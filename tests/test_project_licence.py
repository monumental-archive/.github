"""Tests for project_licence.py, the reader both derivations call (#1589).

The derivation rows live beside their derivations (`test_citation.py`,
`test_badges.py`), which run each one whole. These run the
reader in process for the branches neither derivation's rows reach.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings
from belt import project_licence as pl
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests import support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "fix:test"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@fixture
def repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> Callable[[dict[str, str]], None]:
    """Stand each row in a repository of its own, its files tracked.

    The reader asks git whether `.badge-states` is tracked (#2013).

    Returns:
        A function that writes and tracks the files and steps in.

    """

    def tree(files: dict[str, str]) -> None:
        for name, text in files.items():
            (tmp_path / name).write_text(text)
        environ = env(tmp_path / ".home")
        for step in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", *step], cwd=tmp_path, env=environ, check=True)
        monkeypatch.chdir(tmp_path)

    return tree


def read() -> str | None:
    """Read the working directory's licence as both derivations do.

    Returns:
        `licence`'s answer, or None when REUSE.toml does not parse.

    """
    config = pl.reuse()
    return None if config is None else pl.licence(config)


# The reader's own branches.
def test_one_expression_is_the_licence(
    capfd: pytest.CaptureFixture[str], repo: Callable[[dict[str, str]], None]
) -> None:
    """No declaration needed where the tree says one thing."""
    repo({"REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "0BSD"\n'})
    assert (read(), capfd.readouterr()) == ("0BSD", ("", ""))


def test_a_list_value_is_read_whole(repo: Callable[[dict[str, str]], None]) -> None:
    """SPDX-License-Identifier may be a list; each entry counts."""
    reuse = '[[annotations]]\nSPDX-License-Identifier = ["0BSD", "MIT"]\n'
    repo({"REUSE.toml": reuse})
    with pytest.raises(pl.RefusedError) as refused:
        read()
    assert refused.value.detail == ("0BSD", "MIT", pl.DECLARE)


def test_no_expression_is_said_by_nothing(
    capfd: pytest.CaptureFixture[str], repo: Callable[[dict[str, str]], None]
) -> None:
    """The caller words its own refusal; the reader stays silent."""
    repo({"REUSE.toml": "version = 1\n"})
    assert (read(), capfd.readouterr()) == ("", ("", ""))


def test_an_annotation_with_no_licence_names_none() -> None:
    """An annotation that only names copyright adds no expression."""
    config: dict[str, object] = {
        "annotations": [
            {"path": "a", "SPDX-FileCopyrightText": "someone"},
            {"path": "b", "SPDX-License-Identifier": "0BSD"},
        ]
    }
    assert pl.expressions(config) == ["0BSD"]


@pytest.mark.parametrize(
    ("names", "declaration", "message", "detail"),
    [
        pytest.param(
            ["0BSD", "MIT"],
            "",
            "REUSE.toml names several licence expressions:",
            ("0BSD", "MIT", pl.DECLARE),
            id="several, none declared",
        ),
        pytest.param(
            ["0BSD"],
            "MIT",
            ".badge-states declares licence MIT, and REUSE.toml names no such"
            " expression:",
            ("0BSD",),
            id="declared, not named",
        ),
    ],
)
def test_a_choice_left_open_is_refused(
    names: list[str], declaration: str, message: str, detail: tuple[str, ...]
) -> None:
    """The refusal's message and each line its caller indents."""
    with pytest.raises(pl.RefusedError) as refused:
        pl.decide(names, declaration)
    assert (refused.value.message, refused.value.detail) == (message, detail)


@pytest.mark.parametrize(
    ("names", "declaration", "chosen"),
    [
        (["0BSD", "MIT"], "MIT", "MIT"),
        (["0BSD"], "", "0BSD"),
        ([], "", ""),
    ],
)
def test_a_choice_the_tree_makes_stands(
    names: list[str], declaration: str, chosen: str
) -> None:
    """A declared expression REUSE.toml names, or its only one, or none."""
    assert pl.decide(names, declaration) == chosen


def test_the_declaration_is_the_working_tree_s_whatever_git_dir_says(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    repo: Callable[[dict[str, str]], None],
) -> None:
    """A hook's GIT_DIR names another repository; the tree's own is read."""
    other = tmp_path_factory.mktemp("other")
    subprocess.run(
        ["git", "init", "-q"], cwd=other, env=env(other / ".home"), check=True
    )
    repo({".badge-states": "licence MIT\n"})
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    config: dict[str, object] = {
        "annotations": [{"SPDX-License-Identifier": ["0BSD", "MIT"]}]
    }
    assert pl.licence(config) == "MIT"


def test_a_declaration_that_is_not_utf8_is_refused(
    repo: Callable[[dict[str, str]], None],
) -> None:
    """A tracked `.badge-states` that is not UTF-8: decoded's refusal."""
    repo({".badge-states": "licence MIT\n"})
    Path(".badge-states").write_bytes(b"licence \xff\n")
    config: dict[str, object] = {"annotations": [{"SPDX-License-Identifier": "MIT"}]}
    with pytest.raises(decoded.UndecodableError) as refused:
        pl.licence(config)
    assert str(refused.value) == "not UTF-8: byte 8 cannot be decoded"


def test_comments_and_other_keys_are_not_the_licence_line() -> None:
    """Only a line whose first field is `licence` declares."""
    states = "# licence MIT\nlicences MIT\n\nlicence  0BSD \n"
    assert pl.declared(states) == "0BSD"
    assert not pl.declared("reuse registered\n")


def test_an_unparsable_file_is_red_by_name(
    capfd: pytest.CaptureFixture[str], repo: Callable[[dict[str, str]], None]
) -> None:
    """A REUSE.toml that is not TOML is named, never read as empty."""
    repo({"REUSE.toml": "[[annotations]\n"})
    assert read() is None
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith("fix:test: REUSE.toml does not parse: "), err


@pytest.mark.parametrize(
    ("reuse", "where"),
    [
        ("annotations = 1\n", "annotations is not a list"),
        ("annotations = [1]\n", "annotations[0] is not an object"),
        (
            "[[annotations]]\nSPDX-License-Identifier = [1]\n",
            (
                "annotations[0].SPDX-License-Identifier is not a string or"
                " a list of strings"
            ),
        ),
    ],
)
def test_a_wrong_shape_is_red_by_where(
    reuse: str,
    where: str,
    capfd: pytest.CaptureFixture[str],
    repo: Callable[[dict[str, str]], None],
) -> None:
    """An annotation of the wrong shape is refused, naming where (#2690)."""
    repo({"REUSE.toml": reuse})
    with pytest.raises(findings.RefusedError) as refused:
        read()
    assert (refused.value.subject, str(refused.value), refused.value.status) == (
        "REUSE.toml",
        where,
        1,
    )
    assert capfd.readouterr() == ("", "")


# The refusal its callers say (#2496).
def test_a_refusal_reads_as_its_message() -> None:
    """The exception's text is the finding's message, not its detail."""
    assert str(pl.RefusedError("the message", "a detail")) == "the message"


def test_a_refusal_is_said_under_the_task_s_name() -> None:
    """The message after the task's name, then each detail line indented."""
    refusal = pl.RefusedError("the message", "one", "two")
    assert refusal.said("fix:x") == "fix:x: the message\n  one\n  two\n"
