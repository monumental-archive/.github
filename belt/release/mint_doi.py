"""Deposit the released source on Zenodo and publish its version DOI.

`mint-doi.yml` calls this as its one step (#1365); before that it was a
211-line `run:` block of bash and `jq`. The behaviour is the block's,
ported: the module docstring of `mint-doi.yml` states the design, and
each function below names the issue that fixed its part.

INPUTS. From the environment, as the step sets them: `ZENODO_TOKEN`
(sent only in the Authorization header of authenticated calls, never in
a URL, never printed), `BASE_URL`, `UNTRUSTED_VERSION`, `TAG`,
`GITHUB_REPOSITORY`, `GITHUB_STEP_SUMMARY`, `ORG_USER_AGENT`, and the
`GH_TOKEN` the `gh` CLI reads. The pipeline sentence of the description
is an argument, so no organisation name lives here.

IDEMPOTENCY (#484). Reads and PUTs converge on the same state however
often they run, so they retry. POSTs create and a DELETE removes: one
shot, never retried; their safety is the state oracle (the concept's
latest PUBLISHED version), consulted before acting and again after a
failed publish. The truth is the archive's state, never an HTTP status.

stdlib only (`urllib`, `json`): no YAML library enters the canon to read
three fields out of CITATION.cff (`read_citation`).
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import http.client
import itertools
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, override
from urllib.parse import quote

from belt import decoded, findings, inputs, typed_std, workflow_command

if TYPE_CHECKING:
    from collections.abc import Mapping

RDM = "application/vnd.inveniordm.v1+json"
JSON = "application/json"
# curl's transient set, which `--retry` without `--retry-all-errors`
# retries: a read whose 404 is an answer (the licence vocabulary).
TRANSIENT = frozenset({408, 429, 500, 502, 503, 504, 522, 524})
# curl `--retry 5 --retry-max-time 120`: five retries, the first after a
# second, doubling, none started past two minutes.
RETRIES = 5
RETRY_MAX_TIME = 120
TIMEOUT = 300
# Three oracle reads after a lost publish response, 20 s apart (#484).
RECOVERY_READS = 3
RECOVERY_SPACING = 20
# The first-mint title guard's listing (#1389): page size, and a bound
# on pages that REFUSES when reached - a page cap never decides a pass
# (#316 addendum A). Measured in run 44129109573: `size=100` answers,
# `size=1000` is a 400, and no Link or total header comes back, so a
# short page is the only end there is.
LISTING_PAGE = 100
LISTING_MAX_PAGES = 1000
SPDX_ID = re.compile(r"[A-Za-z0-9.+-]+")
FAMILY = re.compile(r'^\s*- family-names:\s*"?([^"]*?)"?\s*$')
GIVEN = re.compile(r'^\s*given-names:\s*"?([^"]*?)"?\s*$')
ALREADY = (
    "**Already published** — a previous attempt minted this version's DOI;"
    " this run converged on it (#484)."
)
RECOVERED = (
    "**Published despite a lost response** — the publish landed; this run"
    " recovered the DOI from the record (#484)."
)
FIRST = (
    "**First mint** — record the concept DOI in CITATION.cff\n"
    "(`identifiers:`, via fix:citation's preserved field) before\n"
    "the next release; later mints resolve the concept from it."
)
FIRST_CONCEPT = "first release — concept DOI equals this version"


class HttpError(Exception):
    """A request that did not answer 2xx, or did not answer at all."""

    def __init__(self, method: str, url: str, detail: str) -> None:
        """Name the request and what went wrong."""
        super().__init__(f"{method} {url}: {detail}")


def loaded(raw: bytes, what: str) -> object:
    """Decode an answer Zenodo gave, or refuse it by name.

    Returns:
        The decoded value.

    Raises:
        findings.RefusedError: it is not JSON, naming `what`.

    """
    try:
        return decoded.load_json(raw)
    except decoded.UndecodableError as e:
        raise findings.RefusedError(f"{what} is not JSON: {e}", annotate=True) from e


def an_object(value: object, where: str) -> dict[str, object]:
    """Narrow an answer's value to an object, or refuse it by name.

    Returns:
        The object.

    Raises:
        findings.RefusedError: it is not one, naming `where`.

    """
    try:
        return decoded.as_object(value, where)
    except decoded.UndecodableError as e:
        raise findings.RefusedError(str(e), annotate=True) from None


def loaded_object(raw: bytes, what: str) -> dict[str, object]:
    """Decode an answer that is one object, or refuse it by name.

    Returns:
        The object.

    """
    return an_object(loaded(raw, what), what)


def a_string(value: object, where: str) -> str:
    """Narrow an answer's value to a string, or refuse it by name.

    Returns:
        The string.

    Raises:
        findings.RefusedError: it is not one, naming `where`.

    """
    try:
        return decoded.as_str(value, where)
    except decoded.UndecodableError as e:
        raise findings.RefusedError(str(e), annotate=True) from None


def a_list(value: object, where: str) -> list[object]:
    """Narrow an answer's value to a list, or refuse it by name.

    Returns:
        The list.

    Raises:
        findings.RefusedError: it is not one, naming `where`.

    """
    try:
        return decoded.as_array(value, where)
    except decoded.UndecodableError as e:
        raise findings.RefusedError(str(e), annotate=True) from None


def nonempty(value: object) -> str | None:
    """Read a field Zenodo answered that the step reports as text.

    Returns:
        The string, or None when the field is absent, empty or not one.

    """
    return value if isinstance(value, str) and value else None


def rendered(value: object) -> str:
    """Render an id as the step always has: a string as is, else compact.

    Returns:
        The id's text.

    """
    return value if isinstance(value, str) else compact(value)


@dataclass(frozen=True)
class Deposition:
    """A deposition, as the step reads one: its id, links and files."""

    id: str
    self_url: str
    bucket: str
    publish: str
    # Each file's id, as its delete URL names it.
    files: list[str]


def an_id(holder: dict[str, object], where: str) -> str:
    """Read the id of an object Zenodo answered, or refuse it by name.

    Returns:
        The id's text.

    Raises:
        findings.RefusedError: the object has none, naming `where`.

    """
    if "id" not in holder:
        raise findings.RefusedError(f"{where} has no id", annotate=True)
    return rendered(holder["id"])


def deposition(raw: bytes, what: str) -> Deposition:
    """Read a deposition Zenodo answered, or refuse it by name.

    Returns:
        Its id, links and file ids.

    """
    dep = loaded_object(raw, what)
    links = an_object(dep.get("links"), f"{what}'s links")
    a_file = f"a file of {what}"
    files = [
        an_id(an_object(item, a_file), a_file)
        for item in a_list(dep.get("files") or [], f"{what}'s files")
    ]
    return Deposition(
        id=an_id(dep, what),
        self_url=a_string(links.get("self"), f"{what}'s links.self"),
        bucket=a_string(links.get("bucket"), f"{what}'s links.bucket"),
        publish=a_string(links.get("publish"), f"{what}'s links.publish"),
        files=files,
    )


def rights_ids(value: object, where: str) -> str:
    """Read a record's licence ids, as `jq -c '[.metadata.rights[].id]'`.

    Returns:
        The ids, compact.

    Raises:
        decoded.UndecodableError: the record holds no list of rights.

    """
    meta = decoded.as_object(decoded.as_object(value, where).get("metadata"), where)
    ids: list[object] = []
    for right in decoded.as_array(meta.get("rights"), f"{where}'s rights"):
        entry = decoded.as_object(right, f"a right of {where}")
        if "id" not in entry:
            raise decoded.UndecodableError(f"a right of {where} has no id")
        ids.append(entry["id"])
    return compact(ids)


class Latest(NamedTuple):
    """The state oracle's answer: the concept's latest published version."""

    # The record's `doi` as it said it, read where the step reports it.
    doi: object
    concept: str
    recid: str
    version: str


def compact(value: object) -> str:
    """Render JSON the way `jq -c` does.

    Returns:
        The value with no insignificant whitespace.

    """
    return json.dumps(
        value,
        separators=(",", ":"),
        ensure_ascii=False,  # pragma: no mutate -- None is as false
    )


@dataclass(frozen=True)
class Citation:
    """The three things CITATION.cff is read for."""

    creators: list[str]
    licence: str
    concept_doi: str


def read_citation(text: str) -> Citation:
    """Read authors, the licence line and the concept DOI.

    The file is fix:citation's render, so its format is the generator's:
    these reads parse what the generator writes, and nothing more.

    - An author is a `- family-names:` line followed by a
      `given-names:` line; it is credited as "family, given".
    - The licence is the rest of the first `license: ` line, verbatim.
    - The concept DOI is the last word of the first line containing
      `value:` at or after the `identifiers:` line; empty when absent.

    Returns:
        The three fields, unvalidated.

    """
    lines = text.splitlines()
    creators = []
    for here, after in itertools.pairwise(lines):
        family, given = FAMILY.match(here), GIVEN.match(after)
        if family and given:
            creators.append(f"{family.group(1)}, {given.group(1)}")
    licence = next(
        (
            line.removeprefix("license: ")
            for line in lines
            if line.startswith("license: ")
        ),
        "",
    )
    identifiers = itertools.dropwhile(
        lambda line: not line.startswith("identifiers:"), lines
    )
    concept = next(
        (line.split()[-1] for line in identifiers if "value:" in line),
        "",
    )
    return Citation(creators, licence, concept)


def licence_ids(licence: str) -> list[str]:
    """Split a CITATION.cff licence expression into lowercase SPDX ids.

    The record states every licence the tree states (#1246). The
    expression is plain SPDX ids joined by OR or AND; anything richer
    (WITH, parentheses) has no faithful place in a list of licence ids
    and refuses by name. A single id is the degenerate case.

    Returns:
        The ids, lowercased, in order.

    Raises:
        findings.RefusedError: the expression is not plain ids joined by OR/AND.

    """
    ids: list[str] = []
    why = _licence_fault(licence, ids)
    if why:
        raise findings.RefusedError(
            f"CITATION.cff license '{licence}' {why} — the record carries"
            " plain SPDX ids joined by OR or AND",
            annotate=True,
        )
    return ids


def _licence_fault(licence: str, ids: list[str]) -> str:
    """Walk the expression, collecting ids, in the order the guards run.

    Returns:
        Why the expression refuses, or "" when `ids` holds every id.

    """
    if not licence.strip():
        return "is empty"
    if "(" in licence or ")" in licence:
        return "uses parentheses"
    words = licence.split()
    for i, word in enumerate(words):
        fault = _word_fault(word, joins=i % 2 == 1)
        if fault:
            return fault
        if i % 2 == 0:
            ids.append(word.lower())
    if not ids or len(words) % 2 == 0:
        return "is not a complete expression"
    return ""


def _word_fault(word: str, *, joins: bool) -> str:
    """Judge one word of the expression, a join or an id by its place.

    Returns:
        Why the word refuses, or "" when it is what its place holds.

    """
    if joins:
        return "" if word in {"OR", "AND"} else f"joins ids with '{word}'"
    if word in {"WITH", "OR", "AND"}:
        return f"has '{word}' where an id belongs"
    if not SPDX_ID.fullmatch(word):
        return f"has '{word}', which is not an SPDX id"
    return ""


class Ask(NamedTuple):
    """One request: method, URL, whether it carries the token, and its payload."""

    method: str
    url: str
    auth: bool = False
    body: bytes | None = None
    accept: str | None = None
    content_type: str | None = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Authenticated calls never follow a redirect: the token stays put."""

    @override
    @staticmethod
    def redirect_request(*_: object, **__: object) -> None:
        """Refuse: urllib then raises the 3xx as an HTTPError."""


@dataclass
class Zenodo:
    """The Zenodo client, by verb, each retried as its idempotency allows (#484)."""

    base: str
    token: str
    agent: str
    _authed: urllib.request.OpenerDirector = field(
        init=False,
        repr=False,
        default_factory=lambda: urllib.request.build_opener(_NoRedirect()),
    )

    def _once(self, ask: Ask) -> tuple[int, bytes]:
        """Make one request.

        An authenticated one goes through the opener that never
        redirects; a public one through urllib's own, which follows.

        Returns:
            The status and body, whatever the status.

        Raises:
            HttpError: no answer at all, or one that dropped before its end.
            findings.RefusedError: what answered is not an HTTP response.

        """
        bearer = f"Bearer {self.token}" if ask.auth else None
        offered = {
            "User-Agent": self.agent,  # pragma: no mutate -- urllib sends a header's name capitalized, whatever case it is given
            "Authorization": bearer,  # pragma: no mutate -- urllib sends a header's name capitalized, whatever case it is given
            "Accept": ask.accept,  # pragma: no mutate -- urllib sends a header's name capitalized, whatever case it is given
            "Content-Type": ask.content_type,  # pragma: no mutate -- urllib sends a header's name capitalized, whatever case it is given
        }
        headers = {name: value for name, value in offered.items() if value is not None}
        try:
            req = typed_std.request(
                ask.url, data=ask.body, headers=headers, method=ask.method
            )
            try:
                with typed_std.urlopen(
                    req, timeout=TIMEOUT, opener=self._authed if ask.auth else None
                ) as resp:
                    return resp.status, resp.read()
            except urllib.error.HTTPError as e:
                # The error is the response: read it, then close it, or its
                # socket is left for the collector.
                with e:
                    return e.code, e.read()
        except typed_std.NotAResponseError as e:
            raise findings.RefusedError(str(e), annotate=True) from None
        except urllib.error.URLError as e:
            raise HttpError(ask.method, ask.url, str(e.reason)) from e
        except (OSError, http.client.HTTPException) as e:
            raise HttpError(ask.method, ask.url, str(e)) from e

    def _retrying(self, ask: Ask, *, transient_only: bool = False) -> tuple[int, bytes]:
        """Make a request, retrying as curl `--retry 5` does.

        Every answer of 400 or above is retried, as
        `--retry-all-errors` does, unless `transient_only`. The last try
        answers whatever it gets, and its HttpError is the caller's.

        Returns:
            The last status and body.

        """
        start = time.monotonic()
        for retry in range(RETRIES):
            if time.monotonic() - start >= RETRY_MAX_TIME:
                break
            try:
                status, data = self._once(ask)
            except HttpError as e:
                print(f"retrying after {e}", file=sys.stderr)
            else:
                again = (
                    status in TRANSIENT
                    if transient_only
                    else status >= HTTPStatus.BAD_REQUEST
                )
                if not again:
                    return status, data
                print(
                    f"retrying {ask.method} {ask.url}: HTTP {status}", file=sys.stderr
                )
            time.sleep(2.0**retry)
        return self._once(ask)

    @staticmethod
    def _body(ask: Ask, status: int, data: bytes) -> bytes:
        """Take the body of a 2xx answer.

        Returns:
            The body.

        Raises:
            HttpError: any other status.

        """
        if not HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES:
            raise HttpError(ask.method, ask.url, f"HTTP {status}")
        return data

    def get(self, url: str, *, accept: str | None = None) -> bytes:
        """Make an authenticated read, retrying.

        Returns:
            The body of a 2xx answer.

        """
        ask = Ask("GET", url, auth=True, accept=accept)
        return self._body(ask, *self._retrying(ask))

    def put(
        self, url: str, body: bytes, *, content_type: str, accept: str | None = None
    ) -> bytes:
        """Make an authenticated PUT, retrying.

        Returns:
            The body of a 2xx answer.

        """
        ask = Ask(
            "PUT", url, auth=True, body=body, accept=accept, content_type=content_type
        )
        return self._body(ask, *self._retrying(ask))

    def post(
        self, url: str, body: bytes | None = None, *, content_type: str | None = None
    ) -> bytes:
        """Make an authenticated POST, once.

        Returns:
            The body of a 2xx answer.

        """
        ask = Ask("POST", url, auth=True, body=body, content_type=content_type)
        return self._body(ask, *self._once(ask))

    def delete(self, url: str) -> None:
        """Make an authenticated DELETE, once, and take a 2xx answer."""
        ask = Ask("DELETE", url, auth=True)
        self._body(ask, *self._once(ask))

    def public(self, url: str, *, accept: str | None = None) -> bytes:
        """PUBLIC read that may REDIRECT, with no token (#316).

        The concept record redirects to its latest version, so this
        follows — and deliberately sends no credentials through a
        redirect for a read that needs none. Measured on canon v1.22.0:
        the token helper returned the HTML redirect body and the DOI was
        lost after the commitment point.

        Returns:
            The body of a 2xx answer.

        """
        ask = Ask("GET", url, accept=accept)
        return self._body(ask, *self._retrying(ask))

    def status(self, url: str) -> int:
        """Public read whose 404 is an answer: transient retries only.

        Returns:
            The final HTTP status.

        """
        status, _ = self._retrying(Ask("GET", url), transient_only=True)
        return status


def gh(env: Mapping[str, str], *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run the `gh` CLI with the step's environment.

    Returns:
        The finished process, stdout and stderr captured.

    """
    return subprocess.run(["gh", *args], env=env, capture_output=True)


@dataclass
class Mint:
    """One run of the step."""

    env: Mapping[str, str]
    zenodo: Zenodo
    version: str
    tag: str
    repo: str
    summary: str
    ids: list[str] = field(default_factory=list)

    @property
    def rights(self) -> list[dict[str, str]]:
        """The licence ids as InvenioRDM `rights`."""
        return [{"id": i} for i in self.ids]

    def oracle(self, concept_recid: str) -> Latest | None:
        """Read the state oracle (#484).

        The concept's latest PUBLISHED version, read directly — no
        search, so no page cap to resolve it wrongly (#316 addendum A).

        Returns:
            The latest version, or None when the read fails or does not
            answer a record.

        """
        url = f"{self.zenodo.base}/api/records/{concept_recid}/versions/latest"
        try:
            rec = decoded.load_json(self.zenodo.public(url))
        except (HttpError, decoded.UndecodableError) as e:
            print(e, file=sys.stderr)
            return None
        if not decoded.is_object(rec):
            return None
        meta = rec.get("metadata")
        version = meta.get("version") if decoded.is_object(meta) else None
        return Latest(
            doi=rec.get("doi"),
            concept=nonempty(rec.get("conceptdoi")) or "unrecorded",
            recid=rendered(rec.get("id")),
            version=nonempty(version) or "unversioned",
        )

    def converged(self, latest: Latest, extra: str) -> int:
        """Finish green on a version already published: verify it, report it.

        The record's DOI is what the summary names, so a record that
        carries none is refused, as `publish` refuses an answer without
        one, never reported empty.

        Returns:
            0, the green exit.

        Raises:
            findings.RefusedError: the record's `doi` is not a string, or is empty.

        """
        where = f"the latest published record {latest.recid}'s doi"
        doi = a_string(latest.doi, where)
        if not doi:
            raise findings.RefusedError(f"{where} is empty", annotate=True)
        self.verify_published(latest.recid, doi)
        return self.done(doi, latest.concept, extra)

    def done(self, doi: str, concept: str, extra: str | None) -> int:
        """Write the summary and the notice.

        Returns:
            0, the green exit.

        """
        lines = ["### DOI minted", "", f"- version: `{doi}`", f"- concept: `{concept}`"]
        if extra is not None:
            lines += ["", extra]
        with Path(self.summary).open("a") as f:
            f.write("\n".join(lines) + "\n")
        workflow_command.notice(f"DOI {doi} (concept {concept})")
        return 0

    def verify_published(self, recid: str, doi: str) -> None:
        """Check the PUBLISHED record states every licence (#1246).

        The draft's read-back is checked before the publish; that the
        legacy publish keeps the list could not be measured without
        minting, and a record over one of two licences is the false
        claim #316 removed. It cannot be unpublished — the red is the
        signal. Every green exit after a publish passes here, the #484
        convergence paths included; a read that cannot be completed is
        unverified, never a pass. One id: no read.

        Raises:
            findings.RefusedError: unreadable, or states other licences.

        """
        if len(self.ids) <= 1:
            return
        want = compact(self.ids)
        try:
            got = rights_ids(
                decoded.load_json(
                    self.zenodo.public(
                        f"{self.zenodo.base}/api/records/{recid}", accept=RDM
                    )
                ),
                f"the published record {recid}",
            )
        except (HttpError, decoded.UndecodableError) as e:
            raise findings.RefusedError(
                f"the published record {recid} could not be read back — the"
                f" licences of DOI {doi} are unverified",
                [str(e)],
                annotate=True,
            ) from e
        if got != want:
            raise findings.RefusedError(
                f"the published record's licences read back as {got}, not {want}"
                f" — the DOI {doi} states less than CITATION.cff",
                annotate=True,
            )

    def fetch(self) -> tuple[bytes, Citation]:
        """Fetch the tag's source tarball and its CITATION.cff.

        The tarball is GitHub's own of the tag, so the DOI names the
        released bytes. CITATION.cff is read at the tag — the attested
        revision — and is REQUIRED: a permanent record never publishes a
        fallback (#316 findings 1+6). gh's exit status decides, not a
        decoder: on a 404 gh prints the JSON error body to stdout.

        Returns:
            The tarball's bytes and the parsed citation.

        Raises:
            findings.RefusedError: either fetch fails.

        """
        tar = gh(self.env, "api", f"repos/{self.repo}/tarball/{self.tag}")
        if tar.returncode != 0:
            sys.stderr.write(tar.stderr.decode(errors="replace"))
            raise findings.RefusedError(
                f"the source tarball of {self.tag} could not be fetched", annotate=True
            )
        cff = gh(
            self.env,
            "api",
            f"repos/{self.repo}/contents/CITATION.cff?ref={self.tag}",
            "--jq",
            ".content",
        )
        text = None
        if cff.returncode == 0:
            # binascii.Error and UnicodeDecodeError both subclass ValueError.
            with contextlib.suppress(ValueError):
                text = base64.b64decode(cff.stdout).decode()
        if text is None:
            raise findings.RefusedError(
                f"no CITATION.cff at {self.tag} — a DOI-minting repo derives one"
                " from REUSE.toml (fix:citation; lint:citation gates this upstream)",
                annotate=True,
            )
        return tar.stdout, read_citation(text)

    def check_vocabulary(self, licence: str) -> None:
        """Ask Zenodo's licence vocabulary for every id, before any deposit.

        A public read (no token); transient answers retry, and a 404 is
        the vocabulary's no.

        Raises:
            findings.RefusedError: an id is absent, or the answer is not 200.

        """
        for i in self.ids:
            code = self.zenodo.status(
                f"{self.zenodo.base}/api/vocabularies/licenses/{i}"
            )
            if code == HTTPStatus.NOT_FOUND:
                raise findings.RefusedError(
                    f"licence id '{i}' (from CITATION.cff '{licence}') is not in"
                    " Zenodo's licence vocabulary",
                    annotate=True,
                )
            if code != HTTPStatus.OK:
                raise findings.RefusedError(
                    f"Zenodo's licence vocabulary answered HTTP {code} for '{i}'"
                    " — not minting on an unchecked licence",
                    annotate=True,
                )

    def read_listing(self, query: str) -> list[dict[str, object]]:
        """Read a deposition listing to its end, page by page (#1389).

        The end is a page shorter than the page size. A page that cannot
        be read, is not a list, or a listing still full at the page
        bound refuses: a guard that saw part of the listing has not
        checked it.

        Returns:
            Every entry, in the order the pages answered.

        Raises:
            findings.RefusedError: the listing could not be read to its end, or
                holds an entry that is not a deposition.

        """
        z = self.zenodo
        entries: list[dict[str, object]] = []
        for page in range(1, LISTING_MAX_PAGES + 1):
            url = (
                f"{z.base}/api/deposit/depositions?{query}"
                f"&size={LISTING_PAGE}&page={page}"
            )
            try:
                got = decoded.load_json(z.get(url))
            except (HttpError, decoded.UndecodableError) as e:
                print(e, file=sys.stderr)
                break
            if not decoded.is_array(got):
                break
            entries += (
                an_object(item, f"an entry of the deposition listing ({query})")
                for item in got
            )
            if len(got) < LISTING_PAGE:
                return entries
        raise findings.RefusedError(
            f"the deposition listing ({query}) could not be read to its end"
            f" ({len(entries)} entries read) — a first mint is never checked"
            " against part of it",
            annotate=True,
        )

    def first_deposit(self) -> Deposition:
        """Create a deposition for a first mint, behind the title guard.

        A submitted deposition already bearing this title is a concept
        the tree failed to record; minting again would split the
        citation record permanently.

        Returns:
            The new deposition.

        Raises:
            findings.RefusedError: a submitted deposition bears the title.

        """
        # The FULL title, quoted, slash encoded (#1389). Measured in run
        # 44129109573 on production: `title:"<repo name>"` answered []
        # for both `.github` and `edtf`, so the guard had never matched
        # anything; `title:"<owner>/<repo>"` answered exactly the record
        # for both, the slash encoded or literal.
        title = quote(
            self.repo,
            safe="",  # pragma: no mutate -- quote never escapes a letter, so a safe set of letters is the empty one
        )
        listing = self.read_listing(f"q=title:%22{title}%22")
        if any(
            d.get("title") == self.repo and d.get("submitted") is True for d in listing
        ):
            raise findings.RefusedError(
                "a submitted deposition already bears this title but CITATION.cff"
                " records no concept DOI — record it under identifiers: before"
                " minting again",
                annotate=True,
            )
        created = self.zenodo.post(
            f"{self.zenodo.base}/api/deposit/depositions", b"{}", content_type=JSON
        )
        return deposition(created, "the new deposition")

    def new_version(self, concept_recid: str, latest: str) -> Deposition:
        """Open a new version of the concept, emptied of inherited files.

        An unpublished draft under the concept is the wreckage of an
        interrupted run: it blocks newversion and its contents are
        unknown, so it is deleted and the deposit built fresh. Published
        records are never touched: a draft is deleted only when it is
        unsubmitted AND under this concept, whatever the search matched.

        Returns:
            The new version's draft deposition.

        """
        z = self.zenodo
        what = "the draft listing"
        listing = z.get(
            f"{z.base}/api/deposit/depositions?q=conceptrecid:{concept_recid}"
            "&status=draft&size=50"
        )
        for item in a_list(loaded(listing, what), what):
            d = an_object(item, f"an entry of {what}")
            under = rendered(d.get("conceptrecid")) == concept_recid
            if d.get("submitted") is False and under:
                links = an_object(d.get("links"), f"a stale draft's links in {what}")
                url = a_string(
                    links.get("self"), f"a stale draft's links.self in {what}"
                )
                workflow_command.notice(
                    f"deleting stale unpublished draft {url} left by an interrupted run"
                )
                z.delete(url)
        what = "the newversion answer"
        newv = loaded_object(
            z.post(f"{z.base}/api/deposit/depositions/{latest}/actions/newversion"),
            what,
        )
        links = an_object(newv.get("links"), f"{what}'s links")
        draft = a_string(links.get("latest_draft"), f"{what}'s links.latest_draft")
        dep = deposition(z.get(draft), "the new draft")
        for fid in dep.files:
            z.delete(f"{dep.self_url}/files/{fid}")
        return dep

    def set_rights(self, recid: str) -> None:
        """Put every licence on the draft through the InvenioRDM API.

        The legacy metadata PUT sets ONE licence and collapses any list
        already on the draft, so with more than one id the full list goes
        on through the InvenioRDM draft of the same record — the
        deposition id IS the record id. Measured on production Zenodo,
        drafts only (#1246): without the InvenioRDM media type
        /api/records answers in the legacy shape and drops `rights`;
        with it, a read-modify-write of {metadata, files} sets every id
        and changes nothing else. A PUT, so it retries.

        Raises:
            findings.RefusedError: the read-back names other ids.

        """
        z = self.zenodo
        url = f"{z.base}/api/records/{recid}/draft"
        what = f"the InvenioRDM draft {recid}"
        draft = loaded_object(z.get(url, accept=RDM), what)
        meta = an_object(draft.get("metadata"), f"{what}'s metadata")
        if "files" not in draft:
            raise findings.RefusedError(f"{what} has no files", annotate=True)
        meta["rights"] = self.rights
        body = compact({"metadata": meta, "files": draft["files"]}).encode()
        what = f"{what}'s read-back"
        back = loaded(z.put(url, body, content_type=JSON, accept=RDM), what)
        try:
            got = rights_ids(back, what)
        except decoded.UndecodableError as e:
            raise findings.RefusedError(str(e), annotate=True) from None
        if got != compact(self.ids):
            raise findings.RefusedError(
                f"the draft's licences read back as {got}, not the"
                f" {compact(self.rights)} CITATION.cff states — not publishing",
                annotate=True,
            )

    def metadata(self, cff: Citation, pipeline: str) -> str:
        """Write the legacy deposit's metadata document.

        Returns:
            The document, as compact JSON.

        """
        desc = f"Release {self.tag} of {self.repo}. {pipeline}"
        # A list of licences cannot say OR from AND, so the expression
        # itself is quoted, exactly as CITATION.cff has it.
        if len(self.ids) > 1:
            desc += (
                f" Licensed under the SPDX expression {cff.licence},"
                " as CITATION.cff states it."
            )
        # The legacy deposit's `license` is ONE string (measured, #1246:
        # a list answers 400). It carries the first id.
        return compact({
            "metadata": {
                "title": self.repo,
                "upload_type": "software",
                "description": desc,
                "version": self.version,
                "creators": [{"name": n} for n in cff.creators],
                "access_right": "open",
                "license": self.ids[0],
            }
        })

    @staticmethod
    def concept_record(concept_doi: str) -> str:
        """Read the concept's Zenodo record id off its DOI.

        Returns:
            The record id.

        Raises:
            findings.RefusedError: the DOI does not end in one.

        """
        recid = concept_doi.rpartition(".")[2]
        if not recid.isascii() or not recid.isdecimal():
            raise findings.RefusedError(
                f"CITATION.cff concept DOI '{concept_doi}' does not end"
                " in a Zenodo record id",
                annotate=True,
            )
        return recid

    def upload(self, dep: Deposition, tarball: bytes, metadata: str) -> None:
        """Put the tarball and the metadata on the draft, then its rights."""
        _, name = self.repo.split("/")
        self.zenodo.put(
            f"{dep.bucket}/{name}-{self.version}.tar.gz",
            tarball,
            content_type="application/octet-stream",
        )
        self.zenodo.put(dep.self_url, metadata.encode(), content_type=JSON)
        if len(self.ids) > 1:
            self.set_rights(dep.id)

    def publish(self, dep: Deposition) -> tuple[str, str] | None:
        """Make the one POST that publishes, reading its DOIs.

        The commitment point. One POST — then the truth is the archive's
        state (#484, measured on v1.34.1: the publish landed and the
        response was lost). A failure to get a DOI out of the response
        is said, for the caller to re-read the oracle.

        Returns:
            The version DOI and the concept DOI, or None when the
            response did not carry a version DOI.

        """
        try:
            answer = loaded_object(self.zenodo.post(dep.publish), "the publish answer")
        except (HttpError, findings.RefusedError) as e:
            print(e, file=sys.stderr)
            return None
        doi = nonempty(answer.get("doi"))
        if doi is None:
            return None
        return doi, nonempty(answer.get("conceptdoi")) or FIRST_CONCEPT

    def recovered(self, concept_recid: str) -> int | None:
        """Re-read the oracle after a lost publish response, spaced.

        A publish that landed as the response was lost may take a moment
        to appear as the latest version.

        Returns:
            The green exit when this version appeared; None when it never did.

        """
        for read in range(RECOVERY_READS):
            if read:
                time.sleep(RECOVERY_SPACING)
            now = self.oracle(concept_recid)
            if now is not None and now.version == self.version:
                return self.converged(now, RECOVERED)
        return None

    def run(self, pipeline: str) -> int:
        """Deposit, then publish — the DOI names the released bytes.

        Returns:
            The exit status.

        Raises:
            findings.RefusedError: any refusal.

        """
        tarball, cff = self.fetch()
        if not cff.creators:
            raise findings.RefusedError(
                "CITATION.cff carries no authors — the record credits people,"
                " never an account name",
                annotate=True,
            )
        self.ids = licence_ids(cff.licence)
        self.check_vocabulary(cff.licence)
        metadata = self.metadata(cff, pipeline)
        if cff.concept_doi:
            concept_recid = self.concept_record(cff.concept_doi)
            # One read answers two questions: is the goal state already
            # true (a rerun after a lost publish response), and if not,
            # which record does newversion grow from?
            latest = self.oracle(concept_recid)
            if latest is None:
                raise findings.RefusedError(
                    f"the concept record {concept_recid} did not resolve to a"
                    " latest published version",
                    annotate=True,
                )
            if latest.version == self.version:
                return self.converged(latest, ALREADY)
            dep = self.new_version(concept_recid, latest.recid)
        else:
            concept_recid = None
            dep = self.first_deposit()
        self.upload(dep, tarball, metadata)
        # Present on a re-read means this run's publish landed — green;
        # absent means it failed — red. First mints have no concept to
        # re-read; there a lost response stays red, and the rerun fails
        # closed on the title guard.
        published = self.publish(dep)
        if published is None and concept_recid is not None:
            status = self.recovered(concept_recid)
            if status is not None:
                return status
        if published is None:
            raise findings.RefusedError(
                "publish failed and the concept's latest published version is"
                f" not {self.version}",
                annotate=True,
            )
        doi, concept = published
        self.verify_published(dep.id, doi)
        return self.done(doi, concept, FIRST if concept_recid is None else None)


class Args(argparse.Namespace):
    """The step's one flag, typed as parsed."""

    pipeline: str


def main(argv: list[str], env: Mapping[str, str] | None = None) -> int:
    """Run the step from its environment.

    An input not set ends it before any request (the reader's refusal).

    Returns:
        The exit status: 0 published (or converged).

    Raises:
        findings.RefusedError: a refusal, annotated, raised where it is
            found; a failed request or an answer that does not decode,
            uncaught below, is one here, named by its kind.

    """
    parser = argparse.ArgumentParser(
        prog="belt mint-doi", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "--pipeline",
        required=True,
        help="the description's sentence on how the release was built and proven",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    env = os.environ if env is None else env
    mint = Mint(
        env=env,
        zenodo=Zenodo(
            inputs.required("BASE_URL", env=env),
            inputs.required("ZENODO_TOKEN", env=env),
            inputs.required("ORG_USER_AGENT", env=env),
        ),
        version=inputs.required("UNTRUSTED_VERSION", env=env),
        tag=inputs.required("TAG", env=env),
        repo=inputs.required("GITHUB_REPOSITORY", env=env),
        summary=inputs.required("GITHUB_STEP_SUMMARY", env=env),
    )
    try:
        return mint.run(args.pipeline)
    except (HttpError, ValueError) as e:
        raise findings.RefusedError(f"{type(e).__name__}: {e}", annotate=True) from e
