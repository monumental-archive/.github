"""Table tests for belt/actions_allowed.py: the allowlist, its lint and its audit.

The logic was lint:actions-allowed's and audit:actions-allowlist's task
bodies over mise/actions-allowed.sh's list. Each row calls the
command's `main` in this process and asserts the status and every line
it prints. The lint: every pattern shape permits what it names and
nothing more, the first `@` ends the repository, local references are
not judged and do not end their file, a `uses:` behind a `#` is not
one, a byte that is not UTF-8 is read past, a forbidden reference is
named with the allowed list, and an unreadable file is a finding that
does not stop the files after it being judged. The
audit, against a stub `gh`: gh absent, the read failing, an answer
with no patterns, an answer the loader refuses by name (not JSON, not
UTF-8), the setting matching in any order, and each drift
and their sum; drift itself reads patterns that are no list as none.
The parser: each usage error, and the help naming each reader and
option. The rows that run the task files are
tests/test_action_lints.py's.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import json
import os
from typing import TYPE_CHECKING

import pytest

from belt import actions_allowed
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

OWNER = "example-org"
SHA = "0123456789abcdef0123456789abcdef01234567"
LINT = "lint:actions-allowed"
AUDIT = "audit:actions-allowlist"
ENDPOINT = f"orgs/{OWNER}/actions/permissions/selected-actions"
ALLOWED = (
    f"  allowed: GitHub-owned plus actions/* github/* {OWNER}/*"
    " jdx/mise-action@* codecov/codecov-action@* ossf/scorecard-action@*"
)
USAGE = 2
GITHUB_OFF = (
    "; github_owned_allowed is false but the belt allows actions/* and github/*"
)
OWN = [
    f"{OWNER}/*",
    "jdx/mise-action@*",
    "codecov/codecov-action@*",
    "ossf/scorecard-action@*",
]


def workflow(*uses: str) -> str:
    """Render a workflow whose one job's steps carry each line.

    Returns:
        The YAML text.

    """
    steps = "".join(f"      - {u}\n" for u in uses)
    return f"on: push\njobs:\n  a:\n    runs-on: ubuntu-26.04\n    steps:\n{steps}"


@pytest.mark.parametrize(
    "ref",
    [
        f"actions/checkout@{SHA}",
        f"github/codeql-action/init@{SHA}",
        f"{OWNER}/signer/.github/workflows/sign.yml@{SHA}",
        f"jdx/mise-action@{SHA}",
        "jdx/mise-action",
    ],
)
def test_each_pattern_permits_what_it_names(ref: str) -> None:
    """`owner/*` is an owner prefix; `owner/repo@*` one repository at any ref."""
    assert actions_allowed.permitted(ref, actions_allowed.patterns(OWNER))


@pytest.mark.parametrize(
    "ref",
    [
        f"jdx/mise-action-fork@{SHA}",
        f"jdx/other@{SHA}",
        f"{OWNER}x/repo@{SHA}",
        f"actionsx/checkout@{SHA}",
    ],
)
def test_each_pattern_permits_nothing_more(ref: str) -> None:
    """A longer name, a sibling repository, a longer owner: forbidden."""
    assert not actions_allowed.permitted(ref, actions_allowed.patterns(OWNER))


def test_a_pattern_with_neither_suffix_permits_nothing() -> None:
    """A literal owner/repo matches nothing rather than everything."""
    assert not actions_allowed.permitted("jdx/mise-action@v1", ["jdx/mise-action"])


def test_the_first_at_ends_the_repository() -> None:
    """A ref holding a second `@` is judged by the name before the first."""
    allowed = actions_allowed.patterns(OWNER)
    assert actions_allowed.permitted(f"jdx/mise-action@{SHA}@x", allowed)


@fixture
def lint_dir(
    tmp_path: Path, as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Stand in an empty tree as the lint.

    Returns:
        The tree.

    """
    as_task(LINT)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def lint(
    tree: Path, capfd: pytest.CaptureFixture[str], **files: str
) -> tuple[int, str, str]:
    """Plant the files and run the lint on them.

    Returns:
        The status, stdout and stderr.

    """
    for name, text in files.items():
        (tree / name).write_text(text)
    status = actions_allowed.main(["lint", "--owner", OWNER, *files])
    out, err = capfd.readouterr()
    return status, out, err


def test_a_clean_tree_passes_with_its_count(
    lint_dir: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Three references, all permitted."""
    text = workflow(
        f"uses: actions/checkout@{SHA} # v6",
        f"uses:   {OWNER}/x@{SHA}",
        "uses: ./.github/actions/canon",
        "uses: $/.github/actions/canon",
        f"# uses: evil/thing@{SHA}",
    )
    one = f"name: x\nruns:\n  steps:\n    - uses: jdx/mise-action@{SHA}\n"
    got = lint(lint_dir, capfd, **{"a.yml": text, "action.yml": one})
    assert got == (0, f"{LINT}: 3 action reference(s), all permitted\n", "")


def test_a_forbidden_reference_is_named_with_the_list(
    lint_dir: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each forbidden reference, by file, then the list and the remedy."""
    got = lint(
        lint_dir,
        capfd,
        **{
            "a.yml": workflow(f"uses: evil/thing@{SHA} # v1", f"uses: jdx/x@{SHA}"),
            "b.yml": workflow(f"uses: actions/checkout@{SHA}"),
        },
    )
    want = [
        (
            f"{LINT}: uses: an action the org allowlist forbids:"
            f" a.yml(evil/thing@{SHA}) a.yml(jdx/x@{SHA})"
        ),
        ALLOWED,
        (
            "  GitHub refuses these at 'Set up job', so nothing goes red"
            " until a run dies"
        ),
        "  widen the org setting deliberately, or use an allowed action",
    ]
    assert (got[0], got[1], got[2].splitlines()) == (actions_allowed.EXIT_RED, "", want)


def test_a_local_reference_does_not_end_its_file(
    lint_dir: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A reference after a local one is still judged."""
    got = lint(
        lint_dir,
        capfd,
        **{"a.yml": workflow("uses: ./.github/actions/x", f"uses: evil/thing@{SHA}")},
    )
    named = (
        f"{LINT}: uses: an action the org allowlist forbids: a.yml(evil/thing@{SHA})"
    )
    assert (got[0], got[1], got[2].splitlines()[:2]) == (
        actions_allowed.EXIT_RED,
        "",
        [named, ALLOWED],
    )


def test_a_byte_that_is_not_utf8_is_read_past(
    lint_dir: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Undecodable bytes are escaped, never a traceback, and the file is judged."""
    text = workflow(f"uses: actions/checkout@{SHA}").encode() + b"# \xff\n"
    (lint_dir / "a.yml").write_bytes(text)
    status = actions_allowed.main(["lint", "--owner", OWNER, "a.yml"])
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        f"{LINT}: 1 action reference(s), all permitted\n",
        "",
    )


def test_an_unreadable_file_is_red_by_name(
    lint_dir: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A named file that is not there is a finding, not a traceback."""
    assert lint_dir.is_dir()
    status = actions_allowed.main(["lint", "--owner", OWNER, "gone.yml"])
    _out, err = capfd.readouterr()
    assert (status, err) == (
        actions_allowed.EXIT_RED,
        f"{LINT}: gone.yml: cannot be read: No such file or directory\n",
    )


def test_an_unreadable_file_does_not_hide_the_next(
    lint_dir: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The file after an unreadable one is judged, and both are named."""
    (lint_dir / "a.yml").write_text(workflow(f"uses: evil/thing@{SHA}"))
    status = actions_allowed.main(["lint", "--owner", OWNER, "gone.yml", "a.yml"])
    out, err = capfd.readouterr()
    want = [
        f"{LINT}: gone.yml: cannot be read: No such file or directory",
        f"{LINT}: uses: an action the org allowlist forbids: a.yml(evil/thing@{SHA})",
        ALLOWED,
    ]
    assert (status, out, err.splitlines()[:3]) == (actions_allowed.EXIT_RED, "", want)


class Org:
    """A stub `gh` answering the live setting, on a PATH of its own."""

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


@fixture
def org(
    tmp_path: Path, as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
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
    status = actions_allowed.main(["audit", "--owner", OWNER])
    out, err = capfd.readouterr()
    return status, out, err.splitlines()


def test_no_gh_is_red_by_name(
    org: Org, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PATH with no gh on it."""
    monkeypatch.setenv("PATH", str(org.bin))
    assert audit(capfd) == (actions_allowed.EXIT_RED, "", [f"{AUDIT}: gh missing"])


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
    assert audit(capfd) == (actions_allowed.EXIT_RED, "", want)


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
    assert audit(capfd) == (actions_allowed.EXIT_RED, "", want)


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
    assert audit(capfd) == (actions_allowed.EXIT_RED, "", want)


def test_output_that_is_not_utf8_is_refused_by_name(
    org: Org, capfd: pytest.CaptureFixture[str]
) -> None:
    """Bytes that are not UTF-8 are the loader's refusal, never a traceback."""
    org.answers(b"\xff\xfe{}")
    assert actions_allowed.live_setting(OWNER) is None
    out, err = capfd.readouterr()
    want = [
        (
            f"{AUDIT}: the answer from {ENDPOINT} could not be read:"
            " not UTF-8: byte 0 cannot be decoded"
        )
    ]
    assert (out, err.splitlines()) == ("", want)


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
            f" {OWNER}/* jdx/mise-action@* ossf/scorecard-action@*] belt:"
            f" [codecov/codecov-action@* {OWNER}/* jdx/mise-action@*"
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
            "; verified_allowed is true — the Marketplace badge is not a"
            " supply-chain control",
            id="verified on",
        ),
        pytest.param(
            OWN[1:],
            {"github_owned_allowed": None, "verified_allowed": None},
            "patterns differ — live: [codecov/codecov-action@* jdx/mise-action@*"
            " ossf/scorecard-action@*] belt: [codecov/codecov-action@*"
            f" {OWNER}/* jdx/mise-action@* ossf/scorecard-action@*]"
            + GITHUB_OFF
            + "; verified_allowed is true — the Marketplace badge is not a"
            " supply-chain control",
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
        "  reconcile belt/actions_allowed.py and security/README.md",
        "  with the live setting, or put the live setting back",
    ]
    assert audit(capfd) == (actions_allowed.EXIT_RED, "", want)


def test_patterns_that_are_not_strings_are_compared_as_none() -> None:
    """Drift reads a `patterns_allowed` that is no list as no patterns."""
    live: dict[str, object] = {
        "patterns_allowed": 7,
        "github_owned_allowed": True,
        "verified_allowed": False,
    }
    assert actions_allowed.drift(live, OWNER) == (
        "patterns differ — live: [] belt: [codecov/codecov-action@*"
        f" {OWNER}/* jdx/mise-action@* ossf/scorecard-action@*]"
    )


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        ([], "the following arguments are required: reader"),
        (["lint", "a.yml"], "the following arguments are required: --owner"),
        (["lint", "--owner", OWNER], "the following arguments are required: FILE"),
        (["audit"], "the following arguments are required: --owner"),
    ],
)
def test_a_usage_error_exits_2(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """The parser refuses the call by name."""
    with pytest.raises(SystemExit) as exited:
        actions_allowed.main(argv)
    assert exited.value.code == USAGE
    assert f"error: {error}" in capfd.readouterr().err


@pytest.mark.parametrize(
    ("argv", "usage", "lines"),
    [
        pytest.param(
            [],
            "usage: belt actions-allowed ",
            [
                "Judge uses: against the org Actions allowlist, or audit it",
                "lint judge every uses: in the files named",
                "audit compare with the live org setting",
            ],
            id="command",
        ),
        pytest.param(
            ["lint"],
            "usage: belt actions-allowed lint ",
            ["--owner OWNER the canon owner"],
            id="lint",
        ),
        pytest.param(
            ["audit"],
            "usage: belt actions-allowed audit ",
            ["--owner OWNER the canon owner"],
            id="audit",
        ),
    ],
)
def test_the_help_names_each_reader_and_option(
    argv: list[str],
    usage: str,
    lines: list[str],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--help: the usage, the description, each reader and option with its help."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as exited:
        actions_allowed.main([*argv, "--help"])
    out, err = capfd.readouterr()
    assert (exited.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0].startswith(usage), said[0]
    assert [line for line in lines if line not in said] == []
