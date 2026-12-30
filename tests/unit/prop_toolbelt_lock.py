"""toolbelt_lock.py's verdict, on any configs, any locks and any mise.

- `environments` (T): the names of a tree's configs, the root's left out.
- `asked` (V): a mise that ends 0 says nothing, and any other status is a
  refusal in its words.
- `tree_of` (V): an entry's tree is its `aube` table's `path`, a string.
- `main` (V): it passes exactly where mise takes the locks, every pinned npm
  tool's entry names a tree, and git tracks each file of it that is there;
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


# A lock entry of any shape, one with a table for its tree among them.
ENTRY: st.SearchStrategy[dict[str, object]] = prop_toml.document("aube") | (
    st.fixed_dictionaries({"aube": prop_toml.document("path")})
)


@given(ENTRY)
@example({"aube": {"path": "a\0b"}})
def test_the_tree_of_an_entry_is_the_path_its_table_holds(
    entry: dict[str, object],
) -> None:
    """None for an entry of any other shape; a string that is no path is refused."""
    aube = entry.get("aube")
    path = aube.get("path") if decoded.is_object(aube) else None
    if isinstance(path, str) and "\0" in path:
        with pytest.raises(decoded.UndecodableError, match=r"^x\.aube\.path is not a"):
            toolbelt_lock.tree_of(entry, "x")
        return
    want = Path(path) if isinstance(path, str) else None
    assert toolbelt_lock.tree_of(entry, "x") == want


# A tool drawn: its key, whether the config pins it, its lock entry's backend,
# and its tree: "tracked", "untracked", "absent", or None for an entry with no
# `aube`.
Tool = tuple[bool, str | None, str | None]
TOOLS = st.dictionaries(
    st.sampled_from(["npm:x", "prettier", "rust"]),
    st.tuples(
        st.booleans(),
        st.sampled_from([None, "npm:y", "core:rust"]),
        st.sampled_from([None, "tracked", "untracked", "absent"]),
    ),
)


PINNED: dict[str, Tool] = {"npm:x": (True, None, "tracked")}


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
    pins = {tool: "1" for tool, (pinned, _, _) in tools.items() if pinned}
    entries: dict[str, object] = {}
    files: dict[str, dict[str, str]] = {"tracked": {}, "untracked": {}, "absent": {}}
    for n, (tool, (_, backend, tree)) in enumerate(tools.items()):
        entry: dict[str, object] = {"version": "1"}
        if backend is not None:
            entry["backend"] = backend
        if tree is not None:
            entry["aube"] = {"path": f".mise/locks/{n}"}
            for name in toolbelt_lock.TREE:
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
    npm = [
        tool
        for tool, (pinned, backend, _) in tools.items()
        if pinned and held != "absent" and (backend or tool).startswith("npm:")
    ]
    unhashed = [tool for tool in npm if tools[tool][2] is None]
    loose = [
        f"  .mise/locks/{n}/{name}"
        for n, tool in enumerate(tools)
        if tool in npm and tools[tool][2] == "untracked"
        for name in toolbelt_lock.TREE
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
