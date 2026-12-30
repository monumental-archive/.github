"""Table tests for belt/actions_allowed.py, audit:actions-allowlist.

Each row calls the module in this process, as the launcher ends it, and
asserts the status and every line it prints. The belt's list is the
delivered config's (`mise/arbitre.yaml`), read here as the command reads
it, and a config that holds none is refused by name. The audit, against
a stub `gh`: gh absent, the read failing, an answer with no patterns, an
answer the loader refuses by name (not JSON, not UTF-8), the setting
matching in any order, and each drift and their sum. The command (#2706)
reads the owner itself, skips a tree that tracks no identity
declaration, and takes no argument.

What the list permits is lint:actions' to judge, held in
tests/unit/test_actions_lint.py.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import json
import os
from typing import TYPE_CHECKING

import pytest

from belt import actions_allowed, findings, identity, launcher, pinned

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

OWNER = "monumental-archive"
AUDIT = "audit:actions-allowlist"
ENDPOINT = f"orgs/{OWNER}/actions/permissions/selected-actions"
GITHUB_OFF = "github_owned_allowed is false but the belt allows actions/* and github/*"
VERIFIED_ON = (
    "verified_allowed is true — the Marketplace badge is not a supply-chain control"
)
OWN = [
    f"{OWNER}/*",
    "jdx/mise-action@*",
    "codecov/codecov-action@*",
    "ossf/scorecard-action@*",
]


def test_the_belt_s_list_is_the_delivered_config_s() -> None:
    """GitHub's two owners, then what the live setting names, as it spells it."""
    assert actions_allowed.patterns() == ["actions/*", "github/*", *OWN]


@pytest.mark.parametrize(
    "held",
    [
        "rules: {forbidden-uses: {allow: actions/*}}",
        "rules: {forbidden-uses: {allow: [actions/*, 1]}}",
        "rules: {forbidden-uses: {deny: [evil/*]}}",
        "rules: {forbidden-uses: error}",
        "profile: pedantic",
    ],
)
def test_a_config_without_the_list_is_refused_by_name(
    held: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing to compare is said, never read as an empty list."""
    config = tmp_path / "arbitre.yaml"
    config.write_text(f"{held}\n")
    monkeypatch.setattr(actions_allowed, "CONFIG", config)
    with pytest.raises(findings.RefusedError) as refused:
        actions_allowed.patterns()
    assert (str(refused.value), refused.value.subject) == (
        "no list of strings at rules.forbidden-uses.allow",
        str(config),
    )


class Org:
    """A stub `gh` answering the live setting, beside the belt's own yq."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make the stub's directory, first on PATH."""
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.monkeypatch = monkeypatch
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")

    def answers(self, body: bytes, status: int = 0) -> None:
        """Make `gh api` print `body` and exit `status`."""
        answer = self.bin / "answer"
        answer.write_bytes(body)
        stub = self.bin / "gh"
        stub.write_text(
            f'#!/bin/sh\n[ "$1 $2" = "api {ENDPOINT}" ] || exit 9\n'
            f"cat '{answer}'\nexit {status}\n"
        )
        stub.chmod(0o755)

    def setting(self, patterns: list[str], **switches: object) -> None:
        """Answer a setting with these patterns and switches."""
        answer: dict[str, object] = {
            "github_owned_allowed": True,
            "verified_allowed": False,
            "patterns_allowed": patterns,
            **switches,
        }
        self.answers(json.dumps(answer).encode())


@pytest.fixture
def org(
    tmp_path: Path,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Org:
    """Give each audit row its own stub org.

    Returns:
        The row's Org.

    """
    as_task(AUDIT)
    return Org(tmp_path, monkeypatch)


def audit(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, list[str]]:
    """Run the audit.

    Returns:
        The status, stdout, and stderr's lines.

    """
    status = launcher.ended(lambda: actions_allowed.audit(OWNER))
    out, err = capfd.readouterr()
    return status, out, err.splitlines()


def test_no_gh_is_red_by_name(
    org: Org, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PATH with no gh on it."""
    monkeypatch.setenv("PATH", str(org.bin))
    assert audit(capfd) == (1, "", [f"{AUDIT}: gh is not on PATH", f"  {pinned.FIX}"])


def test_an_unreadable_setting_is_its_own_red(
    org: Org, capfd: pytest.CaptureFixture[str]
) -> None:
    """A failed read is 'unreadable', never compared (#349 finding 10)."""
    org.answers(b"null", status=1)
    want = [
        f"{AUDIT}: could not read {ENDPOINT}",
        "  no comparison was made — this red is 'unreadable', not 'drifted'.",
        "  The endpoint needs an org-admin-capable token (AUDIT_TOKEN).",
    ]
    assert audit(capfd) == (1, "", want)


@pytest.mark.parametrize(
    "body",
    [
        b"null",
        b"[]",
        b'{"github_owned_allowed": true}',
        b'{"patterns_allowed": "x/*"}',
    ],
)
def test_an_answer_without_patterns_is_refused(
    body: bytes, org: Org, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing to compare is said, never compared against."""
    org.answers(body)
    want = [
        (
            f"{AUDIT}: the endpoint answered without patterns_allowed"
            " — refusing to compare against null"
        )
    ]
    assert audit(capfd) == (1, "", want)


def test_an_answer_that_is_not_json_is_refused_by_name(
    org: Org, capfd: pytest.CaptureFixture[str]
) -> None:
    """The loader's reason is the finding: nothing is compared."""
    org.answers(b"not json")
    want = [
        (
            f"{AUDIT}: the answer from {ENDPOINT} could not be read:"
            " Expecting value: line 1 column 1 (char 0)"
        )
    ]
    assert audit(capfd) == (1, "", want)


def test_output_that_is_not_utf8_is_refused_by_name(
    org: Org, capfd: pytest.CaptureFixture[str]
) -> None:
    """Bytes that are not UTF-8 are the loader's refusal, never a traceback."""
    org.answers(b"\xff\xfe{}")
    with pytest.raises(findings.RefusedError) as refused:
        actions_allowed.live_setting(OWNER)
    error = refused.value
    assert (str(error), error.subject, error.status) == (
        (
            f"the answer from {ENDPOINT} could not be read:"
            " not UTF-8: byte 0 cannot be decoded"
        ),
        "",
        1,
    )
    assert capfd.readouterr() == ("", "")


def test_the_setting_matching_in_any_order_is_green(
    org: Org, capfd: pytest.CaptureFixture[str]
) -> None:
    """The org carrying the belt's list, reversed."""
    org.setting(list(reversed(OWN)))
    none: list[str] = []
    want = (0, f"{AUDIT}: live org allowlist matches the belt\n", none)
    assert audit(capfd) == want


@pytest.mark.parametrize(
    ("patterns", "switches", "fail"),
    [
        pytest.param(
            [*OWN, "docker/login-action@*"],
            {},
            "patterns differ — live: [codecov/codecov-action@* docker/login-action@*"
            f" jdx/mise-action@* {OWNER}/* ossf/scorecard-action@*] belt:"
            f" [codecov/codecov-action@* jdx/mise-action@* {OWNER}/*"
            " ossf/scorecard-action@*]",
            id="widened",
        ),
        pytest.param(
            OWN,
            {"github_owned_allowed": False},
            GITHUB_OFF,
            id="github-owned off",
        ),
        pytest.param(
            OWN,
            {"verified_allowed": True},
            VERIFIED_ON,
            id="verified on",
        ),
        pytest.param(
            OWN[1:],
            {"github_owned_allowed": None, "verified_allowed": None},
            "patterns differ — live: [codecov/codecov-action@* jdx/mise-action@*"
            " ossf/scorecard-action@*] belt: [codecov/codecov-action@*"
            f" jdx/mise-action@* {OWNER}/* ossf/scorecard-action@*]"
            f"; {GITHUB_OFF}; {VERIFIED_ON}",
            id="all three",
        ),
    ],
)
def test_each_drift_is_named(
    patterns: list[str],
    switches: dict[str, object],
    fail: str,
    org: Org,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every difference, joined, then the remedy."""
    org.setting(patterns, **switches)
    want = [
        f"{AUDIT}: {fail}",
        "  reconcile mise/arbitre.yaml and security/README.md",
        "  with the live setting, or put the live setting back",
    ]
    assert audit(capfd) == (1, "", want)


class Canon:
    """A tracked tree and the canon identity the package reads its owner from."""

    def __init__(
        self, tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Declare the owner in a canon of the row's own, and stand in a tree."""
        canon = tmp_path / "canon"
        (canon / "security").mkdir(parents=True)
        (canon / "security" / "identity.toml").write_text(f'owner = "{OWNER}"\n')
        monkeypatch.setattr(identity, "ROOT", canon)
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        self.track = track
        monkeypatch.chdir(self.tree)

    def plant(self, files: dict[str, str]) -> None:
        """Write files, and track the tree."""
        for name, text in files.items():
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.track(self.tree)


@pytest.fixture
def canon(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Canon:
    """Give each command row its own tree and identity, as the audit.

    Returns:
        The row's Canon.

    """
    as_task(AUDIT)
    return Canon(tmp_path, track, monkeypatch)


def command(argv: list[str], capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command, as the launcher ends it.

    Returns:
        The status, stdout and stderr.

    """
    status = launcher.ended(lambda: actions_allowed.main(argv))
    out, err = capfd.readouterr()
    return status, out, err


def test_the_audit_skips_a_tree_with_no_identity_declaration(
    canon: Canon,
    org: Org,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Not the canon: the audit says it skipped, and gh is never asked (#2706)."""
    canon.plant({"README.md": "x\n"})
    org.answers(b"", status=9)
    assert command([], capfd) == (
        0,
        f"{AUDIT}: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )


@pytest.mark.parametrize(
    ("patterns", "want"),
    [
        pytest.param(
            list(reversed(OWN)),
            (0, f"{AUDIT}: live org allowlist matches the belt\n", []),
            id="matching",
        ),
        pytest.param(
            [*OWN, "docker/login-action@*"],
            (
                1,
                "",
                [
                    (
                        f"{AUDIT}: patterns differ — live: [codecov/codecov-action@*"
                        f" docker/login-action@* jdx/mise-action@* {OWNER}/*"
                        " ossf/scorecard-action@*] belt: [codecov/codecov-action@*"
                        f" jdx/mise-action@* {OWNER}/* ossf/scorecard-action@*]"
                    ),
                    "  reconcile mise/arbitre.yaml and security/README.md",
                    "  with the live setting, or put the live setting back",
                ],
            ),
            id="widened",
        ),
    ],
)
def test_the_audit_reads_the_canon_owner(
    patterns: list[str],
    want: tuple[int, str, list[str]],
    canon: Canon,
    org: Org,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """In the canon, the endpoint named by the declared owner is compared (#2706)."""
    canon.plant({"security/identity.toml": ""})
    org.setting(patterns)
    status, out, err = command([], capfd)
    assert (status, out, err.splitlines()) == want


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as exited:
        actions_allowed.main(["audit"])
    assert exited.value.code == 2
    assert capfd.readouterr().err.splitlines()[-1] == (
        "belt actions-allowed: error: unrecognized arguments: audit"
    )


def test_two_patterns_are_not_one_that_holds_both() -> None:
    """A pattern with a space in it is not the two it would read as (#3667)."""
    joined = [f"{OWN[1]} {OWN[0]}", *OWN[2:]]
    live = actions_allowed.Live(joined, github_owned=True, verified=False)
    assert actions_allowed.drift(live).startswith("patterns differ")
