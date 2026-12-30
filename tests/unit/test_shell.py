"""Table tests for `lint:shell` and `fix:shell`' command, `belt shell` (#2191).

Each row plants a git tree, stands in it and calls `main` in this
process with the belt's own shfmt and shellcheck, asserting the status
and every line said: the skip with no shell tracked, the list
`shfmt --find` keeps, a format finding, a shellcheck finding at the
delivered config, a tracked `.shellcheckrc` refused, a clean run
counted, the fixer's rewrite, each shellcheck `disable=` directive
refused by file and line (#2365), a script read in its own dialect,
and every check's finding said in one run (#2500).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import launcher, shell
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

LINT = "lint:shell"
FIX = "fix:shell"
CLEAN = '#!/usr/bin/env bash\necho "${1:-}"\n'
# shfmt at the org's flags indents by two; this is the same script by four.
UNFORMATTED = '#!/usr/bin/env bash\nif true; then\n    echo "${1:-}"\nfi\n'
FORMATTED = '#!/usr/bin/env bash\nif true; then\n  echo "${1:-}"\nfi\n'
# Formatted, and red only at the org's level: an unbraced `$x` is
# SC2250, an optional check shellcheck's defaults leave off.
UNBRACED = '#!/usr/bin/env bash\nx=1\necho "$x"\n'


@pytest.fixture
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
            path.write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        return tmp_path

    return plant


def test_no_shell_tracked_skips(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
) -> None:
    """Vendored shell and a file that is not shell leave nothing to lint."""
    as_task(LINT)
    planted({"vendor/lib.sh": UNFORMATTED, "README.md": "# not shell\n"})
    said = flushed()
    assert (shell.main(["lint"]), *capfd.readouterr()) == (0, "", "")
    assert said.at == [said.getvalue()] == [f"{LINT}: no shell tracked, skipped\n"]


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
    (tree / "scratch.sh").write_text(UNFORMATTED)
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
    """The shfmt diff, then the finding naming the fixer."""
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
    assert (tree / "bad.sh").read_text() == FORMATTED
    assert (tree / "vendor/lib.sh").read_text() == UNFORMATTED


def test_a_tracked_shellcheckrc_is_refused(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """At the root and below it, each named."""
    as_task(LINT)
    planted({
        "ok.sh": CLEAN,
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
    (tree / ".shellcheckrc").write_text("disable=SC2250\n")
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
    assert (tree / "bad.sh").read_text() == FORMATTED


# Each place shellcheck honours a `disable=` directive (#2365): its own
# line, trailing a keyword, indented in a body, and beside another key.
# The planted line is the directive's, named with the file.
A_DISABLE_DIRECTIVE_IS_REFUSED_ROWS = [
    ("#!/usr/bin/env bash\n# shellcheck disable=SC2086\necho ${1:-}\n", 2),
    (
        (
            "#!/usr/bin/env bash\nif true; then # shellcheck disable=SC2086\n"
            "  echo ${1:-}\nfi\n"
        ),
        2,
    ),
    (
        (
            "#!/usr/bin/env bash\nf() {\n  # shellcheck disable=SC2086\n"
            '  echo ${1:-}\n}\nf "${1:-}"\n'
        ),
        3,
    ),
    (
        ("#!/usr/bin/env bash\n# shellcheck source=x.sh disable=SC2086\necho ${1:-}\n"),
        2,
    ),
]


@pytest.mark.parametrize(("text", "line"), A_DISABLE_DIRECTIVE_IS_REFUSED_ROWS)
def test_a_disable_directive_is_refused(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    text: str,
    line: int,
) -> None:
    """Planted: the directive is red by file and line; nothing counted."""
    as_task(LINT)
    planted({"ok.sh": CLEAN, "sub/d.sh": text})
    assert (shell.main(["lint"]), *capfd.readouterr()) == (
        1,
        "",
        (
            f"{LINT}: sub/d.sh:{line}: a disable= directive to shellcheck cannot"
            " go stale loudly: rewrite the site so the check passes (#2365)\n"
        ),
    )


# Comments and text that are not a `disable=` directive: the legal
# directive keys, and a directive's text quoted in a string or written
# in a heredoc body.
NOT_A_DISABLE_DIRECTIVE_ROWS = [
    '#!/usr/bin/env bash\n# shellcheck source=x.sh\necho "${1:-}"\n',
    '#!/usr/bin/env bash\n# shellcheck shell=bash\necho "${1:-}"\n',
    '#!/usr/bin/env bash\necho "# shellcheck disable=SC2086"\n',
    "#!/usr/bin/env bash\ncat << 'EOF'\n# shellcheck disable=SC2086\nEOF\n",
    # An empty comment: shfmt's tree gives it no text.
    '#!/usr/bin/env bash\n#\necho "${1:-}"\n',
]


@pytest.mark.parametrize("text", NOT_A_DISABLE_DIRECTIVE_ROWS)
def test_not_a_disable_directive_is_clean(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    text: str,
) -> None:
    """Only a comment that is a `disable=` directive is refused."""
    as_task(LINT)
    planted({"ok.sh": text})
    assert (shell.main(["lint"]), *capfd.readouterr()) == (
        0,
        f"{LINT}: 1 script(s) formatted and linted\n",
        "",
    )


def test_a_script_shfmt_cannot_parse_names_no_directive() -> None:
    """The parse error is the format diff's and shellcheck's to report."""
    assert shell.disables(b"# shellcheck disable=SC2086\nif then\n", "x.sh") == []


# A bats test, with no shebang: bats syntax that bash cannot parse.
BATS = '@test "x" {\n  # shellcheck disable=SC2034\n  true\n}\n'


def test_a_file_is_parsed_in_its_own_dialect(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A `.bats` file is read as bats, so its directive is found."""
    as_task(LINT)
    planted({"t.bats": BATS})
    status = shell.main(["lint"])
    assert (status, capfd.readouterr().err) == (
        1,
        (
            f"{LINT}: t.bats:2: a disable= directive to shellcheck cannot"
            " go stale loudly: rewrite the site so the check passes (#2365)\n"
        ),
    )


def test_a_tracked_file_shfmt_cannot_read_ends_the_task(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A tracked script gone from the tree is never read as no shell."""
    as_task(LINT)
    tree = planted({"gone.sh": CLEAN})
    (tree / "gone.sh").unlink()
    status = launcher.ended(lambda: shell.main(["lint"]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.startswith(f"{LINT}: shfmt: could not name the shell files:\n")
    assert "gone.sh" in err


def test_a_mode_that_is_not_lint_or_fix_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Argparse's exit 2 and its error; nothing listed or formatted."""
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        shell.main(["check"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt shell: error: argument mode: invalid choice: 'check'"
        " (choose from 'lint', 'fix')"
    )


def test_every_check_reports_in_one_run(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Planted: one finding per check, all four said, red once (#2500)."""
    as_task(LINT)
    planted({
        ".shellcheckrc": "disable=SC2250\n",
        "bad.sh": UNFORMATTED,
        "brace.sh": UNBRACED,
        "d.sh": "#!/usr/bin/env bash\n# shellcheck disable=SC2086\necho ${1:-}\n",
    })
    status = shell.main(["lint"])
    out, err = capfd.readouterr()
    assert (status, err) == (
        1,
        (
            f"{LINT}: the belt delivers the org's shellcheck settings; a repo"
            " must not track its own\n"
            "  tracked: .shellcheckrc\n"
            "  git rm --cached it: --rcfile beats discovery, so it changes nothing"
            " and reads as if it did\n"
            f"{LINT}: formatting differs from the org's — run fix:shell\n"
            f"{LINT}: d.sh:2: a disable= directive to shellcheck cannot go stale"
            " loudly: rewrite the site so the check passes (#2365)\n"
        ),
    )
    assert "+  echo" in out, out
    assert "In brace.sh line 3:" in out, out
    assert "SC2250" in out, out
    assert "formatted and linted" not in out, out


def test_a_name_that_holds_a_newline_is_one_file(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """It was read as two names, and neither is a file (#3658)."""
    as_task(LINT)
    planted({"a\nb.sh": CLEAN})
    assert shell.main(["lint"]) == 0
    assert capfd.readouterr() == (f"{LINT}: 1 script(s) formatted and linted\n", "")


def test_a_find_that_fails_is_refused_in_its_words(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shfmt's own status, never a traceback (#3658)."""
    as_task(LINT)
    tree = planted({"ok.sh": CLEAN})
    path = Path(support.git_only(tree.with_name(f"{tree.name}-bin")))
    (path / "shfmt").write_text("#!/bin/sh\necho planted >&2\nexit 3\n")
    (path / "shfmt").chmod(0o755)
    monkeypatch.setenv("PATH", str(path))
    status = launcher.ended(lambda: shell.main(["lint"]))
    assert (status, *capfd.readouterr()) == (
        3,
        "",
        f"{LINT}: shfmt: could not name the shell files:\n  planted\n",
    )


@pytest.mark.parametrize("missing", ["shfmt", "shellcheck"])
def test_a_tool_that_is_missing_is_refused_by_name(
    planted: Callable[[dict[str, str]], Path],
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    missing: str,
) -> None:
    """The shell's 127, never a traceback (#3658)."""
    as_task(LINT)
    tree = planted({"ok.sh": CLEAN})
    path = support.git_only(tree.with_name(f"{tree.name}-bin"))
    if missing == "shellcheck":
        (Path(path) / "shfmt").symlink_to(support.tool("shfmt"))
    monkeypatch.setenv("PATH", path)
    status = launcher.ended(lambda: shell.main(["lint"]))
    assert (status, *capfd.readouterr()) == (
        127,
        "",
        f"{LINT}: {missing}: No such file or directory\n",
    )
