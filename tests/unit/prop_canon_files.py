"""canon_files.py, the files the canon writes, on repositories nobody wrote.

The properties of `test_canon_files.py`'s fixed rows (#3655), over
generated held files, values files and trees. The masters are the
delivered ones, read through the package.

- T: what a held file keeps of its own (the version lefthook.yml names,
  what is below `.editorconfig`'s marker, all of CLAUDE.md but its one
  section) is in the rendering as it was, the rest is the master's, and a
  second rendering changes nothing.
- T: a values file's branch and inputs read back from it, and from the
  workflow written from them, whose canon pins are the tree's.
- R: a values file of any other shape is refused by its name.
- V: after `fix` the tree is held, and `lint` names each file changed since
  and no other: one that differs, is gone, or is not tracked.
- V: a setting the canon decides is a finding in any other mise config, and
  one it does not decide is none.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import functools
import re
from contextlib import chdir

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import canon_files, decoded, findings, identity, workflow_yaml
from belt.project_licence import UnderivedError
from tests.support import planted
from tests.support import shared as support
from tests.unit.release.prop_caller_pins import VALUE, toml_document

LINE = st.text(st.characters(codec="utf-8", exclude_characters="\r\n"), max_size=8)
LINES = st.lists(LINE, max_size=4)
# What ends a file's last line, where an editor did or did not.
LAST = st.sampled_from(["\n", ""])
SECTION = "## Code standard"
HEADING = st.sampled_from(["# Top", "## Next", "## Code standards"])
BRANCH = st.from_regex(r"(main|trunk|release/[a-z]{1,4}[.-][0-9])", fullmatch=True)
PIN = st.from_regex(r"[0-9a-f]{40} # v[0-9]\.[0-9]\.[0-9]", fullmatch=True)
# An input's value; the last two are what a master has a hole for.
INPUT = (
    st.text(max_size=100)
    | st.integers()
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
    (own,) = [line for line in master.splitlines() if "ref: v" in line]
    want = master.replace(own, named[0]) if named else master
    assert canon_files.versioned(master, held) == want
    assert canon_files.versioned(master, want) == want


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
            canon_files.marked(master, held)
        assert refused.value.subject == ".editorconfig"
        return
    own = "\n".join(below) + last if marked and below else ""
    text = canon_files.marked(master, held)
    assert text == f"{master}\n{marker}\n{own}"
    assert canon_files.marked(master, text) == text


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
    text = canon_files.sectioned(master, held)
    ours = master[master.index(SECTION) :]
    if not held:
        assert text == master
    elif section is None:
        assert text == f"{held}\n{ours}"
    else:
        kept = "".join(f"{line}\n" for line in before)
        tail = "\n" + "\n".join(rest) + last if rest else ""
        assert text == kept + ours + tail
    assert canon_files.sectioned(master, text) == text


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
    values = canon_files.Values(branch, {name: inputs})
    canon = identity.repository()
    text = canon_files.stub(name, master, values, canon, pinned)
    document = workflow_yaml.load_document(text.encode())
    want = workflow_yaml.load_document(
        master.replace("$default-branch", branch).encode()
    )
    for job in workflow_yaml.jobs(want).values():
        for held in (job, *workflow_yaml.steps(job)):
            uses = held.get("uses")
            if pinned and isinstance(uses, str) and uses.startswith(f"{canon}/"):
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
    if not draw(st.integers(0, 9)):
        document["branch"] = "main"
    return document


def holds(document: dict[str, object]) -> bool:
    """Say whether a values file's table is one the canon writes from.

    Returns:
        True when it holds its two keys and no other, and each table is a
        workflow's with a master, holding the inputs that workflow takes.

    """
    tables = document.get("workflows")
    return (
        document.keys() == {"default-branch", "workflows"}
        and isinstance(document["default-branch"], str)
        and decoded.is_object(tables)
        and all(
            name in takes()
            and decoded.is_object(table)
            and table.keys() <= takes()[name].keys()
            and all(isinstance(value, str | int) for value in table.values())
            and {key for key, required in takes()[name].items() if required}
            <= table.keys()
            for name, table in tables.items()
        )
    )


@pytest.fixture(scope="module")
def repository(
    tmp_path_factory: pytest.TempPathFactory, env: support.Env
) -> planted.Repository:
    """Give the module one repository.

    Returns:
        It, holding nothing.

    """
    return planted.Repository(tmp_path_factory.mktemp("canon-files"), env)


@given(
    st.composite(draw_values)(),
    st.sampled_from(["tracked"] * 5 + ["untracked", "gone", "not TOML"]),
)
def test_a_values_file_is_read_or_refused(
    repository: planted.Repository, document: dict[str, object], state: str
) -> None:
    """Its branch and tables as written, or a refusal naming it."""
    text = "x = \n" if state == "not TOML" else toml_document(document)
    files = {canon_files.VALUES: text}
    if state == "untracked":
        repository.hold({}, untracked=files)
    else:
        repository.hold(files, gone=files if state == "gone" else ())
    with chdir(repository.root):
        if state == "tracked" and holds(document):
            read = canon_files.values()
            assert read.branch == document["default-branch"]
            assert read.workflows == document["workflows"]
            return
        with pytest.raises(findings.RefusedError) as refused:
            canon_files.values()
    assert refused.value.subject == canon_files.VALUES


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
    text = toml_document({**head, "annotations": annotations})
    if not licences:
        return text, False
    return text, True if named and len(licences) == 1 else None


CHANGES = ("changed", "gone", "untracked")


@given(
    st.lists(st.sampled_from(["ci.yml", "release.yml", "scorecard.yml"]), unique=True),
    st.none() | st.composite(draw_reuse)(),
    st.dictionaries(
        st.sampled_from([".editorconfig", "CLAUDE.md", "lefthook.yml", ".miserc.toml"]),
        st.text(max_size=20),
    ),
    st.data(),
)
def test_lint_names_each_file_changed_since_fix_and_no_other(
    repository: planted.Repository,
    names: list[str],
    reuse: tuple[str, bool | None] | None,
    held: dict[str, str],
    data: st.DataObject,
) -> None:
    """What the fixer could not write is said by both; the rest is held."""
    tables: dict[str, object] = {name: {} for name in names}
    values = toml_document({"default-branch": "main", "workflows": tables})
    stated = {"REUSE.toml": reuse[0]} if reuse else {}
    repository.hold({canon_files.VALUES: values, **stated, **held})
    left = [".editorconfig"] if held.get(".editorconfig") else []
    owed = reuse[1] if reuse else False
    if owed is None:
        left.append(canon_files.STATEMENT)
    fixed = repository.run("fix:canon-files", lambda: canon_files.main(["fix"]))
    assert (fixed.status, fixed.found) == (0, [])
    said = re.findall(r"^fix:canon-files: ([^ :]+): ", fixed.out, re.MULTILINE)
    assert said == left
    written = [
        *canon_files.RENDERED,
        *([canon_files.STATEMENT] if owed else []),
        *(f"{canon_files.WORKFLOWS}{name}" for name in names),
    ]
    written = [name for name in written if name not in left]
    assert f"fix:canon-files: {len(written)} file(s) are" in fixed.out
    change = data.draw(
        st.dictionaries(st.sampled_from(written), st.sampled_from(CHANGES), max_size=3)
    )
    for name, how in change.items():
        path = repository.root / name
        if how == "changed":
            path.write_text(f"# x\n{path.read_text()}")
    repository.track()
    for name, how in change.items():
        if how == "gone":
            (repository.root / name).unlink()
        elif how == "untracked":
            repository.git("rm", "-q", "--cached", name)
    ran = repository.run("lint:canon-files", lambda: canon_files.main(["lint"]))
    # Its own text above the marker, and before a master's section, is kept.
    red = {name for name in change if name != "CLAUDE.md" or change[name] != "changed"}
    assert sorted(each.subject for each in ran.found) == sorted({*red, *left})
    assert ran.status == (1 if ran.found else 0)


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
    repository: planted.Repository, config: str, settings: dict[str, object]
) -> None:
    """Named in any config at the root; no other is, nor one that is a table."""
    tables: dict[str, object] = {}
    cargo: dict[str, object] = {}
    for key, value in settings.items():
        table, _, name = key.rpartition(".")
        (cargo if table else tables)[name] = value
    if cargo:
        tables["cargo"] = cargo
    repository.hold({config: toml_document({"settings": tables})})
    ran = repository.run("lint:canon-files", canon_files.overriding)
    decided = sorted(
        key
        for key in settings.keys() & {"locked", "pin", "cargo.binstall"}
        if not decoded.is_object(settings[key])
    )
    if decided and config != "sub/mise.toml":
        (found,) = ran.found
        assert found.subject == config
        assert found.message.startswith(f"[settings] sets {', '.join(decided)}, ")
    else:
        assert not ran.found
