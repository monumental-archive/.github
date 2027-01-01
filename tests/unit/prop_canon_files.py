"""canon_files.py, the files the canon writes, on repositories nobody wrote.

The properties of `test_canon_files.py`'s fixed rows (#3655), over
generated held files, values files and trees. The masters are the
delivered ones, read through the package.

- T: what a held file keeps of its own (the version lefthook.yml names,
  what is below the marker of `.editorconfig` and of a mise config, all of
  CLAUDE.md but its one section) is in the rendering as it was, the rest
  is the master's, and a second rendering changes nothing. A renovate.json
  that extends the canon's preset is kept whole (#3884), and one of any
  other shape is refused by its name.
- T: a values file's branch, agreement and inputs read back from it, and from the
  workflow written from them, whose canon pins are the tree's.
- R: a values file of any other shape is refused by its name.
- V: after `fix` the tree is held, and `lint` names each file changed since
  and no other: one that differs, is gone, or is not tracked.
- V: the tree's pin is the first gate stub's, in git's order; and each
  workflow of the repository's with no table is named where it is a copy of
  a master, by its name or by what a job of it calls.
- V: in the canon's own tree a master that passes what the canon's workflow
  or action does not declare, or lacks what it requires, is named for each,
  and one that passes what it takes is not.
- V: a setting the canon decides is a finding in any other mise config, and
  one it does not decide is none.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import functools
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import (
    canon_files,
    decoded,
    findings,
    identity,
    selections,
    workflow_yaml,
)
from belt.canon_files import Held
from belt.project_licence import UnderivedError
from belt.publish_stub import inner
from tests.support import prop_toml, trees
from tests.support import prop_workflows as drawn
from tests.support.ended import ended
from tests.support.prop_damaged import broken
from tests.support.prop_json import JSON
from tests.support.prop_toml import VALUE

if TYPE_CHECKING:
    from tests.support.prop_workflows import Tree, Workflow

CANON = "monumental-archive/.github"
LINE = st.text(st.characters(codec="utf-8", exclude_characters="\r\n"), max_size=8)
LINES = st.lists(LINE, max_size=4)
# What ends a file's last line, where an editor did or did not.
LAST = st.sampled_from(["\n", ""])
SECTION = "## Code standard"
HEADING = st.sampled_from(["# Top", "## Next", "## Code standards"])
BRANCH = st.from_regex(r"(main|trunk|release/[a-z]{1,4}[.-][0-9])", fullmatch=True)
NAMED = st.sampled_from(["CLA.md", "docs/CLA.md"])
PIN = st.from_regex(r"[0-9a-f]{40} # v[0-9]\.[0-9]\.[0-9]", fullmatch=True)
# An input's value; the last two are what a master has a hole for.
INPUT = (
    st.text(max_size=100)
    | st.integers(-canon_files.EXACT, canon_files.EXACT)
    | st.booleans()
    | st.just("echo $default-branch")
    | PIN.map("uses: monumental-archive/.github/x@{}".format)
)


def scaffold(name: str) -> str:
    """Read the master of a file that is no workflow.

    Returns:
        Its text.

    """
    return (canon_files.SCAFFOLD / name).read_text()


@functools.cache
def takes() -> dict[str, dict[str, bool]]:
    """Read what each workflow with a master takes.

    Returns:
        Whether each input is required, by its name, by the workflow's.

    """
    return {
        name: canon_files.declared(str(call[2]), "inputs")
        if (call := canon_files.CALL.search(text))
        else {}
        for name, text in canon_files.masters().items()
    }


# T: what a held file keeps.
@given(
    st.lists(
        LINE
        | st.from_regex(r"    ref: v[0-9]\.[0-9](-rc\.1)?", fullmatch=True)
        | st.just("    ref: main"),
        max_size=4,
    ),
    LAST,
)
def test_the_version_a_held_lefthook_config_names_is_kept(
    lines: list[str], last: str
) -> None:
    """The first it names, or the master's own; nothing else is its."""
    held = "\n".join(lines) + last
    master = scaffold("lefthook.yml")
    named = [line for line in lines if line.startswith("    ref: v")]
    (own,) = [line for line in decoded.lines(master) if "ref: v" in line]
    want = master.replace(own, named[0]) if named else master
    for text in (held, want):
        assert canon_files.versioned(master, Held("lefthook.yml", text)) == want


@given(above=LINES, marked=st.booleans(), below=LINES, last=LAST)
def test_what_is_below_the_marker_is_kept(
    *, above: list[str], marked: bool, below: list[str], last: str
) -> None:
    """The master, the marker and those lines; no marker is a refusal."""
    marker = canon_files.MARKER
    held = "\n".join([*above, *([marker, *below] if marked else [])]) + last
    master = scaffold(".editorconfig")
    if held and not marked:
        with pytest.raises(UnderivedError) as refused:
            canon_files.marked(master, Held(".editorconfig", held))
        assert refused.value.subject == ".editorconfig"
        return
    own = "\n".join(below) + last if marked and below else ""
    text = canon_files.marked(master, Held(".editorconfig", held))
    assert text == f"{master}\n{marker}\n{own}"
    assert canon_files.marked(master, Held(".editorconfig", text)) == text


CONFIGS = ("mise.toml", "mise.rust.toml", "mise.pypi.toml", "mise.pgrx.toml")
# Where the canon's part of a mise config is not a table's: root keys alone.
CANONS_KEYS = ("include", "task_config")


@given(
    st.sampled_from(CONFIGS),
    PIN,
    st.none() | PIN,
    prop_toml.document("env"),
    st.dictionaries(st.sampled_from(["tools", "tasks", "min_version"]), VALUE),
)
def test_a_mise_config_keeps_what_is_below_the_marker(
    name: str,
    pinned: str,
    before: str | None,
    env: dict[str, object],
    own: dict[str, object],
) -> None:
    """Its part byte for byte and key for key, whatever pin the file held."""
    below = prop_toml.written({**own, **env})
    master = scaffold(name)
    parts = master.partition(f"{canon_files.MARKER}\n")
    old = canon_files.at("".join(parts[:2]), before)
    now = canon_files.at(master, pinned)
    text = canon_files.marked(now, Held(name, old + below))
    above, _, kept = text.partition(f"{canon_files.MARKER}\n")
    assert kept == below
    sha, _, version = pinned.partition(" # ")
    pins = [line for line in above.splitlines() if "?ref=" in line]
    assert len(pins) == parts[0].count("?ref=")
    assert all(line.endswith(f'?ref={sha}", # {version}') for line in pins)
    mine = decoded.load_toml(below.encode())
    canons = decoded.load_toml(above.encode())
    assert canons.keys() <= {*CANONS_KEYS}
    assert repr(decoded.load_toml(text.encode())) == repr(canons | mine)


def of_section(line: str) -> bool:
    """Say whether a line stays in the section it stands in.

    Returns:
        True for one that is no heading of the section's level or above.

    """
    return not line.startswith(("# ", "## "))


@given(
    LINES,
    st.none() | st.lists(LINE.filter(of_section), max_size=3),
    st.none() | st.tuples(HEADING, LINES),
    LAST,
)
def test_all_of_claude_md_but_the_section_is_kept(
    before: list[str],
    section: list[str] | None,
    after: tuple[str, list[str]] | None,
    last: str,
) -> None:
    """The section is the master's, where it stood or at the end."""
    rest = [after[0], *after[1]] if after else []
    old = [] if section is None else [SECTION, *section]
    held = "\n".join([*before, *old, *rest]) + last
    master = scaffold("CLAUDE.md")
    text = canon_files.sectioned(master, Held("CLAUDE.md", held))
    ours = master[master.index(SECTION) :]
    if not held:
        assert text == master
    elif section is None:
        assert text == f"{held}\n{ours}"
    else:
        kept = "".join(f"{line}\n" for line in before)
        tail = "\n" + "\n".join(rest) + last if rest else ""
        assert text == kept + ours + tail
    assert canon_files.sectioned(master, Held("CLAUDE.md", text)) == text


VERSION = st.from_regex(r"v[0-9]\.[0-9]\.[0-9](-rc\.1)?", fullmatch=True)
PRESET = VERSION.map(f"github>{CANON}#{{}}".format)
# What names the canon's preset and is not it at a version.
NEAR = st.sampled_from([
    f"github>{CANON}",
    f"github>{CANON}#main",
    f"github>{CANON}:other#v1.2.3",
    f"github>{CANON}x#v1.2.3",
    f"xgithub>{CANON}#v1.2.3",
])
OWN = st.dictionaries(
    st.sampled_from(["packageRules", "customManagers", "mise"]) | st.text(), JSON
)
EXTENDS = st.lists(PRESET | NEAR | JSON, max_size=3)


@given(
    OWN,
    st.none() | EXTENDS | JSON,
    st.sampled_from([None, 0, 2, "\t"]),
    st.sampled_from(["", "\n", "\n\n"]),
)
def test_a_renovate_config_is_kept_whole_or_refused(
    own: dict[str, object], extends: object, indent: int | str | None, last: str
) -> None:
    """Kept as written where its extends names the preset; else named."""
    config = {**own, **({} if extends is None else {"extends": extends})}
    held = Held("renovate.json", json.dumps(config, indent=indent) + last)
    master = scaffold("renovate.json")
    listed = config.get("extends", [])
    if not decoded.is_array(listed):
        with pytest.raises(decoded.UndecodableError) as unread:
            canon_files.extending(master, held)
        assert unread.value.subject == held.path
    elif any(re.fullmatch(rf"github>{CANON}#v[0-9].*", str(each)) for each in listed):
        assert canon_files.extending(master, held) == held.text
    else:
        with pytest.raises(UnderivedError) as refused:
            canon_files.extending(master, held)
        assert refused.value.subject == held.path


# T: a workflow written from its table.
def draw_inputs(draw: st.DrawFn, name: str) -> dict[str, object]:
    """Draw the inputs a workflow's table holds, every required one there.

    Returns:
        Each input's value by its name.

    """
    return {
        key: draw(INPUT)
        for key, required in takes()[name].items()
        if required or draw(st.booleans())
    }


@given(st.data(), BRANCH, st.none() | PIN)
def test_a_workflow_holds_its_tables_inputs_and_the_trees_pin(
    data: st.DataObject, branch: str, pinned: str | None
) -> None:
    """Its master, but for the `with:`, the branch and the canon's pins."""
    name = data.draw(st.sampled_from(sorted(takes())))
    inputs = data.draw(st.composite(draw_inputs)(name))
    master = canon_files.masters()[name]
    values = canon_files.Values(branch, None, {name: inputs})
    text = canon_files.stub(name, master, values, CANON, pinned)
    document = workflow_yaml.load_document(text.encode())
    want = workflow_yaml.load_document(
        master.replace("$default-branch", branch).encode()
    )
    for job in workflow_yaml.jobs(want).values():
        for held in (job, *workflow_yaml.steps(job)):
            uses = held.get("uses")
            if pinned and isinstance(uses, str) and uses.startswith(f"{CANON}/"):
                held["uses"] = f"{uses.partition('@')[0]}@{pinned.partition(' ')[0]}"
        if "uses" in job:
            job.pop("with", None)
            if inputs:
                job["with"] = inputs
    assert document == want


# T and R: the values file.
def draw_table(draw: st.DrawFn, name: str) -> object:
    """Draw a workflow's table, often one it takes.

    Returns:
        The table, or what stands in its place.

    """
    match draw(st.sampled_from(["taken"] * 5 + ["short", "more", "odd", "value"])):
        case "short":
            table = draw_inputs(draw, name) if name in takes() else {}
            return dict(list(table.items())[1:])
        case "more":
            return {"no-input": "x"}
        case "odd":
            return dict.fromkeys(takes().get(name, {}), draw(VALUE))
        case "value":
            return draw(VALUE)
        case _:
            return draw_inputs(draw, name) if name in takes() else {}


def draw_values(draw: st.DrawFn) -> dict[str, object]:
    """Draw a values file's table, often one that reads.

    Returns:
        The table.

    """
    document: dict[str, object] = {}
    if draw(st.integers(0, 9)):
        document["default-branch"] = draw(BRANCH | BRANCH | BRANCH | VALUE)
    if draw(st.integers(0, 9)):
        names = draw(
            st.lists(
                st.sampled_from([*sorted(takes()), "gate.yml"]), max_size=2, unique=True
            )
        )
        tables: object = {name: draw_table(draw, name) for name in names}
        document["workflows"] = tables if draw(st.integers(0, 9)) else draw(VALUE)
    if draw(st.booleans()):
        document["agreement"] = draw(NAMED | NAMED | NAMED | VALUE)
    if not draw(st.integers(0, 9)):
        document["branch"] = "main"
    return document


def holds(document: dict[str, object]) -> bool:
    """Say whether a values file's table is one the canon writes from.

    Returns:
        True when it holds its two keys, an agreement's path or none, and no
        other, and each table is a workflow's with a master, holding the inputs
        that workflow takes.

    """
    tables = document.get("workflows")
    agreement = document.get("agreement", "")
    return (
        document.keys() - {"agreement"} == {"default-branch", "workflows"}
        and isinstance(document["default-branch"], str)
        and isinstance(agreement, str)
        and "\0" not in agreement
        and decoded.is_object(tables)
        and all(
            name in takes()
            and decoded.is_object(table)
            and table.keys() <= takes()[name].keys()
            and all(
                isinstance(value, str)
                or (isinstance(value, int) and abs(value) <= canon_files.EXACT)
                for value in table.values()
            )
            and {key for key, required in takes()[name].items() if required}
            <= table.keys()
            for name, table in tables.items()
        )
    )


@given(
    st.composite(draw_values)(),
    st.sampled_from(["tracked"] * 5 + ["untracked", "gone", "not TOML"]),
)
def test_a_values_file_is_read_or_refused(
    document: dict[str, object], state: str
) -> None:
    """Its branch, agreement and tables as written, or a refusal naming it."""
    text = "x = \n" if state == "not TOML" else prop_toml.written(document)
    files = {canon_files.VALUES: text}
    held = {} if state == "untracked" else {**files}
    with trees.standing(
        dict.fromkeys(held) if state == "gone" else held,
        untracked=files if state == "untracked" else {},
    ):
        if state == "tracked" and holds(document):
            read = canon_files.values()
            assert read.branch == document["default-branch"]
            assert read.workflows == document["workflows"]
            named = document.get("agreement")
            assert read.agreement == (
                Path(str(named)) if "agreement" in document else None
            )
            return
        with pytest.raises(findings.RefusedError) as refused:
            canon_files.values()
    assert refused.value.subject == canon_files.VALUES


@given(st.data(), st.sampled_from(["no input", "no value", "none required"]))
def test_a_table_wrong_in_one_place_is_refused(data: st.DataObject, place: str) -> None:
    """The one input that is wrong, or is not there, is what it says."""
    names = [
        name
        for name, inputs in takes().items()
        if any(inputs.values() if place == "none required" else inputs)
    ]
    name = data.draw(st.sampled_from(names))
    table = data.draw(st.composite(draw_inputs)(name))
    if place == "no input":
        key, why = "no-input", " is no input of the workflow, which takes "
        table[key] = "x"
    elif place == "no value":
        key, why = data.draw(st.sampled_from(sorted(takes()[name]))), " is not a string"
        table[key] = data.draw(st.sampled_from([1.5, ["x"], {"x": "y"}]))
    else:
        key = next(key for key, required in takes()[name].items() if required)
        why = ", which the workflow requires"
        del table[key]
    text = prop_toml.written({"default-branch": "main", "workflows": {name: table}})
    with (
        trees.standing({canon_files.VALUES: text}),
        pytest.raises(decoded.UndecodableError) as refused,
    ):
        canon_files.values()
    lacks = f" lacks {key}" if place == "none required" else f".{key}"
    assert str(refused.value).startswith(f'workflows."{name}"{lacks}{why}')


# V: the tree.
def spdx(draw: st.DrawFn) -> str:
    """Draw a licence expression.

    Returns:
        It.

    """
    names = st.sampled_from(["MIT", "0BSD", "Apache-2.0", "GPL-2.0+"])
    join = draw(st.sampled_from([" OR ", " AND ", " WITH "]))
    return join.join(draw(st.lists(names, min_size=1, max_size=2)))


def draw_reuse(draw: st.DrawFn) -> tuple[str, bool | None]:
    """Draw a REUSE.toml.

    Returns:
        Its text, and whether a security statement is owed: None where
        the file leaves that undecided.

    """
    licences = draw(st.lists(st.composite(spdx)(), max_size=2, unique=True))
    named = draw(st.booleans())
    url = "https://github.com/org/"
    name = draw(st.from_regex(r"[A-Za-z0-9._-]{1,8}", fullmatch=True))
    head: dict[str, object] = (
        {"SPDX-PackageDownloadLocation": f"{url}{name}"} if named else {}
    )
    annotations: list[object] = [
        {"path": "**", "SPDX-License-Identifier": each} for each in licences
    ]
    text = prop_toml.written({**head, "annotations": annotations})
    if not licences:
        return text, False
    return text, True if named and len(licences) == 1 else None


def changes(written: list[str]) -> st.SearchStrategy[dict[str, str]]:
    """Draw what is done to some of the files the fixer wrote.

    Returns:
        The strategy: what is done, by the file.

    """
    done = st.sampled_from(["changed", "gone", "untracked"])
    return st.dictionaries(st.sampled_from(written), done, max_size=3)


@given(
    st.lists(st.sampled_from(["ci.yml", "release.yml", "scorecard.yml"]), max_size=1),
    st.none() | st.composite(draw_reuse)(),
    st.fixed_dictionaries(
        {},
        optional={
            **dict.fromkeys(
                (".editorconfig", "CLAUDE.md", "lefthook.yml", ".miserc.toml"),
                st.text(max_size=20),
            ),
            **dict.fromkeys(
                ("mise.toml", "mise.rust.toml", "mise.own.toml"),
                st.sampled_from(["", "# Ours.\n"]),
            ),
        },
    ),
    st.data(),
)
def test_lint_names_each_file_changed_since_fix_and_no_other(
    names: list[str],
    reuse: tuple[str, bool | None] | None,
    held: dict[str, str],
    data: st.DataObject,
) -> None:
    """What the fixer could not write is said by both; the rest is held."""
    tables: dict[str, object] = {name: {} for name in names}
    values = prop_toml.written({"default-branch": "main", "workflows": tables})
    stated = {"REUSE.toml": reuse[0]} if reuse else {}
    environments = [name for name in ("mise.rust.toml",) if name in held]
    marked = (".editorconfig", "mise.toml", "mise.rust.toml")
    left = [name for name in marked if held.get(name)]
    owed = reuse[1] if reuse else False
    if owed is None:
        left.append(canon_files.STATEMENT)
    written = [
        *canon_files.RENDERED,
        *environments,
        *([canon_files.STATEMENT] if owed else []),
        *(f"{canon_files.WORKFLOWS}{name}" for name in names),
    ]
    written = [name for name in written if name not in left]
    with trees.standing({canon_files.VALUES: values, **stated, **held}) as root:
        fixed = ended("fix:canon-files", lambda: canon_files.main(["fix"]))
        change = data.draw(changes(written))
        for name in written:
            if change.get(name) == "changed":
                (root / name).write_text(f"\n{(root / name).read_text()}")
        trees.git(root, "add", "-A", "-f")
        for name, how in change.items():
            if how == "gone":
                (root / name).unlink()
            elif how == "untracked":
                trees.git(root, "rm", "-q", "--cached", name)
        said = ended("lint:canon-files", lambda: canon_files.main(["lint"]))
    assert (fixed.status, fixed.err) == (0, "")
    assert re.findall(r"^fix:canon-files: (\S+): ", fixed.out, re.MULTILINE) == left
    assert f"fix:canon-files: {len(written)} file(s) are" in fixed.out
    # Its own text above a master's section is kept, and so is a Renovate
    # config's; an environment's config that is not tracked is none of the
    # canon's.
    kept = {
        *((name, "changed") for name in ("CLAUDE.md", "renovate.json")),
        *((name, "untracked") for name in environments),
    }
    red = {name for name, how in change.items() if (name, how) not in kept}
    named = re.findall(r"^lint:canon-files: (\S+): ", said.err, re.MULTILINE)
    assert sorted(named) == sorted({*red, *left})
    assert said.status == (1 if named else 0)


SETTINGS = ("locked", "pin", "cargo.binstall", "jobs", "cargo.registry_name")


@given(
    st.sampled_from([
        "mise.toml",
        "mise.rust.toml",
        ".config/mise/conf.d/own.toml",
        "sub/mise.toml",
    ]),
    st.dictionaries(st.sampled_from(SETTINGS), VALUE),
)
@example("mise.toml", {"locked": {}})
def test_a_setting_the_canon_decides_is_its_own(
    config: str, settings: dict[str, object]
) -> None:
    """Named in any config at the root; no other is, nor one that is a table."""
    tables: dict[str, object] = {}
    cargo: dict[str, object] = {}
    for key, value in settings.items():
        table, _, name = key.rpartition(".")
        (cargo if table else tables)[name] = value
    if cargo:
        tables["cargo"] = cargo
    with trees.standing({config: prop_toml.written({"settings": tables})}):
        said = ended("lint:canon-files", canon_files.overriding)
    decided = sorted(
        key
        for key in settings.keys() & {"locked", "pin", "cargo.binstall"}
        if not decoded.is_object(settings[key])
    )
    if decided and config != "sub/mise.toml":
        assert said.status == 1
        assert said.err.startswith(
            f"lint:canon-files: {config}: [settings] sets {', '.join(decided)}, "
        )
        assert said.err.count("lint:canon-files: ") == 1
    else:
        assert said == (0, "", "")


@given(prop_toml.document("settings"))
def test_settings_of_any_shape_are_read_or_refused(table: dict[str, object]) -> None:
    """A table is read; anything else is refused by its file."""
    with trees.standing({"mise.toml": prop_toml.written(table)}):
        said = ended("lint:canon-files", canon_files.overriding)
    if not decoded.is_object(table.get("settings", {})):
        why = "lint:canon-files: mise.toml: settings is not an object\n"
        assert said == (1, "", why)
    else:
        assert "is not an object" not in said.err


@given(
    st.dictionaries(st.sampled_from(canon_files.CANONS), st.text(max_size=20)),
    st.text(max_size=20),
)
def test_the_canons_own_tree_takes_its_mise_config_alone(
    held: dict[str, str], own: str
) -> None:
    """Whatever it held of those files; its other files are its own."""
    with trees.standing({
        identity.DECLARATION: "",
        "lefthook.yml": own,
        **held,
    }) as root:
        said = ended("fix:canon-files", lambda: canon_files.main(["fix"]))
        again = ended("fix:canon-files", lambda: canon_files.main(["fix"]))
        assert (root / "lefthook.yml").read_bytes() == own.encode()
        for name in canon_files.CANONS:
            assert (root / name).read_text() == scaffold(name)
    assert said.status == 0
    last = "fix:canon-files: 3 file(s) are the canon's rendering\n"
    assert said.out.endswith(last)
    assert again == (0, last, "")


FLOWS = ".github/workflows"


SHARED = f"{CANON}/.github/workflows"
CALLS = st.sampled_from([
    f"{SHARED}/ci.yml@{'a' * 40}",
    f"{SHARED}/ci.yaml@main",
    f"{SHARED}/repo-records.yml@{'b' * 40}",
    f"{SHARED}/repro-check.yml@{'a' * 40}",
    "o/r/.github/workflows/ci.yml@v1",
])
COPIED = drawn.of_jobs(drawn.called(CALLS) | drawn.built(drawn.steps(CALLS)))
COPIES = drawn.workflows(COPIED)


def pinned(workflow: Workflow) -> str | None:
    """Read the pin of a workflow's first gate call on a line of its own.

    Returns:
        What follows its `@`, the line's end; None where there is none.

    """
    gate = f"{CANON}/.github/workflows/ci."
    lines = [line.lstrip(" ") for line in workflow.lines]
    at = [
        line.partition("@")[2]
        for line in lines
        if line.startswith((f"uses: {gate}yml@", f"uses: {gate}yaml@"))
    ]
    return at[0] if at else None


@given(
    st.dictionaries(
        st.sampled_from([f"{FLOWS}/{name}" for name in ("a.yml", "ci.yml", "z.yml")]),
        COPIES,
    ),
    st.sets(st.sampled_from(["ci.yml", "records.yml"])),
)
def test_a_workflow_with_no_table_is_named(tree: Tree, tabled: set[str]) -> None:
    """A copy of a master's, by its name or its call; and the pin it holds."""
    tree = dict(sorted(tree.items()))
    with trees.standing({name: held.source for name, held in tree.items()}):
        texts = map(canon_files.held, selections.files("workflows"))
        pin = canon_files.pin(texts, CANON)
        files = dict.fromkeys((f"{FLOWS}/{name}" for name in tabled), "")
        said = ended("lint:canon-files", lambda: canon_files.untabled({**files}))
    assert pin == next(filter(None, map(pinned, tree.values())), None)
    want = []
    masters = {
        f"{CANON}/.github/workflows/{shared}": name
        for shared, name in (("ci.yml", "ci.yml"), ("repo-records.yml", "records.yml"))
    }
    for name, workflow in tree.items():
        copied = [
            masters[called]
            for job in workflow_yaml.jobs(workflow.document).values()
            if (called := str(job.get("uses")).partition("@")[0]) in masters
        ]
        if name == f"{FLOWS}/ci.yml":
            copied = ["ci.yml"]
        if not copied or name in files:
            continue
        if copied[0] in tabled:
            want.append(f"{name}: is a second copy of the canon's {copied[0]}: ")
        else:
            want.append(f"{name}: is the canon's {copied[0]}, and")
    found = said.err.split("lint:canon-files: ")[1:]
    assert [each[: len(head)] for each, head in zip(found, want, strict=True)] == want


@given(COPIED.flatmap(broken))
def test_any_shape_is_judged_or_refused(shape: object) -> None:
    """Never a traceback, and what is said of the file names it."""
    with trees.standing({f"{FLOWS}/a.yml": json.dumps(shape)}):
        said = ended("lint:canon-files", lambda: canon_files.untabled({}))
    assert said.status == 0 or f"{FLOWS}/a.yml" in said.err


USED = (
    *(f"{SHARED}/{name}.yml" for name in ("level", "publish", "repo-dependencies")),
    f"{CANON}/.github/actions/canon",
)
PASSED: st.SearchStrategy[object] = st.dictionaries(
    st.sampled_from([
        *("tracks", "classes", "environments", "no-input"),
        *("release-app-private-key", "propose-app-private-key"),
    ]),
    st.just("x"),
).map(dict[str, object])
USES = st.sampled_from([*(f"{used}@{'a' * 40}" for used in USED), "o/r/x@v1"])


def using(*, step: bool) -> st.SearchStrategy[dict[str, object]]:
    """Draw a job or a step that uses something, the canon's most often.

    Returns:
        The strategy.

    """
    secrets = {} if step else {"secrets": PASSED | st.just("inherit")}
    return drawn.shuffled(
        st.fixed_dictionaries({"uses": USES}, optional={"with": PASSED, **secrets})
    )


MASTER = drawn.workflows(
    drawn.of_jobs(
        st.one_of(
            using(step=False), drawn.built(st.lists(using(step=True), max_size=2))
        )
    )
)


@functools.cache
def interface(used: str) -> dict[str, dict[str, bool]]:
    """Read what a workflow or an action of the canon's declares.

    Returns:
        Whether each input and each secret is required, by its name.

    """
    return {
        "secret": canon_files.declared(used, "secrets"),
        "input": canon_files.declared(used, "inputs"),
    }


def wrong(call: dict[str, object]) -> list[str]:
    """Say what is wrong with one call of a master.

    Returns:
        The words of each finding, the secrets' first.

    """
    used = str(call.get("uses")).partition("@")[0]
    if used not in USED:
        return []
    found = []
    for kind, field in (("secret", "secrets"), ("input", "with")):
        if call.get(field) == "inherit":
            continue
        passed, takes = inner(call, field), interface(used)[kind]
        found += [
            f"passes the {kind} {name}, which {used} does not declare"
            for name in passed
            if name not in takes
        ]
        found += [
            f"lacks the {kind} {name}, which {used} requires"
            for name, required in takes.items()
            if required and name not in passed
        ]
    return found


@given(MASTER)
def test_a_master_is_held_to_what_it_uses(master: Workflow) -> None:
    """Each finding by the master and the name, in the canon's own tree alone."""
    config = {name: scaffold(name) for name in canon_files.CANONS}
    with (
        trees.standing(
            {identity.DECLARATION: "", **config},
            untracked={"masters/x.yml": master.source},
        ) as root,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(canon_files, "TEMPLATES", root / "masters")
        said = ended("lint:canon-files", lambda: canon_files.main(["lint"]))
    want = [
        f"lint:canon-files: masters/x.yml: {each}\n"
        for job in workflow_yaml.jobs(master.document).values()
        for call in (job, *workflow_yaml.steps(job))
        for each in wrong(call)
    ]
    held = (
        "lint:canon-files: 3 file(s) are the canon's rendering\n"
        "lint:canon-files: 1 master(s) pass what they use takes\n"
    )
    assert said == (int(bool(want)), "" if want else held, "".join(want))
