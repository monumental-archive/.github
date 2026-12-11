"""Rows for the one derivation of the tree's Rust workspaces (#2004).

`belt/rust_workspaces.py` resolves every tracked manifest outside
`vendor/` to its workspace root with `cargo locate-project`, and
`resolved()` hands the list to each helper that loops over it. Each row
plants a tree with two roots, `Cargo.toml` and `fuzz/Cargo.toml` (its
own workspace, as cargo-fuzz crates are in edtf, iiif-server and
release-lab), a member of the first, and a vendored crate. cargo is a
stub that records every manifest it is asked about and answers by path
through a symlink to the tree, so a root is compared physically. A
refusing row asserts its message, not only its status (#650): every
manifest that cannot be placed is one `findings.RefusedError`, raised
together as one `ExceptionGroup` once every manifest is asked (#2706).
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, rust_workspaces, tracked

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests import support

# The planted tree: a root workspace with one member, a fuzz crate that
# is its own workspace, and a vendored crate nobody may ask about.
FILES = {
    "Cargo.toml": "[workspace]\nmembers = ['crates/a']\n",
    "crates/a/Cargo.toml": "[package]\nname = 'a'\n",
    "fuzz/Cargo.toml": "[package]\nname = 'a-fuzz'\n\n[workspace]\n",
    "vendor/up/Cargo.toml": "[package]\nname = 'up'\n",
}

# `cargo locate-project --workspace --manifest-path M --message-format
# plain`: the fuzz crate is its own root, everything else is the top's.
# Paths are spelled through STUB_TOP, a symlink to the tree.
CARGO = """\
#!/usr/bin/env bash
want="locate-project --workspace --manifest-path --message-format plain 6"
[[ "$1 $2 $3 $5 $6 $#" == "$want" ]] || exit 1
printf '%s\\n' "$4" >> "${STUB_LOG}"
case "${STUB_MODE:-}:$4" in
  fail:fuzz/Cargo.toml)
    echo "error: planted: failed to parse manifest at $4" >&2
    exit 101
    ;;
  outside:fuzz/Cargo.toml) echo "${STUB_OUTSIDE}/Cargo.toml" ;;
  *:fuzz/Cargo.toml) echo "${STUB_TOP}/fuzz/Cargo.toml" ;;
  *) echo "${STUB_TOP}/Cargo.toml" ;;
esac
"""

OUTSIDE_MESSAGE = (
    "lint:rust: fuzz/Cargo.toml belongs to a workspace outside this tree: {root}\n"
    "  give it its own [workspace] table, or make it a member of a tracked"
    " workspace\n"
)

FAILED_MESSAGE = (
    "lint:rust: cargo locate-project failed for fuzz/Cargo.toml\n"
    "  error: planted: failed to parse manifest at fuzz/Cargo.toml\n"
)


class Planted:
    """A planted two-root tree, the cargo stub, and their environment."""

    def __init__(self, base: Path, mode: str = "", *, env: support.Env) -> None:
        """Plant the tree under `base`, a directory of the row's own."""
        self.make_env = env
        base.mkdir(parents=True, exist_ok=True)
        self.base = base
        self.tree = self.base / "repo"
        self.log = self.base / "asked.log"
        self.outside = (self.base / "elsewhere").resolve()
        bindir = self.base / "bin"
        bindir.mkdir()
        self.cargo = bindir / "cargo"
        self.cargo.write_text(CARGO)
        self.cargo.chmod(0o755)
        (self.base / "link").symlink_to(self.tree)
        for name, text in FILES.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        self.env = self.make_env(
            self.base / "home",
            MISE_TASK_NAME="lint:rust",
            ORG_FINDINGS="",
            STUB_LOG=str(self.log),
            STUB_MODE=mode,
            STUB_OUTSIDE=str(self.outside),
            STUB_TOP=str(self.base / "link"),
        )
        subprocess.run(["git", "init", "-q"], cwd=self.tree, env=self.env, check=True)
        subprocess.run(
            ["git", "add", "--", *FILES], cwd=self.tree, env=self.env, check=True
        )
        self.env["PATH"] = f"{bindir}:{self.env.get('PATH', '')}"

    def asked(self) -> list[str]:
        """Read the manifests the stub was asked about.

        Returns:
            Each manifest, in the order asked.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()

    def enter(self, monkeypatch: pytest.MonkeyPatch, cwd: Path | None = None) -> None:
        """Stand in the tree (or `cwd`), under the planted environment."""
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(cwd or self.tree)


# resolved(): the distinct workspaces, the top one first.
def test_two_roots_top_first_vendor_never_asked(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo.toml, then fuzz/Cargo.toml; the member folds into the top."""
    planted = Planted(tmp_path, env=env)
    planted.enter(monkeypatch)
    listed = rust_workspaces.resolved()
    out, err = capfd.readouterr()
    assert (out, err) == ("", "")
    assert listed == ["Cargo.toml", "fuzz/Cargo.toml"]
    asked: list[str] = sorted(planted.asked())
    want = ["Cargo.toml", "crates/a/Cargo.toml", "fuzz/Cargo.toml"]
    assert want == asked


def test_a_tree_with_no_top_manifest_lists_the_rest_sorted() -> None:
    """No Cargo.toml at the top: nothing is put first."""
    bare: list[str] = ["a", "b"]
    topped: list[str] = ["Cargo.toml", "a", "z"]
    assert bare == rust_workspaces.ordered({"b", "a"})
    assert topped == rust_workspaces.ordered({"z", "Cargo.toml", "a"})


def refusal() -> findings.RefusedError:
    """Resolve the entered tree, which must refuse one manifest, and write it.

    Returns:
        The group's one refusal, written once.

    """
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        rust_workspaces.resolved()
    [refused] = raised.value.exceptions
    assert isinstance(refused, findings.RefusedError)
    refused.write()
    return refused


def test_a_root_outside_the_tree_is_red_by_name(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fuzz/Cargo.toml resolved outside: the refusal, its message and remedy, exact."""
    planted = Planted(tmp_path / "outside", "outside", env=env)
    planted.enter(monkeypatch)
    root = planted.outside / "Cargo.toml"
    refused = refusal()
    assert (str(refused), refused.detail, refused.subject, refused.status) == (
        f"fuzz/Cargo.toml belongs to a workspace outside this tree: {root}",
        (rust_workspaces.REMEDY,),
        "",
        1,
    )
    out, err = capfd.readouterr()
    assert (out, err) == ("", OUTSIDE_MESSAGE.format(root=root))


def test_a_failing_locate_project_carries_cargos_text(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo exits 101: its own words, and every other manifest still asked."""
    planted = Planted(tmp_path, "fail", env=env)
    planted.enter(monkeypatch)
    refused = refusal()
    assert (str(refused), refused.subject, refused.status) == (
        "cargo locate-project failed for fuzz/Cargo.toml",
        "",
        1,
    )
    out, err = capfd.readouterr()
    assert (out, err) == ("", FAILED_MESSAGE)
    assert len(planted.asked()) == 3


def test_git_failing_is_red_with_gits_words(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside a repository: the one error in git's words, never a list."""
    planted = Planted(tmp_path, env=env)
    outside = planted.base / "plain"
    outside.mkdir()
    planted.enter(monkeypatch, outside)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not name the tree \(exit 128\):"
            " fatal: not a git repository"
        ),
    ):
        rust_workspaces.resolved()
    assert capfd.readouterr() == ("", "")


def test_resolved_is_the_roots_or_raises_having_said_nothing(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The roots; a group on an unresolved manifest, nothing written before it."""
    planted = Planted(tmp_path, env=env)
    roots: list[str] = ["Cargo.toml", "fuzz/Cargo.toml"]
    planted.enter(monkeypatch)
    assert rust_workspaces.resolved() == roots
    assert not capfd.readouterr().err
    refused = Planted(tmp_path / "outside", "outside", env=env)
    refused.enter(monkeypatch)
    with pytest.RaisesGroup(findings.RefusedError):
        rust_workspaces.resolved()
    assert capfd.readouterr() == ("", "")


BUILT_AS_HOLDS_THE_FLAGS_AND_PUTS_THEM_BACK_ROWS: list[tuple[dict[str, str], str]] = [
    ({}, "--cfg fuzzing"),
    ({"RUSTFLAGS": "-Cx"}, "-Cx --cfg fuzzing"),
]


@pytest.fixture
def manifest(tmp_path: Path) -> Callable[[str], str]:
    """Give each row a writer of a root manifest in its own directory.

    Returns:
        The writer: it writes the text and answers the manifest's path.

    """

    def write(text: str) -> str:
        path = tmp_path / "Cargo.toml"
        path.write_text(text)
        return str(path)

    return write


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("[package]\nmetadata = { cargo-fuzz = true }\n", True),
        ('[package]\nmetadata = { cargo-fuzz = "true" }\n', False),
        ("[package]\nmetadata = { cargo-fuzz = false }\n", False),
        ("[package]\nmetadata = { other = true }\n", False),
        ("[package]\nmetadata = 1\n", False),
        ('[package]\nname = "fuzz"\n', False),
        ("package = 1\n", False),
        ("[workspace]\nmetadata = { cargo-fuzz = true }\n", False),
    ],
)
def test_only_a_true_cargo_fuzz_in_package_metadata_is_the_marker(
    *, manifest: Callable[[str], str], text: str, want: bool
) -> None:
    """Every other shape of the manifest is not a cargo-fuzz crate."""
    assert want == rust_workspaces.fuzzing(manifest(text))


def test_the_cfg_is_appended_to_the_variable_cargo_reads(
    manifest: Callable[[str], str],
) -> None:
    """RUSTFLAGS, or the encoded variable whenever it is set at all."""
    marked = manifest("[package]\nmetadata = { cargo-fuzz = true }\n")
    encoded = "CARGO_ENCODED_RUSTFLAGS"
    for environ, want in (
        ({}, {"RUSTFLAGS": "--cfg fuzzing"}),
        ({"RUSTFLAGS": ""}, {"RUSTFLAGS": "--cfg fuzzing"}),
        ({"RUSTFLAGS": "-Dwarnings"}, {"RUSTFLAGS": "-Dwarnings --cfg fuzzing"}),
        ({encoded: ""}, {encoded: "--cfg\x1ffuzzing"}),
        (
            {encoded: "-D\x1fwarnings", "RUSTFLAGS": "-Cx"},
            {encoded: "-D\x1fwarnings\x1f--cfg\x1ffuzzing"},
        ),
    ):
        assert want == rust_workspaces.rustflags(marked, environ)


def test_an_unmarked_root_adds_nothing(manifest: Callable[[str], str]) -> None:
    """No marker: no variable is named, whatever is already set."""
    plain = manifest("[workspace]\n")
    nothing: dict[str, str] = {}
    added = rust_workspaces.rustflags(plain, {"RUSTFLAGS": "-Cx"})
    assert nothing == added


@pytest.mark.parametrize(
    ("before", "inside"), BUILT_AS_HOLDS_THE_FLAGS_AND_PUTS_THEM_BACK_ROWS
)
def test_built_as_holds_the_flags_and_puts_them_back(
    manifest: Callable[[str], str],
    before: dict[str, str],
    inside: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Set inside, restored after: a value kept, an absent one removed."""
    marked = manifest("[package]\nmetadata = { cargo-fuzz = true }\n")
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in before.items():
        monkeypatch.setenv(name, value)
    with rust_workspaces.built_as(marked):
        assert inside == os.environ["RUSTFLAGS"]
    assert before.get("RUSTFLAGS") == os.environ.get("RUSTFLAGS")


def test_built_as_restores_after_a_raise(
    manifest: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An exception inside still puts the environment back."""
    marked = manifest("[package]\nmetadata = { cargo-fuzz = true }\n")
    empty: dict[str, str] = {}
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in empty.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(KeyError), rust_workspaces.built_as(marked):
        _ = os.environ["PLANTED_ABSENT"]
    assert "RUSTFLAGS" not in os.environ
