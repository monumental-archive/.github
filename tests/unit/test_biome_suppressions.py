"""Tests for biome_suppressions.py, one row per branch (#2137).

The helper's rows hold each form (`-all`, `-start`, `-end`), found on any
line that holds it, a comment or not (#3863), and what is none of them (a
one-line ignore, a longer word).

The command's rows call `main` in this process, ended as the launcher
ends it: every refusal is said, the files that are not UTF-8 first.
The belt's real `lint:biome` over a planted tree is
tests/repo/test_biome_suppressions.py's.
"""

import io
import os
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import biome_suppressions as bsup
from belt import findings, launcher

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:biome"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


# Each form is found by its line, whatever it stands in.
@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param(
            "// biome-ignore-all lint/suspicious/noDebugger: x\n",
            [(1, "biome-ignore-all")],
            id="a line comment",
        ),
        pytest.param(
            "// biome-ignore-start lint/x/y: z\n"
            "export const a = 1;\n"
            "// biome-ignore-end lint/x/y: z\n",
            [(1, "biome-ignore-start"), (3, "biome-ignore-end")],
            id="a range",
        ),
        pytest.param(
            "/* biome-ignore-start x */ a(); /* biome-ignore-end x */\n",
            [(1, "biome-ignore-start"), (1, "biome-ignore-end")],
            id="a range on one line",
        ),
        pytest.param(
            "const a = 1;\n/*\n * biome-ignore-all lint/x/y: z\n */\n",
            [(3, "biome-ignore-all")],
            id="a block comment's later line",
        ),
        pytest.param(
            "const a = <p>a ` b</p>;\n/* biome-ignore-start x */\n",
            [(2, "biome-ignore-start")],
            id="below a backtick in JSX text",
        ),
        pytest.param(
            "if (x) /`/.test(y);\n/* biome-ignore-start x */\n",
            [(2, "biome-ignore-start")],
            id="below a regex after a parenthesis",
        ),
        pytest.param(
            "function f(){}\n/`/.test(y);\n/* biome-ignore-start x */\n",
            [(3, "biome-ignore-start")],
            id="below a regex after a brace",
        ),
        pytest.param(
            'const a = "biome-ignore-all";\n', [(1, "biome-ignore-all")], id="a string"
        ),
        pytest.param(
            "const a = `\nbiome-ignore-all\n`;\n",
            [(2, "biome-ignore-all")],
            id="a template literal",
        ),
        pytest.param(
            "const a = /biome-ignore-end/u;\n", [(1, "biome-ignore-end")], id="a regex"
        ),
        pytest.param(
            "// never write biome-ignore-all here\n",
            [(1, "biome-ignore-all")],
            id="prose",
        ),
        pytest.param(
            "// a\rb\r\n# biome-ignore-all x\r\n",
            [(2, "biome-ignore-all")],
            id="below a carriage return that stands alone",
        ),
    ],
)
def test_a_line_that_holds_a_form_is_found(
    text: str, want: list[tuple[int, str]]
) -> None:
    """Each form on it, at the line's number."""
    assert bsup.wide_ignores(text) == want


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            "// biome-ignore lint/suspicious/noDebugger: x\ndebugger;\n",
            id="the one-line form",
        ),
        pytest.param(
            "// biome-ignore-allx\n// biome-ignore-all-y\n// biome-ignore-ends\n",
            id="a longer word",
        ),
        pytest.param("// biome-ignore-\n// all\n", id="a form over two lines"),
        pytest.param("", id="an empty file"),
    ],
)
def test_what_is_no_wide_form_passes(text: str) -> None:
    """Biome itself reports the one-line form when it suppresses nothing."""
    assert bsup.wide_ignores(text) == []


# The command: paths on stdin, findings and remedy on stderr.
@pytest.fixture
def listed(monkeypatch: pytest.MonkeyPatch) -> Callable[[Path, str], None]:
    """Stand each row in a tree as the task does, the files named on stdin.

    Returns:
        A function that steps into `root` with `names` on stdin.

    """

    def stand(root: Path, names: str) -> None:
        monkeypatch.setenv("MISE_TASK_NAME", TASK)
        monkeypatch.chdir(root)
        monkeypatch.setattr(sys, "stdin", io.StringIO(names))

    return stand


def test_findings_name_each_file_line_and_the_remedy(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """Every file's forms together, then the remedy; exit 1."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_text("\n// biome-ignore-all x\n")
        (root / "b.css").write_text("/* biome-ignore-start x */\n")
        listed(root, "a.ts\0\0b.css\0gone.ts\0")
        status = launcher.ended(lambda: bsup.main([]))
        out, err = capfd.readouterr()
    assert status == 1
    assert not out
    assert (
        f"lint:biome: {bsup.HEAD}\n"
        "  a.ts:2: biome-ignore-all\n"
        "  b.css:1: biome-ignore-start\n"
        "lint:biome: suppress one line, or change the config\n"
        + "".join(f"  {line}\n" for line in bsup.REMEDY)
    ) == err


def test_clean_input_prints_nothing(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """No finding: exit 0, silent."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_text("// biome-ignore lint/x/y: z\n")
        listed(root, "a.ts\0")
        status = launcher.ended(lambda: bsup.main([]))
        out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")


def test_a_file_that_is_not_utf8_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """Name a file biome could not read either."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "a.ts").write_bytes(b"\xff\n")
        listed(Path(tmp), "a.ts\0")
        status = launcher.ended(lambda: bsup.main([]))
        _out, err = capfd.readouterr()
    assert status == 1
    assert err == "lint:biome: a.ts: not UTF-8: byte 0 cannot be decoded\n"


def test_a_file_that_is_not_utf8_does_not_hide_the_next(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """A refused file stops its own scan only; the next is still judged."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_bytes(b"\xff\n")
        (root / "b.ts").write_text("// biome-ignore-all x\n")
        listed(root, "a.ts\0b.ts\0")
        status = launcher.ended(lambda: bsup.main([]))
        err = capfd.readouterr().err
    assert status == 1
    assert "lint:biome: a.ts: not UTF-8: byte 0 cannot be decoded\n" in err
    assert "  b.ts:1: biome-ignore-all\n" in err


def test_a_missing_path_is_passed_over(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """A tracked path gone from the tree does not end the check."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_text("// biome-ignore-all x\n")
        listed(root, "gone.ts\0a.ts\0")
        status = launcher.ended(lambda: bsup.main([]))
        err = capfd.readouterr().err
    assert status == 1
    assert "  a.ts:1: biome-ignore-all\n" in err


def test_every_refusal_is_raised_together(tmp_path: Path) -> None:
    """A file not UTF-8, its name the subject, then the ignores and remedy."""
    (tmp_path / "a.ts").write_bytes(b"\xff\n")
    (tmp_path / "b.ts").write_text("// biome-ignore-all x\n")
    with pytest.RaisesGroup(
        findings.RefusedError,
        findings.RefusedError,
        findings.RefusedError,
        match=r"^biome suppressions$",
    ) as raised:
        bsup.check([str(tmp_path / "a.ts"), str(tmp_path / "b.ts")])
    said = [
        (type(refusal), str(refusal), refusal.subject, refusal.status)
        for refusal in raised.value.exceptions
        if isinstance(refusal, findings.RefusedError)
    ]
    assert said == [
        (
            findings.RefusedError,
            "not UTF-8: byte 0 cannot be decoded",
            str(tmp_path / "a.ts"),
            1,
        ),
        (findings.RefusedError, bsup.HEAD, "", 1),
        (findings.RefusedError, "suppress one line, or change the config", "", 1),
    ]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_a_file_the_system_may_not_read_is_refused_by_name(tmp_path: Path) -> None:
    """Its words are the system's, and the next file is still judged (#3712)."""
    sealed, after = tmp_path / "a.ts", tmp_path / "b.ts"
    sealed.touch()
    sealed.chmod(0)
    after.write_bytes(b"\xff")
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as raised:
        bsup.check([str(sealed), str(after)])
    said = [str(refusal) for refusal in raised.value.exceptions]
    assert said == [
        f"[Errno 13] Permission denied: '{sealed}'",
        "not UTF-8: byte 0 cannot be decoded",
    ]
