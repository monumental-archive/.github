"""Table tests for the FROM reader and lint:from-digests (#715, #2191).

`belt dockerfile-bases` rows plant one Dockerfile and assert every line
the command prints: each kind of line it drops (scratch, a stage named
anywhere in the file), the `--platform=` skip, the FROM-line rule, and
both refusals with their messages. `belt from-digests` rows plant a git
tree and assert the skip, the pass, the red naming each unpinned
`file(ref)`, a refusal carried out as its status, and the vendor/
exclusion. Every row calls a command's `main` in this process; a
refusal is ended as the launcher ends it. The rows that run
lint:from-digests' own file are tests/repo/test_dockerfile_bases.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import dockerfile_bases, findings, from_digests, launcher
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:from-digests"
PINNED = "rust:1.97-slim@sha256:" + "a" * 64
BASE = "debian:trixie-slim@sha256:" + "b" * 64
HINT = "  pin as image:tag@sha256:… — Renovate rolls tag and digest together"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


BASES_ROWS = [
    pytest.param("", [], id="no-from-line"),
    pytest.param(f"FROM {PINNED}\n", [PINNED], id="one-base"),
    pytest.param(
        f"FROM {PINNED} AS build\nFROM {BASE}\nCOPY --from=build /a /a\n",
        [PINNED, BASE],
        id="every-base-in-file-order",
    ),
    pytest.param("FROM scratch\n", [], id="scratch-dropped"),
    pytest.param("FROM SCRATCH AS out\n", [], id="scratch-any-case"),
    pytest.param(f"FROM {PINNED} AS build\nFROM build\n", [PINNED], id="stage-dropped"),
    pytest.param(
        f"FROM later\nFROM {PINNED} AS later\n",
        [PINNED],
        id="stage-named-later-dropped",
    ),
    pytest.param(
        f"FROM {PINNED} as one AS two\nFROM two\nFROM one\n",
        [PINNED, "one"],
        id="last-as-names-the-stage",
    ),
    pytest.param(
        f"FROM --platform=$BUILDPLATFORM {PINNED}\n",
        [PINNED],
        id="platform-skipped",
    ),
    pytest.param(f"  \tfrom {PINNED}\n", [PINNED], id="indented-lowercase"),
    pytest.param("FROM\nFROMAGE x\n# FROM x\n", [], id="not-a-from-line"),
    pytest.param(f"FROM {PINNED}\r\n", [PINNED], id="crlf"),
]


@pytest.mark.parametrize(("text", "want"), BASES_ROWS)
def test_bases_prints_each_external_reference(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], text: str, want: list[str]
) -> None:
    """Each external base, one per line, in file order; nothing else."""
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(text)
    status = dockerfile_bases.main([str(dockerfile)])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out.splitlines(), err) == (want, "")


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("FROM --platform=linux/amd64", id="platform-only"),
        pytest.param("FROM \t", id="blanks-only"),
    ],
)
def test_a_from_line_naming_no_image_is_refused(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], line: str
) -> None:
    """A FROM line with no reference refuses, never prints nothing."""
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(f"FROM {PINNED}\n{line}\n")
    status = launcher.ended(lambda: dockerfile_bases.main([str(dockerfile)]))
    out, err = capfd.readouterr()
    assert status == dockerfile_bases.EXIT_REFUSED
    assert (out, err.splitlines()) == (
        "",
        [f"{TASK}: {dockerfile}: a FROM line names no image: {line}"],
    )


def test_an_unreadable_dockerfile_is_refused(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A path that cannot be read refuses, never an empty base list."""
    missing = tmp_path / "Dockerfile"
    status = launcher.ended(lambda: dockerfile_bases.main([str(missing)]))
    out, err = capfd.readouterr()
    assert status == dockerfile_bases.EXIT_REFUSED
    assert (out, err.splitlines()) == (
        "",
        [
            (
                f"{TASK}: {missing} is not readable — a missing Dockerfile is a"
                " refusal, never an empty base list"
            )
        ],
    )


@pytest.mark.parametrize(
    ("text", "said"),
    [
        pytest.param(
            None,
            "{} is not readable — a missing Dockerfile is a refusal,"
            " never an empty base list",
            id="unreadable",
        ),
        pytest.param(
            "FROM \t\n", "{}: a FROM line names no image: FROM \t", id="no-image"
        ),
    ],
)
def test_bases_raises_the_refusal_with_its_words_and_status(
    tmp_path: Path, text: str | None, said: str
) -> None:
    """The reader raises the one refusal: its words, no subject, its 2."""
    dockerfile = tmp_path / "Dockerfile"
    if text is not None:
        dockerfile.write_text(text)
    with pytest.raises(findings.RefusedError) as raised:
        dockerfile_bases.bases(str(dockerfile))
    refused = raised.value
    assert (str(refused), refused.subject, refused.status) == (
        said.format(dockerfile),
        "",
        2,
    )


def test_no_dockerfile_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """No argument: argparse's usage error."""
    with pytest.raises(SystemExit) as raised:
        dockerfile_bases.main([])
    assert raised.value.code == support.USAGE
    _, err = capfd.readouterr()
    assert "the following arguments are required: DOCKERFILE" in err, err


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the description."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        dockerfile_bases.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0].startswith("usage: belt dockerfile-bases "), said[0]
    assert "Print the external base references a Dockerfile names" in said


def test_a_byte_that_is_not_utf8_is_read_past(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A Latin-1 comment does not stop the read: the base is still named."""
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_bytes(b"# Latin-1 \xa9\nFROM " + PINNED.encode() + b"\n")
    status = dockerfile_bases.main([str(dockerfile)])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out, err) == (f"{PINNED}\n", "")


def test_each_reference_is_flushed_as_it_is_printed(
    tmp_path: Path, flushed: Callable[[], support.Flushed]
) -> None:
    """Each line reaches the reader before the next is printed."""
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(f"FROM {PINNED}\nFROM {BASE}\n")
    out = flushed()
    assert dockerfile_bases.main([str(dockerfile)]) == 0
    assert out.at == [f"{PINNED}\n", f"{PINNED}\n{BASE}\n"]


class Tree:
    """A planted git tree the lint reads."""

    def __init__(self, root: Path, track: support.Track) -> None:
        """Hold the tree and its tracker."""
        self.root = root
        self.track = track

    def plant(self, files: dict[str, str]) -> None:
        """Write each file and track the tree."""
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.track(self.root)


@pytest.fixture
def tree(tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch) -> Tree:
    """Stand each row in its own git tree.

    Returns:
        The row's tree.

    """
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    return Tree(tmp_path, track)


SKIPPED = [f"{TASK}: no Dockerfiles tracked, skipped"]


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({"README.md": "x\n"}, id="none"),
        pytest.param({"vendor/x/Dockerfile": "FROM rust:1\n"}, id="vendor-only"),
    ],
)
def test_no_dockerfile_tracked_skips(
    tree: Tree, capfd: pytest.CaptureFixture[str], files: dict[str, str]
) -> None:
    """No Dockerfile outside vendor/: a skip."""
    tree.plant(files)
    status = launcher.ended(lambda: from_digests.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out.splitlines(), err) == (SKIPPED, "")


def test_every_base_pinned_passes(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every naming the lint reads, each pinned or exempt: ok."""
    tree.plant({
        "Dockerfile": f"FROM {PINNED} AS build\nFROM build\n",
        "docker/Dockerfile": "FROM scratch\n",
        "docker/app.Dockerfile": f"FROM --platform=$P {BASE}\n",
        "Dockerfile.dev": f"FROM {BASE}\n",
        "vendor/y/Dockerfile": "FROM rust:1\n",
    })
    status = launcher.ended(lambda: from_digests.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out.splitlines(), err) == ([f"{TASK}: ok"], "")


def test_an_unpinned_base_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """Each unpinned base is named as file(ref), in one finding."""
    tree.plant({
        "Dockerfile": f"FROM rust:1.97-slim AS build\nFROM {BASE}\n",
        "docker/app.Dockerfile": "FROM debian:trixie\nFROM build\n",
    })
    status = launcher.ended(lambda: from_digests.main([]))
    out, err = capfd.readouterr()
    assert status == from_digests.EXIT_RED
    assert (out, err.splitlines()) == (
        "",
        [
            (
                f"{TASK}: FROM without a digest pin: Dockerfile(rust:1.97-slim)"
                " docker/app.Dockerfile(debian:trixie)"
                " docker/app.Dockerfile(build)"
            ),
            HINT,
        ],
    )


def test_an_unpinned_base_raises_the_refusal(tree: Tree) -> None:
    """The lint raises the one refusal: its words, its hint, EXIT_RED."""
    tree.plant({"Dockerfile": "FROM rust:1\n"})
    with pytest.raises(findings.RefusedError) as raised:
        from_digests.main([])
    refused = raised.value
    assert (str(refused), refused.detail, refused.subject, refused.status) == (
        "FROM without a digest pin: Dockerfile(rust:1)",
        (HINT.strip(),),
        "",
        1,
    )


def test_a_nested_dockerfile_variant_is_read(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`sub/Dockerfile.x` is a Dockerfile, as lint:hadolint reads it (#2295).

    The lint once spelled its own list without `*/Dockerfile.*`, so an
    unpinned base there was green.
    """
    tree.plant({"sub/Dockerfile.x": "FROM debian:trixie\n"})
    status = launcher.ended(lambda: from_digests.main([]))
    out, err = capfd.readouterr()
    assert status == from_digests.EXIT_RED
    assert (out, err.splitlines()) == (
        "",
        [
            f"{TASK}: FROM without a digest pin: sub/Dockerfile.x(debian:trixie)",
            HINT,
        ],
    )


def test_a_refused_dockerfile_is_the_status(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A FROM naming no image ends the lint with the refusal's status."""
    tree.plant({"Dockerfile": "FROM --platform=linux/amd64\n"})
    status = launcher.ended(lambda: from_digests.main([]))
    out, err = capfd.readouterr()
    assert status == dockerfile_bases.EXIT_REFUSED
    assert (out, err.splitlines()) == (
        "",
        [
            (
                f"{TASK}: Dockerfile: a FROM line names no image:"
                " FROM --platform=linux/amd64"
            )
        ],
    )


def test_from_digests_takes_no_argument(capfd: pytest.CaptureFixture[str]) -> None:
    """An argument: argparse's usage error."""
    with pytest.raises(SystemExit) as raised:
        from_digests.main(["Dockerfile"])
    assert raised.value.code == support.USAGE
    _, err = capfd.readouterr()
    assert "unrecognized arguments: Dockerfile" in err, err


def test_from_digests_help_says_what_it_holds(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the description."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        from_digests.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0] == "usage: belt from-digests [-h]"
    assert "Every FROM in a tracked Dockerfile is digest-pinned" in said, said


@pytest.mark.parametrize(
    ("files", "line"),
    [
        pytest.param({"README.md": "x\n"}, SKIPPED[0], id="skipped"),
        pytest.param({"Dockerfile": f"FROM {PINNED}\n"}, f"{TASK}: ok", id="ok"),
    ],
)
def test_from_digests_flushes_its_one_line(
    tree: Tree,
    flushed: Callable[[], support.Flushed],
    files: dict[str, str],
    line: str,
) -> None:
    """The skip and the pass are each flushed as printed."""
    tree.plant(files)
    out = flushed()
    assert from_digests.main([]) == 0
    assert out.at[-1:] == [f"{line}\n"]
