"""mise_config.py's readers, on configs and task files nobody wrote down.

- `read` and `strings` (R): any document is the config it says, or a
  refusal that names its file.
- `remote_entries` and `included` (T): each entry of an `include` is read as
  the kind it was written as: the canon's, another remote's, or a file beside
  the config; `tools` lays each file's over the one before it.
- `belt_tools`, `belt_tasks` (T): what a belt's files hold is what is read.
- `header` (T, R): a table written over `#MISE` lines is read back, whatever
  characters its values hold; any other file is a refusal that names it.
- `task_name` (T): a file is named by its path below a task directory.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import operator
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, mise_config
from tests.support import prop_toml, trees

CANON = "octo/canon"
AT = f"git::https://github.com/{CANON}.git//"
NAME = st.from_regex(r"[a-z][a-z0-9-]{0,8}", fullmatch=True)
STRINGS: st.SearchStrategy[object] = st.lists(st.text(max_size=6), max_size=3)
TABLE: st.SearchStrategy[object] = prop_toml.document()
CONFIG: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {},
    optional={
        "tasks": TABLE | prop_toml.VALUE,
        "env": TABLE | prop_toml.VALUE,
        "tools": TABLE | prop_toml.VALUE,
        "include": STRINGS | prop_toml.VALUE,
        "task_config": st.fixed_dictionaries({}, optional={"includes": STRINGS})
        | prop_toml.VALUE,
    },
)


def is_task(value: object) -> bool:
    """Say whether mise takes a value as a task.

    Returns:
        True for a table, a string or a list.

    """
    return isinstance(value, dict | str | list)


def holds(doc: dict[str, object]) -> bool:
    """Say whether every key `read` takes has the shape mise gives it.

    Returns:
        True for a config mise would read.

    """
    tasks, task_config = doc.get("tasks", {}), doc.get("task_config", {})
    return (
        decoded.is_object(tasks)
        and all(map(is_task, tasks.values()))
        and decoded.is_object(doc.get("env", {}))
        and decoded.is_object(doc.get("tools", {}))
        and decoded.is_strings(doc.get("include", []))
        and decoded.is_object(task_config)
        and decoded.is_strings(task_config.get("includes", []))
    )


@given(CONFIG)
def test_a_config_is_read_whole_or_refused_by_file(doc: dict[str, object]) -> None:
    """Every key as written, a short task as its `run`."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "mise.toml"
        path.write_bytes(prop_toml.written(doc).encode())
        if not holds(doc):
            with pytest.raises(decoded.UndecodableError) as refused:
                mise_config.read(path)
            assert refused.value.subject == str(path)
            return
        config = mise_config.read(path)
    tasks = decoded.as_object(doc.get("tasks", {}), "tasks")
    task_config = decoded.as_object(doc.get("task_config", {}), "task_config")
    want = mise_config.Config(
        {k: v if decoded.is_object(v) else {"run": v} for k, v in tasks.items()},
        decoded.as_object(doc.get("env", {}), "env"),
        decoded.as_object(doc.get("tools", {}), "tools"),
        mise_config.strings(doc, "include"),
        mise_config.strings(task_config, "includes"),
    )
    assert repr(config) == repr(want)


@given(st.binary(max_size=60))
@example(b"\xff")
def test_any_bytes_are_a_config_or_a_refusal_by_file(content: bytes) -> None:
    """Whatever the file holds."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "mise.toml"
        path.write_bytes(content)
        subject = str(path)
        try:
            mise_config.read(path)
        except decoded.UndecodableError as refused:
            subject = refused.subject
    assert subject == str(path)


@given(prop_toml.VALUE | STRINGS)
def test_a_list_of_strings_is_read_and_any_other_value_refused(value: object) -> None:
    """The refusal says the key."""
    if decoded.is_strings(value):
        assert mise_config.strings({"x": value}, "x") == value
        return
    with pytest.raises(decoded.UndecodableError, match=r"\bx is not a (list|string)$"):
        mise_config.strings({"x": value}, "x")


# One entry as it is written, and as `remote_entries` reads it: none for a
# local path.
Entry = tuple[str, tuple[str, str] | None]
SEGMENTS = st.lists(NAME, min_size=1, max_size=3).map("/".join)
REF = st.text(alphabet="0123456789abcdef", min_size=1, max_size=40)


def canons(path: str, ref: str | None) -> Entry:
    """Write an entry of the canon's, at a commit or at none.

    Returns:
        The entry, read as its path and its commit.

    """
    return f"{AT}{path}" + ("" if ref is None else f"?ref={ref}"), (path, ref or "")


def foreign(written: str) -> Entry:
    """Take an entry as one mise may fetch, and not in the canon's form.

    Returns:
        The entry, read as no path of the canon's.

    """
    return written, ("", "")


FOREIGN = st.one_of(
    st.builds("git::https://github.com/{}/{}.git//{}".format, NAME, NAME, SEGMENTS),
    st.builds("git::https://github.com/x{}.git//{}".format, st.just(CANON), SEGMENTS),
    st.builds("git::ssh://git@github.com/{}.git//{}".format, st.just(CANON), SEGMENTS),
    st.builds("{}{}//{}".format, st.just(AT), NAME, NAME),
    st.builds("{}::{}".format, st.sampled_from(["oci", "zip"]), SEGMENTS),
    st.builds("{}{{{{ {} }}}}".format, st.sampled_from([AT, ""]), NAME),
).map(foreign)
LOCAL = SEGMENTS.map(lambda path: (path, None))
ENTRIES: st.SearchStrategy[list[Entry]] = st.lists(
    st.one_of(st.builds(canons, SEGMENTS, st.none() | REF), FOREIGN, LOCAL), max_size=4
)


@given(ENTRIES, ENTRIES)
def test_each_remote_entry_is_read_by_its_kind(
    include: list[Entry], tasks: list[Entry]
) -> None:
    """Tools then tasks, in order; no local path among them."""
    doc: dict[str, object] = {
        "include": [written for written, _ in include],
        "task_config": {"includes": [written for written, _ in tasks]},
    }
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "mise.toml"
        path.write_text(prop_toml.written(doc))
        found = mise_config.remote_entries(path, CANON)
    assert found == [
        (written, *read) for written, read in (*include, *tasks) if read is not None
    ]


PINS = st.dictionaries(NAME, NAME, max_size=3)


@given(
    st.lists(
        st.tuples(st.booleans(), NAME, PINS),
        max_size=3,
        unique_by=operator.itemgetter(1),
    )
)
def test_an_include_is_the_belts_file_or_the_one_beside_the_config(
    files: list[tuple[bool, str, dict[str, str]]],
) -> None:
    """Each in order, a later file's pin over an earlier's."""
    with tempfile.TemporaryDirectory() as scratch, pytest.MonkeyPatch.context() as at:
        belt, tree = Path(scratch, "belt"), Path(scratch, "tree")
        at.setattr(mise_config, "MISE", belt)
        where = {
            name: (belt / "include" if belts else tree) / f"{name}.toml"
            for belts, name, _ in files
        }
        for _, name, pins in files:
            text = prop_toml.written({"tools": pins})
            trees.write(where[name].parent, {f"{name}.toml": text})
        entries = [
            f"{AT}mise/include/{name}.toml?ref=x" if belts else f"{name}.toml"
            for belts, name, _ in files
        ]
        config = tree / "mise.toml"
        trees.write(tree, {"mise.toml": prop_toml.written({"include": entries})})
        assert mise_config.included(config) == [where[name] for _, name, _ in files]
        merged: dict[str, object] = {}
        for _, _, pins in files:
            merged |= pins
        assert mise_config.tools(config) == merged


@given(FOREIGN | st.text(max_size=12).map(foreign))
@example(("gone.toml", None))
@example(("\0", None))
@example(("", None))
def test_an_include_that_gives_no_file_is_refused(entry: Entry) -> None:
    """By the file where it is a path, and by the config where it is none."""
    with tempfile.TemporaryDirectory() as scratch:
        config = Path(scratch, "tree", "mise.toml")
        text = prop_toml.written({"include": [entry[0]]})
        trees.write(config.parent, {"mise.toml": text})
        with pytest.raises(decoded.UndecodableError) as refused:
            mise_config.tools(config)
        none = "::" in entry[0] or "\0" in entry[0]
        named = config if none else config.parent / entry[0]
        assert refused.value.subject == str(named)


@given(st.dictionaries(NAME, PINS, max_size=4))
def test_the_belts_pins_are_those_of_all_its_files(
    files: dict[str, dict[str, str]],
) -> None:
    """The last by name where two pin one tool."""
    want: dict[str, object] = {}
    for name in sorted(files, key="{}.toml".format):
        want |= files[name]
    with tempfile.TemporaryDirectory() as scratch:
        belt = Path(scratch)
        texts = {
            f"include/{name}.toml": prop_toml.written({"tools": pins})
            for name, pins in files.items()
        }
        trees.write(belt, texts)
        assert mise_config.belt_tools(belt) == want


# A header line as each task file may spell it, and a line that is none.
SPELLED = st.sampled_from(["#MISE ", "# MISE ", "#[MISE] ", "# [MISE] ", "#\tMISE\t"])
OTHER = st.sampled_from(["", "# a note", "#MISER x=1", "true", "echo '#MISE x=1'"])


@given(prop_toml.document("depends", "env", size=3), st.data())
def test_a_header_reads_back_as_the_table_written(
    table: dict[str, object], data: st.DataObject
) -> None:
    """In any spelling of the word, among any other lines of the file."""
    lines = ["#!/usr/bin/env bash"]
    for line in prop_toml.written(table).split("\n")[:-1]:
        between = data.draw(st.lists(OTHER, max_size=2))
        word = data.draw(SPELLED)
        lines += [*between, f"{word}{line}"]
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "task"
        path.write_bytes(("\n".join(lines) + "\n").encode())
        assert repr(mise_config.header(path)) == repr(table)


@given(content=st.binary(max_size=30), said=st.booleans())
def test_any_file_is_a_header_or_a_refusal_by_file(
    content: bytes, *, said: bool
) -> None:
    """A header that is not TOML, and a file that is not text."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "task"
        path.write_bytes((b"#MISE " if said else b"") + content)
        subject = str(path)
        try:
            mise_config.header(path)
        except decoded.UndecodableError as refused:
            subject = refused.subject
    assert subject == str(path)


@given(st.dictionaries(SEGMENTS, st.booleans(), max_size=4))
def test_the_belts_tasks_are_the_files_of_its_directory(
    drawn: dict[str, bool],
) -> None:
    """Each by its path, under its own header."""
    files = {
        path: hidden
        for path, hidden in drawn.items()
        if not any(other.startswith(f"{path}/") for other in drawn)
    }
    with tempfile.TemporaryDirectory() as scratch, pytest.MonkeyPatch.context() as at:
        root = Path(scratch)
        at.setattr(mise_config, "ROOT", root)
        at.setattr(mise_config, "MISE", root / "mise")
        texts = {
            f"mise/tasks/{path}": f"#!x\n#MISE hide={'true' if hidden else 'false'}\n"
            for path, hidden in files.items()
        }
        trees.write(root, texts)
        assert mise_config.belt_tasks() == {
            path.replace("/", ":"): {"hide": hidden, "file": f"mise/tasks/{path}"}
            for path, hidden in files.items()
        }


@given(
    lines=st.lists(
        st.sampled_from([
            mise_config.PLATFORM_BUILD,
            mise_config.TOOLCHAIN,
            f" {mise_config.PLATFORM_BUILD}",
            f"{mise_config.PLATFORM_BUILD}s",
            "x",
        ]),
        max_size=4,
    ),
    name=SEGMENTS,
)
def test_a_task_runs_its_platforms_build_where_its_file_says_so(
    lines: list[str], name: str
) -> None:
    """By the whole line, wherever it stands (#4014)."""
    path = f"mise-tasks/{name}"
    with tempfile.TemporaryDirectory() as scratch:
        trees.write(Path(scratch), {path: "\n".join(["#!x", *lines])})
        found = mise_config.platform_build_tasks([path], Path(scratch))
    said = mise_config.PLATFORM_BUILD in lines
    assert found == ({name.replace("/", ":")} if said else set())


# A directory above a task directory, its last part only ending in one's name.
ABOVE = st.lists(NAME.map("x-{}".format), max_size=2)


@given(
    above=ABOVE,
    directory=st.sampled_from(mise_config.TASK_DIRS),
    below=SEGMENTS,
    default=st.booleans(),
)
def test_a_task_file_is_named_by_its_path_below_the_directory(
    above: list[str], directory: str, below: str, *, default: bool
) -> None:
    """`:` for `/`, and a group's own file by the group."""
    path = "/".join([*above, directory, below, *(["_default"] if default else [])])
    assert mise_config.task_name(path) == below.replace("/", ":")
    assert mise_config.task_name("/".join([*above, directory, "_default"])) is None
    assert mise_config.task_name("/".join([*above, below])) is None


@given(st.text(max_size=30))
def test_any_path_outside_a_task_directory_names_no_task(path: str) -> None:
    """One is found by whole components alone."""
    inside = any(f"/{d}/" in f"/{path}" for d in mise_config.TASK_DIRS)
    if not inside:
        assert mise_config.task_name(path) is None
