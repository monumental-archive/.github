"""belt/release/targets.py: what a repository's releases build for (#3853).

The readers in process, what each gives and what it refuses, then the
targets of planted `.github/canon.toml` files, over the canon's real
publish.yml and continuous.yml.
"""

from typing import TYPE_CHECKING

import pytest

from belt import canon_files, findings
from belt.release import matrix, targets
from tests.support import trees

if TYPE_CHECKING:
    from pathlib import Path

MUSL = ["x86_64-unknown-linux-musl", "aarch64-unknown-linux-musl"]
GNU = ["x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"]
APPLE = ["x86_64-apple-darwin", "aarch64-apple-darwin"]
MSVC = "x86_64-pc-windows-msvc"
WASM = "wasm32-unknown-unknown"


def publish(tmp_path: Path, inputs: str) -> Path:
    """Write a canon publish.yml whose `workflow_call` declares `inputs`.

    Returns:
        Its path.

    """
    path = tmp_path / "publish.yml"
    path.write_text(f'"on":\n  workflow_call:\n{inputs}')
    return path


TARGET_INPUTS = (
    "    inputs:\n"
    "      binary-targets:\n"
    "        default: x86_64-apple-darwin # the one\n"
    "      go-targets:\n"
    "        type: string\n"
    "        default: 'darwin-arm64'\n"
)


def test_the_canon_defaults_are_read(tmp_path: Path) -> None:
    """Each input's default as YAML holds it, and no key for one with none."""
    more = (
        "      dry-run:\n        default: false\n"
        "      classes:\n        required: true\n"
    )
    got = targets.canon_defaults(publish(tmp_path, TARGET_INPUTS + more))
    assert got == {
        "binary-targets": "x86_64-apple-darwin",
        "go-targets": "darwin-arm64",
        "dry-run": False,
    }


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('"on":\n  push:\n', id="no workflow_call"),
        pytest.param('"on":\n  workflow_call:\n', id="no inputs"),
        pytest.param("name: publish\n", id="no on"),
        pytest.param(
            '"on":\n  workflow_call:\n  workflow_dispatch:\n' + TARGET_INPUTS,
            id="inputs of another trigger",
        ),
    ],
)
def test_a_workflow_that_takes_no_input_has_no_default(
    tmp_path: Path, text: str
) -> None:
    """Another trigger's are not a caller's to leave out."""
    path = tmp_path / "publish.yml"
    path.write_text(text)
    assert targets.canon_defaults(path) == {}


@pytest.mark.parametrize(
    "value", ["a", "a,b", "a, b", " a,b,", "a,,b", ",a", ",", "a\nb", "a,b\nc,d"]
)
def test_the_check_and_the_build_split_one_value_alike(value: str) -> None:
    """What the build would refuse or leave out is judged as it reads it."""
    assert targets.fields(value, "w") == targets.split(value)


@pytest.mark.parametrize(
    "value", ["", "  ", "\na", "${{ x }}", "a,${{ x }}", None, True, 18, ["a"]]
)
def test_what_names_no_list_is_refused(value: object) -> None:
    """Nothing named, an expression, or no string: refused, by name."""
    with pytest.raises(findings.RefusedError) as refused:
        targets.fields(value, "w")
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        f"{targets.UNREADABLE} — w: {value!r} is not a comma-separated string",
        targets.DECLARE,
        2,
    )


def test_the_targets_of_a_class_name_their_platforms() -> None:
    """Each once, by the build's own table; one it lacks is refused."""
    declared = "darwin-arm64, linux-amd64,darwin-arm64"
    assert targets.binary("go-binary", declared, "wf") == {
        "darwin-arm64": "macos-arm64",
        "linux-amd64": "linux-x64",
    }
    with pytest.raises(findings.RefusedError) as refused:
        targets.binary("rust-binary", declared, "wf")
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        (
            f"{targets.UNREADABLE} — wf: rust-binary target 'darwin-arm64' has no known"
            " runner platform"
        ),
        targets.DECLARE,
        2,
    )


def declared(language: targets.Language, tables: str) -> list[str]:
    """Read a language's targets in a repository of these tables.

    Returns:
        The targets.

    """
    text = f'default-branch = "main"\n{tables}'
    with trees.standing({canon_files.VALUES: text}):
        return targets.declared(language)


def release(classes: str, *inputs: str) -> str:
    """Write the table of a release.

    Returns:
        Its text.

    """
    table = f'[workflows."publish.yml"]\nclasses = "{classes}"\n'
    return table + "".join(f"{line}\n" for line in inputs)


STREAM = '[workflows."continuous.yml"]\n'
IMAGE = 'binary-crate = "crates/tool"'


@pytest.mark.parametrize(
    ("tables", "rust", "go"),
    [
        (release("rust-binary"), [*MUSL, *APPLE], []),
        (release("rust-binary", f'binary-targets = "{MSVC}"'), [MSVC], []),
        (
            release("go-binary"),
            [],
            ["linux-amd64", "linux-arm64", "darwin-amd64", "darwin-arm64"],
        ),
        (release("go-binary", 'go-targets = "linux-arm64"'), [], ["linux-arm64"]),
        (release("wasm-npm"), [WASM], []),
        (release("pgrx-extension", 'pg-majors = "17,18"'), GNU, []),
        (release("oci-image", IMAGE), MUSL, []),
        (release("oci-image"), [], []),
        (release("rust-crate"), [], []),
        (STREAM + IMAGE, MUSL, []),
        (STREAM, [], []),
        (f"{release('wasm-npm,oci-image', IMAGE)}{STREAM}{IMAGE}", [WASM, *MUSL], []),
        ("[workflows]\n", [], []),
    ],
)
def test_each_class_builds_for_its_targets(
    tables: str, rust: list[str], go: list[str]
) -> None:
    """An input left out is the canon's default, and each target is once."""
    assert (declared("rust", tables), declared("go", tables)) == (rust, go)


def test_a_repository_with_no_values_file_builds_for_none() -> None:
    """It ships nothing the canon's workflows build."""
    with trees.standing({"README.md": "none\n"}):
        assert targets.stated() == []
        assert targets.declared("rust") == []


def test_a_class_is_stated_with_its_inputs_and_where() -> None:
    """The table's own over the defaults, for a refusal to name."""
    text = f'default-branch = "main"\n{release("wasm-npm")}{STREAM}{IMAGE}\n'
    with trees.standing({canon_files.VALUES: text}):
        first, stream = targets.stated()
    assert (first.cls, first.where, first.inputs["crate-dir"]) == (
        "wasm-npm",
        ".github/canon.toml publish.yml",
        ".",
    )
    assert (stream.cls, stream.where, stream.inputs["binary-crate"]) == (
        "oci-image",
        ".github/canon.toml continuous.yml",
        "crates/tool",
    )


@pytest.mark.parametrize(
    ("tables", "said"),
    [
        (release(""), "classes: '' is not a comma-separated string"),
        (
            release("rust-binary", 'binary-targets = ""'),
            "binary-targets: '' is not a comma-separated string",
        ),
    ],
)
def test_a_table_that_names_nothing_is_refused(tables: str, said: str) -> None:
    """By the file, the table and the input."""
    with pytest.raises(findings.RefusedError) as refused:
        declared("rust", tables)
    where = ".github/canon.toml publish.yml"
    assert str(refused.value) == f"{targets.UNREADABLE} — {where} {said}"


def test_every_arch_the_matrix_builds_an_extension_on_has_a_target() -> None:
    """One table names the runner of each arch, the other its target."""
    assert list(targets.PGRX_TARGETS) == list(matrix.PGRX_ARCHES)
