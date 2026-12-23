"""The belt's enforcement copy of the org Actions allowlist, and its two readers.

The org restricts Actions to GitHub-owned plus the patterns `patterns`
names, and GitHub enforces it at `Set up job`, where a run dies before
a step executes with nothing red until then. The tasks' comments in
mise/config.toml have the reasons; security/README.md is the record of
the same list.

    belt actions-allowed lint
        lint:actions-allowed: judges every `uses:` in the tracked
        workflows and actions (the action lints' one selection,
        belt/selections.py); with none, it says it skipped;
    belt actions-allowed audit
        audit:actions-allowlist: compares the list with the live org
        setting, read with `gh api`; in a tree that tracks no
        `security/identity.toml`, not the canon, it says it skipped.
        That identity guard is the whole guard (#738): the two things
        compared are the live setting and the belt's own copy, so the
        audit has no tree input of its own to red on.

Both name the canon owner as the identity declaration does
(belt/identity.py), read in process.

Both read the one list, `patterns`: the audit once scraped the lint's
own text for its list, the lint's spelling changed, and the audit died
with no message. A pattern is matched against a reference, never a
path: as one unquoted shell string, `actions/*` once expanded against
the working directory, and in a repository tracking `actions/<name>/`
every GitHub-owned action was reported forbidden (#1448).

github_owned_allowed=true covers the actions/ and github/ owners.
verified_allowed=false: a Marketplace verification badge is a publisher
check, not a supply-chain one, and it is not ours to revoke.

Exit 0 with one line, 1 with the refusals, 2 on a usage error. Stdlib
only.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

from belt import decoded, findings, identity, selections
from belt.skipped import skipped

GITHUB_OWNED = ("actions/*", "github/*")
# grep's [[:space:]] and [^[:space:]] within one line.
SPACE = r"[ \t\r\f\v]"
USES = re.compile(rf"^[^#]*uses:{SPACE}*[A-Za-z0-9._$/-]+/[A-Za-z0-9._-]+[^ \t\r\f\v]*")
LEAD = re.compile(rf"^.*uses:{SPACE}*")


def patterns(owner: str) -> list[str]:
    """Name the patterns the org allowlist permits.

    Returns:
        The two GitHub owners, the canon owner, then the named actions.

    """
    return [
        *GITHUB_OWNED,
        f"{owner}/*",
        "jdx/mise-action@*",
        "codecov/codecov-action@*",
        "ossf/scorecard-action@*",
    ]


def refs(text: str) -> list[str]:
    """Read the reference of every `uses:` outside a comment.

    Returns:
        Each reference, in file order.

    """
    found: list[str] = []
    for line in text.split("\n"):
        match = USES.match(line)
        if match is not None:
            found.append(LEAD.sub("", match.group(0)))
    return found


def permitted(ref: str, allowed: list[str]) -> bool:
    """Judge one reference against the list.

    `owner/repo@*` permits that repository at any ref, `owner/*` every
    repository of that owner. A pattern with neither suffix is a literal
    owner/repo the org does not use; it matches nothing rather than
    everything.

    Returns:
        True when some pattern permits it.

    """
    owner_repo = ref.partition("@")[0]
    for pat in allowed:
        if pat.endswith("@*") and owner_repo == pat.removesuffix("@*"):
            return True
        if pat.endswith("/*") and owner_repo.startswith(pat.removesuffix("*")):
            return True
    return False


def lint(owner: str, files: list[str]) -> int:
    """Judge every `uses:` in the files named.

    Local references (`./path`, `$/path`) are the repository's own tree,
    never a third party: the allowlist does not govern them. A file that
    cannot be read is its own refusal, and the files after it are still
    judged.

    Returns:
        0 when every file is read and every reference is permitted.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per file that cannot
            be read, then one naming every forbidden reference.

    """
    allowed = patterns(owner)
    refused: list[findings.RefusedError] = []
    bad: list[str] = []
    checked = 0
    for name in files:
        try:
            text = Path(name).read_bytes().decode(errors="surrogateescape")
        except OSError as err:
            refused.append(
                findings.RefusedError(f"cannot be read: {err.strerror}", subject=name)
            )
            continue
        for ref in refs(text):
            if ref.startswith(("./", "$/")):
                continue
            checked += 1
            if not permitted(ref, allowed):
                bad.append(f"{name}({ref})")
    if bad:
        refused.append(
            findings.RefusedError(
                f"uses: an action the org allowlist forbids: {' '.join(bad)}",
                [
                    f"allowed: GitHub-owned plus {' '.join(allowed)}",
                    (
                        "GitHub refuses these at 'Set up job', so nothing goes red"
                        " until a run dies"
                    ),
                    "widen the org setting deliberately, or use an allowed action",
                ],
            )
        )
    if refused:
        raise ExceptionGroup("lint:actions-allowed", refused)
    print(f"lint:actions-allowed: {checked} action reference(s), all permitted")
    return 0


class Live(NamedTuple):
    """The live org setting, its switches as answered: absent is None."""

    patterns: list[str]
    github_owned: object
    verified: object


def live_setting(owner: str) -> Live:
    """Read the live org setting.

    The read comes first, and a read that fails is its own red, never
    an input to the comparison: this leg once compared the belt against
    the `null` an unauthorised read returned, reporting drift that was
    the exact opposite of the live setting (#349 finding 10). The
    org-scoped endpoint needs an org-admin-capable token (AUDIT_TOKEN
    via the audit environment in CI); the default job token cannot read
    it.

    Returns:
        The setting.

    Raises:
        findings.RefusedError: gh is missing, the read failed, or the
            answer is not JSON holding `patterns_allowed`.

    """
    if shutil.which("gh") is None:
        raise findings.RefusedError("gh missing")
    endpoint = f"orgs/{owner}/actions/permissions/selected-actions"
    done = subprocess.run(["gh", "api", endpoint], capture_output=True)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"could not read {endpoint}",
            [
                "no comparison was made — this red is 'unreadable', not 'drifted'.",
                "The endpoint needs an org-admin-capable token (AUDIT_TOKEN).",
            ],
        )
    try:
        live = decoded.load_json(done.stdout)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"the answer from {endpoint} could not be read: {err}"
        ) from err
    if not decoded.is_object(live) or not decoded.is_strings(
        allowed := live.get("patterns_allowed")
    ):
        raise findings.RefusedError(
            "the endpoint answered without patterns_allowed"
            " — refusing to compare against null"
        )
    return Live(allowed, live.get("github_owned_allowed"), live.get("verified_allowed"))


def drift(live: Live, owner: str) -> str:
    """Compare the live setting with the belt's list.

    The two GitHub owners are the github_owned_allowed switch, not
    patterns.

    Returns:
        Every difference, `; `-joined; empty when there is none.

    """
    live_patterns = " ".join(sorted(live.patterns))
    own = [p for p in patterns(owner) if p not in GITHUB_OWNED]
    belt_patterns = " ".join(sorted(own))
    differs: list[str] = []
    if live_patterns != belt_patterns:
        differs.append(
            f"patterns differ — live: [{live_patterns}] belt: [{belt_patterns}]"
        )
    if live.github_owned is not True:
        differs.append(
            "github_owned_allowed is false but the belt allows actions/* and github/*"
        )
    if live.verified is not False:
        differs.append(
            "verified_allowed is true — the Marketplace badge is not a"
            " supply-chain control"
        )
    return "; ".join(differs)


def audit(owner: str) -> int:
    """Compare the live org allowlist with the belt's list.

    Returns:
        0 when they match.

    Raises:
        findings.RefusedError: the setting cannot be read, or it differs,
            every difference named.

    """
    fail = drift(live_setting(owner), owner)
    if fail:
        raise findings.RefusedError(
            fail,
            [
                "reconcile belt/actions_allowed.py and security/README.md",
                "with the live setting, or put the live setting back",
            ],
        )
    print("audit:actions-allowlist: live org allowlist matches the belt")
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    reader: str


def main(argv: list[str]) -> int:
    """Run the lint or the audit, on the canon owner.

    Returns:
        The reader's status; 0 when it does not apply, after its skip
        line; 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt actions-allowed",
        description="Judge uses: against the org Actions allowlist, or audit it",
    )
    readers = parser.add_subparsers(dest="reader", required=True)
    readers.add_parser(
        "lint", help="judge every uses: in the tracked workflows and actions"
    )
    readers.add_parser("audit", help="compare with the live org setting")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args only types the fields the parser sets; a bare Namespace holds the same
    )
    if args.reader == "lint":
        files = selections.selected("actions")
        if not files:
            return skipped("no workflows or actions")
        return lint(identity.field("owner"), files)
    if not identity.is_canon():
        return skipped(f"no tracked {identity.DECLARATION}, not the canon")
    return audit(identity.field("owner"))
