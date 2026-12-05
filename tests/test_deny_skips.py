"""Tests for deny_skips.py's one-entry variants (#1555).

The regression rows of the defect `prop_deny_skips.py` found: a
variant dropped every line naming the crate, not the one skip entry.
Two skips of one crate at two versions each lost both, so a needless
one of the pair was never caught; and a `deny` entry for the crate was
dropped beside its skip.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt import deny_skips as ds
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:deny"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


HERE = support.MISE

TWO_VERSIONS = """\
[bans]
skip = [
  { crate = "windows-sys@0.48", reason = "a" },
  { crate = "windows-sys@0.52", reason = "b" },
]
"""
DENIED_TOO = """\
[bans]
deny = [
  { crate = "openssl", wrappers = ["native-tls"] },
]
skip = [
  "openssl@0.10",
]
"""


@fixture
def deny(tmp_path: Path) -> Callable[[str], Path]:
    """Write a row's deny.toml for the helper.

    Returns:
        A function that writes `text` and returns the file's path.

    """

    def write(text: str) -> Path:
        path = tmp_path / "deny.toml"
        path.write_text(text, encoding="utf-8")
        return path

    return write


def variants(path: Path) -> list[tuple[str, dict[str, object]]]:
    """Write the variants beside the row's deny.toml, and read them.

    Returns:
        Each spec with its variant's `[bans]` table.

    """
    written = ds.variants(str(path), path.parent)
    assert written is not None
    found: list[tuple[str, dict[str, object]]] = []
    for spec, variant in written:
        config = decoded.load_toml(variant.read_text("utf-8"))
        found.append((spec, decoded.as_object(config["bans"], "[bans]")))
    return found


def crates(bans: dict[str, object], key: str) -> list[str]:
    """Name the crate of each entry in one `[bans]` list.

    Returns:
        The `crate` of every entry under `key`, in order.

    """
    return [
        decoded.as_str(decoded.as_object(entry, key)["crate"], f"{key} crate")
        for entry in decoded.as_array(bans[key], key)
    ]


# Each variant is missing its own entry and nothing else.
def test_two_versions_of_one_crate_are_two_variants(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str], Path]
) -> None:
    """Each version's variant keeps the other version's skip."""
    got = variants(deny(TWO_VERSIONS))
    assert capfd.readouterr() == ("", "")
    skipped = [(spec, crates(bans, "skip")) for spec, bans in got]
    want: list[tuple[str, list[str]]] = [
        ("windows-sys@0.48", ["windows-sys@0.52"]),
        ("windows-sys@0.52", ["windows-sys@0.48"]),
    ]
    assert skipped == want


def test_a_deny_entry_for_the_crate_is_kept(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str], Path]
) -> None:
    """Only the skip goes; the deny entry stays."""
    [(spec, bans)] = variants(deny(DENIED_TOO))
    assert capfd.readouterr() == ("", "")
    assert spec == "openssl@0.10"
    none: list[object] = []
    assert bans["skip"] == none
    denied: list[str] = ["openssl"]
    assert crates(bans, "deny") == denied


# A deny.toml the helper cannot read is refused by name.
@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("[bans\n", "lint:deny: PATH: Expected ']' at the end of a table"),
        ("bans = 1\n", "lint:deny: PATH: bans is not an object\n"),
        ("[bans]\nskip = 1\n", "lint:deny: PATH: bans.skip is not a list\n"),
        (
            "[bans]\nskip-tree = {}\n",
            "lint:deny: PATH: bans.skip-tree is not a list\n",
        ),
    ],
)
def test_each_wrong_document_is_named(
    text: str, said: str, deny: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """Not TOML, `bans` not a table, a skip key not an array."""
    path = deny(text)
    written = ds.variants(str(path), path.parent)
    out, err = capfd.readouterr()
    err = err.replace(str(path), "PATH")
    assert (written, out) == (None, "")
    assert err.startswith(said), err


def test_no_skip_writes_no_variant(
    deny: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """A policy with no skip: nothing to test, nothing said."""
    path = deny('[bans]\nwildcards = "deny"\n')
    none: list[tuple[str, Path]] = []
    assert ds.variants(str(path), path.parent) == none
    assert capfd.readouterr() == ("", "")


def test_no_bans_table_writes_no_variant(
    deny: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """A policy with no `[bans]` at all: no skip, nothing said."""
    path = deny("[graph]\nall-features = true\n")
    none: list[tuple[str, Path]] = []
    assert ds.variants(str(path), path.parent) == none
    assert capfd.readouterr() == ("", "")


def test_an_entry_naming_no_crate_is_not_a_skip() -> None:
    """A table whose crate is not text, or empty text, is not collected."""
    config: dict[str, object] = {
        "bans": {"skip": [{"crate": 1}, {"reason": "x"}, "", {"crate": "a@1"}]}
    }
    want: list[tuple[str, str]] = [("skip", "a@1")]
    assert ds.entries(config) == want


THRICE = """\
[bans]
skip = [
  { crate = "a@1", reason = "first" },
  { crate = "a@1", reason = "second" },
  { crate = "a@1", reason = "third" },
]
"""


def test_one_crate_skipped_three_times_is_three_variants(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str], Path]
) -> None:
    """The nth variant drops the nth entry and keeps the other two."""
    got = variants(deny(THRICE))
    assert capfd.readouterr() == ("", "")
    reasons = [
        (
            spec,
            [
                decoded.as_object(entry, "skip")["reason"]
                for entry in decoded.as_array(bans["skip"], "skip")
            ],
        )
        for spec, bans in got
    ]
    want: list[tuple[str, list[object]]] = [
        ("a@1", ["second", "third"]),
        ("a@1", ["first", "third"]),
        ("a@1", ["first", "second"]),
    ]
    assert reasons == want


DENIED_FIRST = """\
[bans]
deny = [
  { crate = "a@1" },
]
skip = [
  { crate = "a@1", reason = "lag" },
]
"""


def test_the_same_spec_denied_before_its_skip_is_kept(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str], Path]
) -> None:
    """A `deny` entry above the skip, spelled alike, is not a skip line."""
    [(spec, bans)] = variants(deny(DENIED_FIRST))
    assert capfd.readouterr() == ("", "")
    assert spec == "a@1"
    none: list[object] = []
    assert bans["skip"] == none
    denied: list[str] = ["a@1"]
    assert crates(bans, "deny") == denied


def test_a_closed_skip_array_takes_no_later_line() -> None:
    """After `skip` closes, the same spec in `deny` is not a second skip."""
    lines = [
        "[bans]\n",
        "skip = [\n",
        '  { crate = "a@1", reason = "lag" },\n',
        "]\n",
        "deny = [\n",
        '  { crate = "a@1" },\n',
        "]\n",
    ]
    assert ds.variant_without(lines, "skip", "a@1", 1) is None


def test_a_policy_that_cannot_be_read_is_named(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """No file at the path: a finding naming it, never a traceback."""
    path = tmp_path / "deny.toml"
    written = ds.variants(str(path), tmp_path)
    assert (written, capfd.readouterr()) == (
        None,
        ("", f"lint:deny: {path}: cannot be read: No such file or directory\n"),
    )


def test_a_policy_that_is_not_utf8_is_named(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A byte that is not UTF-8: decoded's refusal, never a traceback."""
    path = tmp_path / "deny.toml"
    path.write_bytes(b"[bans]\n# \xff\n")
    written = ds.variants(str(path), tmp_path)
    assert (written, capfd.readouterr()) == (
        None,
        ("", f"lint:deny: {path}: not UTF-8: byte 9 cannot be decoded\n"),
    )
