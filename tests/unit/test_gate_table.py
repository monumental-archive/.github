"""Table tests for the reader of the gate's platforms (#3381, #2932).

The planted table read whole, a repository's `shards.toml` read against
it, each refusal by its words, and the runners of a job that runs on each
Linux platform the file names (#3910).
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, gate_table, launcher

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

# Planted labels, never the delivered table's (#2940).
IMAGES = """
[shards.images]
linux-x64 = "an-x64-image"
linux-arm64 = "an-arm-image"
"""


def test_the_images_read_in_the_tables_order(tmp_path: Path) -> None:
    """Each platform and its label, as written."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(IMAGES)
    assert [*gate_table.images(path).items()] == [
        ("linux-x64", "an-x64-image"),
        ("linux-arm64", "an-arm-image"),
    ]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("shards = 1\n", "shards is not an object"),
        ("[shards]\nlint = 2\n", "shards.images is not an object"),
        (
            IMAGES.replace('"an-arm-image"', "26"),
            "shards.images.linux-arm64 is not a string",
        ),
        (
            IMAGES.replace("an-arm-image", ""),
            "shards.images.linux-arm64 names no image",
        ),
    ],
    ids=["shards", "no images", "a label that is no string", "no image"],
)
def test_each_wrong_shape_is_refused_by_name(
    text: str, error: str, tmp_path: Path
) -> None:
    """The refusal names the table, or the platform."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(text)
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_table.images(path)
    assert str(caught.value) == error


def test_a_file_that_does_not_decode_carries_its_path(tmp_path: Path) -> None:
    """The refusal's subject is the file (#3116)."""
    path = tmp_path / "gate-shards.toml"
    path.write_text("[shards")
    with pytest.raises(decoded.UndecodableError) as caught:
        gate_table.images(path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expected ']' at the end of a table declaration (at end of document)",
    )


X64, ARM = "linux-x64", "linux-arm64"
HELD = {X64: "an-x64-image", ARM: "an-arm-image"}


def test_the_default_platforms_are_the_tables(tmp_path: Path) -> None:
    """In the table's order, as written."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(f'[shards]\nplatforms = ["{ARM}", "{X64}"]\n')
    assert gate_table.platforms(path) == [ARM, X64]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("shards = 1\n", "shards is not an object"),
        ("[shards]\n", "shards.platforms is not a list"),
        ("[shards]\nplatforms = [1]\n", "shards.platforms is not a string"),
    ],
)
def test_default_platforms_off_their_type_are_named(
    text: str, error: str, tmp_path: Path
) -> None:
    """The refusal names the field."""
    path = tmp_path / "gate-shards.toml"
    path.write_text(text)
    with pytest.raises(decoded.UndecodableError) as caught:
        gate_table.platforms(path)
    assert str(caught.value) == error


@pytest.mark.parametrize("text", ["", f'platforms = ["{ARM}", "{X64}"]\n'])
def test_the_file_s_platforms_are_read_as_written(text: str, tmp_path: Path) -> None:
    """None where it names none."""
    (tmp_path / gate_table.FILE).write_text(text)
    want = [ARM, X64] if text else []
    assert gate_table.read_platforms([gate_table.FILE], tmp_path, HELD) == want


def test_a_file_that_is_not_tracked_is_not_read(tmp_path: Path) -> None:
    """It names no platform, whatever it holds."""
    (tmp_path / gate_table.FILE).write_text("platforms = [")
    assert gate_table.read_platforms(["mise.toml"], tmp_path, HELD) == []


def refused(text: str, tree: Path) -> tuple[str, list[tuple[str, str]]]:
    """Read a file that must be refused.

    Returns:
        The group's words, empty for a refusal alone, and each refusal's
        subject and words.

    """
    (tree / gate_table.FILE).write_text(text)
    try:
        gate_table.read_platforms([gate_table.FILE], tree, HELD)
    except findings.RefusedError as alone:
        return "", [(alone.subject, str(alone))]
    except ExceptionGroup as group:
        said = [
            (each.subject, str(each))
            for each in launcher.leaves(group)
            if isinstance(each, findings.RefusedError)
        ]
        return group.message, said
    pytest.fail("the file was not refused")


@pytest.mark.parametrize(
    ("value", "said"),
    [
        ("[]", ["platforms = [] is not a list of platforms"]),
        (f'"{ARM}"', [f"platforms = '{ARM}' is not a list of platforms"]),
        ("[1]", ["platforms = [1] is not a list of platforms"]),
        (
            '["macos-x64", "an-arm-image"]',
            [
                f"platforms: macos-x64: not a platform the gate has ({X64}, {ARM})",
                f"platforms: an-arm-image: not a platform the gate has ({X64}, {ARM})",
            ],
        ),
        (f'["{ARM}", "{ARM}"]', [f"platforms: {ARM}: named 2 times"]),
    ],
    ids=["empty", "a string", "a number", "unknown", "twice"],
)
def test_platforms_that_are_none(value: str, said: list[str], tmp_path: Path) -> None:
    """A list that is no set of the gate's platforms: each defect, by name."""
    assert refused(f"platforms = {value}\n", tmp_path) == (
        "shards.toml holds defects",
        [("", f"shards.toml: {line}") for line in said],
    )


def test_each_other_key_is_refused_beside_the_platforms_defects(
    tmp_path: Path,
) -> None:
    """A count has one home, and the file is not it (#3245)."""
    text = 'lint = 4\nplatforms = ["macos-x64"]\n[test]\n"test:py" = 2\n'
    key = (
        "not a key the file holds (platforms); a shard count is the Actions"
        " variable GATE_SHARDS's"
    )
    unknown = f"macos-x64: not a platform the gate has ({X64}, {ARM})"
    assert refused(text, tmp_path) == (
        "shards.toml holds defects",
        [
            ("", f"shards.toml: lint: {key}"),
            ("", f"shards.toml: test: {key}"),
            ("", f"shards.toml: platforms: {unknown}"),
        ],
    )


def test_a_repository_s_file_that_does_not_decode_is_refused_on_it(
    tmp_path: Path,
) -> None:
    """Its reason, on the name the repository knows it by."""
    said = "Invalid value (at end of document)"
    assert refused("platforms = [", tmp_path) == ("", [("shards.toml", said)])


def test_a_tracked_file_that_is_gone_is_refused(tmp_path: Path) -> None:
    """One git tracks and the tree lost is red, never the defaults."""
    with pytest.raises(findings.RefusedError) as caught:
        gate_table.read_platforms([gate_table.FILE], tmp_path, HELD)
    assert (caught.value.subject, str(caught.value)) == (
        "shards.toml",
        f"[Errno 2] No such file or directory: '{tmp_path / gate_table.FILE}'",
    )


@pytest.mark.parametrize(
    ("named", "want"),
    [
        pytest.param(None, [(X64, "")], id="no file"),
        pytest.param([X64], [(X64, "")], id="the default alone"),
        pytest.param([ARM], [(ARM, "")], id="another alone"),
        pytest.param(["macos-arm64"], [(X64, "")], id="no Linux one"),
        pytest.param(
            ["windows-x64", ARM, "macos-arm64"], [(ARM, "")], id="one Linux one"
        ),
        pytest.param([ARM, X64], [(ARM, f" ({ARM})"), (X64, f" ({X64})")], id="two"),
    ],
)
def test_each_linux_platform_named_has_a_runner(
    named: list[str] | None,
    want: list[tuple[str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
) -> None:
    """On the table's image, in the file's order, named where there are several."""
    if named is not None:
        (tmp_path / gate_table.FILE).write_text(f"platforms = {named}\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    held = gate_table.images()
    assert gate_table.linux_runners() == [
        gate_table.Runner(held[platform], where) for platform, where in want
    ]
