"""toolbelt_lock.py's verdict, on any configs, any locks and any mise.

- `environments` (T): the names of a tree's configs, the root's left out.
- `asked` (V): a mise that ends 0 says nothing, and any other status is a
  refusal in its words.
- `files_of` (V): an entry's tree is the `path`, a string, of the table its
  backend's layout names.
- `main` (V): it passes exactly where mise takes the locks, every pinned
  `npm:` or `pipx:` tool's entry names its backend's tree, and git tracks each
  file of it that is there;
  each of the three that fails is said, whichever others do.
- `main` (R): any two TOML documents are a verdict or a refusal by file.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, toolbelt_lock
from tests.support import prop_toml, trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

NAME = st.from_regex(r"[a-z][a-z0-9-]{0,8}", fullmatch=True)


@given(names=st.lists(NAME, unique=True, max_size=4), root=st.booleans())
def test_every_environment_of_the_tree_is_named(
    names: list[str], *, root: bool
) -> None:
    """In the configs' order; none for the root's."""
    configs = [*(["mise.toml"] * root), *(f"mise.{name}.toml" for name in names)]
    assert toolbelt_lock.environments(configs) == ",".join(names)


@given(st.integers(0, 3), st.lists(NAME, max_size=3), NAME, st.binary(max_size=4))
@example(1, ["why"], "rust", b"")
def test_mises_own_words_are_the_refusal(
    status: int, said: list[str], named: str, odd: bytes
) -> None:
    """Whatever else it printed, and whatever its bytes; the environments go on."""

    def mise(call: Call) -> Answer:
        assert (call.argv[1:], call.env["MISE_ENV"]) == (["config", "ls"], named)
        return Answer(status, b"output", "".join(f"{x}\n" for x in said).encode() + odd)

    with answering(mise):
        if not status:
            toolbelt_lock.asked("why", named, "config", "ls")
            return
        with pytest.raises(findings.RefusedError) as refused:
            toolbelt_lock.asked("why", named, "config", "ls")
    assert str(refused.value) == "`mise config ls` why"
    assert refused.value.detail[: len(said)] == tuple(said)


@given(st.sampled_from([FileNotFoundError(2, "gone"), PermissionError(13, "no")]))
def test_a_mise_that_is_not_started_is_the_refusal(why: OSError) -> None:
    """In the system's words, naming mise."""

    def mise(_: Call) -> Answer:
        raise why

    with answering(mise), pytest.raises(findings.RefusedError) as refused:
        toolbelt_lock.check(["mise.toml"])
    assert (refused.value.subject, str(refused.value)) == ("mise", why.strerror)


# What `mise lock` names a tree by in an entry, and what it writes there.
FILES = {
    "aube": ("aube-lock.yaml", "package.json"),
    "uv": ("uv.lock", "pyproject.toml"),
}
# Which of the two each backend that has a tree takes.
KEYS = {"npm": "aube", "pipx": "uv", "pypi": "uv"}


@st.composite
def entries(draw: st.DrawFn) -> tuple[str, dict[str, object]]:
    """Draw a backend, and a lock entry of any shape.

    Returns:
        The backend, and the entry; one with a table for its tree among them.

    """
    key = KEYS[backend := draw(st.sampled_from(sorted(KEYS)))]
    shaped: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries({
        key: prop_toml.document("path")
    })
    return backend, draw(prop_toml.document(*FILES) | shaped)


@given(entries())
@example(("npm", {"aube": {"path": "a\0b"}}))
@example(("pipx", {"uv": {"path": "a\0b"}}))
@example(("pipx", {"aube": {"path": "a"}}))
def test_the_tree_of_an_entry_is_the_path_its_table_holds(
    drawn: tuple[str, dict[str, object]],
) -> None:
    """None for an entry of any other shape; a string that is no path is refused."""
    backend, entry = drawn
    key = KEYS[backend]
    layout = toolbelt_lock.LAYOUTS[f"{backend}:"]
    table = entry.get(key)
    path = table.get("path") if decoded.is_object(table) else None
    if isinstance(path, str) and "\0" in path:
        said = rf"^x\.{key}\.path is not a"
        with pytest.raises(decoded.UndecodableError, match=said):
            toolbelt_lock.files_of(entry, layout, "x")
        return
    want = [Path(path) / name for name in FILES[key]] if isinstance(path, str) else []
    assert toolbelt_lock.files_of(entry, layout, "x") == want


# A tool drawn: its key, whether the config pins it, its lock entry's backend,
# what the entry names a tree by, and that tree: "tracked", "untracked",
# "absent", or None for an entry that names none.
Tool = tuple[bool, str | None, str, str | None]
TOOLS = st.dictionaries(
    st.sampled_from(["npm:x", "pipx:x", "prettier", "yamllint", "rust"]),
    st.tuples(
        st.booleans(),
        st.sampled_from([None, "npm:y", "pipx:y", "pypi:y", "core:rust"]),
        st.sampled_from(sorted(FILES)),
        st.sampled_from([None, "tracked", "untracked", "absent"]),
    ),
)


PINNED: dict[str, Tool] = {
    "npm:x": (True, None, "aube", "tracked"),
    "yamllint": (True, "pypi:yamllint", "uv", "tracked"),
}


@given(
    tools=TOOLS,
    config=st.sampled_from(["mise.toml", "mise.rust.toml"]),
    held=st.sampled_from(["tracked", "untracked", "absent"]),
    failing=st.sampled_from([None, "config ls", "lock --check"]),
)
@example(tools=PINNED, config="mise.toml", held="tracked", failing=None)
@example(tools=PINNED, config="mise.toml", held="tracked", failing="lock --check")
@example(tools={}, config="mise.toml", held="tracked", failing=None)
@example(tools={}, config="mise.toml", held="absent", failing=None)
def test_each_thing_a_locked_install_lacks_is_said(
    tools: dict[str, Tool],
    config: str,
    held: str,
    failing: str | None,
) -> None:
    """A refusal of mise's hides none of the lint's own."""
    pins = {tool: "1" for tool, (pinned, *_) in tools.items() if pinned}
    entries: dict[str, object] = {}
    files: dict[str, dict[str, str]] = {"tracked": {}, "untracked": {}, "absent": {}}
    for n, (tool, (_, backend, key, tree)) in enumerate(tools.items()):
        entry: dict[str, object] = {"version": "1"}
        if backend is not None:
            entry["backend"] = backend
        if tree is not None:
            entry[key] = {"path": f".mise/locks/{n}"}
            for name in FILES[key]:
                files[tree][f".mise/locks/{n}/{name}"] = "x\n"
        entries[tool] = [entry]
    lock = config.replace(".toml", ".lock")
    files[held][lock] = prop_toml.written({"tools": entries})

    def mise(call: Call) -> Answer:
        fails = " ".join(call.argv[1:]) == failing
        return Answer(1, err=b"refused") if fails else Answer()

    planting = {config: prop_toml.written({"tools": pins}), **files["tracked"]}
    with (
        trees.standing(planting, untracked=files["untracked"]),
        answering(mise, real=["git"]),
    ):
        status, out, err = ended("lint:toolbelt-lock", lambda: toolbelt_lock.main([]))
    if not pins:
        assert status == (1 if held == "tracked" else 0)
        assert "no tool" in (err if held == "tracked" else out)
        return
    # Each pinned tool whose backend has a tree, and what names it there.
    owing = {
        tool: KEYS[of]
        for tool, (pinned, backend, _, _) in tools.items()
        if pinned
        and held != "absent"
        and (of := (backend or tool).partition(":")[0]) in KEYS
    }
    unhashed = [
        tool
        for tool, key in owing.items()
        if tools[tool][3] is None or tools[tool][2] != key
    ]
    loose = [
        f"  .mise/locks/{n}/{name}"
        for n, tool in enumerate(tools)
        if tool in owing and tool not in unhashed and tools[tool][3] == "untracked"
        for name in FILES[owing[tool]]
    ]
    loose += [f"  {lock}"] * (held == "untracked")
    said = decoded.lines(err)
    assert ("  refused" in said) == (failing is not None)
    named = f"{lock} holds no dependency tree for: {' '.join(unhashed)}"
    assert any(line.endswith(named) for line in said) == bool(unhashed)
    assert sorted(line for line in said if line in loose) == sorted(loose)
    assert ("git does not track" in err) == bool(loose)
    green = not (failing or unhashed or loose)
    assert status == (0 if green else 1)
    assert out == (
        f"lint:toolbelt-lock: {len(pins)} tools locked in {lock}\n" if green else ""
    )


@given(st.none() | prop_toml.document("tools", "include"), prop_toml.document("tools"))
@example(None, {})
def test_any_config_and_lock_are_a_verdict_or_a_refusal(
    config: dict[str, object] | None, lock: dict[str, object]
) -> None:
    """2 where one cannot be read, and it is named; a skip where no config is."""
    planting = {"mise.lock": prop_toml.written(lock)}
    if config is not None:
        planting["mise.toml"] = prop_toml.written(config)
    with trees.standing(planting), answering(lambda _: Answer(), real=["git"]):
        status, _, err = ended("lint:toolbelt-lock", lambda: toolbelt_lock.main([]))
    assert status in ({0, 1, 2} if config is not None else {0})
    assert ("cannot be read — " in err) == (status == 2)
