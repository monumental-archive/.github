"""Table tests for belt/toml_lint.py, lint:toml's logic (#2191).

A row per branch, each asserting its message: clean files pass with the
count, a tracked `taplo.toml` at the top or below it is refused, a
format difference names fix:toml, a duplicate key (which formats clean)
is taplo lint's red, all three planted at once are each said before
one red (#2500), and no `--config` is argparse's usage error.

The rows run the belt's taplo at the delivered config, so this file
runs under the belt's tools (`mise run test`, or `mise x --`).
"""

import io
import sys
from typing import TYPE_CHECKING

import pytest

from belt import toml_lint
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:toml"
CONFIG = str(support.MISE / "taplo-org.toml")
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


@fixture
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
    """Plant and track the files, then judge the `.toml` ones in the tree.

    Returns:
        The command's status.

    """
    for rel, text in files.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    track(tree)
    monkeypatch.chdir(tree)
    listing = "".join(f"{rel}\0" for rel in files if rel.endswith(".toml"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(listing))
    return toml_lint.main(["--config", CONFIG])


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
    """Any name taplo discovers, at any depth: exit 1, named first."""
    status = run(tmp_path, {"a.toml": CLEAN, local: CLEAN}, monkeypatch, track)
    out, err = capfd.readouterr()
    assert (status, out) == (toml_lint.EXIT_RED, "")
    block = [REFUSED, f"  tracked: {local}", *HOW]
    assert err.splitlines()[: len(block)] == block


def test_a_format_difference_names_fix_toml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """The diff from taplo, then the one finding, exit 1."""
    status = run(tmp_path, {"a.toml": "a=1\n"}, monkeypatch, track)
    out, err = capfd.readouterr()
    assert status == toml_lint.EXIT_RED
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
    """Formats clean, so only taplo lint sees it: its status, no count."""
    status = run(tmp_path, {"a.toml": "a = 1\na = 2\n"}, monkeypatch, track)
    out, err = capfd.readouterr()
    assert status != 0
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
    assert status == toml_lint.EXIT_RED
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
    assert status == toml_lint.EXIT_RED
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
    assert status == toml_lint.EXIT_RED
    assert "duplicate key" in out + err


def test_the_help_names_the_config(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage line, what the command does, and its one option."""
    with pytest.raises(SystemExit) as ended:
        toml_lint.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:3] == [
        "usage: belt toml-lint [-h] --config CONFIG",
        "",
        "lint:toml: taplo's format check and lint, at the org's format (#691).",
    ]
    assert said[-1] == "--config CONFIG the delivered taplo config"


def test_no_config_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """No --config: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        toml_lint.main([])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt toml-lint "), err
    assert err.splitlines()[-1] == (
        "belt toml-lint: error: the following arguments are required: --config"
    )
