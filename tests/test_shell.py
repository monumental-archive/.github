"""Table tests for `lint:shell` and `fix:shell`' command, `belt shell` (#2191).

Each row plants a git tree, stands in it and calls `main` in this
process with the belt's own shfmt and shellcheck, asserting the status
and every line said: the skip with no shell tracked, the list
`shfmt --find` keeps, a format finding, a shellcheck finding at the
delivered config, a tracked `.shellcheckrc` refused, a clean run
counted, and the fixer's rewrite.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from belt import shell
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    from tests import support

LINT = "lint:shell"
FIX = "fix:shell"
CLEAN = '#!/usr/bin/env bash\necho "${1:-}"\n'
# shfmt at the org's flags indents by two; this is the same script by four.
UNFORMATTED = '#!/usr/bin/env bash\nif true; then\n    echo "${1:-}"\nfi\n'
FORMATTED = '#!/usr/bin/env bash\nif true; then\n  echo "${1:-}"\nfi\n'
# Formatted, and red only at the org's level: an unbraced `$x` is
# SC2250, an optional check shellcheck's defaults leave off.
UNBRACED = '#!/usr/bin/env bash\nx=1\necho "$x"\n'


@fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
) -> Callable[[dict[str, str]], Path]:
    """Plant files in a fresh repository and stand the row in it.

    Returns:
        The planter: it writes each file, tracks them all and returns
        the tree.

    """

    def plant(files: dict[str, str]) -> Path:
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        return tmp_path

    return plant


def test_no_shell_tracked_skips(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Vendored shell and a file that is not shell leave nothing to lint."""
    as_task(LINT)
    planted({"vendor/lib.sh": UNFORMATTED, "README.md": "# not shell\n"})
    assert (shell.main(["lint"]), *capfd.readouterr()) == (
        0,
        f"{LINT}: no shell tracked, skipped\n",
        "",
    )


def test_nothing_tracked_skips(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An empty repository never starts shfmt, which would read stdin."""
    as_task(FIX)
    planted({})
    assert (shell.main(["fix"]), *capfd.readouterr()) == (
        0,
        f"{FIX}: no shell tracked, skipped\n",
        "",
    )


def test_untracked_shell_is_not_read(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A script git does not track is never linted."""
    as_task(LINT)
    tree = planted({"ok.sh": CLEAN})
    (tree / "scratch.sh").write_text(UNFORMATTED, encoding="utf-8")
    assert (shell.main(["lint"]), *capfd.readouterr()) == (
        0,
        f"{LINT}: 1 script(s) formatted and linted\n",
        "",
    )


def test_clean_shell_is_counted(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An extensionless script with a shell shebang is found too."""
    as_task(LINT)
    planted({"ok.sh": CLEAN, "bin/run": CLEAN, "notes.txt": "x\n"})
    assert (shell.main(["lint"]), *capfd.readouterr()) == (
        0,
        f"{LINT}: 2 script(s) formatted and linted\n",
        "",
    )


def test_unformatted_shell_is_a_finding(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The shfmt diff, then the finding naming the fixer; no shellcheck."""
    as_task(LINT)
    planted({"bad.sh": UNFORMATTED})
    status = shell.main(["lint"])
    out, err = capfd.readouterr()
    assert (status, err) == (
        1,
        f"{LINT}: formatting differs from the org's — run fix:shell\n",
    )
    assert "-    echo" in out, out
    assert "+  echo" in out, out


def test_shellcheck_reads_the_org_config(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """SC2250 is red, so the delivered rcfile was read; nothing counted."""
    as_task(LINT)
    planted({"brace.sh": UNBRACED})
    status = shell.main(["lint"])
    out, err = capfd.readouterr()
    assert (status, err) == (1, "")
    assert "SC2250" in out, out
    assert "formatted and linted" not in out, out


def test_fix_rewrites_in_place(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The fixer writes the org's format and leaves vendored shell alone."""
    as_task(FIX)
    tree = planted({"bad.sh": UNFORMATTED, "vendor/lib.sh": UNFORMATTED})
    assert (shell.main(["fix"]), *capfd.readouterr()) == (0, "", "")
    assert (tree / "bad.sh").read_text(encoding="utf-8") == FORMATTED
    assert (tree / "vendor/lib.sh").read_text(encoding="utf-8") == UNFORMATTED


def test_a_tracked_shellcheckrc_is_refused(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """At the root and below it, each named; shfmt never runs."""
    as_task(LINT)
    planted({
        "bad.sh": UNFORMATTED,
        ".shellcheckrc": "disable=SC2250\n",
        "sub/.shellcheckrc": "disable=SC2250\n",
    })
    assert (shell.main(["lint"]), *capfd.readouterr()) == (
        1,
        "",
        (
            f"{LINT}: the belt delivers the org's shellcheck settings; a repo"
            " must not track its own\n"
            "  tracked: .shellcheckrc\n"
            "  tracked: sub/.shellcheckrc\n"
            "  git rm --cached it: --rcfile beats discovery, so it changes nothing"
            " and reads as if it did\n"
            "  a check genuinely wrong for one site takes a # shellcheck"
            " disable=SCxxxx there, with a reason\n"
        ),
    )


def test_an_untracked_shellcheckrc_is_not_refused(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file git does not track is no repo config."""
    as_task(LINT)
    tree = planted({"ok.sh": CLEAN})
    (tree / ".shellcheckrc").write_text("disable=SC2250\n", encoding="utf-8")
    assert (shell.main(["lint"]), *capfd.readouterr()) == (
        0,
        f"{LINT}: 1 script(s) formatted and linted\n",
        "",
    )


def test_fix_does_not_refuse_a_shellcheckrc(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The refusal is the lint's; the fixer formats regardless."""
    as_task(FIX)
    tree = planted({"bad.sh": UNFORMATTED, ".shellcheckrc": "disable=SC2250\n"})
    assert (shell.main(["fix"]), *capfd.readouterr()) == (0, "", "")
    assert (tree / "bad.sh").read_text(encoding="utf-8") == FORMATTED
