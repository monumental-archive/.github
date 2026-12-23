"""Table tests for belt/toml_lint.py, lint:toml's logic (#2191).

A row per branch, each asserting its message: no TOML tracked is the
task's skip (#2706), a vendored file is not handed to taplo, clean files
pass with the count, a tracked `taplo.toml` at the top or below it is
refused, a format difference names fix:toml, a duplicate key (which
formats clean) is taplo lint's red, all three planted at once are each
said before one red (#2500), and an argument is argparse's usage error.

The rows run the belt's taplo at the delivered config, so this file
runs under the belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import toml_lint

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:toml"
CLEAN = 'a = 1\nb = ["x", "y"]\n'
REFUSED = (
    "lint:toml: the belt delivers the org TOML format; a repo must not track its own"
)
HOW = [
    (
        "  git rm --cached it: --config replaces it, so it changes nothing"
        " and reads as if it did"
    ),
    (
        "  its exclude globs steer taplo's walker, which the belt never"
        " uses — the file list is git's"
    ),
]


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def run(
    tree: Path,
    files: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
) -> int:
    """Plant and track the files, then judge the tree's TOML.

    Returns:
        The command's status.

    """
    for rel, text in files.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    track(tree)
    monkeypatch.chdir(tree)
    return toml_lint.main([])


def test_no_toml_tracked_is_the_task_s_skip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Nothing to judge: the task's own line, exit 0, taplo never started."""
    status = run(tmp_path, {"README.md": "# x\n"}, monkeypatch, track)
    assert (status, capfd.readouterr()) == (
        0,
        ("lint:toml: no TOML tracked, skipped\n", ""),
    )


def test_a_vendored_file_is_not_handed_to_taplo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """A duplicate key under vendor/ is not the repository's: the count is one."""
    files = {"a.toml": CLEAN, "vendor/b.toml": "a = 1\na = 2\n"}
    status = run(tmp_path, files, monkeypatch, track)
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert out.splitlines()[-1] == "lint:toml: 1 file(s) checked"


def test_clean_files_pass_with_the_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Formatted and lint-clean: exit 0, the count on stdout."""
    status = run(tmp_path, {"a.toml": CLEAN, "sub/b.toml": CLEAN}, monkeypatch, track)
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert out.splitlines()[-1] == "lint:toml: 2 file(s) checked"


@pytest.mark.parametrize(
    "local",
    ["taplo.toml", "sub/taplo.toml", ".taplo.toml", "sub/.taplo.toml"],
)
def test_a_tracked_taplo_config_is_refused(
    local: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Any name taplo discovers, at any depth: exit 1, both taplo checks clean.

    The file is a config taplo accepts, so the refusal alone is the red.
    """
    files = {"a.toml": CLEAN, local: 'include = ["a.toml"]\n'}
    status = run(tmp_path, files, monkeypatch, track)
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    block = [REFUSED, f"  tracked: {local}", *HOW]
    assert err.splitlines()[: len(block)] == block
    assert "ERROR" not in err


def test_a_format_difference_names_fix_toml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """The diff from taplo, then the one finding, exit 1."""
    status = run(tmp_path, {"a.toml": "a=1\n"}, monkeypatch, track)
    out, err = capfd.readouterr()
    assert status == 1
    assert "+a = 1" in out + err
    assert "lint:toml: formatting differs from the org's — run fix:toml" in (
        err.splitlines()
    )
    assert "file(s) checked" not in out


def test_a_duplicate_key_is_lint_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Formats clean, so only taplo lint sees it: exit 1, no count."""
    status = run(tmp_path, {"a.toml": "a = 1\na = 2\n"}, monkeypatch, track)
    out, err = capfd.readouterr()
    assert status == 1
    assert "duplicate key" in out + err
    assert "formatting differs" not in err
    assert "file(s) checked" not in out


def test_every_check_is_said_before_one_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """A local config, a format difference and a duplicate key: all said."""
    files = {"taplo.toml": CLEAN, "a.toml": "a=1\n", "b.toml": "a = 1\na = 2\n"}
    status = run(tmp_path, files, monkeypatch, track)
    out, err = capfd.readouterr()
    assert status == 1
    assert REFUSED in err.splitlines()
    assert "lint:toml: formatting differs from the org's — run fix:toml" in (
        err.splitlines()
    )
    assert "duplicate key" in out + err
    assert "file(s) checked" not in out


def test_the_delivered_config_is_the_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Two blank lines, taplo's own default, are one too many at the org's."""
    status = run(tmp_path, {"a.toml": "a = 1\n\n\nb = 2\n"}, monkeypatch, track)
    _out, err = capfd.readouterr()
    assert status == 1
    assert "lint:toml: formatting differs from the org's — run fix:toml" in (
        err.splitlines()
    )


def test_a_local_config_steers_neither_check(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """A tracked `.taplo.toml` excluding a file: refused, the file still judged."""
    files = {
        ".taplo.toml": 'exclude = ["b.toml"]\n',
        "a.toml": CLEAN,
        "b.toml": "a = 1\na = 2\n",
    }
    status = run(tmp_path, files, monkeypatch, track)
    out, err = capfd.readouterr()
    assert status == 1
    assert "duplicate key" in out + err


def test_the_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage line, what the command does, and no option."""
    with pytest.raises(SystemExit) as ended:
        toml_lint.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:3] == [
        "usage: belt toml-lint [-h]",
        "",
        "lint:toml: taplo's format check and lint, at the org's format (#691).",
    ]
    assert said[-1] == "-h, --help show this help message and exit"


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        toml_lint.main(["--config", "taplo.toml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt toml-lint [-h]",
        "belt toml-lint: error: unrecognized arguments: --config taplo.toml",
    ]
