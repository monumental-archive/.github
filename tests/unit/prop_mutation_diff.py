"""mutation_diff.py's readers of a change, on changes nobody wrote down.

The properties of `test_mutation_diff.py`'s fixed rows (#3660). Each example
is two trees git holds, the change's base and what stands on disk, read
under settings of a user's own:

- Invariance (V): `changed` names each path whose bytes, mode or kind
  differ, in git's order, and no other; the tree is `dirty` exactly where
  one does.
- Invariance (V): `edited` answers for each text file whose lines differ.
  The lines outside its runs are lines the base held, in the base's order,
  and its runs hold no more than what stands between the file's unchanged
  beginning and end. No setting of a user's changes the answer.
- Invariance (V): `texts` gives each function the module was made of, its
  text what was written, and nothing else.
- Invariance (V): `functions` names exactly the functions whose text is not
  what the base held under that name.
- Refusal (R): `functions` answers any bytes with names, or with one
  refusal naming the file.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os
import shutil
import subprocess
from itertools import pairwise
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, mutation_diff

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from tests.support import shared as support


class Entry(NamedTuple):
    """One file of a tree: its bytes, or where it links, and its mode."""

    content: bytes
    kind: str


type Tree = dict[str, Entry]

KINDS = ("file", "program", "link")
# Names git quotes, and names that read as an option or a pattern.
NAME = st.text("ab -\"'\\*[:\n\té", min_size=1, max_size=4).map(lambda n: f"{n}.ts")
# Lines alike and lines that read as a diff's own, a lone CR in one.
LINE = st.sampled_from([
    b"a",
    b"b",
    b"",
    b"@@ -1 +9,9 @@",
    b"diff --git a/x b/x",
    b"-- a/x",
    b"++ b/x",
    b"\\ No newline at end of file",
    b"\xe9t\xe9",
    b"c\rd",
])


def draw_lines(draw: st.DrawFn) -> bytes:
    """Draw a file's bytes: its lines, the last one ended or not.

    Returns:
        The bytes.

    """
    text = b"".join(b"%s\n" % line for line in draw(st.lists(LINE, max_size=6)))
    return text.removesuffix(b"\n") if draw(st.booleans()) else text


LINES = st.composite(draw_lines)()
# A NUL makes a file binary, whose lines git shows none of.
CONTENT = st.one_of(LINES, LINES, st.just(b"\0a\n"), st.just(b"\0b\n"))
LINK = st.builds(Entry, st.sampled_from([b"a", b"gone"]), st.just("link"))
ENTRY = st.one_of(
    st.builds(Entry, CONTENT, st.sampled_from(["file", "program"])),
    LINK,
)
# Settings that change what a bare `git diff` or `git status` prints.
SETTINGS = {
    "color.diff": "always",
    "color.status": "always",
    "core.quotePath": "false",
    "diff.algorithm": "patience",
    "diff.context": "4",
    "diff.external": "false",
    "diff.interHunkContext": "9",
    "diff.mnemonicPrefix": "true",
    "diff.noprefix": "true",
    "diff.renames": "copies",
    "diff.submodule": "log",
    "diff.suppressBlankEmpty": "true",
    "status.branch": "true",
    "status.short": "true",
}
CHOSEN = st.sets(st.sampled_from(sorted(SETTINGS)))


def draw_change(draw: st.DrawFn) -> tuple[Tree, Tree]:
    """Draw a tree, and what a change made of it.

    Returns:
        The base's files, and the tree's.

    """
    before = draw(st.dictionaries(NAME, ENTRY, max_size=4))
    after: Tree = {}
    for path, entry in before.items():
        match draw(
            st.sampled_from(["kept", "gone", "moved", "rewritten", "grown", "cut"])
        ):
            case "kept":
                after[path] = entry
            case "moved":
                after[draw(NAME)] = entry
            case "rewritten":
                after[path] = draw(ENTRY)
            case "grown" if entry.kind != "link":
                after[path] = Entry(entry.content + draw(LINES), entry.kind)
            case "cut" if entry.kind != "link":
                kept = entry.content.split(b"\n")[draw(st.integers(0, 3)) :]
                after[path] = Entry(b"\n".join(kept), entry.kind)
            case _:
                pass
    return before, draw(st.dictionaries(NAME, ENTRY, max_size=2)) | after


CHANGE = st.composite(draw_change)()


class Repository:
    """One repository, whose tree each example replaces."""

    def __init__(self, root: Path, env: support.Env) -> None:
        """Make the repository, its HOME a directory of its own."""
        self.root = root / "tree"
        self.root.mkdir()
        self.home = root / "home"
        self.home.mkdir()
        self.env = env(self.home, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the repository."""
        subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True)

    def track(self, tree: Tree) -> None:
        """Make a tree the one on disk, every file of it tracked."""
        for held in self.root.iterdir():
            if held.name != ".git":
                held.unlink()
        for path, entry in tree.items():
            place = self.root / path
            if entry.kind == "link":
                place.symlink_to(os.fsdecode(entry.content))
            else:
                place.write_bytes(entry.content)
                place.chmod(0o755 if entry.kind == "program" else 0o644)
        self.git("add", "-A")

    def plant(self, before: Tree, after: Tree) -> None:
        """Commit one tree, and leave another on disk, tracked."""
        self.track(before)
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        self.track(after)

    def configure(self, chosen: set[str]) -> None:
        """Make these the user's settings, and no other."""
        lines = [
            f"[{section}]\n\t{key} = {SETTINGS[name]}\n"
            for name in sorted(chosen)
            for section, key in [name.split(".")]
        ]
        (self.home / ".gitconfig").write_text("".join(lines))


@pytest.fixture(scope="module")
def repository(
    tmp_path_factory: pytest.TempPathFactory, env: support.Env
) -> Generator[Repository]:
    """Give the file's properties one repository, gone when they have run.

    Yields:
        The repository.

    """
    root = tmp_path_factory.mktemp("change")
    yield Repository(root, env)
    shutil.rmtree(root)


def lines_of(content: bytes) -> list[bytes]:
    """Split a file as git does: at each LF, which the line keeps.

    Returns:
        The lines.

    """
    ended = [line + b"\n" for line in content.split(b"\n")]
    last = ended.pop().removesuffix(b"\n")
    return [*ended, last] if last else ended


def in_order(some: list[bytes], held: list[bytes]) -> bool:
    """Whether some lines stand in a file, in the order given.

    Returns:
        True where they do.

    """
    rest = iter(held)
    return all(line in rest for line in some)


def shared(one: list[bytes], other: list[bytes]) -> int:
    """Count the lines two files begin with alike.

    Returns:
        How many.

    """
    pairs = enumerate(zip(one, other, strict=False))
    return next((n for n, (a, b) in pairs if a != b), min(len(one), len(other)))


def differing(before: Tree, after: Tree) -> list[str]:
    """Name each path that is not in both trees alike.

    Returns:
        The paths, in git's order.

    """
    paths = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    return sorted(paths, key=os.fsencode)


def came_from(runs: list[range], old: list[bytes], new: list[bytes]) -> bool:
    """Whether these runs are what a change from one text to another added.

    Returns:
        True where every other line is the old text's, in its order, and the
        runs hold no more than what is between the ends the two share.

    """
    added = {n for run in runs for n in run}
    kept = [line for n, line in enumerate(new, 1) if n not in added]
    head = shared(old, new)
    tail = shared(old[head:][::-1], new[head:][::-1])
    return in_order(kept, old) and len(added) <= len(new) - head - tail


# A file that became a link has two parts in git's diff and one name (#3660).
@given(CHANGE, CHOSEN)
@example(
    ({"a.ts": Entry(b"a\n", "file")}, {"a.ts": Entry(b"gone", "link")}),
    set(),
)
def test_a_change_is_read_for_what_it_made_of_the_tree(
    repository: Repository, change: tuple[Tree, Tree], chosen: set[str]
) -> None:
    """Each path that differs, and in each text the lines that came."""
    before, after = change
    repository.configure(set())
    repository.plant(before, after)
    repository.configure(chosen)
    with pytest.MonkeyPatch.context() as patched:
        for name, value in repository.env.items():
            patched.setenv(name, value)
        patched.chdir(repository.root)
        changed = mutation_diff.changed("HEAD")
        dirty = mutation_diff.dirty()
        edited = mutation_diff.edited("HEAD")
        added = mutation_diff.added("HEAD")
        repository.configure(set())
        assert mutation_diff.edited("HEAD") == edited
    paths = differing(before, after)
    assert changed == paths
    assert bool(dirty) == bool(paths)
    assert added == {path: runs for path, runs in edited.items() if runs}
    gone = [entry for path, entry in before.items() if path not in after]
    texts = {p: e.content for p, e in after.items() if b"\0" not in e.content}
    for path, runs in edited.items():
        assert path in paths
        new = lines_of(texts.get(path, b""))
        assert all(run and run[0] >= 1 and run[-1] <= len(new) for run in runs)
        assert all(one.stop < other.start for one, other in pairwise(runs))
        # What it was: its own text where it stands in both trees as one
        # kind, and else nothing, or a file that went, which it was before.
        held = before.get(path)
        olds = [b"", *(entry.content for entry in gone)]
        if held is not None and (held.kind == "link") == (after_link(after, path)):
            olds = [held.content]
        assert any(came_from(runs, lines_of(old), new) for old in olds)
    for path in before.keys() & texts.keys():
        old = before[path].content
        if old != texts[path] and b"\0" not in old:
            assert path in edited


def after_link(tree: Tree, path: str) -> bool:
    """Whether a path is a link in a tree.

    Returns:
        False where it is a file, or is not there.

    """
    return path in tree and tree[path].kind == "link"


# --- the functions of a Python file ---

FUNCTION = st.sampled_from(["f", "g", "h"])
OWNER = st.sampled_from(["", "", "Box", "Case"])


class Function(NamedTuple):
    """One function a module is made of: its owner, its name and its text."""

    owner: str
    name: str
    lines: list[str]

    @property
    def key(self) -> str:
        """Its name, as mutmut spells it."""
        return f"{self.owner}.{self.name}" if self.owner else self.name


def draw_function(draw: st.DrawFn) -> Function:
    """Draw a function, with what can stand around and inside one.

    Returns:
        The function, its lines without its owner's indentation.

    """
    name = draw(FUNCTION)
    kind = draw(st.sampled_from(["def", "async def"]))
    body = draw(
        st.lists(
            st.sampled_from([
                "x = 1",
                "x = 2  # pragma: no mutate -- a reason",
                "# a comment",
                "",
                "def f(): return 3",
                "class Box: y = 4",
                's = """a\n  b"""',
                "s = 'a\x0cb'",
            ]),
            max_size=3,
        )
    )
    lines = [
        *draw(st.lists(st.sampled_from(["@cache", "@wraps(\n    f)"]), max_size=2)),
        f"{kind} {name}(self, a=1):",
        *(f"    {line}" for line in body),
        "    return a  # the end",
    ]
    return Function(draw(OWNER), name, "\n".join(lines).split("\n"))


MODULE = st.lists(st.composite(draw_function)(), max_size=5)
# What is no function of the module's: it touches none.
BETWEEN = st.sampled_from(["LIMIT = 3", "# a comment", "", "\x0c", "if LIMIT: pass"])


class Written(NamedTuple):
    """A module as it stands in a file, and each function's own text there."""

    source: bytes
    texts: dict[str, list[list[bytes]]]


def draw_module(draw: st.DrawFn, functions: list[Function]) -> Written:
    """Write a module of these functions, something else between them.

    Returns:
        The module, its line ends drawn.

    """
    lines: list[str] = []
    texts: dict[str, list[list[bytes]]] = {}
    for function in functions:
        lines += draw(st.lists(BETWEEN, max_size=2))
        indent = "    " if function.owner else ""
        if function.owner:
            lines.append(f"class {function.owner}:")
        text = [f"{indent}{line}" for line in function.lines]
        lines += text
        texts.setdefault(function.key, []).append([line.encode() for line in text])
    lines += draw(st.lists(BETWEEN, max_size=2))
    end = draw(st.sampled_from(["\n", "\r\n", "\r"]))
    return Written(end.join([*lines, ""]).encode(), texts)


written = st.composite(draw_module)


@given(st.data(), MODULE)
def test_each_function_has_the_text_it_was_written_with(
    data: st.DataObject, functions: list[Function]
) -> None:
    """From its first decorator to its last line, under mutmut's name for it."""
    module = data.draw(written(functions))
    assert mutation_diff.texts(module.source, "m.py") == module.texts


# Nested deeper than Python's parser goes, which is no SyntaxError.
DEEP = b"x = " + b"-" * 10_000 + b"1\n"
# Any bytes: some no Python, some no text at all.
RAW = st.one_of(
    st.binary(max_size=40), st.text(max_size=40).map(str.encode), st.just(DEEP)
)


def draw_modules(draw: st.DrawFn) -> tuple[Written | bytes | None, Written | bytes]:
    """Draw one Python file at a change's base, and in its tree.

    Returns:
        The two, the first None where the base does not hold the file, and
        either as bare bytes where it is not known to parse.

    """
    functions = draw(MODULE)
    after = draw(st.one_of(written(functions), RAW))
    kept = [f for f in functions if draw(st.integers(0, 3))]
    edited = [
        f._replace(lines=[*f.lines[:-1], "    return a + 1"])
        if draw(st.integers(0, 3)) == 0
        else f
        for f in kept
    ]
    return draw(st.one_of(st.none(), written(edited), RAW)), after


def source_of(module: Written | bytes) -> bytes:
    """Take a module's bytes, however it was drawn.

    Returns:
        The bytes.

    """
    return module.source if isinstance(module, Written) else module


# mutmut's name for a function is touched where its text is another.
@given(st.composite(draw_modules)())
@example((DEEP, Written(b"def f(): 1\n", {"f": []})))
@example((None, DEEP))
def test_a_function_is_touched_where_its_text_is_not_the_bases(
    repository: Repository, files: tuple[Written | bytes | None, Written | bytes]
) -> None:
    """The names whose texts differ, or the one file that does not parse."""
    before, after = files
    base = {} if before is None else {"m.py": Entry(source_of(before), "file")}
    repository.configure(set())
    repository.plant(base, {"m.py": Entry(source_of(after), "file")})
    with pytest.MonkeyPatch.context() as patched:
        for name, value in repository.env.items():
            patched.setenv(name, value)
        patched.chdir(repository.root)
        why = ("", "")
        touched: list[str] | None
        try:
            touched = mutation_diff.functions("m.py", "HEAD")
        except findings.RefusedError as refused:
            why, touched = (refused.subject, str(refused)[:16]), None
    if touched is None:
        assert not isinstance(after, Written)
        assert why == ("m.py", "does not parse: ")
    elif isinstance(after, Written) and not isinstance(before, bytes):
        held = {} if before is None else before.texts
        assert touched == [n for n, text in after.texts.items() if held.get(n) != text]
