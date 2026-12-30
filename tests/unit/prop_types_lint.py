"""types_lint.py's readers and verdict, on trees and a tsc nobody wrote.

The properties of `test_types_lint.py`'s fixed rows (#3658):

- Invariance (V): `flag_words` is every word outside a comment, in order.
- Invariance (V): `marked` names exactly the lines that hold a whole-file
  suppression, or one with no reason, whatever bytes stand on the others;
  a path that is no file has none.
- Invariance (V): `check` ends with the status of the first run tsc reds,
  and holds the files of every program it listed, any name a file can have
  among them.
- Invariance (V): the command is red exactly when a check is: no project,
  no tsc, a suppression, dependencies not installed, tsc's own status, or
  a tracked file no project lists.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os
import shutil
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import types_lint
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

TASK = "lint:types"
FLAG = st.sampled_from(["--strict", "--lib", "es2024", "false"])
# A comment's text holds anything but the newline that ends its line.
COMMENT = st.text(
    st.characters(codec="utf-8", exclude_characters="\n"), max_size=8
).map(lambda text: f"#{text}")


@given(st.lists(st.tuples(st.lists(FLAG, max_size=3), st.just("") | COMMENT)))
def test_every_word_outside_a_comment(lines: list[tuple[list[str], str]]) -> None:
    """The order the file says them in."""
    text = "".join(f" {'  '.join(words)}{comment}\n" for words, comment in lines)
    assert types_lint.flag_words(text) == [word for words, _ in lines for word in words]


NOCHECK = (b"// @ts-nocheck", b"/* a @ts-nocheck: why */")
BARE = (b"// @ts-expect-error", b"// @ts-expect-error  \r", b"/* @ts-expect-error */")
PASSED = (b"// @ts-expect-error: why", b"x;", b"", b"\xff\x0c\r;", b"// ts-nocheck")
SOURCE = st.lists(st.sampled_from([*NOCHECK, *BARE, *PASSED]), max_size=5)


@given(st.lists(st.none() | SOURCE, max_size=3))
@example([None, [NOCHECK[0], b"\xff", BARE[0]]])
def test_exactly_the_lines_that_suppress(drawn: list[list[bytes] | None]) -> None:
    """`<path>:<line>:<text>`, in the paths' order."""
    names = [f"{at}.ts" for at in range(len(drawn))]
    files = {
        name: None if lines is None else b"\n".join(lines)
        for name, lines in zip(names, drawn, strict=True)
    }
    with trees.standing(files):
        for forms, pattern in ((NOCHECK, types_lint.NOCHECK), (BARE, types_lint.BARE)):
            assert types_lint.marked(names, pattern) == [
                f"{name}:{number}:{line.decode()}"
                for name, lines in zip(names, drawn, strict=True)
                for number, line in enumerate(lines or [], 1)
                if line in forms
            ]


STATUS = st.sampled_from([0, 0, 1, 2])
NAME = st.sampled_from([
    b"a.ts",
    b"b\xff.ts",
    b"/lib.d.ts",
    "é.ts".encode(),
])


class Project(NamedTuple):
    """What tsc answers of one project: each run's status, and its files."""

    checked: int
    listed: int
    files: list[bytes]


PROJECT = st.builds(Project, STATUS, STATUS, st.lists(NAME, max_size=3))


@given(st.lists(PROJECT, max_size=3))
@example([Project(0, 0, [b"b\xff.ts"])])
@example([Project(2, 0, []), Project(0, 1, [b"\xff"]), Project(0, 0, [b"a.ts"])])
def test_the_first_red_status_and_every_listed_file(projects: list[Project]) -> None:
    """A red project hides neither the next one's verdict nor its files."""
    configs = [f"{at}/tsconfig.json" for at in range(len(projects))]
    with trees.standing({}) as root:

        def answer(call: Call) -> Answer:
            project = projects[configs.index(call.after("-p"))]
            if "--listFilesOnly" not in call.argv:
                return Answer(project.checked)
            lines = [os.fsencode(root / os.fsdecode(name)) for name in project.files]
            return Answer(project.listed, b"".join(line + b"\n" for line in lines))

        with answering(answer):
            found = types_lint.check(configs, ["--strict"])
    statuses = [each.checked or each.listed for each in projects]
    listed = {
        os.fsdecode(name)
        for each in projects
        if not (each.checked or each.listed)
        for name in each.files
    }
    assert found == (next((status for status in statuses if status), 0), listed)


@given(
    files=st.dictionaries(
        st.sampled_from(["a.ts", "b.ts"]), st.sampled_from([*NOCHECK, *BARE, *PASSED])
    ),
    project=st.booleans(),
    compiler=st.booleans(),
    dependencies=st.sampled_from(["none", "tracked", "installed"]),
    answer=st.tuples(STATUS, st.sets(st.sampled_from(["a.ts", "b.ts"]))),
)
@example(files={}, project=True, compiler=True, dependencies="none", answer=(0, set()))
@example(
    files={"a.ts": b"x;"},
    project=True,
    compiler=True,
    dependencies="installed",
    answer=(0, {"a.ts"}),
)
@example(
    files={"a.ts": b"x;"},
    project=True,
    compiler=True,
    dependencies="none",
    answer=(0, set()),
)
@example(
    files={"a.ts": b"x;"},
    project=True,
    compiler=True,
    dependencies="none",
    answer=(2, set()),
)
def test_the_command_is_red_exactly_where_a_check_is(
    *,
    files: dict[str, bytes],
    project: bool,
    compiler: bool,
    dependencies: str,
    answer: tuple[int, set[str]],
) -> None:
    """Each check says its own finding; tsc is asked only when it can answer."""
    status, seen = answer
    config = {"tsconfig.json": "{}"} if project else {}
    manifest = {} if dependencies == "none" else {"package.json": "{}"}
    installed = {"node_modules/a": ""} if dependencies == "installed" else {}

    def tsc(call: Call) -> Answer:
        if "--listFilesOnly" not in call.argv:
            return Answer(status)
        return Answer(out="".join(f"{Path.cwd()}/{name}\n" for name in seen).encode())

    def which(program: str) -> str | None:
        return program if compiler else None

    with (
        trees.standing({**files, **config, **manifest}, untracked=installed),
        answering(tsc, real=["git"]),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(shutil, "which", which)
        ran = ended(TASK, lambda: types_lint.main([]))
    if not files:
        assert ran == (0, f"{TASK}: no TypeScript tracked, skipped\n", "")
        return
    asked = project and compiler and dependencies != "tracked"
    red = {
        "no tsconfig.json is": not project,
        "tsc missing from the belt": not compiler,
        "dependencies are not installed": dependencies == "tracked",
        "@ts-nocheck disables": any(line in NOCHECK for line in files.values()),
        "without a written reason": any(line in BARE for line in files.values()),
        "that no project checks": asked and status == 0 and not {*files} <= seen,
    }
    assert {said: said in ran.err for said in red} == red
    assert ran.status == ((asked and status) or int(any(red.values())))
    assert (f"1 project(s) checked, {len(files)} files covered" in ran.out) == (
        ran.status == 0
    )
