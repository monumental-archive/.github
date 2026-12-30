"""Tests for belt/release/notices.py, which fills a release's stage (#3446).

Each row stands in a repository of its own, its files tracked, and calls
the helper in process, with a stand-in for a language's half: this file
is about what every class shares. Rust's half is test_notices_rust.py's.
"""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, tree
from belt.release import notices
from tests.support import trees
from tests.unit.release import texts

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

TARGET = "x86_64-unknown-linux-musl"
SHIPMENT = notices.Shipment(["tool"], TARGET)
TEXTS = {
    "LICENSES/0BSD.txt": "zero clause\n",
    "LICENSES/deep/MIT.txt": "mit \r\n",
    "README.md": "not a licence\n",
}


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


def half(_shipment: notices.Shipment, directory: Path) -> None:
    """Stand a language's half in: it writes one text."""
    notices.write(b"theirs\n", directory / "tool.txt")


FILLED = {
    "LICENSES/0BSD.txt": (b"zero clause\n", 0o644),
    "LICENSES/deep/MIT.txt": (b"mit \r\n", 0o644),
    "THIRD-PARTY-LICENSES/tool.txt": (b"theirs\n", 0o644),
}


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
    notices.fill(half, SHIPMENT, stage)
    assert texts.held(stage) == FILLED | {"tool": (b"program\n", 0o755)}


def test_two_fills_of_one_stage_give_identical_bytes(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """The rebuild's stage is the build's, and a second fill changes nothing."""
    repo(TEXTS)
    first, second = tmp_path / "first", tmp_path / "second"
    notices.fill(half, SHIPMENT, first)
    notices.fill(half, SHIPMENT, second)
    notices.fill(half, SHIPMENT, second)
    assert texts.held(first) == texts.held(second) == FILLED


def test_a_repository_with_no_licence_text_is_refused(
    repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
) -> None:
    """Before the language's half runs, and nothing is staged."""
    repo({"README.md": "none\n"})
    with pytest.raises(findings.RefusedError) as refused:
        notices.fill(half, SHIPMENT, tmp_path / "stage")
    assert (str(refused.value), refused.value.annotate) == (
        "no tracked LICENSES/ — an artifact carries its repository's licence texts",
        True,
    )
    assert not (tmp_path / "stage").exists()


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


def test_what_packages_owe_is_refused_together(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """A package with no text, and a licence with none, in one run."""
    repo({})
    package = notices.Package("a", "1.0.0", texts.unpacked(tmp_path / "a", "README"))
    group = pytest.RaisesGroup(findings.RefusedError)
    words = "^licence texts owed for packages$"
    with pytest.RaisesGroup(group, group, match=words) as every:
        notices.owe([package], {"MIT", "LicenseRef-Planted"}, tmp_path / "out")
    at = "THIRD-PARTY-LICENSES/a@1.0.0/"
    lacking = "ships no licence file, and this repository tracks none for it"
    text = "LicenseRef-Planted: mise/licence-texts/LicenseRef-Planted.txt"
    assert [str(refused) for refused in launcher.leaves(every.value)] == [
        f"a@1.0.0 {lacking} at {at}",
        f"the canon holds no text for {text}",
    ]


def test_a_package_s_own_files_are_carried_whole(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """By how a name begins, in any case, at any depth, each at its own path.

    Every file under a directory of such a name is one, whatever its own.
    """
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
        "c_src/x/LICENSE",
        "c_src/y/LICENSE",
        "Licenses/deep/MIT.txt",
        "tests/fixture/COPYRIGHT",
        "src/licenses.rs",
    )
    others = ("README.md", "MY-LICENSE", "src/lib.rs")
    source = texts.unpacked(tmp_path / "a", *own, *others)
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source)], out)
    assert texts.names(out) == {f"a@1.0.0/{name}": f"{name}\n" for name in own}


CODE = (".rs", ".go", ".c", ".h", ".cc", ".cpp", ".py", ".js", ".ts", ".sh", ".RS")


@pytest.mark.parametrize(
    "only",
    [
        *(f"licenses{suffix}" for suffix in CODE),
        "c_src/x/LICENSE",
        "src/licenses/MIT.txt",
    ],
)
def test_a_package_with_no_text_of_its_own_takes_the_tracked_files(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path, only: str
) -> None:
    """Code is no licence, and one deeper down is for the code beside it.

    Either is carried beside the tracked files all the same.
    """
    repo({"THIRD-PARTY-LICENSES/a@1.0.0/COPYING": "tracked\n"})
    source = texts.unpacked(tmp_path / "a", only)
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source)], out)
    assert texts.names(out) == {
        "a@1.0.0/COPYING": "tracked\n",
        f"a@1.0.0/{only}": f"{only}\n",
    }


@pytest.mark.parametrize(
    ("only", "licence_file"),
    [
        ("LICENSE", None),
        ("Licenses/deep/MIT.txt", None),
        ("docs/terms.txt", Path("docs/terms.txt")),
    ],
)
def test_a_package_with_a_text_of_its_own_takes_no_tracked_file(
    repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    only: str,
    licence_file: Path | None,
) -> None:
    """At its root, under a directory of such a name there, or by its manifest."""
    repo({"THIRD-PARTY-LICENSES/a@1.0.0/COPYING": "not taken\n"})
    source = texts.unpacked(tmp_path / "a", only)
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source, licence_file)], out)
    assert texts.names(out) == {f"a@1.0.0/{only}": f"{only}\n"}


@pytest.mark.parametrize("beside", [(), ("NOTICE",)])
def test_the_file_a_manifest_names_is_carried(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path, beside: tuple[str, ...]
) -> None:
    """Whatever it is called and wherever it is, beside the others."""
    repo({})
    source = texts.unpacked(tmp_path / "a", "docs/terms.txt", *beside)
    out = tmp_path / "out"
    notices.carry([notices.Package("a", "1.0.0", source, Path("docs/terms.txt"))], out)
    assert texts.names(out) == {
        f"a@1.0.0/{name}": f"{name}\n" for name in ("docs/terms.txt", *beside)
    }


@pytest.mark.parametrize("outside", ["../LICENSE-X", "docs/../../LICENSE-X", "/"])
def test_a_file_named_outside_the_package_is_carried_at_its_root(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path, outside: str
) -> None:
    """Cargo 1.97.1 gives a workspace's `license-file` to a member as `../<file>`."""
    repo({})
    texts.unpacked(tmp_path / "workspace", "LICENSE-X", "a/docs/README.md")
    named = tmp_path / "workspace/LICENSE-X" if outside == "/" else Path(outside)
    package = notices.Package("a", "1.0.0", tmp_path / "workspace/a", named)
    notices.carry([package], tmp_path / "out")
    assert texts.names(tmp_path / "out") == {"a@1.0.0/LICENSE-X": "LICENSE-X\n"}


def test_two_packages_that_name_one_path_outside_each_keep_their_text(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """`../LICENSE` is another file for each: neither is written over the other."""
    repo({})
    packages = []
    for name in ("a", "b"):
        source = texts.unpacked(tmp_path / name / "crate", "README.md")
        (tmp_path / name / "LICENSE").write_text(f"{name}'s\n")
        packages.append(notices.Package(name, "1.0.0", source, Path("../LICENSE")))
    notices.carry(packages, tmp_path / "out")
    assert texts.names(tmp_path / "out") == {
        "a@1.0.0/LICENSE": "a's\n",
        "b@1.0.0/LICENSE": "b's\n",
    }


def test_two_packages_of_one_name_and_version_each_keep_their_text(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """Told apart by where they are from; and so is what is tracked for each."""
    repo({"THIRD-PARTY-LICENSES/a@1.0.0@three/COPYING": "three's\n"})
    registry = texts.unpacked(tmp_path / "registry", "LICENSE")
    git = texts.unpacked(tmp_path / "git", "docs/README.md")
    (git / "LICENSE").write_text("git's\n")
    bare = texts.unpacked(tmp_path / "bare", "README.md")
    packages = [
        notices.Package("a", "1.0.0", registry),
        notices.Package("a", "1.0.0", git, origin="git%2Bx"),
        notices.Package("a", "1.0.0", bare, origin="three"),
    ]
    notices.carry(packages, tmp_path / "out")
    assert texts.names(tmp_path / "out") == {
        "a@1.0.0/LICENSE": "LICENSE\n",
        "a@1.0.0@git%2Bx/LICENSE": "git's\n",
        "a@1.0.0@three/COPYING": "three's\n",
    }


@pytest.mark.parametrize(
    ("own", "said"),
    [
        (
            "a's own\n",
            (
                "::warning::a@1.0.0 names ../terms.txt as its licence file, and has a"
                " terms.txt of its own: that is carried\n"
            ),
        ),
        ("terms.txt\n", ""),
    ],
)
def test_a_package_s_own_file_stands_over_one_outside_of_its_name(
    repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    own: str,
    said: str,
) -> None:
    """As cargo 1.97.1 packages it: the copy in the root, and a warning."""
    repo({})
    texts.unpacked(tmp_path / "workspace", "terms.txt")
    source = tmp_path / "workspace" / "a"
    source.mkdir()
    (source / "terms.txt").write_text(own)
    package = notices.Package("a", "1.0.0", source, Path("../terms.txt"))
    notices.carry([package], tmp_path / "out")
    assert texts.names(tmp_path / "out") == {"a@1.0.0/terms.txt": own}
    assert capsys.readouterr() == (said, "")


def test_a_package_with_no_file_takes_the_tracked_ones(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """At its own version, the files under it whole; a name may hold a slash."""
    repo({
        "THIRD-PARTY-LICENSES/host/a@1.0.0/LICENSE": "tracked\n",
        "THIRD-PARTY-LICENSES/host/a@1.0.0/more/NOTICE": "notice\n",
        "THIRD-PARTY-LICENSES/host/a@1.0.1/LICENSE": "another version\n",
    })
    source = texts.unpacked(tmp_path / "a", "README.md")
    out = tmp_path / "out"
    notices.carry([notices.Package("host/a", "1.0.0", source)], out)
    assert texts.names(out) == {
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
        "THIRD-PARTY-LICENSES/a@0.9.0/more/NOTICE": "x\n",
        "THIRD-PARTY-LICENSES/ab@1.0.0/LICENSE": "x\n",
    })
    stray = root / "THIRD-PARTY-LICENSES" / "b@2.0.0" / "LICENSE"
    stray.parent.mkdir()
    stray.write_text("untracked\n")
    bare = texts.unpacked(tmp_path / "bare", "README.md")
    packages = [
        notices.Package("a", "1.0.0", bare),
        notices.Package("fine", "1.0.0", texts.unpacked(tmp_path / "fine", "LICENSE")),
        # A manifest that names a file the package does not hold.
        notices.Package("b", "2.0.0", bare, Path("gone.txt")),
        # Its only match is code, by its manifest's own word.
        notices.Package(
            "c",
            "3.0.0",
            texts.unpacked(tmp_path / "c", "licenses.rs"),
            Path("licenses.rs"),
        ),
        # Its only match is another project's.
        notices.Package(
            "d", "4.0.0", texts.unpacked(tmp_path / "d", "c_src/x/LICENSE")
        ),
    ]
    each = [findings.RefusedError] * 4
    with pytest.RaisesGroup(*each, match=r"^packages with no licence text$") as every:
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
        (said.format("c@3.0.0"), (), True),
        (said.format("d@4.0.0"), (), True),
    ]


def named(group: ExceptionGroup[findings.RefusedError]) -> list[str]:
    """Read which file each refusal of a group names.

    Returns:
        Each one's subject, in the order raised.

    """
    return [
        refused.subject
        for refused in group.exceptions
        if isinstance(refused, findings.RefusedError)
    ]


def test_each_text_of_its_own_that_is_no_file_is_refused(tmp_path: Path) -> None:
    """Deleted and not staged, and a submodule; the one there is staged (#3704)."""
    files = {"LICENSES/0BSD.txt": "zero clause\n", "LICENSES/MIT.txt": None}
    unread = r"^licence texts that cannot be read$"
    with (
        trees.standing(files, submodules=["LICENSES/sub"]),
        pytest.RaisesGroup(*[findings.RefusedError] * 2, match=unread) as every,
    ):
        notices.own(tmp_path)
    assert named(every.value) == ["LICENSES/MIT.txt", "LICENSES/sub"]
    assert refusals(every.value) == [
        ("cannot be read: No such file or directory", (), True),
        ("cannot be read: Is a directory", (), True),
    ]
    assert texts.names(tmp_path) == {"LICENSES/0BSD.txt": "zero clause\n"}


def test_each_tracked_file_of_a_package_that_is_no_file_is_refused(
    tmp_path: Path,
) -> None:
    """Beside a package with neither, and every other is carried (#3704)."""
    bare = texts.unpacked(tmp_path / "bare", "README.md")
    packages = [notices.Package(name, "1.0.0", bare) for name in ("a", "b", "c")]
    held = "THIRD-PARTY-LICENSES"
    files = {f"{held}/a@1.0.0/LICENSE": None, f"{held}/a@1.0.0/NOTICE": "x\n"}
    with (
        trees.standing(
            {**files, f"{held}/c@1.0.0/LICENSE": "c\n"},
            submodules=[f"{held}/a@1.0.0/sub"],
        ),
        pytest.RaisesGroup(*[findings.RefusedError] * 3) as every,
    ):
        notices.carry(packages, tmp_path / "out")
    ours = f"{held}/a@1.0.0"
    assert named(every.value) == [f"{ours}/LICENSE", f"{ours}/sub", ""]
    neither = (
        "b@1.0.0 ships no licence file, and this repository tracks none for it"
        f" at {held}/b@1.0.0/"
    )
    assert refusals(every.value) == [
        ("cannot be read: No such file or directory", (), True),
        ("cannot be read: Is a directory", (), True),
        (neither, (), True),
    ]
    assert texts.names(tmp_path / "out") == {
        "a@1.0.0/NOTICE": "x\n",
        "c@1.0.0/LICENSE": "c\n",
    }


@pytest.fixture
def _texts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand the canon's texts in: MIT, and a GPL whose name holds a dot."""
    folder = tmp_path / "licence-texts"
    texts.unpacked(folder, "MIT.txt", "GPL-2.0-only.txt", "README.md")
    monkeypatch.setattr(notices, "TEXTS", folder)


@pytest.mark.usefixtures("_texts")
def test_the_full_text_of_each_licence_is_carried(tmp_path: Path) -> None:
    """Those named, once each; every one the canon holds, for a caller of `held`."""
    notices.full_texts(["MIT", "MIT"], tmp_path / "out")
    assert texts.names(tmp_path / "out") == {"_texts/MIT.txt": "MIT.txt\n"}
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
    root = texts.unpacked(tmp_path / "toolchain", "share/A.html", "PATENTS")
    notices.toolchain([root / "share/A.html", root / "PATENTS"], tmp_path / "out")
    assert texts.names(tmp_path / "out") == {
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
