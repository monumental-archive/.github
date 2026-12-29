"""Rows for the one derivation of the tree's Rust workspaces (#2004).

`belt/rust_workspaces.py` resolves every tracked manifest outside
`vendor/` to its workspace root with `cargo locate-project`, and
`resolved()` hands the list to each helper that loops over it. Each row
plants a tree with two roots, `Cargo.toml` and `fuzz/Cargo.toml` (its
own workspace, as every cargo-fuzz crate was before #2930), a member of
the first, and a vendored crate. cargo is a stub that records every
manifest it is asked about and answers by path through a symlink to the
tree, so a root is compared physically. A refusing row asserts its
message, not only its status (#650): every manifest that cannot be
placed is one `findings.RefusedError`, raised together as one
`ExceptionGroup` once every manifest is asked (#2706).
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, rust_workspaces, tracked

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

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
  bytes:fuzz/Cargo.toml)
    printf 'error: \\377\\n' >&2
    exit 101
    ;;
  noise:fuzz/Cargo.toml) printf '/a\\377\\n' ;;
  nul:fuzz/Cargo.toml) printf '/a\\0b\\n' ;;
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

    def __init__(
        self,
        base: Path,
        mode: str = "",
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant the tree under `base`, a directory of the row's own."""
        self.make_env = env
        base.mkdir(parents=True, exist_ok=True)
        self.base = base
        self.tree = self.base / "repo"
        self.log = self.base / "asked.log"
        self.outside = (self.base / "elsewhere").resolve()
        bindir = self.base / "bin"
        store.toolchain(bindir / "cargo", CARGO)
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


@pytest.fixture
def plant(
    tmp_path: Path, env: support.Env, store: standins.Store
) -> Callable[[str], Planted]:
    """Give a row the planted tree, cargo answering in the mode it names.

    Returns:
        A function that plants it.

    """
    return lambda mode: Planted(tmp_path, mode, env=env, store=store)


# resolved(): the distinct workspaces, the top one first.
def test_two_roots_top_first_vendor_never_asked(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo.toml, then fuzz/Cargo.toml; the member folds into the top."""
    planted = Planted(tmp_path, env=env, store=store)
    planted.enter(monkeypatch)
    listed = rust_workspaces.resolved()
    out, err = capfd.readouterr()
    assert (out, err) == ("", "")
    assert listed == ["Cargo.toml", "fuzz/Cargo.toml"]
    assert sorted(planted.asked()) == [
        "Cargo.toml",
        "crates/a/Cargo.toml",
        "fuzz/Cargo.toml",
    ]


def test_a_tree_with_no_top_manifest_lists_the_rest_sorted() -> None:
    """No Cargo.toml at the top: nothing is put first."""
    assert rust_workspaces.ordered({"b", "a"}) == ["a", "b"]
    assert rust_workspaces.ordered({"z", "Cargo.toml", "a"}) == ["Cargo.toml", "a", "z"]


def refusal() -> findings.RefusedError:
    """Resolve the entered tree, which must refuse one manifest, and write it.

    Returns:
        The group's one refusal, written once.

    """
    with pytest.RaisesGroup(
        findings.RefusedError,
        match=r"^a manifest's workspace is not in the tree$",
    ) as raised:
        rust_workspaces.resolved()
    [refused] = raised.value.exceptions
    assert isinstance(refused, findings.RefusedError)
    refused.write()
    return refused


def test_a_root_outside_the_tree_is_red_by_name(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fuzz/Cargo.toml resolved outside: the refusal, its message and remedy, exact."""
    planted = Planted(tmp_path / "outside", "outside", env=env, store=store)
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


def test_a_manifest_linked_from_outside_the_tree_is_outside_it(
    tmp_path: Path,
    env: support.Env,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tracked link is its file, which no path from the top names (#3666)."""
    planted = Planted(tmp_path, env=env, store=store)
    planted.outside.mkdir()
    linked = planted.outside / "Cargo.toml"
    linked.touch()
    manifest = planted.tree / "fuzz" / "Cargo.toml"
    manifest.unlink()
    manifest.symlink_to(linked)
    planted.enter(monkeypatch)
    said = f"fuzz/Cargo.toml belongs to a workspace outside this tree: {linked}"
    assert str(refusal()) == said


@pytest.mark.parametrize(
    ("mode", "said", "detail"),
    [
        (
            "bytes",
            "cargo locate-project failed for fuzz/Cargo.toml",
            r"error: \xff",
        ),
        (
            "noise",
            "cargo locate-project names no root for fuzz/Cargo.toml",
            "not UTF-8: byte 2 cannot be decoded",
        ),
        (
            "nul",
            "cargo locate-project names no root for fuzz/Cargo.toml",
            "its answer is not a path",
        ),
    ],
)
def test_a_cargo_that_prints_no_text_is_refused_by_name(
    plant: Callable[[str], Planted],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    said: str,
    detail: str,
) -> None:
    """Its words shown where it failed, its answer refused where it did not (#3666)."""
    plant(mode).enter(monkeypatch)
    refused = refusal()
    assert (str(refused), refused.detail) == (said, (detail,))


def test_a_failing_locate_project_carries_cargos_text(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo exits 101: its own words, and every other manifest still asked."""
    planted = Planted(tmp_path, "fail", env=env, store=store)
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
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside a repository: the one error in git's words, never a list."""
    planted = Planted(tmp_path, env=env, store=store)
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
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The roots; a group on an unresolved manifest, nothing written before it."""
    planted = Planted(tmp_path, env=env, store=store)
    planted.enter(monkeypatch)
    assert rust_workspaces.resolved() == ["Cargo.toml", "fuzz/Cargo.toml"]
    assert not capfd.readouterr().err
    refused = Planted(tmp_path / "outside", "outside", env=env, store=store)
    refused.enter(monkeypatch)
    with pytest.RaisesGroup(findings.RefusedError):
        rust_workspaces.resolved()
    assert capfd.readouterr() == ("", "")


def test_a_harness_s_cfg_is_appended_to_the_variable_cargo_reads() -> None:
    """RUSTFLAGS, or the encoded variable whenever it is set at all."""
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
        assert want == rust_workspaces.rustflags(environ, harness=True)


def test_a_crate_that_is_no_harness_adds_nothing() -> None:
    """No variable is named, whatever is already set."""
    assert rust_workspaces.rustflags({"RUSTFLAGS": "-Cx"}, harness=False) == {}
