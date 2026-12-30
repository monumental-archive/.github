"""Publish a packed tarball to npm with trusted publishing (#1383).

The body of publish-wasm-npm.yml's Publish step, moved out of the YAML so
it is tested where it lives. Run from the caller's checkout, with the
packed tarball under dist/ and the caller's npm pin in PIN:

    belt publish-npm <name@version>

TWO HALVES OF ONE QUESTION (#907). Trusted publishing needs npm >= 11.5.1,
which detects the OIDC environment itself — no token is exchanged by hand
and none is ever printed. If the pinned npm is too old the answer is to
bump the pin, never to mutate the runner with an unpinned global install.
That proves npm CAN do trusted publishing; the second check proves the
runner OFFERED it. Neither implies the other, and the missing second half
is what cost edtf v1.3.2 three release runs: npm, finding no OIDC
environment, does not say so — it looks for a stored credential and dies
`ENEEDAUTH ... This command requires you to be logged in`, which reads as
a missing token secret and sends the reader to the registry's publisher
config, which was correct all along.

RESUMABLE. A version already on the registry is a completed step, not a
failure; the unpublish window makes re-runs real.

THE PUBLISH. npm generates provenance automatically under trusted
publishing; --provenance is asserted anyway so a silent fallback to a
weaker auth path fails instead of publishing unattested. The `./` prefix
is load-bearing: an argument with one slash and no leading `./` is a
GitHub SHORTHAND to npm (owner/repo), and it tried to git-clone
dist/<name>.tgz as a repository (found by the v0.14.0 run).

ON FAILURE ONLY, npm's own debug log is printed (#907): npm writes the
line naming the step it failed at to a file and prints only a path, so
three re-runs of edtf v1.3.2 were blind by construction. It is MASKED,
because it is a third-party CLI's log from an authenticated path landing
in a public job log: lines naming a credential are dropped outright
rather than rewritten — dropping cannot half-work — and any long opaque
token-shaped run of characters left elsewhere is redacted. The lines this
exists to read (`npm verb publish`, the OIDC calls) carry no credentials,
so the masking cannot eat the evidence.
"""

import argparse
import os
import re
import subprocess
from pathlib import Path

from belt import (
    decoded,
    findings,
    inputs,
    pinned,
    typed_std,
    version_order,
    workflow_command,
)

NEED = "11.5.1"
LOG_TAIL = 300
CREDENTIAL_LINE = re.compile(
    r"[Aa]uthorization|[Bb]earer|_authToken|[Ss]et-[Cc]ookie|npm-otp"
)
TOKEN_SHAPED = re.compile(r"[A-Za-z0-9_-]{32,}")


def say(line: str) -> None:
    """Print one job-log line at once, in order with npm's own."""
    workflow_command.say(line)


def version_key(version: str) -> tuple[tuple[int, str], ...]:
    """Order versions as `sort -V` orders these: numerically, part by part.

    Returns:
        The version's numeric parts, as `version_order.number` reads each.

    """
    return tuple(
        version_order.number(typed_std.required(m))
        for m in re.finditer(r"[0-9]+", version)
    )


def npm(*args: str) -> subprocess.CompletedProcess[bytes]:
    """Run the npm of the pin the step hands over, in the job's directory.

    Returns:
        The finished process, its output captured for the three reads.

    """
    return subprocess.run(
        [pinned.toolchain("npm", inputs.required("PIN")), *args],
        capture_output=args[0] in {"--version", "view", "config"},
    )


def masked(log: str) -> list[str]:
    """Drop credential lines and redact token-shaped runs, keeping the tail.

    Returns:
        The last LOG_TAIL lines that survive, each redacted.

    """
    kept = [
        TOKEN_SHAPED.sub("<redacted>", line)
        for line in decoded.lines(log)
        if not CREDENTIAL_LINE.search(line)
    ]
    return kept[-LOG_TAIL:]


def show_debug_log() -> None:
    """Print npm's latest debug log, masked, or say there is none."""
    # Shown, not read: npm's failure is what the step ends with, so a name
    # that is not UTF-8 is a directory not found, never a refusal.
    asked = decoded.shown_text(npm("config", "get", "logs-dir").stdout).strip()
    logdir = Path(asked) if asked else None
    if logdir is None or not logdir.is_dir():
        logdir = Path.home() / ".npm" / "_logs"
    logs = sorted(str(p) for p in logdir.rglob("*-debug-0.log") if p.is_file())
    if not logs:
        workflow_command.warning(f"npm left no debug log under {logdir}")
        return
    workflow_command.group(f"npm debug log (masked) — {logs[-1]}")
    for line in masked(decoded.shown_text(Path(logs[-1]).read_bytes())):
        say(line)
    workflow_command.endgroup()


def run(package: str) -> int:
    """Publish the one tarball under dist/ unless the version is already out.

    npm runs in the job's own environment and working directory.

    Returns:
        The exit code: npm publish's own, 0 when already published.

    Raises:
        findings.RefusedError: npm is too old, the job has no OIDC token
            endpoint, or dist/ does not hold exactly one tarball.

    """
    have = decoded.load_text(npm("--version").stdout).strip()
    if version_key(have) < version_key(NEED):
        raise findings.RefusedError(
            f"npm {have} < {NEED}; trusted publishing needs {NEED}+"
            " — bump the pin in this repository's mise config",
            annotate=True,
        )
    if not os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL") or not os.environ.get(
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN"
    ):
        raise findings.RefusedError(
            "the OIDC token endpoint is absent from this job's environment,"
            " so npm cannot use trusted publishing — every job in the call chain must"
            " grant id-token: write, including the caller's own job in its repository",
            annotate=True,
        )
    say(f"trusted publishing: npm {have}, OIDC endpoint present")

    if npm("view", package, "version").returncode == 0:
        workflow_command.notice(
            f"{package} already on the registry; publish is complete"
        )
        return 0

    # The shell's `dist/*.tgz`: hidden names are not matched.
    tarballs = sorted(
        str(p) for p in Path("dist").glob("*.tgz") if not p.name.startswith(".")
    )
    if len(tarballs) != 1:
        raise findings.RefusedError(
            f"expected exactly one tarball, found {len(tarballs)}", annotate=True
        )

    rc = npm(
        "publish", f"./{tarballs[0]}", "--provenance", "--access", "public"
    ).returncode
    if rc != 0:
        show_debug_log()
    return rc


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    spec: str


def main(argv: list[str]) -> int:
    """Publish argv's one package from the job's environment.

    Returns:
        The exit code.

    """
    parser = argparse.ArgumentParser(
        prog="belt publish-npm",
        description="Publish argv's one package from the job's environment",
    )
    parser.add_argument("spec", metavar="NAME@VERSION")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args only types the fields the parser sets; a bare Namespace holds the same
    )
    return run(args.spec)
