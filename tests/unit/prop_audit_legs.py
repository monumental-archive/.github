"""audit_legs.py's answers, on trees and manifests nobody wrote down.

The properties of `test_audit_legs.py`'s fixed rows (#3664), over drawn
manifests, trees and first steps:

- Refusal (R): a fuzz manifest gives its `[[bin]]` names in order, or is
  refused where one is not a table with a string name.
- Invariance (V): a tree's fuzz targets are the bins its manifest names,
  then each `func Fuzz…(… *testing.F)` of a tracked `_test.go` a module
  owns, wherever it is and whatever else the file holds; a file that is
  not UTF-8, or no TOML, is refused by its name, and so are two targets
  of one leg.
- Invariance (V): a leg's name holds one character for each of the
  target's, a lower-case letter, a digit or `-`.
- Invariance (V): the command prints one output for each job, in order,
  false exactly where the first step skips, then each matrix's list.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import posixpath
import unicodedata

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import audit_legs, decoded, findings, launcher
from belt.skipped import Skip
from tests.support import trees
from tests.support.answering import Answer, answering
from tests.support.prop_json import JSON
from tests.support.prop_toml import written

NAME = st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True)
# A manifest's bins: right, nearly right, and anything.
BIN: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"name": st.text(max_size=8)}, optional={"path": JSON}
)
BINS: st.SearchStrategy[object] = st.one_of(
    st.lists(BIN, max_size=4),
    st.lists(BIN | st.fixed_dictionaries({"name": JSON}) | JSON, max_size=4),
    JSON,
)
MANIFEST: st.SearchStrategy[dict[str, object]] = st.one_of(
    st.just({}), st.fixed_dictionaries({"bin": BINS})
)


def named(entry: object) -> str | None:
    """Read a bin's name, as cargo needs one.

    Returns:
        The name, or None where the entry has none that is a string.

    """
    name = entry.get("name") if decoded.is_object(entry) else None
    return name if isinstance(name, str) else None


@given(MANIFEST)
def test_a_manifest_gives_its_names_or_is_refused(manifest: dict[str, object]) -> None:
    """Every bin's name in order, or no answer at all."""
    bins = manifest.get("bin", [])
    names = [named(entry) for entry in bins] if decoded.is_array(bins) else [None]
    if None in names:
        with pytest.raises(decoded.UndecodableError, match=r"^\[\[bin\]\]"):
            audit_legs.bin_names(manifest)
    else:
        assert audit_legs.bin_names(manifest) == names


# A directory of the tree, `.` its root; a module or a package may be at any.
DIRECTORY = st.lists(
    st.sampled_from(["a", "b", "vendor", "a b"]), max_size=3
).map(lambda parts: "/".join(parts) or ".")
# What follows `Fuzz` in a name, as Go has letters and digits: of any script.
IDENTIFIER = st.text(
    st.just("_")
    | st.characters(categories=["L", "N"]).filter(
        lambda char: char.isalpha() or char.isdecimal()
    ),
    max_size=4,
)


def draw_line(draw: st.DrawFn) -> tuple[str, str | None]:
    """Draw one line of a Go test file.

    Returns:
        The line, and the fuzz target it declares, if it does.

    """
    rest = draw(IDENTIFIER)
    name = f"Fuzz{rest}"
    parameter = draw(st.sampled_from(["f", "_", "fz1"]))
    # Go reads a name whose next letter is lower-case as no fuzz test.
    is_target = not rest or unicodedata.category(rest[0]) != "Ll"
    return draw(
        st.sampled_from([
            (f"func {name}({parameter} *testing.F) {{", name if is_target else None),
            (f"func {name}({parameter} *testing.T) {{", None),
            (f"func Test{rest}({parameter} *testing.F) {{", None),
            (f"\tfunc {name}({parameter} *testing.F) {{", None),
            (f"// func {name}({parameter} *testing.F) {{", None),
            (f"func {name}() {{", None),
            ("", None),
        ])
    )


LINES = st.lists(st.composite(draw_line)(), max_size=5)
# None is a file whose bytes are no UTF-8.
TESTS = st.dictionaries(
    st.tuples(DIRECTORY, st.sampled_from(["x_test.go", "y_test.go", "x.go"])),
    st.one_of(LINES, LINES, LINES, st.none()),
    max_size=5,
)


def owner(package: str, modules: set[str]) -> str | None:
    """Walk up from a package to the first directory that is a module.

    Returns:
        The module's directory, or None where there is none.

    """
    while package not in modules:
        if package == ".":
            return None
        package = posixpath.dirname(package) or "."
    return package


def vendored(directory: str) -> bool:
    """Say whether a directory is a dependency's, not the repository's.

    Returns:
        True under any `vendor/`.

    """
    return "vendor" in directory.split("/")


@given(
    st.one_of(st.none(), st.lists(NAME, max_size=3), st.just("[[bin")),
    st.sets(DIRECTORY, max_size=3),
    TESTS,
)
@example(None, {"."}, {("a", "x_test.go"): [("func Fuzz(f *testing.F) {", "Fuzz")]})
def test_a_tree_s_targets_are_the_ones_it_declares(
    bins: list[str] | str | None,
    modules: set[str],
    tests: dict[tuple[str, str], list[tuple[str, str | None]] | None],
) -> None:
    """The matrix is each bin, then each Go target a module owns, once."""
    tree: dict[str, bytes] = {
        posixpath.normpath(f"{module}/go.mod"): b"module x\n" for module in modules
    }
    if bins is not None:
        broken = isinstance(bins, str)
        text = bins if broken else written({"bin": [{"name": name} for name in bins]})
        tree["fuzz/Cargo.toml"] = text.encode()
    expected: list[dict[str, str]] = [
        {"kind": "rust", "target": name, "leg": audit_legs.leg_name(name)}
        for name in (bins if isinstance(bins, list) else [])
    ]
    refused = "fuzz/Cargo.toml" if isinstance(bins, str) else None
    owned = {module for module in modules if not vendored(module)}
    by_path = {posixpath.normpath("/".join(at)): (at, tests[at]) for at in tests}
    for path in sorted(by_path, key=str.encode):
        (package, file), lines = by_path[path]
        found = lines or []
        tree[path] = (
            b"\xff" if lines is None else "\n".join(x for x, _ in found).encode()
        )
        module = None if vendored(package) else owner(package, owned)
        if module is None or not file.endswith("_test.go"):
            continue
        if lines is None:
            refused = refused or path
        for _, target in found:
            if target is None:
                continue
            short = target.removeprefix("Fuzz")
            leg = short if package == "." else f"{package}-{short}"
            expected.append({
                "kind": "go",
                "target": target,
                "leg": audit_legs.leg_name(leg),
                "package": package,
                "module": module,
            })
    legs = [target["leg"] for target in expected]
    shared = next((leg for at, leg in enumerate(legs) if leg in legs[:at]), None)
    with trees.standing(tree):
        if refused is None and shared is None:
            assert audit_legs.fuzz_targets() == expected
            return
        with pytest.raises(findings.RefusedError) as said:
            audit_legs.fuzz_targets()
    assert (said.value.subject, said.value.annotate) == (refused or "", True)
    if refused is None:
        both = [target["target"] for target in expected if target["leg"] == shared]
        assert str(said.value).startswith(f"two fuzz targets share the leg {shared}: ")
        assert f" {both[0]} in " in str(said.value)
        assert f", and {both[1]} in " in str(said.value)


@given(st.text(max_size=20))
@example("Kelvin \N{KELVIN SIGN}")
def test_a_leg_s_name_is_one_character_for_each_of_the_target_s(name: str) -> None:
    """ASCII letters and digits stay, lower-cased; any other is a dash."""
    leg = audit_legs.leg_name(name)
    kept = (c.lower() if c.isascii() and c.isalnum() else "-" for c in name)
    assert leg == "fuzz-" + "".join(kept)


# What a job's first step answers: its work, whatever that is, or its skip.
ANSWER: st.SearchStrategy[object] = st.one_of(
    st.text(min_size=1).map(Skip), st.lists(NAME), JSON
)
ENTRIES = st.lists(st.dictionaries(st.text(), st.text(), max_size=3), max_size=3)


@given(
    st.sampled_from(sorted(audit_legs.ASKS)),
    st.dictionaries(NAME, ANSWER, max_size=4),
    st.none() | ENTRIES,
)
def test_each_job_is_answered_once_in_order(
    workflow: str,
    asks: dict[str, object],
    entries: list[dict[str, str]] | None,
) -> None:
    """`false` only for a skip, the lists after the jobs, on one line each."""
    matrix = {} if entries is None else {"fuzz": ("targets", lambda: entries, "none")}
    wanted = [
        *(
            f"{job}={'false' if isinstance(answer, Skip) else 'true'}"
            for job, answer in asks.items()
        ),
        *([] if entries is None else [f"fuzz={'true' if entries else 'false'}"]),
    ]
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _: Answer()) as tools,
    ):
        steps = {job: (lambda answer=answer: answer) for job, answer in asks.items()}
        patched.setitem(audit_legs.ASKS, workflow, steps)
        patched.setattr(audit_legs, "MATRICES", {workflow: matrix})
        assert launcher.ended(lambda: audit_legs.main([workflow])) == 0
    printed = tools.out.removesuffix("\n").split("\n") if tools.out else []
    if entries is not None:
        assert json.loads(printed.pop().removeprefix("targets=")) == entries
    assert printed == wanted
