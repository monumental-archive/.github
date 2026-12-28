"""audit:actions-allowlist: the live org Actions allowlist is the belt's own.

The org restricts Actions to GitHub-owned plus a list of patterns, and
GitHub enforces it at `Set up job`, where a run dies before a step
executes with nothing red until then. lint:actions is the early warning:
arbitre refuses a `uses:` outside the list its delivered config carries
(`forbidden-uses` in `mise/arbitre.yaml`, #3538). That list is the one
copy in the belt, and this compares it with the live setting, read with
`gh api`. security/README.md is the record of the same list.

github_owned_allowed=true covers the actions/ and github/ owners, which
the list names as patterns. verified_allowed=false: a Marketplace
verification badge is a publisher check, not a supply-chain one, and it
is not ours to revoke.

A tree that tracks no `security/identity.toml` is not the canon, and the
command says it skipped. That identity guard is the whole guard (#738):
the two things compared are the live setting and the belt's own copy, so
the audit has no tree input of its own to red on. The owner whose setting
is read is the identity declaration's (belt/identity.py).

Usage:
  belt actions-allowed

Exit 0 with one line, 1 with the refusal, 2 on a usage error. Stdlib
and yq only.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from typing import NamedTuple

from belt import decoded, findings, identity, workflow_yaml
from belt.skipped import skipped
from belt.tree import MISE

CONFIG = MISE / "arbitre.yaml"
GITHUB_OWNED = ("actions/*", "github/*")


def patterns() -> list[str]:
    """Read the patterns lint:actions permits, from the config it hands arbitre.

    Returns:
        The two GitHub owners, the canon owner, then the named actions.

    Raises:
        findings.RefusedError: the config holds no such list.

    """
    held: object = workflow_yaml.document(CONFIG)
    for key in ("rules", "forbidden-uses", "allow"):
        held = held.get(key) if decoded.is_object(held) else None
    if not decoded.is_strings(held):
        raise findings.RefusedError(
            "no list of strings at rules.forbidden-uses.allow", subject=str(CONFIG)
        )
    return held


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


def drift(live: Live) -> str:
    """Compare the live setting with the belt's list.

    The two GitHub owners are the github_owned_allowed switch, not
    patterns.

    Returns:
        Every difference, `; `-joined; empty when there is none.

    """
    live_patterns = " ".join(sorted(live.patterns))
    own = [p for p in patterns() if p not in GITHUB_OWNED]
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
    fail = drift(live_setting(owner))
    if fail:
        raise findings.RefusedError(
            fail,
            [
                "reconcile mise/arbitre.yaml and security/README.md",
                "with the live setting, or put the live setting back",
            ],
        )
    print("audit:actions-allowlist: live org allowlist matches the belt")
    return 0


def main(argv: list[str]) -> int:
    """Run the audit, on the canon owner.

    Returns:
        0 when the two match, or in a tree that is not the canon, after
        its skip line; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt actions-allowed",
        description="Compare the live org Actions allowlist with the belt's",
    ).parse_args(argv)
    if not identity.is_canon():
        return skipped(f"no tracked {identity.DECLARATION}, not the canon")
    return audit(identity.field("owner"))
