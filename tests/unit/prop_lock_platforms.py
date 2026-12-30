"""lock_platforms.py's readers, on targets and configs nobody wrote down.

The properties of `test_lock_platforms.py`'s fixed rows (#1548), over
generated target lists and tool configs:

- Invariance (V): a list of targets reads as the same targets in every
  form YAML writes a string in (#3431).
- Refusal (R): `fields` reads any string as the build does, or refuses
  it by name.
- Invariance (V): an `os` restriction excludes exactly the platforms
  it does not name, and only where it is the locked version's.
- Round trip (T): each pin of a config is a row, and each lock entry its
  platforms, in every form either is written in.
- Invariance (V): `main` is red on exactly the platforms the stub's build
  runs on that a configured tool installs on and is not locked for.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import operator
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, publish_stub
from belt import lock_platforms as lp
from belt.release import matrix
from tests.support import prop_toml, trees
from tests.support import shared as support
from tests.support.ended import ended

VALUE = st.from_regex(r"[a-z0-9][a-z0-9_.,-]{0,20}", fullmatch=True)
PUBLISH = "monumental-archive/.github/.github/workflows/publish.yml@0123abcd # v1.0.0"


# One list, in every form YAML writes a string in.
FORMS = (
    "{0}",
    "'{0}'",
    '"{0}" # why',
    "\n        {0}",
    ">-\n        {0}",
    ">\n        {0}",
    "|\n        {0}",
    "|-\n        {0}",
)


@given(st.lists(VALUE, min_size=1, max_size=5), st.sampled_from(FORMS))
def test_a_list_reads_the_same_in_every_form(names: list[str], form: str) -> None:
    """The fields the build reads, whatever the style."""
    listed = ",".join(f"t-{name}" for name in names)
    text = (
        f"jobs:\n  publish:\n    uses: {PUBLISH}\n    with:\n"
        f"      binary-targets: {form.format(listed)}\n"
    )
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "release.yml"
        path.write_text(text)
        ((value,),) = [call.values() for call in publish_stub.publish_calls(path)]
    assert lp.fields(value, "w") == matrix.split(listed)


@given(st.text(max_size=60))
def test_any_string_is_read_as_the_build_reads_it_or_refused(value: str) -> None:
    """A refusal, ending 2, where nothing is named or an expression is."""
    if matrix.split(value) and "${{" not in value:
        assert lp.fields(value, "w") == matrix.split(value)
        return
    with pytest.raises(findings.RefusedError) as refused:
        lp.fields(value, "w")
    assert refused.value.status == 2


OS = st.sampled_from(["linux", "macos", "windows"])
ARCH = st.sampled_from(["x64", "arm64"])
VERSION = st.sampled_from(["1.0", "2.0", "latest"])
# What an `os` list may hold: an OS alone, or with an architecture either way.
ALLOWED = st.lists(OS | st.builds("{}{}{}".format, OS, st.sampled_from("-/"), ARCH))
ROWS = st.lists(st.tuples(st.none() | VERSION, st.none() | ALLOWED), max_size=3)


@given(ROWS, VERSION, OS, ARCH)
@example([("1.0", ["macos/arm64"]), ("2.0", None)], "1.0", "macos", "x64")
@example([("latest", ["linux"])], "1.0", "macos", "x64")
def test_only_a_restriction_of_the_locked_version_excludes(
    rows: list[tuple[str | None, list[str] | None]],
    version: str,
    os_name: str,
    arch: str,
) -> None:
    """The rows of that version, else the only row; one free row installs."""
    held = [allowed for named, allowed in rows if named == version]
    if not held and len(rows) == 1:
        held = [rows[0][1]]
    named = {os_name, f"{os_name}-{arch}", f"{os_name}/{arch}"}
    excluded = bool(held) and all(
        allowed is not None and named.isdisjoint(allowed) for allowed in held
    )
    assert lp.installs_on(rows, version, f"{os_name}-{arch}") == (not excluded)


# One `[tools]` element as it is written, and as it is read.
Element = tuple[object, tuple[str | None, list[str] | None]]


def table(version: str | None, allowed: object) -> Element:
    """Write an element as a table, an `os` that is no list restricting nothing.

    Returns:
        The table, and its row.

    """
    written: dict[str, object] = {} if version is None else {"version": version}
    if allowed is not None:
        written["os"] = allowed
    listed = [str(each) for each in allowed] if decoded.is_array(allowed) else None
    return written, (version, listed)


ELEMENT: st.SearchStrategy[Element] = st.one_of(
    VERSION.map(lambda version: (version, (version, None))),
    st.builds(table, st.none() | VERSION, st.none() | ALLOWED | st.text(max_size=4)),
)


@given(st.dictionaries(VALUE, st.lists(ELEMENT, max_size=3), max_size=3))
def test_each_pin_of_a_config_is_a_row(tools: dict[str, list[Element]]) -> None:
    """One element alone, or in an array."""
    pins: dict[str, object] = {
        tool: listed[0][0] if len(listed) == 1 else [written for written, _ in listed]
        for tool, listed in tools.items()
    }
    text = prop_toml.written({"tools": pins}).encode()
    want = {tool: [row for _, row in listed] for tool, listed in tools.items()}
    assert support.from_file(lp.configured, text) == want


KEYS = st.sets(st.builds("{}-{}".format, OS, ARCH), max_size=3)


@given(
    st.lists(st.tuples(st.sampled_from(["a", "b"]), VERSION, KEYS, KEYS), max_size=4)
)
def test_each_locked_entry_with_platforms_is_read(
    drawn: list[tuple[str, str, set[str], set[str]]],
) -> None:
    """Its platforms by dotted key, nested table, or both."""
    tools: dict[str, object] = {}
    for tool, version, dotted, nested in drawn:
        listed = tools.setdefault(tool, [])
        assert isinstance(listed, list)
        listed.append(
            {"version": version, "platforms": dict[str, object].fromkeys(nested, {})}
            | {f"platforms.{key}": {} for key in dotted}
        )
    want = [
        (tool, version, dotted | nested)
        for tool, version, dotted, nested in sorted(drawn, key=operator.itemgetter(0))
        if dotted | nested
    ]
    text = prop_toml.written({"tools": tools}).encode()
    found = support.from_file(lp.lock_entries, text)
    assert sorted(found, key=operator.itemgetter(0)) == want


@given(prop_toml.document("tools"))
def test_any_lock_is_read_or_refused(doc: dict[str, object]) -> None:
    """A tool's entries that are no tables are named."""
    text = prop_toml.written(doc).encode()
    with contextlib.suppress(decoded.UndecodableError):
        assert all(keys for _, _, keys in support.from_file(lp.lock_entries, text))


STUB = ".github/workflows/publish.yml"
CLASSES = {
    "rust-binary": "binary-targets",
    "go-binary": "go-targets",
    "rust-crate": None,
}
PLATFORMS = ["linux-x64", "linux-arm64", "macos-x64", "macos-arm64", "windows-x64"]
# Targets of a class, one of no class, and a value that is no list of them.
DECLARED = st.one_of(
    st.none(),
    st.lists(
        st.sampled_from([
            *matrix.TARGETS["rust-binary"][0],
            *matrix.TARGETS["go-binary"][0],
            "plan9-mips",
        ]),
        min_size=1,
        max_size=3,
        unique=True,
    ).map(",".join),
    st.just("${{ inputs.targets }}"),
)
# A tool: locked for these platforms, restricted to these, still configured.
Tool = tuple[set[str], list[str] | None, bool]
TOOLS: st.SearchStrategy[dict[str, Tool]] = st.dictionaries(
    st.sampled_from(["node", "aqua:o/r"]),
    st.tuples(
        st.sets(st.sampled_from(PLATFORMS), min_size=1),
        st.none() | st.lists(OS, min_size=1, max_size=2),
        st.booleans(),
    ),
)


UNDECLARED: dict[str, str | None] = {"binary-targets": None, "go-targets": None}


def stubbed(classes: list[str], declared: dict[str, str | None]) -> str:
    """Write the workflow that calls publish.yml.

    Returns:
        Its text.

    """
    lines = [f"      {name}: {json.dumps(v)}" for name, v in declared.items() if v]
    head = f"jobs:\n  publish:\n    uses: {PUBLISH}\n    with:\n"
    return "\n".join([f"{head}      classes: {','.join(classes)}", *lines, ""])


def owed(classes: list[str], declared: dict[str, str | None]) -> set[str] | None:
    """Work out the platforms a stub's build runs on.

    Returns:
        The platforms; None where a declaration cannot be read.

    """
    platforms: set[str] = set()
    for name in classes:
        key = CLASSES[name]
        if key is None:
            continue
        known, _ = matrix.TARGETS[name]
        value = declared[key]
        # publish.yml's own default: every target of the class but Windows'.
        targets = (
            value.split(",")
            if value
            else [t for t, on in known.items() if on != "windows-x64"]
        )
        if not {*targets} <= {*known}:
            return None
        platforms |= {known[target] for target in targets}
    return platforms


@given(
    classes=st.lists(
        st.sampled_from(sorted(CLASSES)), min_size=1, max_size=2, unique=True
    ),
    declared=st.fixed_dictionaries({
        "binary-targets": DECLARED,
        "go-targets": DECLARED,
    }),
    tools=TOOLS,
    absent=st.sampled_from([
        None,
        None,
        None,
        "mise.rust.toml",
        "mise.rust.lock",
        STUB,
    ]),
)
@example(
    classes=["rust-binary"], declared=UNDECLARED, tools={}, absent="mise.rust.toml"
)
@example(
    classes=["rust-binary"], declared=UNDECLARED, tools={}, absent="mise.rust.lock"
)
@example(classes=["rust-binary"], declared=UNDECLARED, tools={}, absent=STUB)
@example(classes=["rust-crate"], declared=UNDECLARED, tools={}, absent=None)
@example(
    classes=["rust-binary"],
    declared=UNDECLARED,
    tools={"node": ({"linux-x64"}, None, True)},
    absent=None,
)
def test_a_platform_a_build_runs_on_and_a_tool_is_not_locked_for_is_red(
    classes: list[str],
    declared: dict[str, str | None],
    tools: dict[str, Tool],
    absent: str | None,
) -> None:
    """2 where the declaration cannot be read, whatever the locks hold."""
    platforms = owed(classes, declared)
    pins: dict[str, object] = {
        tool: {"version": "1"} | ({} if allowed is None else {"os": allowed})
        for tool, (_, allowed, still) in tools.items()
        if still
    }
    entries: dict[str, object] = {
        tool: [{"version": "1"} | {f"platforms.{key}": {} for key in sorted(keys)}]
        for tool, (keys, _, _) in tools.items()
    }
    planting = {
        "mise.rust.toml": prop_toml.written({"tools": pins}),
        "mise.rust.lock": prop_toml.written({"tools": entries}),
        STUB: stubbed(classes, declared),
    }
    planting.pop(absent or "", None)
    with trees.standing(planting):
        status, out, err = ended("lint:lock-platforms", lambda: lp.main([]))
    if absent:
        said = {"mise.rust.toml": "mise config", "mise.rust.lock": "mise.lock"}
        skip = f"{lp.NAME}: no {said.get(absent, 'publish stub')}, skipped\n"
        assert (status, out, err) == (0, skip, "")
        return
    if platforms is None:
        assert (status, out) == (2, "")
        assert lp.TARGETS in err
        return
    missing = {
        key: sorted(
            tool
            for tool, (keys, allowed, still) in tools.items()
            if still
            and key not in keys
            and (allowed is None or key.split("-")[0] in allowed)
        )
        for key in platforms
    }
    red = {key: listed for key, listed in missing.items() if listed}
    assert (status, bool(out), bool(err)) == (
        (1, False, True) if red else (0, True, False)
    )
    resolved = {line for line in decoded.lines(err) if "mise lock --platform" in line}
    assert resolved == {
        f"    mise lock --platform {key} {' '.join(listed)}"
        for key, listed in red.items()
    }
    if not platforms:
        assert out.endswith("declares no binary class, skipped\n")
