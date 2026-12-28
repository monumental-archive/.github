"""Tests for belt/release/notices.py, which fills a release's stage (#3446).

Each row stands in a repository of its own, its files tracked, and calls
the helper in process. A language's half is a stand-in here, which keeps
what it was handed: this file is about what every class shares.
"""

import stat
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, tree
from belt.release import notices

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TARGET = "x86_64-unknown-linux-musl"
SHIPMENT = notices.Shipment(["tool"], TARGET)
TEXTS = {
    "LICENSES/0BSD.txt": "zero clause\n",
    "LICENSES/deep/MIT.txt": "mit \r\n",
    "README.md": "not a licence\n",
}
# The status a stand-in tool fails with.
TOOL_FAILED = 3


@pytest.fixture
def repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> Callable[[dict[str, str]], Path]:
    """Stand each row in a repository of its own, its files tracked.

    Returns:
        A function that writes and tracks the files, steps in and gives
        the root.

    """

    def planted(files: dict[str, str]) -> Path:
        root = tmp_path / "repo"
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        root.mkdir(exist_ok=True)
        track(root)
        monkeypatch.chdir(root)
        return root

    return planted


@pytest.fixture
def handed(monkeypatch: pytest.MonkeyPatch) -> list[notices.Shipment]:
    """Stand a language in, which writes one text and keeps what it is handed.

    Returns:
        Each shipment the half was handed, in order.

    """
    kept: list[notices.Shipment] = []

    def half(shipment: notices.Shipment, directory: Path) -> None:
        kept.append(shipment)
        notices.write(b"theirs\n", directory / "tool.txt")

    monkeypatch.setattr(notices, "WRITERS", {"standin": half})
    return kept


def held(stage: Path) -> dict[str, tuple[bytes, int]]:
    """Read every file of a stage.

    Returns:
        Each path to its bytes and its mode bits.

    """
    return {
        str(p.relative_to(stage)): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
        for p in stage.rglob("*")
        if p.is_file()
    }


FILLED = {
    "LICENSES/0BSD.txt": (b"zero clause\n", 0o644),
    "LICENSES/deep/MIT.txt": (b"mit \r\n", 0o644),
    "THIRD-PARTY-LICENSES/tool.txt": (b"theirs\n", 0o644),
}


@pytest.mark.usefixtures("handed")
def test_a_stage_holds_both_directories_beside_the_program(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """The tracked texts whole, byte for byte, and nothing untracked."""
    root = repo(TEXTS)
    (root / "LICENSES" / "stray.txt").write_text("untracked\n")
    (root / "LICENSES" / "0BSD.txt").chmod(0o600)
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "tool").write_text("program\n")
    (stage / "tool").chmod(0o755)
    notices.fill("standin", SHIPMENT, stage)
    assert held(stage) == FILLED | {"tool": (b"program\n", 0o755)}


@pytest.mark.usefixtures("handed")
def test_two_fills_of_one_stage_give_identical_bytes(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """The rebuild's stage is the build's, and a second fill changes nothing."""
    repo(TEXTS)
    first, second = tmp_path / "first", tmp_path / "second"
    notices.fill("standin", SHIPMENT, first)
    notices.fill("standin", SHIPMENT, second)
    notices.fill("standin", SHIPMENT, second)
    assert held(first) == held(second) == FILLED


def test_a_repository_with_no_licence_text_is_refused(
    repo: Callable[[dict[str, str]], Path],
    handed: list[notices.Shipment],
    tmp_path: Path,
) -> None:
    """Before the language's half runs, and nothing is staged."""
    repo({"README.md": "none\n"})
    with pytest.raises(findings.RefusedError) as refused:
        notices.fill("standin", SHIPMENT, tmp_path / "stage")
    assert (str(refused.value), refused.value.annotate) == (
        "no tracked LICENSES/ — an artifact carries its repository's licence texts",
        True,
    )
    assert handed == []
    assert not (tmp_path / "stage").exists()


@pytest.mark.parametrize(
    ("argv", "shipment"),
    [
        (["tool"], notices.Shipment(["tool"], TARGET)),
        (
            ["--features", "pg18,extra", "tool", "other"],
            notices.Shipment(["tool", "other"], TARGET, "pg18,extra"),
        ),
    ],
)
def test_the_command_hands_the_shipment_on(
    repo: Callable[[dict[str, str]], Path],
    handed: list[notices.Shipment],
    tmp_path: Path,
    argv: list[str],
    shipment: notices.Shipment,
) -> None:
    """Every package named, for the target, into the stage named."""
    repo(TEXTS)
    stage = tmp_path / "stage"
    given = ["standin", "--target", TARGET, "--stage", str(stage), *argv]
    assert launcher.ended(lambda: notices.main(given)) == 0
    assert handed == [shipment]
    assert held(stage) == FILLED


@pytest.mark.parametrize("missing", ["--target", "--stage"])
@pytest.mark.usefixtures("handed")
def test_a_target_and_a_stage_are_the_caller_s(
    missing: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Neither has a default."""
    flags = {"--target": TARGET, "--stage": "stage"}
    del flags[missing]
    argv = [word for flag in flags.items() for word in flag]
    with pytest.raises(SystemExit):
        notices.main(["standin", *argv, "tool"])
    said = capsys.readouterr().err
    assert said.endswith(f"error: the following arguments are required: {missing}\n")


def test_a_tool_that_fails_ends_the_command_with_its_status(
    repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tool has said why on stderr, so no finding is added."""
    repo(TEXTS)

    def half(_shipment: notices.Shipment, _directory: Path) -> None:
        raise subprocess.CalledProcessError(TOOL_FAILED, "a-tool")

    monkeypatch.setattr(notices, "WRITERS", {"standin": half})
    argv = ["standin", "--target", TARGET, "--stage", "stage", "tool"]
    assert launcher.ended(lambda: notices.main(argv)) == TOOL_FAILED


def unpacked(root: Path, *files: str) -> Path:
    """Unpack a package's source, each file holding its own name.

    Returns:
        The source's root.

    """
    root.mkdir(parents=True)
    for name in files:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(f"{name}\n")
    return root


def names(directory: Path) -> dict[str, str]:
    """Read every file under a directory.

    Returns:
        Each path to its text.

    """
    return {path: text.decode() for path, (text, _) in held(directory).items()}


def refusals(
    group: ExceptionGroup[findings.RefusedError],
) -> list[tuple[str, tuple[str, ...], bool]]:
    """Read what each refusal of a group says.

    Returns:
        Each one's message, detail and annotation, in the order raised.

    """
    said: list[tuple[str, tuple[str, ...], bool]] = []
    for refused in group.exceptions:
        assert isinstance(refused, findings.RefusedError)
        said.append((str(refused), refused.detail, refused.annotate))
    return said


def test_a_package_s_own_files_are_carried_whole(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """By how a name begins, in any case, at the root of the source alone."""
    repo({"THIRD-PARTY-LICENSES/a@1.0.0/LICENSE": "not taken\n"})
    own = (
        "COPYING",
        "Copyright.txt",
        "LICENCE",
        "LICENSE-MIT",
        "NOTICE.txt",
        "PATENTS",
        "UNLICENSE",
        "license-apache",
    )
    others = ("README.md", "MY-LICENSE", "src/LICENSE", "LICENSES/MIT.txt")
    source = unpacked(tmp_path / "a", *own, *others)
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source)], out)
    assert names(out) == {f"a@1.0.0/{name}": f"{name}\n" for name in own}


@pytest.mark.parametrize("beside", [(), ("NOTICE",)])
def test_the_file_a_manifest_names_is_carried(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path, beside: tuple[str, ...]
) -> None:
    """Whatever it is called and wherever it is, beside the others."""
    repo({})
    source = unpacked(tmp_path / "a", "docs/terms.txt", *beside)
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source, "docs/terms.txt")], out)
    assert names(out) == {
        f"a@1.0.0/{name}": f"{name}\n" for name in ("docs/terms.txt", *beside)
    }


def test_a_package_with_no_file_takes_the_tracked_ones(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """At its own version, the files under it whole; a name may hold a slash."""
    repo({
        "THIRD-PARTY-LICENSES/host/a@1.0.0/LICENSE": "tracked\n",
        "THIRD-PARTY-LICENSES/host/a@1.0.0/more/NOTICE": "notice\n",
        "THIRD-PARTY-LICENSES/host/a@1.0.1/LICENSE": "another version\n",
    })
    source = unpacked(tmp_path / "a", "README.md")
    out = tmp_path / "out"
    notices.carry([notices.Package("host/a", "1.0.0", source)], out)
    assert names(out) == {
        "host/a@1.0.0/LICENSE": "tracked\n",
        "host/a@1.0.0/more/NOTICE": "notice\n",
    }


def test_each_package_with_neither_is_refused(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """Every one by name and version, with what is tracked at another."""
    root = repo({
        "THIRD-PARTY-LICENSES/a@1.0.1/LICENSE": "x\n",
        "THIRD-PARTY-LICENSES/a@0.9.0/LICENSE": "x\n",
        "THIRD-PARTY-LICENSES/a@0.9.0/NOTICE": "x\n",
        "THIRD-PARTY-LICENSES/ab@1.0.0/LICENSE": "x\n",
    })
    stray = root / "THIRD-PARTY-LICENSES" / "b@2.0.0" / "LICENSE"
    stray.parent.mkdir()
    stray.write_text("untracked\n")
    bare = unpacked(tmp_path / "bare", "README.md")
    packages = [
        notices.Package("a", "1.0.0", bare),
        notices.Package("fine", "1.0.0", unpacked(tmp_path / "fine", "LICENSE")),
        # A manifest that names a file the package does not hold.
        notices.Package("b", "2.0.0", bare, "gone.txt"),
    ]
    two = (findings.RefusedError, findings.RefusedError)
    with pytest.RaisesGroup(*two, match=r"^packages with no licence text$") as every:
        notices.carry(packages, tmp_path / "out")
    said = (
        "{0} ships no licence file, and this repository tracks none for it"
        " at THIRD-PARTY-LICENSES/{0}/"
    )
    assert refusals(every.value) == [
        (
            said.format("a@1.0.0"),
            ("tracked at another version: 0.9.0", "tracked at another version: 1.0.1"),
            True,
        ),
        (said.format("b@2.0.0"), (), True),
    ]


@pytest.fixture
def _texts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand the canon's texts in: MIT, and a GPL whose name holds a dot."""
    folder = tmp_path / "licence-texts"
    unpacked(folder, "MIT.txt", "GPL-2.0-only.txt", "README.md")
    monkeypatch.setattr(notices, "TEXTS", folder)


@pytest.mark.usefixtures("_texts")
def test_the_full_text_of_each_licence_is_carried(tmp_path: Path) -> None:
    """Those named, once each; every one the canon holds, for a caller of `held`."""
    notices.full_texts(["MIT", "MIT"], tmp_path / "out")
    assert names(tmp_path / "out") == {"_texts/MIT.txt": "MIT.txt\n"}
    assert notices.held() == ["GPL-2.0-only", "MIT"]


@pytest.mark.usefixtures("_texts")
def test_each_licence_with_no_text_is_refused(tmp_path: Path) -> None:
    """By its identifier, and nothing is written."""
    two = (findings.RefusedError, findings.RefusedError)
    with pytest.RaisesGroup(*two, match=r"^licences with no text$") as every:
        notices.full_texts(["Zlib", "MIT", "ISC"], tmp_path / "out")
    said = "the canon holds no text for {0}: mise/licence-texts/{0}.txt"
    assert refusals(every.value) == [
        (said.format("ISC"), (), True),
        (said.format("Zlib"), (), True),
    ]
    assert not (tmp_path / "out").exists()


def test_the_canon_s_own_texts_are_read() -> None:
    """From the belt's directory, where every class finds them."""
    assert notices.TEXTS == tree.MISE / "licence-texts"


def test_the_toolchain_s_notices_are_carried(tmp_path: Path) -> None:
    """Under one name in every class, whatever the toolchain's own layout."""
    root = unpacked(tmp_path / "toolchain", "share/A.html", "PATENTS")
    notices.toolchain([root / "share/A.html", root / "PATENTS"], tmp_path / "out")
    assert names(tmp_path / "out") == {
        "_toolchain/A.html": "share/A.html\n",
        "_toolchain/PATENTS": "PATENTS\n",
    }


def test_a_toolchain_with_no_notices_is_refused(tmp_path: Path) -> None:
    """By the file it lacks."""
    gone = tmp_path / "A.html"
    with pytest.raises(findings.RefusedError) as refused:
        notices.toolchain([gone], tmp_path / "out")
    assert (str(refused.value), refused.value.annotate) == (
        f"the toolchain ships no {gone}, its standard library's notices",
        True,
    )
