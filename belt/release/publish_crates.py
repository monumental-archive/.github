"""Publish a workspace to crates.io, resumably (#1383; the step's history below).

The body of publish-rust-crate.yml's Publish step, moved out of the YAML
so it is tested where it lives. Run from the caller's checkout, with the
canon tree beside this file; `cargo` is the caller's pinned toolchain.

RESUMABLE. A crate already at this version is a completed step, not a
failure. crates.io is yank-only, so re-running a partly finished release
must converge rather than abort. `cargo publish --workspace` does not do
that by itself: it refuses the whole workspace when any member already
exists — edtf v1.3.3's crates leg died that way on every re-run (#1218).
So the index is asked first, and what is there is excluded.

1. The members this run would publish: workspace members with crates.io
   among their registries, with their versions. Nothing else narrows it
   (#1273): a member the build could not compile still publishes unless
   its own manifest says `publish = false`. The set is the canon's
   (belt/release/crates_io_members.py), the same one the build read to
   decide its release subjects (#1310) — one definition, read from the
   one cargo metadata run.
2. The sparse index, the static host, is asked for each exact name and
   version, at the path the belt's one index rule names (#1383). A 404 or
   a record without the version is "not published"; any other answer
   fails the run by status and is never read as "not published". The
   org's User-Agent rides anyway — the API host's policy is the reason it
   exists (#907).
3. A member on the index at this version is skipped only if it is the
   same bytes: it is packaged here (`--no-verify`, so no build runs, as
   for the publish) and the .crate's sha256 compared with the index's
   `cksum`. A resumed release must be resuming the release that was cut.
4. Nothing left is a finished leg, not a failure — and it mints no token
   it would not use.
5. Trusted publishing, by hand rather than through an action. This is the
   one job in the organisation holding `id-token: write` beside a checkout
   of caller source, and third-party code belongs there least of all.
   Contract read from crates.io's own exchange handler:
       POST /api/v1/trusted_publishing/tokens  {"jwt": "<oidc>"}
       -> {"token": "<short-lived crates.io token>"}
   The audience is `crates.io`. Neither token is ever printed, and the
   exchanged one is masked before it can reach a log. It is single-use —
   crates.io records the JWT's jti and rejects a replay — so each run
   mints its own.

THE USER-AGENT IS LOAD-BEARING (#907). crates.io's data access policy
requires a request to identify who is making it, and its protection layer
refuses an unidentified one BEFORE any trusted-publishing validation
happens. Without the header the exchange dies as HTTP 403 carrying only a
boilerplate "unable to process your request" naming neither the header
nor the endpoint, which reads like a trust-configuration mismatch — three
of edtf v1.3.2's release runs were spent looking at its publisher config,
which was correct the whole time. Measured 2026-08-24 with a deliberately
invalid JWT: UA-less answers 403, and with it the same request reaches
real validation and answers 400 "Failed to decode JWT". If that 403 ever
returns, the policy has tightened again — look at the header before
looking at the publisher config.

The environment carries ORG_USER_AGENT and, from the runner,
ACTIONS_ID_TOKEN_REQUEST_URL and ACTIONS_ID_TOKEN_REQUEST_TOKEN.
"""

import argparse
import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from belt import (
    cargo_workspace,
    crates_index,
    decoded,
    findings,
    inputs,
    pinned,
    typed_std,
    workflow_command,
)
from belt.release import crates_io_members

if TYPE_CHECKING:
    from collections.abc import Mapping

EXCHANGE = "https://crates.io/api/v1/trusted_publishing/tokens"
HTTP_OK = 200
HTTP_NOT_FOUND = 404
TIMEOUT = 60


@dataclass
class Response:
    """One HTTP answer: the status (None when no whole one came) and body."""

    status: int | None
    body: bytes

    @property
    def said(self) -> str:
        """Name the answer as the job log says it: its status, or nothing.

        Returns:
            The status, or "nothing" when no host answered.

        """
        return "nothing" if self.status is None else str(self.status)


def http(url: str, headers: Mapping[str, str], data: bytes | None = None) -> Response:
    """Make one request, answering every status rather than raising.

    A request with data is a POST and one without a GET, urllib's own
    choice and the only two this step makes.

    Returns:
        The status and body, or a None status when the host never answered
        whole: no connection, no answer in time, or one that dropped.

    Raises:
        findings.RefusedError: what answered is not an HTTP response.

    """
    try:
        req = typed_std.request(url, data=data, headers=headers)
        answer = typed_std.answered(
            req,
            timeout=TIMEOUT,  # pragma: no mutate -- None waits forever where TIMEOUT stops at a minute; no row can wait either out
        )
    except typed_std.NotAResponseError as e:
        raise findings.RefusedError(str(e), annotate=True) from None
    except typed_std.NoAnswerError:
        return Response(None, b"")
    return Response(answer.status, answer.body)


class Fetch(Protocol):
    """Make one HTTP request: `http`, or a test's stand-in for it."""

    def __call__(
        self, url: str, headers: Mapping[str, str], data: bytes | None = None
    ) -> Response:
        """Answer one request."""
        ...


def say(line: object) -> None:
    """Print one job-log line at once, in order with cargo's own."""
    print(line, flush=True)


def index_records(body: bytes) -> list[dict[str, object]] | None:
    """Read an index file: one JSON object per line.

    One that does not read so is unread, never "not published": bytes
    that are not UTF-8, or a line that is not an object, died in the
    reader as a traceback (#1556).

    Returns:
        Each record, or None when the file is not so.

    """
    records: list[dict[str, object]] = []
    for line in body.split(b"\n"):
        if not line.strip():
            continue
        try:
            record = decoded.load_json(line)
        except decoded.UndecodableError:
            return None
        if not decoded.is_object(record):
            return None
        records.append(record)
    return records


def answer_field(body: bytes, key: str, where: str) -> str:
    """Read one string field of a JSON object something answered.

    Returns:
        The field's value.

    Raises:
        findings.RefusedError: the answer is not JSON, not an object, or its field
            is not a string; naming `where`.

    """
    try:
        doc = decoded.load_json(body)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"{where} is not JSON: {err}", annotate=True
        ) from err
    try:
        return decoded.as_str(
            decoded.as_object(doc, where).get(key), f"{where}'s {key}"
        )
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), annotate=True) from err


def published_checksum(
    name: str, version: str, user_agent: str, fetch: Fetch
) -> str | None:
    """Ask the sparse index whether name@version is published.

    Returns:
        The index's checksum for that version, or None when it is not published.

    Raises:
        findings.RefusedError: when the index answered anything but 200 or 404,
            or a 200 that is not one JSON record per line with a cksum.

    """
    url = crates_index.index_url(name)
    answer = fetch(url, {"User-Agent": user_agent})
    if answer.status == HTTP_NOT_FOUND:
        return None
    if answer.status != HTTP_OK:
        raise findings.RefusedError(
            f"the crates.io index answered {answer.said} for {name} ({url});"
            ' an unread index is not "not published"',
            annotate=True,
        )
    records = index_records(answer.body)
    if records is not None:
        for record in records:
            if record.get("vers") == version:
                cksum = record.get("cksum")
                if isinstance(cksum, str) and cksum:
                    return cksum
                break
        else:
            return None
    raise findings.RefusedError(
        f"the crates.io index for {name} ({url}) is not one JSON"
        ' record per line with a cksum; an unread index is not "not published"',
        annotate=True,
    )


def exchange_token(user_agent: str, fetch: Fetch) -> str:
    """Mint the runner's OIDC token for crates.io and exchange it.

    A step without the runner's token request is the reader's refusal.

    Returns:
        The short-lived crates.io token.

    Raises:
        findings.RefusedError: when either request is answered with anything but 200,
            or with anything but a JSON object holding its token string, or
            the token is one cargo refuses to send.

    """
    url = inputs.required("ACTIONS_ID_TOKEN_REQUEST_URL")
    bearer = inputs.required("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    oidc = fetch(f"{url}&audience=crates.io", {"Authorization": f"bearer {bearer}"})
    if oidc.status != HTTP_OK:
        raise findings.RefusedError(
            f"the runner's OIDC token endpoint answered {oidc.said}", annotate=True
        )
    jwt = answer_field(oidc.body, "value", "the runner's OIDC token answer")
    payload: dict[str, str] = {"jwt": jwt}
    exchanged = fetch(
        EXCHANGE,
        {"content-type": "application/json", "User-Agent": user_agent},
        json.dumps(payload).encode(),
    )
    if exchanged.status != HTTP_OK:
        raise findings.RefusedError(
            f"the crates.io token exchange answered {exchanged.said}"
            " — if 403, check the User-Agent before the publisher config (#907)",
            annotate=True,
        )
    token = answer_field(
        exchanged.body, "token", "the crates.io token exchange's answer"
    )
    # cargo sends it in a header, so it takes neither an empty one nor a
    # control character, and no process can be given a NUL in its environment.
    if not token or not token.isprintable():
        raise findings.RefusedError(
            "the crates.io token exchange answered a token that is empty or"
            " holds a character that does not print",
            annotate=True,
        )
    return token


def cargo() -> str:
    """Find the cargo of the pin the step hands over (#3459, #3568).

    Returns:
        Its path. A step that hands none is the reader's refusal.

    """
    return pinned.toolchain("cargo", inputs.required("PIN"))


def workspace() -> tuple[Path, list[tuple[str, str]]]:
    """Read cargo's account of the workspace: its target, and what ships.

    Returns:
        The target directory, and each member crates.io receives.

    A read that fails ends the step at the launcher (#2444).

    Raises:
        findings.RefusedError: cargo metadata is not its shape, naming the field.

    """
    metadata = cargo_workspace.workspace(cargo=cargo())
    try:
        target = decoded.as_str(
            metadata.get("target_directory"), "cargo metadata's target_directory"
        )
        return Path(target), crates_io_members.members(metadata)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), annotate=True) from err


def run(fetch: Fetch) -> int:
    """Publish what is not yet on crates.io.

    Every command runs in the job's own environment and working
    directory. An unread workspace, index or exchange raises from the
    helpers above, each an annotated `findings.RefusedError` for the
    launcher to write; an input not set is the reader's refusal.

    Returns:
        The exit code: cargo publish's own, or 0 when nothing was left.

    Raises:
        findings.RefusedError: `cargo package` failed, at its status.
        ExceptionGroup: a refusal per crate whose checksum differs.

    """
    user_agent = inputs.required("ORG_USER_AGENT")
    target_dir, shipping = workspace()
    held: list[tuple[str, str, str]] = []
    for name, version in shipping:
        cksum = published_checksum(name, version, user_agent, fetch)
        if cksum is not None:
            held.append((name, version, cksum))

    if held:
        named = [flag for name, _, _ in held for flag in ("-p", name)]
        package = [cargo(), "package", "--locked", "--no-verify", *named]
        packed = subprocess.run(package).returncode
        if packed != 0:
            raise findings.RefusedError(
                f"{pinned.spelled(package)} exited {packed}",
                status=packed,
                annotate=True,
            )
        differs: list[findings.RefusedError] = []
        for name, version, cksum in held:
            crate = target_dir / "package" / f"{name}-{version}.crate"
            local = hashlib.sha256(crate.read_bytes()).hexdigest()
            if local == cksum:
                say(f"{name}: already on crates.io at {version}, skipped")
            else:
                differs.append(
                    findings.RefusedError(
                        f"{name} {version} is on crates.io with checksum"
                        f" {cksum}, but this tree packages {local}",
                        annotate=True,
                    )
                )
        if differs:
            raise ExceptionGroup("the crates already published differ", differs)

    if len(held) == len(shipping):
        say(
            "every crate this release publishes is already on crates.io"
            " at its version; nothing to publish"
        )
        return 0

    token = exchange_token(user_agent, fetch)
    workflow_command.mask(token)
    excludes = [flag for name, _, _ in held for flag in ("--exclude", name)]
    publish = [
        cargo(),
        "publish",
        "--workspace",
        "--locked",
        "--no-verify",
        *excludes,
    ]
    return subprocess.run(
        publish, env={**os.environ, "CARGO_REGISTRY_TOKEN": token}
    ).returncode


def main(argv: list[str]) -> int:
    """Run against the job's environment and working directory.

    Returns:
        The exit code.

    """
    argparse.ArgumentParser(
        prog="belt publish-crates",
        description="Run against the job's environment and working directory",
    ).parse_args(argv)
    return run(http)
