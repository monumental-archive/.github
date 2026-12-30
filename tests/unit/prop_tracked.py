"""tracked.py's answers, on trees nobody wrote down (#3704).

- Invariance (V): over a tree whose paths are drawn as files, files gone
  from the working tree, links, submodules and untracked files, `tracked`
  is every path git holds, and `files` and `modes` exactly the files among
  them, each one there to read.
- Invariance (V): `has` is true of exactly the names git holds, whatever a
  name would match as a pattern.
- Invariance (V): `commit` answers any name with a full id or with None,
  or refuses in git's words a path above the repository.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os
import re
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import tracked
from tests.support import trees

# Names a pathspec would read as a pattern, or as more than one path. No
# name here holds a byte that is not UTF-8: macOS keeps none in a file's name.
NAMES = ("a", "[a]", "*", "a b", "é", "a\nb", ":!a", "-x")
STATES = ("file", "script", "gone", "link", "submodule", "untracked")
TREE = st.dictionaries(
    st.sampled_from([*NAMES, *(f"d/{name}" for name in NAMES)]),
    st.sampled_from(STATES),
)


@given(TREE)
@example({"a": "gone", "*": "file", "d/a": "submodule", "d/*": "link"})
def test_the_files_among_the_names_git_holds(states: dict[str, str]) -> None:
    """Whatever stands beside each."""
    named = {
        state: sorted(
            (name for name in states if states[name] == state), key=os.fsencode
        )
        for state in STATES
    }
    held = dict.fromkeys((*named["file"], *named["script"]), "")
    with trees.standing(
        {**held, **dict.fromkeys(named["gone"])},
        untracked=dict.fromkeys(named["untracked"], ""),
        submodules=named["submodule"],
    ) as root:
        for name in named["script"]:
            trees.git(root, "update-index", "--chmod=+x", "--", name)
        for name in named["link"]:
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).symlink_to(root)
            trees.git(root, "--literal-pathspecs", "add", "--", name)
        git_holds = sorted({*states} - {*named["untracked"]}, key=os.fsencode)
        assert tracked.tracked() == git_holds
        modes = {
            name: "100755" if name in named["script"] else "100644"
            for name in sorted(held, key=os.fsencode)
        }
        assert tracked.modes() == modes
        assert tracked.files() == [*modes]
        assert all(Path(name).is_file() for name in tracked.files())


@given(TREE, st.sampled_from([*NAMES, "d", "d/", ":/", ".", "**"]))
@example({"d/a": "file"}, "d")
@example({"a": "file"}, "[a]")
def test_a_name_is_tracked_as_itself(states: dict[str, str], name: str) -> None:
    """Never as a pattern, nor as the directory of another."""
    files = dict.fromkeys(states, "")
    with trees.standing(files):
        assert tracked.has(name) == (name in files)


# What an argument to a program can hold: no NUL, and no lone surrogate.
REVISION = st.one_of(
    st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=8),
    st.text("^~-@{}:./HEAD0", max_size=8),
)


@given(REVISION)
@example("HEAD")
@example("^HEAD")
@example("--all")
@example(":../")
def test_a_commit_is_a_full_id_or_none(revision: str) -> None:
    """In a repository that has one commit, or git's refusal of a path outside."""
    with trees.standing({"a": ""}) as root:
        trees.git(root, "commit", "-q", "-m", "one")
        head = tracked.commit("HEAD")
        named = refusal = None
        try:
            named = tracked.commit(revision)
        except tracked.GitUnanswerableError as refused:
            refusal = str(refused)
    # A path above the repository is no question git answers.
    assert refusal is None or (
        ":" in revision and " is outside repository at " in refusal
    )
    assert head is not None
    assert re.fullmatch(r"[0-9a-f]{40}", head)
    assert named in {head, None}
    assert revision != "^HEAD" or named is None
