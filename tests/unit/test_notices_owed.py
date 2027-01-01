"""lint:notices: what a release owes for its packages, on a planted tree (#3853).

A row stands in a repository whose `.github/canon.toml` declares a class,
and cargo and go are answered in process (tests/support/answering.py) with
one workspace and one module: each class compiles in a package of its own
that ships no licence file, so a refusal says which class was judged. The
canon's workflows, whose defaults an input left out takes, are the real
ones. What a build fills its stage with is `tests/unit/release/`'s.
"""

import json
from typing import TYPE_CHECKING

import pytest

from belt import canon_files, findings, notices_owed
from belt.notices_owed import Declared
from belt.release import notices, notices_rust, targets
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import Ended, ended

if TYPE_CHECKING:
    from pathlib import Path

TASK = "lint:notices"
APPLE, MSVC = "aarch64-apple-darwin", "x86_64-pc-windows-msvc"
TWO = f'binary-targets = "{APPLE},{MSVC}"\n'
# Each member: its directory, and the crate of another project it links in.
MEMBERS = {
    "tool": ("crates/tool", "library"),
    "glue": ("crates/glue", "glued"),
    "edtf_pg": ("crates/extension", "extended"),
}
# The status a stand-in tool fails with.
TOOL_FAILED = 3


def unlicensed(name: str) -> str:
    """Spell the refusal of a package with no licence file.

    Returns:
        The line the command prints.

    """
    where = f"{notices.THIRD_PARTY}/{name}/"
    return (
        f"::error::{TASK}: {name} ships no licence file, and this repository"
        f" tracks none for it at {where}\n"
    )


def package(name: str, manifest: Path, *, member: bool) -> dict[str, object]:
    """Describe one crate as cargo's metadata lists it.

    Returns:
        The package; the extension's, with what makes it one.

    """
    extension = name == "edtf_pg"
    return {
        "id": f"{name}-id",
        "name": name,
        "version": "1.0.0",
        "manifest_path": str(manifest / "Cargo.toml"),
        "source": None if member else notices_rust.CRATES_IO,
        "license": "0BSD" if member else "MIT",
        "dependencies": [{"name": "pgrx"}] if extension else [],
        "features": {"pg17": [], "pg18": []} if extension else {},
        "targets": [{"name": name, "kind": ["bin" if name == "tool" else "lib"]}],
    }


def workspace(root: Path) -> dict[str, object]:
    """Describe the workspace planted at a root: MEMBERS, and what each links in.

    Returns:
        The document.

    """
    ours = [package(n, root / at, member=True) for n, (at, _) in MEMBERS.items()]
    theirs = [
        package(on, root / "registry" / on, member=False) for _, on in MEMBERS.values()
    ]
    ids = [f"{name}-id" for name in MEMBERS]
    return {
        "packages": [*ours, *theirs],
        "workspace_members": ids,
        "workspace_default_members": ids,
        "workspace_root": str(root),
    }


def planted(tables: str) -> dict[str, str]:
    """Write the repository's tracked files.

    Returns:
        Each file's text by its path.

    """
    return {
        canon_files.VALUES: f'default-branch = "main"\n{tables}',
        "LICENSES/0BSD.txt": "ours\n",
        "crates/extension/Cargo.toml": '[package]\nname = "edtf_pg"\n',
    }


def publish(classes: str, *inputs: str) -> str:
    """Write the table of a release.

    Returns:
        Its text.

    """
    table = f'[workflows."publish.yml"]\nclasses = "{classes}"\n'
    return table + "".join(f"{line}\n" for line in inputs)


def sources() -> dict[str, str]:
    """Write the crates and the module of other projects, none with a licence.

    Returns:
        Each file's text by its path, which the repository does not track.

    """
    names = [*(on for _, on in MEMBERS.values()), "module"]
    return {f"registry/{name}/README.md": "none\n" for name in names}


def tools(call: Call, root: Path, licence: str = "MIT") -> Answer:
    """Spell cargo's answer for the planted workspace, `library` under a licence.

    Returns:
        Its metadata; for its tree, the member asked for and what it links in.

    """
    if call.argv[1] == "tree":
        name = call.after("-p")
        at, on = MEMBERS[name]
        return Answer(out=f"{name} v1.0.0 ({root / at})\n{on} v1.0.0\n".encode())
    document = json.dumps(workspace(root))
    return Answer(out=document.replace('"MIT"', json.dumps(licence)).encode())


def judge(
    files: dict[str, str], *, licence: str = "MIT", go: int = 0
) -> tuple[Ended, list[Call]]:
    """Run the command in the planted tree.

    `licence` is what the crates of other projects declare, and `go` the
    status a go ends with.

    Returns:
        How it ended, and each call of cargo and of go.

    """
    with trees.standing(files, untracked=sources()) as root:

        def answer(call: Call) -> Answer:
            if call.program == "cargo":
                return tools(call, root, licence)
            assert call.argv[:2] == ["go", "list"]
            if call.argv[2] == "-deps":
                module = root / "registry" / "module"
                line = f"false\texample.com/dep\tv1.0.0\t{module}\n"
                return Answer(go, line.encode())
            return Answer(out=b"example.com/m/cmd/a\n")

        with answering(answer, real=["git", "yq"]) as started:
            did = ended(TASK, lambda: notices_owed.main([]))
    return did, [c for c in started.calls if c.program in {"cargo", "go"}]


def platforms(calls: list[Call]) -> list[str]:
    """Name the target of each graph cargo was asked for.

    Returns:
        The targets, in order.

    """
    flag = "--filter-platform"
    return [call.after(flag) for call in calls if flag in call.argv]


def test_a_package_with_no_licence_file_is_named_before_any_build() -> None:
    """Once for the two targets that compile it in, in the release's words."""
    did, calls = judge(planted(publish("rust-binary", TWO)))
    assert did == (1, "", unlicensed("library@1.0.0"))
    assert platforms(calls) == [APPLE, MSVC]
    assert {call.argv[1] for call in calls} == {"metadata", "tree"}


def test_the_refusals_are_one_group() -> None:
    """Raised whole, for a caller that is not the launcher."""
    files = planted(publish("rust-binary", TWO))
    with trees.standing(files, untracked=sources()) as root:
        words = "^licence texts a release owes$"
        with (
            answering(lambda call: tools(call, root), real=["git", "yq"]),
            pytest.RaisesGroup(findings.RefusedError, match=words),
        ):
            notices_owed.main([])


def test_a_package_whose_text_is_tracked_passes() -> None:
    """At the version the lock resolves; at another, it is refused naming it."""
    files = planted(publish("rust-binary", TWO))
    at = f"{notices.THIRD_PARTY}/library@"
    did, _ = judge(files | {f"{at}1.0.0/LICENSE": "theirs\n"})
    said = f"{TASK}: 2 shipment(s) hold the licence texts their packages owe\n"
    assert did == (0, said, "")
    did, _ = judge(files | {f"{at}0.9.0/LICENSE": "theirs\n"})
    also = "  tracked at another version: 0.9.0\n"
    assert did == (1, "", unlicensed("library@1.0.0") + also)


def test_every_refusal_is_said_together() -> None:
    """The repository's own texts, a package's and a licence's, once each."""
    files = planted(publish("rust-binary", TWO))
    del files["LICENSES/0BSD.txt"]
    did, _ = judge(files, licence="LicenseRef-Planted")
    own = "no tracked LICENSES/ — an artifact carries its repository's licence texts"
    text = "LicenseRef-Planted: mise/licence-texts/LicenseRef-Planted.txt"
    assert did == (
        1,
        "",
        (
            f"::error::{TASK}: {own}\n"
            f"{unlicensed('library@1.0.0')}"
            f"::error::{TASK}: the canon holds no text for {text}\n"
        ),
    )


def test_targets_left_out_are_the_workflow_s_default() -> None:
    """The four publish.yml declares, Windows not among them."""
    did, calls = judge(planted(publish("rust-binary")))
    assert did == (1, "", unlicensed("library@1.0.0"))
    assert platforms(calls) == [
        "x86_64-unknown-linux-musl",
        "aarch64-unknown-linux-musl",
        "x86_64-apple-darwin",
        APPLE,
    ]


CONTINUOUS = '[workflows."continuous.yml"]\n'
IMAGE = 'binary-crate = "crates/tool"'
MUSL = ["x86_64-unknown-linux-musl", "aarch64-unknown-linux-musl"]


@pytest.mark.parametrize(
    "tables",
    [
        f"{CONTINUOUS}{IMAGE}\n",
        publish("oci-image", IMAGE),
        f"{publish('oci-image', IMAGE)}{CONTINUOUS}{IMAGE}\n",
    ],
    ids=["a stream", "a release", "both, asked once"],
)
def test_the_binary_of_an_image_is_judged(tables: str) -> None:
    """On each arch the image is built for."""
    did, calls = judge(planted(tables))
    assert did == (1, "", unlicensed("library@1.0.0"))
    assert platforms(calls) == MUSL


def test_a_wasm_crate_is_judged() -> None:
    """Its own packages, for wasm-pack's target."""
    did, calls = judge(planted(publish("wasm-npm", 'crate-dir = "crates/glue"')))
    assert did == (1, "", unlicensed("glued@1.0.0"))
    assert platforms(calls) == ["wasm32-unknown-unknown"]


@pytest.mark.parametrize(
    ("majors", "features"), [('"17,18"', ["pg17", "pg18"]), ("18", ["pg18"])]
)
def test_a_pgrx_crate_is_judged_at_each_major(majors: str, features: list[str]) -> None:
    """On both arches, one major written as a number among them."""
    where = 'extension-crate-dir = "crates/extension"'
    tables = publish("pgrx-extension", where, f"pg-majors = {majors}")
    did, calls = judge(planted(tables))
    assert did == (1, "", unlicensed("extended@1.0.0"))
    linux = ["x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"]
    assert platforms(calls) == linux * len(features)
    asked = [
        (call.argv[1], call.after("--features"))
        for call in calls
        if "--features" in call.argv
    ]
    assert asked == [
        (command, feature)
        for feature in features
        for _ in linux
        for command in ("metadata", "tree")
    ]


GO = publish("go-binary", 'go-targets = "linux-amd64,darwin-arm64"')


def test_a_go_command_is_judged() -> None:
    """By go's own listing, for each target."""
    did, calls = judge(planted(GO))
    assert did == (1, "", unlicensed("example.com/dep@v1.0.0"))
    listed = [c.env["GOOS"] for c in calls if c.argv[2] == "-deps"]
    assert listed == ["linux", "darwin"]


def test_a_tool_that_fails_ends_it_with_its_status() -> None:
    """The tool has said why: no refusal stands in for its words."""
    did, _ = judge(planted(GO), go=TOOL_FAILED)
    assert did == (TOOL_FAILED, "", "")


def test_a_repository_that_declares_nothing_is_skipped() -> None:
    """No values file, and tables with no class that compiles code, by name."""
    files = planted(publish("rust-crate,oci-image"))
    did, calls = judge(files)
    said = f"no class in {canon_files.VALUES} compiles code"
    assert (did, calls) == ((0, f"{TASK}: {said}, skipped\n", ""), [])
    did, _ = judge(planted("[workflows]\n"))
    assert did == (0, f"{TASK}: {said}, skipped\n", "")
    del files[canon_files.VALUES]
    did, _ = judge(files)
    assert did == (0, f"{TASK}: no {canon_files.VALUES}, skipped\n", "")


def test_a_tree_with_no_values_declares_no_shipment() -> None:
    """For a caller that asks for the shipments alone."""
    with trees.standing({"README.md": "none\n"}):
        assert notices_owed.declared() == []


def test_each_shipment_is_declared_with_its_language() -> None:
    """The order the tables' classes are in, each once."""
    tables = publish(
        "go-binary,rust-binary,wasm-npm",
        'go-targets = "linux-amd64"',
        f'binary-targets = "{APPLE}"',
        'crate-dir = "crates/glue"',
    )
    with trees.standing(planted(tables)) as root:

        def answer(call: Call) -> Answer:
            is_go = call.program == "go"
            return Answer(out=b"example.com/a\n") if is_go else tools(call, root)

        with answering(answer, real=["git", "yq"]):
            found = notices_owed.declared()
            aimed = {name: targets.declared(name) for name in notices_owed.OWED}
    assert aimed == {
        language: [s.target for of, s in found if of == language]
        for language in notices_owed.OWED
    }
    assert found == [
        Declared("go", notices.Shipment(["example.com/a"], "linux-amd64")),
        Declared("rust", notices.Shipment(["tool"], APPLE)),
        Declared("rust", notices.Shipment(["glue"], "wasm32-unknown-unknown")),
    ]


@pytest.mark.parametrize(
    ("classes", "stated", "status", "said"),
    [
        (
            "rust-binary",
            'binary-targets = "sparc"',
            2,
            (
                "cannot read the declared release targets — .github/canon.toml"
                " publish.yml: rust-binary target 'sparc' has no known runner platform"
            ),
        ),
        (
            "",
            "",
            2,
            (
                "cannot read the declared release targets — .github/canon.toml"
                " publish.yml classes: '' is not a comma-separated string"
            ),
        ),
        (
            "wasm-npm",
            "crate-dir = 3",
            1,
            ".github/canon.toml publish.yml crate-dir is not a string",
        ),
        (
            "oci-image",
            "binary-crate = 3",
            1,
            ".github/canon.toml publish.yml binary-crate is not a string",
        ),
        (
            "pgrx-extension",
            'pg-majors = "18"\nextension-crate-dir = "a\\u0000"',
            1,
            ".github/canon.toml publish.yml extension-crate-dir is not a path",
        ),
        ("pgrx-extension", 'pg-majors = "x"', 1, "x is not a PG major"),
    ],
)
def test_an_input_no_shipment_can_be_read_from_is_refused(
    classes: str, stated: str, status: int, said: str
) -> None:
    """By the file, the table and the input, before a graph is asked for."""
    did, calls = judge(planted(publish(classes, stated)))
    assert did.status == status
    assert f"{TASK}: {said}\n" in did.err
    assert platforms(calls) == []
