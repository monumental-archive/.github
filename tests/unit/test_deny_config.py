"""deny_config.py: a tree's lists and the org's policy, as one config (#3861).

Each row composes from the delivered mise/deny-org.toml itself, in a git
tree of its own. What cargo-deny says of the result is
tests/repo/test_deny_lint.py's.
"""

import json
import os
from typing import TYPE_CHECKING

import pytest

from belt import decoded, deny_config, findings, gate_table, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

LINUX = ["x86_64-unknown-linux-gnu"]
# One entry of each list, a comment above one, and no line end at the end.
LISTED = b"""\
# The lag of a build tool.
[[bans.skip]]
crate = "syn@2"
reason = "lag"

[[bans.skip-tree]]
crate = "pgrx-tests"

[[bans.build.allow-build-scripts]]
crate = "ring"

[[bans.build.bypass]]
crate = "ring"
allow-globs = ["crypto/**/*.pl"]

[[licenses.exceptions]]
allow = ["NCSA"]
crate = "libfuzzer-sys" # its runtime"""

# cargo's account of a workspace whose one generated crate is `hack`, and a
# stand-in that gives it to the one question it is asked.
MEMBERS = {
    "app": '[package]\nname = "app"\n',
    "hack": (
        '[package]\nname = "hack"\n\n### BEGIN HAKARI SECTION\n[dependencies]\n'
        'dep = { version = "1" }\n\n### END HAKARI SECTION\n'
    ),
}
CARGO = """\
#!/usr/bin/env bash
asked="metadata --no-deps --format-version 1 --locked --manifest-path ${PLANT_MANIFEST}"
[ "$*" = "${asked}" ] && printf '%s' "${PLANT_OUT}"
"""


@pytest.fixture
def plant(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> Callable[[dict[str, bytes]], None]:
    """Give a row its tree.

    Returns:
        A function that writes files, tracks them and steps into the tree.

    """

    def planted(files: dict[str, bytes]) -> None:
        for name, content in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)

    return planted


@pytest.fixture
def hakari(
    tmp_path: Path,
    plant: Callable[[dict[str, bytes]], None],
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[bytes, str], dict[str, str]]:
    """Give a row a workspace of MEMBERS that tracks the tool's config.

    Returns:
        A function that plants it under a directory, "" or one that ends in
        a slash, and gives each member's id.

    """

    def planted(config: bytes, under: str) -> dict[str, str]:
        plant(
            {
                f"{under}deny.toml": b"",
                f"{under}.config/hakari.toml": config,
            }
            | {
                f"{under}{name}/Cargo.toml": text.encode()
                for name, text in MEMBERS.items()
            }
        )
        ids = {name: f"path+file:///w/{name}#0.1.0" for name in MEMBERS}
        packages = [
            {
                "name": name,
                "version": "0.1.0",
                "id": ids[name],
                "manifest_path": str(tmp_path / f"{under}{name}/Cargo.toml"),
            }
            for name in MEMBERS
        ]
        account = {"packages": packages, "workspace_members": list(ids.values())}
        store.toolchain(tmp_path / "bin" / "cargo", CARGO)
        path = f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"
        monkeypatch.setenv("PATH", path)
        monkeypatch.setenv("PLANT_MANIFEST", f"{under}Cargo.toml")
        monkeypatch.setenv("PLANT_OUT", json.dumps(account))
        return ids

    return planted


def filled(*, scripts: bool) -> dict[str, object]:
    """Read the policy as it is filled for LINUX.

    Returns:
        Its document.

    """
    return decoded.load_toml(deny_config.policy(LINUX, scripts=scripts).encode())


def refusals(manifest: str) -> list[findings.RefusedError]:
    """Compose a config that is refused.

    Returns:
        Each refusal, in the order raised.

    """
    found: list[findings.RefusedError] = []
    try:
        deny_config.repository(manifest, LINUX)
        deny_config.workspace_rule(manifest, LINUX)
    except* findings.RefusedError as group:
        found = list(launcher.leaves(group))
    assert found
    return found


def test_the_lists_are_first_and_unchanged_and_the_whole_decodes(
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """The file byte for byte, then the policy's keys beside its entries."""
    plant({"deny.toml": LISTED})
    document = deny_config.repository("Cargo.toml", LINUX)
    assert document.startswith(LISTED + b"\n")
    policy = filled(scripts=True)
    lists = decoded.load_toml(LISTED)
    whole = decoded.load_toml(document)
    bans, own = (decoded.as_object(each["bans"], "bans") for each in (policy, lists))
    build = [decoded.as_object(each["build"], "build") for each in (bans, own)]
    licences = [
        decoded.as_object(each["licenses"], "licenses") for each in (policy, lists)
    ]
    assert whole == policy | {
        "bans": bans | own | {"build": build[0] | build[1]},
        "licenses": licences[0] | licences[1],
    }


def test_an_empty_file_is_the_policy_with_no_build_script_allowed(
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """A tree with nothing to list: with no key, cargo-deny allows every one."""
    plant({"deny.toml": b""})
    whole = decoded.load_toml(deny_config.repository("Cargo.toml", LINUX))
    assert whole == filled(scripts=False)
    bans = decoded.as_object(whole["bans"], "bans")
    assert decoded.as_object(bans["build"], "build")["allow-build-scripts"] == []


@pytest.mark.parametrize("under", ["", "a/b/"])
def test_a_workspace_with_a_generated_crate_has_two_configs(
    hakari: Callable[[bytes, str], dict[str, str]], under: str
) -> None:
    """The policy with one line lifted, and the rule without the crate."""
    ids = hakari(b'hakari-package = "hack"\nresolver = "3"\n', under)
    whole = decoded.load_toml(deny_config.repository(f"{under}Cargo.toml", LINUX))
    policy = filled(scripts=False)
    graph, bans = (decoded.as_object(policy[key], key) for key in ("graph", "bans"))
    rule = {
        "duplicates": "deny",
        "include-path-dependencies": True,
        "unused": "deny",
    }
    assert bans["workspace-dependencies"] == rule
    lifted = {"workspace-dependencies": rule | {"duplicates": "allow"}}
    assert whole == policy | {"bans": bans | lifted}
    alone = deny_config.workspace_rule(f"{under}Cargo.toml", LINUX)
    assert alone is not None
    assert decoded.load_toml(alone) == {
        "graph": graph | {"exclude": [ids["hack"]]},
        "bans": {
            "multiple-versions": "allow",
            "wildcards": "allow",
            "workspace-dependencies": rule,
        },
    }


def test_a_workspace_that_does_not_track_the_tool_s_config_has_the_policy(
    plant: Callable[[dict[str, bytes]], None], tmp_path: Path
) -> None:
    """Not for an untracked one, nor for the one of the tree above."""
    plant({".config/hakari.toml": b'hakari-package = "hack"\n', "a/deny.toml": b""})
    (tmp_path / "a" / ".config").mkdir()
    (tmp_path / "a" / ".config" / "hakari.toml").write_text('hakari-package = "hack"\n')
    whole = decoded.load_toml(deny_config.repository("a/Cargo.toml", LINUX))
    assert whole == filled(scripts=False)
    assert deny_config.workspace_rule("a/Cargo.toml", LINUX) is None


@pytest.mark.parametrize(
    ("config", "said"),
    [
        (
            b'hakari-package = "gone"\n',
            "hakari-package names gone, which is no member of the workspace",
        ),
        (
            b'hakari-package = "app"\n',
            (
                "hakari-package names app, which cargo-hakari does not generate: its"
                " manifest has no line `### BEGIN HAKARI SECTION`"
            ),
        ),
        (b'resolver = "3"\n', "hakari-package is not a string"),
        (b"# \xff\n", "not UTF-8: byte 2 cannot be decoded"),
    ],
)
def test_a_tool_s_config_that_names_no_generated_crate_is_refused_on_it(
    hakari: Callable[[bytes, str], dict[str, str]], config: bytes, said: str
) -> None:
    """No member, a member a person writes, no name, or no document."""
    hakari(config, "a/")
    [refused] = refusals("a/Cargo.toml")
    assert (str(refused), refused.subject) == (said, "a/.config/hakari.toml")


@pytest.mark.parametrize(
    "line", [deny_config.TARGETS, deny_config.SCRIPTS, deny_config.DUPLICATES]
)
def test_the_policy_holds_each_line_to_fill_once(line: str) -> None:
    """Whole, so that what is written for it is all there is."""
    assert deny_config.POLICY.read_text().splitlines(keepends=True).count(line) == 1


def test_the_policy_is_filled() -> None:
    """The targets as given, and a line for no build script or none at all."""
    built = [*LINUX, "x86_64-pc-windows-msvc"]
    graph = {"all-features": True, "targets": built}
    documents = [
        decoded.load_toml(deny_config.policy(built, scripts=scripts).encode())
        for scripts in (True, False)
    ]
    assert [each["graph"] for each in documents] == [graph, graph]
    builds = [
        decoded.as_object(decoded.as_object(each["bans"], "bans")["build"], "build")
        for each in documents
    ]
    assert builds[1] == builds[0] | {"allow-build-scripts": []}
    assert "allow-build-scripts" not in builds[0]


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        (b"[graph]\n", ["graph"]),
        (b'[advisories]\nignore = ["RUSTSEC-2021-0127"]\n', ["advisories"]),
        (b"bans = 1\n", ["bans"]),
        (
            b'[licenses]\nallow = []\n[[bans.skip]]\ncrate = "a"\n[bans.build]\nx=1\n',
            ["licenses.allow", "bans.build.x"],
        ),
        (b'[bans.std-replacements]\nlevel = "deny"\n', ["bans.std-replacements"]),
    ],
)
def test_each_key_of_the_policy_is_refused_by_name(
    plant: Callable[[dict[str, bytes]], None], text: bytes, keys: list[str]
) -> None:
    """One refusal a key, on the file, each saying where it is decided."""
    plant({"a/deny.toml": text})
    assert [
        (str(each), each.detail, each.subject) for each in refusals("a/Cargo.toml")
    ] == [
        (
            f"{key} is the org's policy — a repository's deny.toml holds its lists",
            (deny_config.REMEDY,),
            "a/deny.toml",
        )
        for key in keys
    ]


@pytest.mark.parametrize(
    "text",
    [
        b'[bans]\nskip = [{ crate = "a" }]\n',
        b'bans.skip = [{ crate = "a" }]\n',
        b"[licenses]\n",
    ],
)
def test_a_list_in_another_form_is_refused_with_the_form(
    plant: Callable[[dict[str, bytes]], None], text: bytes
) -> None:
    """It opens a table the policy opens, which TOML allows once."""
    plant({"deny.toml": text})
    [refused] = refusals("Cargo.toml")
    said = "it is no config with the org's policy after it: "
    assert str(refused).startswith(said)
    assert (refused.detail, refused.subject) == ((deny_config.FORM,), "deny.toml")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (b"[bans\n", "Expected ']' at the end of a table"),
        (b"# \xff\n", "not UTF-8: byte 2 cannot be decoded"),
        (b'[bans.skip]\ncrate = "a"\n', "bans.skip is not a list"),
    ],
)
def test_a_file_that_does_not_read_is_refused_on_it(
    plant: Callable[[dict[str, bytes]], None], text: bytes, said: str
) -> None:
    """Not TOML, not UTF-8, or one table where a list is."""
    plant({"a/deny.toml": text})
    [refused] = refusals("a/Cargo.toml")
    assert str(refused).startswith(said)
    assert refused.subject == "a/deny.toml"


def test_no_file_beside_the_manifest_is_refused_on_its_directory(
    plant: Callable[[dict[str, bytes]], None], tmp_path: Path
) -> None:
    """The parent's is never taken, nor one that is not tracked."""
    plant({"deny.toml": b"", "a/b/Cargo.toml": b""})
    (tmp_path / "a" / "b" / "deny.toml").write_text("")
    [refused] = refusals("a/b/Cargo.toml")
    assert (str(refused), refused.subject) == (deny_config.NO_LISTS, "a/b")


def test_every_platform_of_the_gate_has_its_target(
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """In the order `shards.toml` names them."""
    named = list(reversed(gate_table.images()))
    plant({"shards.toml": f"platforms = {named}\n".encode()})
    assert deny_config.targets() == [
        "x86_64-pc-windows-msvc",
        "aarch64-apple-darwin",
        "x86_64-apple-darwin",
        "aarch64-unknown-linux-gnu",
        "x86_64-unknown-linux-gnu",
    ]


@pytest.mark.parametrize("files", [{}, {"shards.toml": b""}])
def test_a_tree_that_names_no_platform_has_the_canon_s(
    plant: Callable[[dict[str, bytes]], None], files: dict[str, bytes]
) -> None:
    """x86-64 Linux: the gate's own default."""
    plant(files)
    assert deny_config.targets() == LINUX


def test_the_targets_of_the_classes_follow_the_platforms_once_each(
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """One a platform or another class has is named once; Go's is none."""
    plant({
        "shards.toml": b'platforms = ["windows-x64", "linux-arm64"]\n',
        ".github/canon.toml": (
            b'default-branch = "main"\n[workflows."publish.yml"]\n'
            b'classes = "go-binary,rust-binary,pgrx-extension,wasm-npm"\n'
            b'binary-targets = "x86_64-unknown-linux-musl,x86_64-pc-windows-msvc"\n'
            b'[workflows."continuous.yml"]\nbinary-crate = "crates/cli"\n'
        ),
    })
    assert deny_config.targets() == [
        "x86_64-pc-windows-msvc",
        "aarch64-unknown-linux-gnu",
        "x86_64-unknown-linux-musl",
        "x86_64-unknown-linux-gnu",
        "wasm32-unknown-unknown",
        "aarch64-unknown-linux-musl",
    ]


def test_a_config_is_written_whole_where_it_is_asked_for(tmp_path: Path) -> None:
    """Its directory is made, and one that is there is kept."""
    path = tmp_path / "a" / "b" / "deny.toml"
    assert deny_config.write(b"\r\n# x", path) == path
    assert path.read_bytes() == b"\r\n# x"
    deny_config.write(b"", path)
    assert path.read_bytes() == b""
