"""gate_surface.py's derivation, on workspaces and stubs nobody wrote down.

The properties of `test_gate_surface.py`'s fixed rows (#1548), over
generated cargo packages and publish stubs:

- Invariance (V): a package's majors are its `pgNN` features, sorted,
  exactly when it depends on pgrx, whatever order its features and
  dependencies come in.
- Invariance (V): a stub's inputs read the same whatever comments,
  blank lines, quoting and folding surround them; the crates the stub names do
  not depend on the order or spacing of `classes`.
- Refusal (R): whatever object cargo metadata hands over, `surface`
  gives the crates, never an exception (#1555: a package or field of
  the wrong type raised). A document that is no object is refused by
  the read, belt/cargo_workspace.py, before it gets here (#2444).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import gate_surface as gs
from belt import publish_stub

NAME = st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True)
FEATURE = st.one_of(
    st.integers(10, 30).map("pg{}".format),
    st.sampled_from(["default", "pg_test", "pgx", "pg", "cshim"]),
)
CLASS = st.sampled_from([
    "rust-crate",
    "rust-binary",
    "pgrx-extension",
    "wasm-npm",
    "oci-image",
])


# pgNN features of a pgrx dependent, and nothing else.
@given(
    st.data(),
    st.lists(FEATURE, unique=True, max_size=6),
    st.lists(NAME, max_size=3),
    st.sampled_from(["pgrx", "plain"]),
)
def test_majors_are_the_pg_features(
    data: st.DataObject, features: list[str], deps: list[str], kind: str
) -> None:
    """Sorted majors, in any feature or dependency order."""
    pgrx = kind == "pgrx"
    names = [*deps, "pgrx"] if pgrx else [d for d in deps if d != "pgrx"]
    declared: dict[str, list[str]] = {
        f: [] for f in data.draw(st.permutations(features))
    }
    pkg = {
        "features": declared,
        "dependencies": [{"name": n} for n in data.draw(st.permutations(names))],
    }
    expected = sorted(
        int(f[2:]) for f in features if f[2:].isdecimal() and f.startswith("pg")
    )
    assert gs.majors(gs.package(pkg)) == (expected if pgrx else [])


def spelled(draw: st.DrawFn, value: str) -> str:
    """Write a value in one of the forms YAML reads as one line.

    Returns:
        What follows the key's colon, a comment perhaps after it.

    """
    note = draw(st.sampled_from(["", "  # why"]))
    return draw(
        st.sampled_from([
            f" {value}{note}",
            f" '{value}'{note}",
            f' "{value}"{note}',
            f"{note}\n        {value}",
            f" >-{note}\n        {value}",
            f" >{note}\n        {value}",
            f" |{note}\n        {value}",
        ])
    )


def draw_stub(draw: st.DrawFn) -> tuple[str, dict[str, str]]:
    """Write a publish stub whose one job calls publish.yml.

    Returns:
        The stub and the inputs it states.

    """
    keys = draw(
        st.dictionaries(
            st.sampled_from(gs.READ),
            st.one_of(
                NAME.map("x{}".format), st.integers(10, 30).map(str), st.just("15,16")
            ),
            min_size=1,
        )
    )
    lines = ["jobs:", "  publish:", "    uses: $/.github/workflows/publish.yml # v1"]
    lines.append("    with:" + draw(st.sampled_from(["", "  # inputs"])))
    for key, value in keys.items():
        note = draw(st.sampled_from(["", "      # a note"]))
        lines += [note, f"      {key}:{spelled(draw, value)}"]
    lines.append("    secrets: inherit")
    return "\n".join(lines) + "\n", keys


stub = st.composite(draw_stub)


# The stub's inputs, as written.
@given(stub())
def test_inputs_read_back(drawn: tuple[str, dict[str, str]]) -> None:
    """Comments, blanks, quotes and folding change nothing."""
    text, keys = drawn
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "publish.yml"
        path.write_text(text)
        calls = publish_stub.publish_calls(path)
    assert [gs.stated(call) for call in calls] == [(keys, [])]


@given(
    st.data(),
    st.lists(CLASS, unique=True, min_size=1),
    st.lists(
        st.fixed_dictionaries({
            "name": NAME,
            "dir": st.sampled_from(["", "a", "b/c"]),
        }),
        max_size=5,
    ),
)
def test_published_does_not_depend_on_spelling(
    data: st.DataObject,
    classes: list[str],
    records: list[dict[str, str]],
) -> None:
    """Order and spaces of the list change nothing."""
    surface = [gs.Crate(r["name"], r["name"], (), r["dir"]) for r in records]

    def spell(items: list[str]) -> str:
        return ",".join(f" {i} " for i in data.draw(st.permutations(items)))

    one = gs.published(
        {"classes": ",".join(classes), "crate-dir": "a"},
        surface,
    )
    two = gs.published(
        {"classes": spell(classes), "crate-dir": "a/"},
        surface,
    )
    assert one == two


SCALAR = st.none() | st.booleans() | st.integers() | st.text(max_size=8)


def nested(inner: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Wrap values in an array or an object.

    Returns:
        The strategy one level deeper.

    """
    return st.lists(inner, max_size=3) | st.dictionaries(
        st.text(max_size=8), inner, max_size=3
    )


JSON = st.recursive(SCALAR, nested, max_leaves=10)
PACKAGE = st.fixed_dictionaries(
    {},
    optional={
        "id": st.one_of(NAME, JSON),
        "name": st.one_of(NAME, JSON),
        "version": st.one_of(st.just("0.1.0"), JSON),
        "features": st.one_of(st.dictionaries(FEATURE, st.just([])), JSON),
        "dependencies": st.one_of(
            st.lists(st.fixed_dictionaries({"name": NAME})), JSON
        ),
        "manifest_path": st.one_of(st.just("/ws/a/Cargo.toml"), JSON),
    },
)
METADATA = st.fixed_dictionaries(
    {},
    optional={
        "workspace_root": st.one_of(st.just("/ws"), JSON),
        "workspace_members": st.one_of(st.lists(st.one_of(NAME, JSON)), JSON),
        "packages": st.one_of(st.lists(st.one_of(PACKAGE, JSON), max_size=3), JSON),
    },
)


DOCUMENT = st.one_of(st.dictionaries(st.text(), JSON), METADATA)


# Any metadata object, a package that is not an object among them: the
# surface, never a crash.
@given(DOCUMENT)
@example({"packages": [1], "workspace_members": []})
def test_surface_answers_any_document(doc: dict[str, object]) -> None:
    """Crates, each named, whatever the object holds."""
    crates = gs.surface(doc)
    assert all(crate.name and crate.spec for crate in crates)
