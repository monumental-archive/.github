"""Tests for licence_texts.py, lint:licence (#214, #1589, #2706).

The canon's REUSE.toml labelled two fixtures copied from edtf as the
canon's own 0BSD work. The relabel names `MIT OR Apache-2.0`, and a
REUSE.toml naming a licence whose text is not tracked is the half of
that defect a machine can hold. Each row plants a tracked tree and
calls the command's `main` in this process, ended as the launcher ends
it: the skip with no tracked file, the red with no licence, and the ok
line are the task's own (#2706). Every red row asserts its message, so
a row cannot pass on a different failure. The canon's own tree is
tests/repo/test_licence_texts.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher
from belt import licence_texts as lt
from tests.support import trees
from tests.support.ended import ended

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:licence"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


FIXTURE_ENTRY = """\
version = 1

[[annotations]]
path = ["**"]
precedence = "aggregate"
SPDX-FileCopyrightText = "2026 Carl Allen"
SPDX-License-Identifier = "0BSD"

[[annotations]]
path = ["testdata/release/edtf-core-1.3.3.crate"]
precedence = "override"
SPDX-FileCopyrightText = "Copyright (c) the edtf contributors"
SPDX-License-Identifier = "MIT OR Apache-2.0"
"""


@pytest.fixture
def listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> Callable[[dict[str, str]], None]:
    """Stand each row in a tree of its own, its files tracked.

    Returns:
        A function that writes and tracks the files and steps into the tree.

    """

    def tree(files: dict[str, str]) -> None:
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)

    return tree


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command as the launcher ends it.

    Returns:
        Its status, stdout and stderr.

    """
    status = launcher.ended(lambda: lt.main([]))
    out, err = capfd.readouterr()
    return status, out, err


# The task's own decisions, now the command's (#2706).
def test_no_tracked_file_is_skipped_by_name(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """A tree that tracks nothing: the task's skip line, 0 (fails before)."""
    listed({})
    assert run(capfd) == (0, "lint:licence: no tracked files, skipped\n", "")


def test_no_licence_is_red(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """No LICENSE and no LICENSES/ outside vendor/: red (fails before)."""
    listed({
        "README.md": "x\n",
        "COPYING": "x\n",
        "vendor/LICENSE": "MIT\n",
        "vendor/LICENSE.md": "MIT\n",
        "vendor/LICENSES/MIT.txt": "MIT\n",
    })
    assert run(capfd) == (
        1,
        "",
        (
            "lint:licence: no tracked LICENSE or LICENSES/ — every repo carries its"
            " own licence (#214)\n"
            "  with no licence the default is all rights reserved, the opposite of"
            " the intent\n"
        ),
    )


@pytest.mark.parametrize("name", ["LICENSE", "LICENSE.md", "LICENSES/0BSD.txt"])
def test_each_place_a_licence_is_kept_counts(
    name: str,
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, str]], None],
) -> None:
    """A licence at any of its places, and no REUSE.toml: ok (fails before)."""
    listed({name: "0BSD\n"})
    assert run(capfd) == (0, "lint:licence: ok\n", "")


def test_a_reuse_toml_under_vendor_is_not_judged(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """Vendored code carries its own licence, never the tree's (fails before)."""
    listed({
        "LICENSE": "0BSD\n",
        "vendor/REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "MIT"\n',
    })
    assert run(capfd) == (0, "lint:licence: ok\n", "")


def test_an_untracked_text_does_not_count(
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, str]], None],
    tmp_path: Path,
) -> None:
    """A text on disk that git does not track satisfies nothing (#1986)."""
    listed({
        "LICENSE": "0BSD\n",
        "REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "MIT"\n',
    })
    (tmp_path / "LICENSES").mkdir()
    (tmp_path / "LICENSES" / "MIT.txt").write_text("MIT\n")
    assert run(capfd) == (
        1,
        "",
        "lint:licence: REUSE.toml names MIT, and LICENSES/MIT.txt is not tracked\n",
    )


def test_a_git_dir_naming_another_repository_moves_nothing(
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, str]], None],
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """A hook's GIT_DIR names another repository; the tree's own is judged."""
    listed({
        "LICENSE": "0BSD\n",
        "REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "MIT"\n',
    })
    other = tmp_path_factory.mktemp("other")
    track(other)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert run(capfd) == (
        1,
        "",
        "lint:licence: REUSE.toml names MIT, and LICENSES/MIT.txt is not tracked\n",
    )


# An expression splits into the identifiers whose texts it needs.
def test_operators_and_parentheses_are_not_identifiers() -> None:
    """OR, AND and WITH in either case, and brackets, name nothing."""
    assert lt.identifiers(
        "(MIT or Apache-2.0) AND GPL-2.0-only WITH Classpath-exception-2.0"
    ) == ["MIT", "Apache-2.0", "GPL-2.0-only", "Classpath-exception-2.0"]


def test_or_later_needs_the_base_text() -> None:
    """`GPL-2.0+` is GPL-2.0's text with the or-later operator."""
    assert lt.identifiers("GPL-2.0+") == ["GPL-2.0"]


def test_each_identifier_is_named_once() -> None:
    """A repeat names nothing more, and a bare `+` names nothing."""
    assert lt.identifiers("MIT OR (MIT AND GPL-2.0+) OR GPL-2.0 +") == [
        "MIT",
        "GPL-2.0",
    ]


# Every identifier a tracked REUSE.toml names has its tracked text.
def test_an_identifier_with_no_text_is_red_by_name(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """A missing text names the identifier and the file naming it."""
    listed({
        "REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "MIT"\n',
        "LICENSES/0BSD.txt": "0BSD\n",
    })
    status, _out, err = run(capfd)
    assert status == 1
    assert (
        err
        == "lint:licence: REUSE.toml names MIT, and LICENSES/MIT.txt is not tracked\n"
    )


def test_an_or_expression_needs_both_texts(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """One text of a dual licence is not enough: the other is named."""
    listed({
        "REUSE.toml": FIXTURE_ENTRY,
        "LICENSES/0BSD.txt": "0BSD\n",
        "LICENSES/MIT.txt": "MIT\n",
    })
    status, _out, err = run(capfd)
    assert status == 1
    assert err == (
        "lint:licence: REUSE.toml names Apache-2.0,"
        " and LICENSES/Apache-2.0.txt is not tracked\n"
    )


def test_main_with_the_relabel_and_no_texts_is_red(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """Main's tree after item 1 alone: both new texts named (fails before)."""
    listed({
        "REUSE.toml": FIXTURE_ENTRY,
        "LICENSES/0BSD.txt": "0BSD\n",
    })
    status, _out, err = run(capfd)
    assert status == 1
    assert err == (
        "lint:licence: REUSE.toml names MIT,"
        " and LICENSES/MIT.txt is not tracked\n"
        "lint:licence: REUSE.toml names Apache-2.0,"
        " and LICENSES/Apache-2.0.txt is not tracked\n"
    )


def test_every_text_present_is_green(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """The dual-licensed fixture entry with all three texts passes."""
    listed({
        "REUSE.toml": FIXTURE_ENTRY,
        "LICENSES/0BSD.txt": "0BSD\n",
        "LICENSES/MIT.txt": "MIT\n",
        "LICENSES/Apache-2.0.txt": "Apache\n",
    })
    status, _out, err = run(capfd)
    assert (status, err) == (0, "")


def test_a_nested_reuse_toml_is_held_too(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """Any tracked REUSE.toml, against the root LICENSES/."""
    listed({
        "REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "0BSD"\n',
        "sub/REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "MIT"\n',
        "LICENSES/0BSD.txt": "0BSD\n",
    })
    status, _out, err = run(capfd)
    assert status == 1
    assert err == (
        "lint:licence: sub/REUSE.toml names MIT, and LICENSES/MIT.txt is not tracked\n"
    )


def test_a_text_elsewhere_does_not_count(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """A text outside LICENSES/, or not `.txt`, is not REUSE's place."""
    listed({
        "REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "MIT"\n',
        "LICENSE-MIT": "MIT\n",
        "MIT.txt": "MIT\n",
        "LICENSES/MIT.md": "MIT\n",
    })
    status, _out, err = run(capfd)
    assert status == 1
    assert (
        err
        == "lint:licence: REUSE.toml names MIT, and LICENSES/MIT.txt is not tracked\n"
    )


def test_the_placeholder_is_still_refused(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """The scaffold's placeholder keeps its message from before (#214)."""
    listed({
        "REUSE.toml": (
            '[[annotations]]\nSPDX-License-Identifier = "<SPDX expression>"\n'
        ),
        "LICENSES/0BSD.txt": "0BSD\n",
    })
    status, _out, err = run(capfd)
    assert status == 1
    assert err == (
        "lint:licence: REUSE.toml still carries the scaffold's"
        " <SPDX expression> placeholder — pick the licence (#214)\n"
    )


def test_a_malformed_file_is_red_by_name(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """A REUSE.toml that is not TOML is named, never read as empty."""
    listed({"LICENSE": "0BSD\n", "REUSE.toml": "[[annotations]\n"})
    status, _out, err = run(capfd)
    assert status == 1
    assert err.startswith("lint:licence: REUSE.toml does not parse: "), err


@pytest.mark.parametrize(
    ("reuse", "where"),
    [
        ("annotations = 1\n", "annotations is not a list"),
        ("annotations = [1]\n", "annotations[0] is not an object"),
        (
            "[[annotations]]\nSPDX-License-Identifier = 1\n",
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
    listed: Callable[[dict[str, str]], None],
) -> None:
    """An annotation of the wrong shape is refused, naming where."""
    listed({"LICENSE": "0BSD\n", "REUSE.toml": reuse})
    status, _out, err = run(capfd)
    assert status == 1
    assert f"lint:licence: REUSE.toml: {where}\n" == err


def test_every_reuse_toml_is_judged_past_a_red_one(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """Each red REUSE.toml is said, and the files after it still judged."""
    listed({
        "LICENSE": "0BSD\n",
        "a/REUSE.toml": (
            '[[annotations]]\nSPDX-License-Identifier = "<SPDX expression>"\n'
        ),
        "b/REUSE.toml": "[[annotations]\n",
        "c/REUSE.toml": "annotations = 1\n",
        "d/REUSE.toml": '[[annotations]]\nSPDX-License-Identifier = "MIT"\n',
    })
    status, _out, said = run(capfd)
    lines = said.splitlines()
    assert status == 1
    assert [line.split(" ", 2)[1] for line in lines] == [
        "a/REUSE.toml",
        "b/REUSE.toml",
        "c/REUSE.toml:",
        "d/REUSE.toml",
    ]
    assert lines[-1] == (
        "lint:licence: d/REUSE.toml names MIT, and LICENSES/MIT.txt is not tracked"
    )


def test_the_defects_are_one_group_of_refusals(
    listed: Callable[[dict[str, str]], None],
) -> None:
    """A refusal per defect, raised together under the lint's name."""
    listed({"REUSE.toml": FIXTURE_ENTRY, "LICENSES/0BSD.txt": "0BSD\n"})
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as red:
        lt.main([])
    assert red.value.message == "lint:licence is red"


def test_no_annotations_is_green(
    capfd: pytest.CaptureFixture[str], listed: Callable[[dict[str, str]], None]
) -> None:
    """A REUSE.toml that annotates nothing names no licence."""
    listed({"LICENSE": "0BSD\n", "REUSE.toml": "version = 1\n"})
    assert run(capfd) == (0, "lint:licence: ok\n", "")


def test_a_file_that_is_not_utf8_is_refused_by_name(
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, str]], None],
    tmp_path: Path,
) -> None:
    """Bytes that are not UTF-8 are the loader's refusal, never a traceback."""
    listed({"LICENSE": "0BSD\n", "REUSE.toml": ""})
    (tmp_path / "REUSE.toml").write_bytes(b"version = 1 # \xff\n")
    status, _out, err = run(capfd)
    assert status == 1
    assert err.startswith("lint:licence: REUSE.toml does not parse: "), err


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            ["extra"],
            "belt licence-texts: error: unrecognized arguments: extra",
            id='["extra"]',
        ),
    ],
)
def test_usage(argv: list[str], error: str, capfd: pytest.CaptureFixture[str]) -> None:
    """An argument is a usage error, not a pass: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        lt.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt licence-texts "), err
    assert err.splitlines()[-1] == error


def test_a_reuse_toml_that_is_no_file_is_refused_by_name() -> None:
    """Deleted and not staged, and a submodule: never passed over (#3704)."""
    with trees.standing(
        {"LICENSE": "", "REUSE.toml": None}, submodules=["x/REUSE.toml"]
    ):
        said = ended("lint:licence", lambda: lt.main([]))
    assert (said.status, said.out, said.err.splitlines()) == (
        1,
        "",
        [
            "lint:licence: REUSE.toml cannot be read: No such file or directory",
            "lint:licence: x/REUSE.toml cannot be read: Is a directory",
        ],
    )
