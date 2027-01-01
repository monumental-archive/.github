"""The cargo-deny tasks run as mise runs them, before the real tool (#3861).

What cargo-deny says of a tree under a config is a fact of the real tool,
so these rows start a task's file on a planted workspace with the one the
belt pins. Nothing is fetched: a crate of the registry's is one the tree
vendors, and the list of crates the standard library replaces is recorded
(testdata/SOURCE.md) and cloned from a repository of the row's own. The
decisions of the belt's own code are tests/unit/'s.
"""

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from tests.support import shared as support

# A crate only a build for Windows compiles, and the class that ships one.
WINDOWS = {
    "Cargo.toml": (
        '[package]\nname = "alone"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
        "[target.'cfg(windows)'.dependencies]\nservice = { path = \"service\" }\n"
        "[workspace]\n"
    ),
    "Cargo.lock": (
        'version = 4\n\n[[package]]\nname = "alone"\nversion = "0.1.0"\n'
        'dependencies = [\n "service",\n]\n\n'
        '[[package]]\nname = "service"\nversion = "0.1.0"\n'
    ),
    "service/Cargo.toml": (
        '[package]\nname = "service"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
    ),
    "service/src/lib.rs": "",
}
SHIPS = """\
default-branch = "main"
[workflows."publish.yml"]
classes = "rust-binary"
"""
LIST = Path(__file__).parents[1] / "testdata" / "std-replacement-data" / "all.bin"
CRATE = {
    "Cargo.toml": (
        '[package]\nname = "alone"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
    ),
    "Cargo.lock": 'version = 4\n\n[[package]]\nname = "alone"\nversion = "0.1.0"\n',
    "src/lib.rs": "",
}


# The member cargo-hakari generates, as the tool writes its manifest: a package
# named for each platform's table, and never from the workspace's.
GENERATED = """\
[package]
name = "workspace-hack"
version = "0.1.0"
edition = "2024"
publish = false

### BEGIN HAKARI SECTION
[target.x86_64-unknown-linux-gnu.dependencies]
shared = { version = "1.0.0" }

[target.x86_64-unknown-linux-gnu.build-dependencies]
shared = { version = "1.0.0" }

### END HAKARI SECTION
"""
HAKARI = {".config/hakari.toml": 'hakari-package = "workspace-hack"\n'}


class Linted(Protocol):
    """The `linted` fixture: a task on a workspace with this deny.toml."""

    def __call__(
        self,
        lists: str,
        files: dict[str, str] | None = None,
        task: str = "lint:deny",
        **given: str,
    ) -> subprocess.CompletedProcess[str]:
        """Plant the workspace, `files` over its own; run the task, `given` set."""
        ...


def vendored(name: str, version: str, use: str, **more: str) -> dict[str, str]:
    """Write a workspace that takes a crate of the registry from beside it.

    `use` is what its requirement says beside the version, and `more` the
    crate's own files at its root.

    Returns:
        The workspace's files.

    """
    checksum = "0" * 64
    crate = {
        "Cargo.toml": (
            f'[package]\nname = "{name}"\nversion = "{version}"\n'
            'edition = "2024"\nlicense = "MIT"\n'
        ),
        "src/lib.rs": "",
        ".cargo-checksum.json": json.dumps({"files": {}, "package": checksum}),
        **more,
    }
    return {
        "Cargo.toml": (
            f"{CRATE['Cargo.toml']}[dependencies]\n"
            f'{name} = {{ version = "{version}"{use} }}\n'
        ),
        "Cargo.lock": (
            'version = 4\n\n[[package]]\nname = "alone"\nversion = "0.1.0"\n'
            f'dependencies = [\n "{name}",\n]\n\n'
            f'[[package]]\nname = "{name}"\nversion = "{version}"\n'
            'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
            f'checksum = "{checksum}"\n'
        ),
        ".cargo/config.toml": (
            '[source.crates-io]\nreplace-with = "beside"\n'
            '[source.beside]\ndirectory = "vendor"\n'
        ),
        **{f"vendor/{name}/{path}": text for path, text in crate.items()},
    }


def hacked(files: dict[str, str]) -> dict[str, str]:
    """Add the generated member to a workspace that takes `shared`.

    The package depends on it as a member does, for its tests and by path.

    Returns:
        The workspace's files.

    """
    needs = ' "shared",\n'
    lock = files["Cargo.lock"].replace(needs, f'{needs} "workspace-hack",\n')
    return files | {
        "Cargo.toml": (
            f"{files['Cargo.toml']}[dev-dependencies]\n"
            'workspace-hack = { path = "workspace-hack" }\n'
            '[workspace]\nmembers = ["workspace-hack"]\n'
        ),
        "Cargo.lock": (
            f'{lock}\n[[package]]\nname = "workspace-hack"\nversion = "0.1.0"\n'
            f"dependencies = [\n{needs}]\n"
        ),
        "workspace-hack/Cargo.toml": GENERATED,
        "workspace-hack/src/lib.rs": "",
    }


@pytest.fixture
def linted(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
    machine_pins: None,
) -> Linted:
    """Give a row its runner.

    Returns:
        The runner: the finished run, both streams captured.

    """
    del machine_pins

    def run(
        lists: str,
        files: dict[str, str] | None = None,
        task: str = "lint:deny",
        **given: str,
    ) -> subprocess.CompletedProcess[str]:
        tree = tmp_path / "tree"
        for name, text in (CRATE | (files or {}) | {"deny.toml": lists}).items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        track(tree)
        as_mise = task_run(task)
        return subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=env(**given) | as_mise.env,
            capture_output=True,
            text=True,
        )

    return run


@pytest.mark.parametrize(
    ("lists", "said"),
    [
        (
            '[[bans.build.allow-build-scripts]]\ncrate = "gone"\n',
            "error[unmatched-allow-build-script]",
        ),
        ('[[bans.skip]]\ncrate = "gone"\n', "error[unmatched-skip]"),
        ('[[bans.skip]]\ncrate = "alone"\n', "error[unnecessary-skip]"),
        ('[[bans.skip-tree]]\ncrate = "gone"\n', "error[unmatched-skip-root]"),
    ],
)
def test_an_allowance_nothing_uses_is_red_on_its_line(
    linted: Linted, lists: str, said: str
) -> None:
    """In cargo-deny's words, at the line of the repository's own file."""
    done = linted(f"# why\n{lists}")
    assert done.returncode == 1, done.stdout + done.stderr
    assert said in done.stderr
    assert "/deny.toml:3:10\n" in done.stderr


@pytest.mark.parametrize("listed", [False, True])
def test_a_build_script_is_red_unless_the_repository_lists_it(
    linted: Linted, *, listed: bool
) -> None:
    """No list means none allowed, where cargo-deny alone would let it run."""
    files = vendored("scripted", "1.0.0", "", **{"build.rs": "fn main() {}\n"})
    entry = '[[bans.build.allow-build-scripts]]\ncrate = "scripted"\n'
    done = linted(entry if listed else "", files)
    assert done.returncode == int(not listed), done.stdout + done.stderr
    assert ("error[build-script-not-allowed]" in done.stderr) is not listed


def test_an_optional_dependency_std_replaces_is_named(
    linted: Linted, tmp_path: Path, track: support.Track
) -> None:
    """Every feature is judged: on the default ones it is not in the graph."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    (upstream / "all.bin").write_bytes(LIST.read_bytes())
    track(upstream)
    for command in (["commit", "-qm", "the list"], ["branch", "-M", "collated"]):
        subprocess.run(["git", *command], cwd=upstream, check=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    done = linted(
        "",
        vendored("once_cell", "1.21.4", ", optional = true"),
        task="audit:std-replacements",
        TMPDIR=str(scratch),
        GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0=f"url.{upstream.as_uri()}.insteadOf",
        GIT_CONFIG_VALUE_0="https://github.com/embarkstudios/std-replacement-data",
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        "audit:std-replacements: Cargo.lock: crate 'once_cell = 1.21.4' is"
        " partially or fully replaced in std and/or core\n"
    )


@pytest.mark.parametrize(
    ("shipped", "said"),
    [
        ("", "error[unmatched-skip]"),
        (SHIPS, "error[unmatched-skip]"),
        (
            f'{SHIPS}binary-targets = "x86_64-pc-windows-msvc"\n',
            "error[unnecessary-skip]",
        ),
    ],
)
def test_the_graph_is_that_of_the_targets_tested_or_shipped(
    linted: Linted, shipped: str, said: str
) -> None:
    """A crate for Windows is in the graph where a release ships for Windows."""
    files = WINDOWS | ({".github/canon.toml": shipped} if shipped else {})
    done = linted('[[bans.skip]]\ncrate = "service"\n', files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert said in done.stderr


def test_a_skip_tree_that_hides_nothing_is_red(linted: Linted) -> None:
    """cargo-deny says nothing of it, so the belt does."""
    done = linted('[[bans.skip-tree]]\ncrate = "alone"\n')
    assert done.returncode == 1, done.stdout + done.stderr
    assert "error[" not in done.stderr
    assert "lint:deny: skip-tree no longer needed: alone\n" in done.stderr


def test_the_scaffold_s_stub_is_green(linted: Linted) -> None:
    """The file every repository copies, as it is copied."""
    done = linted((repo_support.CANON / "scaffold" / "deny.toml").read_text())
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == "bans ok, licenses ok, sources ok\n"


@pytest.mark.parametrize("tracked", [True, False])
def test_a_crate_cargo_hakari_generates_is_green_with_the_tool_s_config(
    linted: Linted, *, tracked: bool
) -> None:
    """It names a package twice; without the config it is any other crate."""
    files = hacked(vendored("shared", "1.0.0", ""))
    done = linted("", files | (HAKARI if tracked else {}))
    assert done.returncode == int(not tracked), done.stdout + done.stderr
    assert ("error[workspace-duplicate]: crate shared" in done.stderr) is not tracked


def test_a_package_only_the_generated_crate_names_is_judged(linted: Linted) -> None:
    """A stale entry, which `cargo hakari verify` passes, by its licence."""
    files = hacked(vendored("shared", "1.0.0", ""))
    stale = vendored("stale", "1.0.0", "")
    package = stale["Cargo.lock"].rpartition("\n[[package]]\n")[2]
    lock = files["Cargo.lock"].replace(
        '\n[[package]]\nname = "workspace-hack"',
        f'\n[[package]]\n{package}\n[[package]]\nname = "workspace-hack"',
    )
    shared = 'shared = { version = "1.0.0" }\n'
    done = linted(
        "",
        files
        | HAKARI
        | {path: text for path, text in stale.items() if path.startswith("vendor/")}
        | {
            "Cargo.lock": f'{lock.removesuffix("]\n")} "stale",\n]\n',
            "vendor/stale/Cargo.toml": stale["vendor/stale/Cargo.toml"].replace(
                "MIT", "NCSA"
            ),
            "workspace-hack/Cargo.toml": GENERATED.replace(
                shared, f'{shared}stale = {{ version = "1.0.0" }}\n', 1
            ),
        },
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert "error[rejected]" in done.stderr
    assert "vendor/stale/Cargo.toml" in done.stderr


def test_a_package_two_members_write_by_version_is_red_beside_a_generated_crate(
    linted: Linted,
) -> None:
    """The rule holds for the manifests a person writes, and counts those alone."""
    files = hacked(vendored("shared", "1.0.0", ""))
    lock = files["Cargo.lock"].replace(
        '\n[[package]]\nname = "shared"',
        '\n[[package]]\nname = "other"\nversion = "0.1.0"\n'
        'dependencies = [\n "shared",\n]\n\n[[package]]\nname = "shared"',
    )
    done = linted(
        "",
        files
        | HAKARI
        | {
            "Cargo.toml": files["Cargo.toml"].replace(
                "[dev-dependencies]\n",
                '[dev-dependencies]\nother = { path = "other" }\n',
            ),
            "Cargo.lock": lock.replace(
                ' "shared",\n "workspace-hack",\n',
                ' "other",\n "shared",\n "workspace-hack",\n',
            ),
            "other/Cargo.toml": (
                '[package]\nname = "other"\nversion = "0.1.0"\nedition = "2024"\n'
                'publish = false\n[dependencies]\nshared = "1.0.0"\n'
            ),
            "other/src/lib.rs": "",
        },
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert (
        "error[workspace-duplicate]: crate shared = 1.0.0 is used 2 times"
        in done.stderr
    )


def test_a_registry_s_crate_of_the_generated_one_s_name_is_judged(
    linted: Linted,
) -> None:
    """By its licence: no call leaves it out for its name."""
    manifest = (
        '[package]\nname = "workspace-hack"\nversion = "1.0.0"\nedition = "2024"\n'
        'license = "NCSA"\n'
    )
    files = vendored("workspace-hack", "1.0.0", "", **{"Cargo.toml": manifest})
    top, used, other = files["Cargo.lock"].split("\n[[package]]\n")
    done = linted(
        "",
        files
        | HAKARI
        | {
            "Cargo.toml": (
                f"{files['Cargo.toml']}[dev-dependencies]\n"
                'generated = { path = "hack", package = "workspace-hack" }\n'
                '[workspace]\nmembers = ["hack"]\n'
            ),
            "Cargo.lock": "\n[[package]]\n".join([
                top,
                used.replace(
                    ' "workspace-hack",\n',
                    ' "workspace-hack 0.1.0",\n "workspace-hack 1.0.0",\n',
                ),
                'name = "workspace-hack"\nversion = "0.1.0"\n',
                other,
            ]),
            "hack/Cargo.toml": (
                '[package]\nname = "workspace-hack"\nversion = "0.1.0"\n'
                'edition = "2024"\npublish = false\n\n'
                "### BEGIN HAKARI SECTION\n\n### END HAKARI SECTION\n"
            ),
            "hack/src/lib.rs": "",
        },
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert "error[rejected]" in done.stderr
