"""notices_owed.py, on any inputs a repository's `.github/canon.toml` holds.

The properties of `test_notices_owed.py`'s fixed rows (#3853), over
generated tables, in its planted repository:

- V: `declared` gives each class's shipments for the inputs the tables
  state, an input left out taking the default publish.yml or continuous.yml
  declares, and each shipment once, whichever tables share it.
- R: an input of any value TOML can write is read, or refused by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import functools
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, notices_owed, workflow_yaml
from belt.notices_owed import Declared
from belt.release import notices, targets
from tests.support import prop_toml, trees
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.unit import test_notices_owed as rows

if TYPE_CHECKING:
    from pathlib import Path

DOCUMENT = workflow_yaml.document
type Inputs = dict[str, object]
type Found = list[Declared] | findings.RefusedError


@functools.cache
def document(path: Path) -> dict[str, object]:
    """Read a workflow of the canon's once for the run: no example changes one.

    Returns:
        The document.

    """
    return DOCUMENT(path)


def declared(tables: dict[str, Inputs]) -> Found:
    """Read the shipments of the planted repository, its tables these.

    Returns:
        The shipments, or the refusal.

    """
    written = prop_toml.written({"default-branch": "main", "workflows": tables})
    files = rows.planted("") | {".github/canon.toml": written}
    with (
        pytest.MonkeyPatch.context() as patched,
        trees.standing(files) as root,
    ):

        def answer(call: Call) -> Answer:
            is_go = call.program == "go"
            return Answer(out=b"example.com/a\n") if is_go else rows.tools(call, root)

        patched.setattr(workflow_yaml, "document", document)
        with answering(answer, real=["git", "yq"]):
            return outcome(notices_owed.declared)


def stated(**inputs: st.SearchStrategy[str]) -> st.SearchStrategy[Inputs]:
    """Draw a table's inputs, each stated or left out.

    Returns:
        The strategy.

    """
    return st.fixed_dictionaries(
        {}, optional=dict[str, st.SearchStrategy[object]](inputs)
    )


def lists(cls: str) -> st.SearchStrategy[str]:
    """Draw a list of a class's targets, as a caller writes one.

    Returns:
        The strategy.

    """
    known = sorted(targets.TARGETS[cls][0])
    listed = st.lists(st.sampled_from(known), min_size=1, unique=True)
    return st.builds(str.join, st.sampled_from([",", ", "]), listed)


MAJORS = st.lists(st.integers(13, 19).map(str), min_size=1, unique=True)
CRATE = st.sampled_from(["", "crates/tool"])
CLASSES = ("rust-crate", "rust-binary", "go-binary", "oci-image", "wasm-npm")
RELEASE = st.builds(
    lambda classes, inputs: inputs | {"classes": ",".join(classes)},
    st.lists(st.sampled_from(CLASSES), min_size=1, unique=True),
    stated(**{
        "binary-targets": lists("rust-binary"),
        "go-targets": lists("go-binary"),
        "binary-crate": CRATE,
    }).map(lambda inputs: inputs | {"crate-dir": "crates/glue"}),
)
EXTENSION = MAJORS.map(
    lambda majors: {
        "classes": "pgrx-extension",
        "extension-crate-dir": "crates/extension",
        "pg-majors": ",".join(majors),
    }
)
STREAM = stated(**{"binary-crate": CRATE})
# What a target's name is made of where the default names it.
DEFAULTS = {
    "binary-targets": (
        "x86_64-unknown-linux-musl,aarch64-unknown-linux-musl,"
        "x86_64-apple-darwin,aarch64-apple-darwin"
    ),
    "go-targets": "linux-amd64,linux-arm64,darwin-amd64,darwin-arm64",
    "binary-crate": "",
}


def ships(cls: str, table: Inputs) -> list[tuple[targets.Language, str, str, str]]:
    """Work out what a class ships of the planted repository.

    Returns:
        Each shipment's language, package, target and features.

    """
    inputs = {name: str(value) for name, value in (DEFAULTS | table).items()}
    match cls:
        case "rust-binary":
            listed = inputs["binary-targets"].replace(" ", "").split(",")
            return [("rust", "tool", target, "") for target in listed]
        case "go-binary":
            listed = inputs["go-targets"].replace(" ", "").split(",")
            return [("go", "example.com/a", target, "") for target in listed]
        case "oci-image":
            arches = rows.MUSL if inputs["binary-crate"] else []
            return [("rust", "tool", target, "") for target in arches]
        case "wasm-npm":
            return [("rust", "glue", "wasm32-unknown-unknown", "")]
        case "pgrx-extension":
            return [
                ("rust", "edtf_pg", f"{arch}-unknown-linux-gnu", f"pg{major}")
                for major in inputs["pg-majors"].split(",")
                for arch in ("x86_64", "aarch64")
            ]
        case _:
            return []


@given(st.none() | RELEASE | EXTENSION, st.none() | STREAM)
@example(None, None)
@example({"classes": "rust-crate"}, {"binary-crate": "crates/tool"})
@example({"classes": "rust-binary"}, {"binary-crate": "crates/tool"})
def test_every_shipment_the_tables_declare_is_read_once(
    release: Inputs | None, stream: Inputs | None
) -> None:
    """V, in the order the tables' classes are in, the release's first."""
    tables = {"publish.yml": release, "continuous.yml": stream}
    want: dict[tuple[targets.Language, str, str, str], None] = {}
    if release is not None:
        for cls in str(release["classes"]).split(","):
            want |= dict.fromkeys(ships(cls, release))
    if stream is not None:
        want |= dict.fromkeys(ships("oci-image", stream))
    found = declared({name: t for name, t in tables.items() if t is not None})
    assert found == [
        Declared(language, notices.Shipment([package], target, features))
        for language, package, target, features in want
    ]


INPUTS = {
    "classes": "rust-binary,go-binary,oci-image,wasm-npm,pgrx-extension",
    "binary-targets": "aarch64-apple-darwin",
    "go-targets": "linux-amd64",
    "binary-crate": "crates/tool",
    "crate-dir": "crates/glue",
    "extension-crate-dir": "crates/extension",
    "pg-majors": "18",
}


@given(st.sampled_from(sorted(INPUTS)), prop_toml.VALUE | st.text(max_size=8))
@example("crate-dir", "\0")
@example("extension-crate-dir", "\0")
@example("binary-crate", "crates")
@example("pg-majors", 18)
@example("classes", "unknown")
def test_any_value_of_an_input_is_read_or_refused(name: str, value: object) -> None:
    """R: a refusal ends the task with its words, and no other error leaves."""
    found = declared({"publish.yml": INPUTS | {name: value}})
    if isinstance(found, findings.RefusedError):
        assert str(found)
    else:
        assert all(shipment.shipment.packages for shipment in found)
