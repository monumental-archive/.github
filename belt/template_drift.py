"""audit:template-pins: the template pin carries every released canon change.

The scheduled half of lint:template-pins (#110, #111): the workflow
templates pin one canon SHA, and what makes a stale pin dangerous is a
commit between that pin and the newest release touching what the pin
delivers, the shared workflows and the toolbelt (`.github/workflows/`,
`mise/`). A commit after the newest release is not the pin's to carry:
a pin names a released tag (lint:template-pins), so there is nothing to
move it to (#2871). The task's comment in mise/config.toml has the
reasons; this is its logic (#1911).

  no tracked template (belt/selections.py's), or no canon pin in them:
  skipped, by name (#2706);
  more than one pinned SHA: red (lint:template-pins should have failed);
  a SHA not in the clone: red (a shallow clone);
  no release tag in the clone: red (its tags were not fetched);
  the newest release differs from the pin in neither path: ok;
  otherwise red, every such commit listed, unless the pin is inside the
  post-release window: a release cannot pin itself (#227), so for 24
  hours after the first release tag newer than the pin's own the lag
  is reported and passes (#290 finding 4). The clock starts at that
  EARLIEST newer tag in git's version order (#310 finding 1), so a burst
  of releases is one short staleness and a week-old lag stays red.

Usage:
  belt template-drift

The canon is `identity.repository()` (#579). Each template is read as
UTF-8, strictly, every one judged before the exit: each that cannot be
is a refusal, all of them raised together. A failed git call is a
refusal too. Exit 0 with its report, 1 on a finding, 2 on a usage or
read error or a failed git call. Stdlib only, and git on PATH, run in
the canon's clone.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import time
from pathlib import Path

from belt import findings, identity, selections, typed_std
from belt.skipped import skipped
from belt.template_pins import read

EXIT_RED = 1
EXIT_ERROR = 2
# The post-release window (#290) and an hour, in seconds.
GRACE = 86400
HOUR = 3600
PATHS = (".github/workflows/", "mise/")
HEX = re.compile(r"[0-9a-f]{40}")


def git(*args: str) -> str:
    """Run git in the working directory.

    Returns:
        Its standard output.

    Raises:
        findings.RefusedError: git exited non-zero, status EXIT_ERROR: its
            answer is not an empty one.

    """
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"git {' '.join(args)} failed ({done.returncode}): {done.stderr.strip()}",
            status=EXIT_ERROR,
        )
    return done.stdout


def pinned(texts: list[str], canon: str) -> list[str]:
    """Name the distinct canon SHAs the templates pin.

    Returns:
        Every 40-hex SHA inside a `uses: <canon>/…@<sha>` match, sorted
        and distinct, as `grep -o | grep -o | sort -u` gave them.

    """
    pin = re.compile(rf"uses:[ \t\r\f\v]*{re.escape(canon)}/[^@\n]+@[0-9a-f]{{40}}")
    shas: set[str] = set()
    for text in texts:
        for match in pin.finditer(text):
            found = HEX.finditer(typed_std.required(match))
            shas.update(typed_std.required(sha) for sha in found)
    return sorted(shas)


def in_window(sha: str, releases: list[str], now: int) -> bool:
    """Report the post-release window when the pin is inside it.

    `releases` is every release tag in git's version order, and the pin
    is behind the last of them.

    Returns:
        True when it is, after printing the report.

    """
    tags = git("tag", "--points-at", sha, "v[0-9]*").split()
    if not tags:
        return False
    pin_tag = tags[0]
    succ_tag = releases[releases.index(pin_tag) + 1]
    age = now - int(git("log", "-1", "--format=%ct", succ_tag))
    if age >= GRACE:
        return False
    # Whole hours, truncated toward zero as bash's `/` is.
    print(
        f"audit:template-pins: post-release window — pin at {pin_tag},"
        f" stale for {int(age / HOUR)}h (since {succ_tag})"
    )
    print("  the lag is structural (#227); Renovate's chore(canon) bump")
    print("  closes it. Red only past the 24h grace (#290, #310).")
    return True


def audit(sha: str, now: int) -> int:
    """Judge one pin against the newest release.

    Returns:
        0 when it carries every change or is inside the window, EXIT_RED
        otherwise.

    """
    if subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True
    ).returncode:
        findings.finding(
            "", f"pinned SHA {sha[:8]} not in local history (shallow clone?)"
        )
        return EXIT_RED
    releases = git("tag", "--list", "v[0-9]*", "--sort=version:refname").split()
    if not releases:
        findings.finding("", "no release tag in local history (tags not fetched?)")
        return EXIT_RED
    span = f"{sha}..{releases[-1]}"
    if not git("diff", "--name-only", span, "--", *PATHS).strip():
        print(
            f"audit:template-pins: pin {sha[:8]} carries all shipped workflow"
            " and belt changes"
        )
        return 0
    if in_window(sha, releases, now):
        return 0
    log = git("log", "--no-decorate", "--oneline", span, "--", *PATHS)
    findings.finding(
        "",
        f"pin {sha[:8]} misses shipped canon changes:",
        [
            *(line for line in log.split("\n") if line),
            "a repo standing up from the templates would not get these —",
            "bump the template pins to current canon (see #110, #111).",
        ],
    )
    return EXIT_RED


def main(argv: list[str], now: int | None = None) -> int:
    """Audit the tracked templates' canon pin.

    Returns:
        0 when it holds or is skipped, EXIT_RED on a finding; argparse's
        2 on a usage error.

    Raises:
        ExceptionGroup: every template that cannot be read, each the
            `findings.RefusedError` `read` raises.

    """
    argparse.ArgumentParser(
        prog="belt template-drift", description="Audit the templates' canon pin"
    ).parse_args(argv)
    templates = selections.selected("templates")
    if not templates:
        return skipped("no workflow-templates/")
    canon = identity.repository()
    texts: list[str] = []
    unread: list[findings.RefusedError] = []
    for name in templates:
        try:
            texts.append(read(Path(name)))
        except findings.RefusedError as refused:
            unread.append(refused)
    if unread:
        raise ExceptionGroup("templates that cannot be read", unread)
    shas = pinned(texts, canon)
    if not shas:
        return skipped("no org pins in templates")
    if len(shas) > 1:
        findings.finding(
            "",
            "templates pin more than one SHA (lint:template-pins should have failed)",
        )
        return EXIT_RED
    return audit(shas[0], int(time.time()) if now is None else now)
