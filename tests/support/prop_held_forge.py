"""A forge held in memory, for the proposers' properties (#3650).

`Held` is one repository: its branches, each commit's files, and its open
pull requests. Its `gh` answers the calls belt/release/forge.py makes, for
tests/support/answering.py, and carries out the ones that write, so a
property asserts what the repository holds after a run and starts no
process.
tests/unit/release/stub_forge.py's `gh` is a program on PATH, for the
rows that assert each call as it is spelled.

`Broken` is one call answered by something else, and `BROKEN` draws one or
none: any text, as an answer or as a refusal. `struck` says whether the run
came to that call. The text is UTF-8 and holds no NUL: what the forge's
readers make of other bytes is belt/release/forge.py's, and its properties'.

`run` runs one mode of a command on it as a step does: the step's inputs
as its whole environment, and the command ended by tests/support/ended.py.
`unset` draws the inputs a step left out. `answered` calls a reader, its
refusal an answer too: every other exception fails the property. `outputs`
reads the step outputs a run gave.

What it promises, held here: a branch reads back as the files that were
committed to it, and a commit on any head but the branch's own is refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import base64
import itertools
import json
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import forge, proposal
from tests.support.answering import Answer, Call, answering
from tests.support.ended import Ended, ended

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

REPO = "monumental-archive/under-test"
HEADERS = "HTTP/2.0 200 OK\r\nX-Github-Request-Id: HELD:3650\r\n\r\n"
# GitHub's answer to a commit whose branch is not at its expectedHeadOid.
STALE = '{"data":{},"errors":[{"type":"STALE_DATA"}]}'

# Its answer to a call that names what the repository does not hold.
MISSING = '{"message":"Not Found"}'


def answered[T](call: Callable[[], T]) -> T | findings.RefusedError:
    """Call a reader that answers or refuses by name.

    Returns:
        What it answers, or its refusal.

    """
    try:
        return call()
    except findings.RefusedError as refused:
        return refused


@dataclass(frozen=True)
class Broken:
    """One call, by its number from 0, that the forge answers otherwise."""

    call: int
    status: int
    answer: str


BROKEN: st.SearchStrategy[Broken | None] = st.none() | st.builds(
    Broken,
    st.integers(0, 12),
    st.sampled_from([0, 1]),
    # The branch moved, no commit, and a commit that is not signed.
    st.sampled_from([STALE, "", "false"])
    | st.text(st.characters(exclude_characters="\0")),
)


def unset(*names: str) -> st.SearchStrategy[dict[str, str | None]]:
    """Draw inputs a step did not set (None) or set empty, by their names.

    Returns:
        The strategy; half of what it draws leaves every input set.

    """
    values: st.SearchStrategy[str | None] = st.sampled_from(["", None])
    return st.just({}) | st.dictionaries(st.sampled_from(names), values, max_size=2)


@dataclass
class Pull:
    """One open pull request."""

    number: str
    title: str = ""
    body: str = ""


@dataclass
class Held:
    """One repository, and the calls made of it."""

    # Each branch's commit, and each commit's files.
    refs: dict[str, str]
    commits: dict[str, dict[str, bytes]]
    # The commit where any two histories part.
    merge_base: str = ""
    # The pull request open from a branch.
    pulls: dict[str, Pull] = field(default_factory=dict)
    broken: Broken | None = None
    struck: bool = False
    made: int = 0
    # Whether a call that writes was carried out.
    wrote: bool = False

    def files(self, branch: str) -> dict[str, bytes] | None:
        """Read the files a branch holds.

        Returns:
            Each one's bytes by its path, or None where there is no branch.

        """
        oid = self.refs.get(branch)
        return None if oid is None else self.commits[oid]

    def gh(self, call: Call) -> Answer:
        """Answer one call of `gh`.

        Returns:
            How it ends, and what it prints.

        """
        broken = self.broken
        if broken is not None and broken.call == self.made:
            self.struck = True
            status, said = broken.status, broken.answer
        else:
            try:
                status, said = self.answer(call.argv[1:], call.stdin)
            except LookupError, StopIteration:
                status, said = 1, MISSING
        self.made += 1
        headers = HEADERS if "--include" in call.argv else ""
        return Answer(status, f"{headers}{said}\n".encode())

    def answer(self, args: list[str], stdin: bytes | str | None) -> tuple[int, str]:
        """Carry out one call.

        Returns:
            The status, and the answer as the call's `--jq` leaves it.

        """
        if args[0] == "pr":
            return 0, self.pull_request(args)
        if args[1] == "graphql":
            assert isinstance(stdin, bytes)
            return self.commit(stdin)
        if "--method" in args:
            return 0, self.move(args)
        return 0, self.read(args[1])

    def read(self, asked: str) -> str:
        """Answer a call that reads.

        Returns:
            The answer.

        """
        url = urlsplit(asked)
        what = url.path.removeprefix(f"repos/{REPO}/")
        kind, _, name = what.rpartition("/")
        if what.startswith("git/matching-refs/heads/"):
            return self.refs.get(what.removeprefix("git/matching-refs/heads/"), "")
        if kind == "git/trees":
            return json.dumps({"truncated": False, "tree": self.tree(name)})
        if kind == "git/blobs":
            texts = [text for files in self.commits.values() for text in files.values()]
            text = next(text for text in texts if proposal.blob_id(text) == name)
            return base64.encodebytes(text).decode()
        if what == "pulls":
            head = parse_qs(url.query)["head"][0].partition(":")[2]
            return self.pulls[head].number if head in self.pulls else ""
        # A compare, the App's bot user, and a commit's signature.
        others = {"compare": self.merge_base, "users": "4242", "commits": "true"}
        return others[kind]

    def tree(self, oid: str) -> list[dict[str, str]]:
        """List a commit's files as the forge lists a tree.

        Returns:
            One entry for each.

        """
        return [
            {"path": path, "mode": "100644", "sha": proposal.blob_id(text)}
            for path, text in self.commits[oid].items()
        ]

    def move(self, args: list[str]) -> str:
        """Create, move or delete a branch.

        Returns:
            The empty answer.

        """
        self.wrote = True
        fields = dict(word.split("=", 1) for word in args if word.count("=") == 1)
        method = args[args.index("--method") + 1]
        if method == "POST":
            self.refs[fields["ref"].removeprefix("refs/heads/")] = fields["sha"]
            return ""
        branch = args[1].partition("/git/refs/heads/")[2]
        if method == "DELETE":
            del self.refs[branch]
            # GitHub closes the pull request of a branch that is deleted.
            self.pulls.pop(branch, None)
        else:
            self.refs[branch] = fields["sha"]
        return ""

    def commit(self, sent: bytes) -> tuple[int, str]:
        """Add the commit a mutation asks for, on the head it expects alone.

        Returns:
            The status, and the new commit or the forge's refusal.

        """
        request = decoded.as_object(decoded.load_json(sent), "the request")
        variables = decoded.as_object(request["variables"], "the variables")
        asked = decoded.as_object(variables["input"], "the input")
        where = decoded.as_object(asked["branch"], "the branch")
        branch = decoded.as_str(where["branchName"], "the branch's name")
        head = self.refs.get(branch)
        if head is None or head != asked["expectedHeadOid"]:
            return 1, STALE
        self.wrote = True
        changes = decoded.as_object(asked["fileChanges"], "the changes")
        files = dict(self.commits[head])
        for listed in decoded.as_array(changes["deletions"], "the deletions"):
            gone = decoded.as_object(listed, "a deletion")
            files.pop(decoded.as_str(gone["path"], "its path"), None)
        for listed in decoded.as_array(changes["additions"], "the additions"):
            added = decoded.as_object(listed, "an addition")
            text = decoded.as_str(added["contents"], "its contents")
            files[decoded.as_str(added["path"], "its path")] = base64.b64decode(text)
        oid = f"{len(self.commits):040x}"
        self.commits[oid] = files
        self.refs[branch] = oid
        return 0, oid

    def pull_request(self, args: list[str]) -> str:
        """Open, edit or close a pull request.

        Returns:
            Its address for a new one, as `gh pr create` prints it.

        """
        self.wrote = True
        said = dict(itertools.pairwise(args))
        assert said["--repo"] == REPO
        if args[1] == "create":
            self.pulls[said["--head"]] = Pull("18", said["--title"], said["--body"])
            return f"https://github.com/{REPO}/pull/18"
        branch = next(b for b, pull in self.pulls.items() if pull.number == args[2])
        if args[1] == "close":
            del self.pulls[branch]
        else:
            self.pulls[branch] = Pull(args[2], said["--title"], said["--body"])
        return ""

    def run(
        self, call: Callable[[], int | None], env: Mapping[str, str | None]
    ) -> Ended:
        """Run a command's body on this forge, `env` its whole environment.

        Returns:
            How it ended.

        """
        stated = {name: value for name, value in env.items() if value is not None}
        with pytest.MonkeyPatch.context() as patched:
            for name in list(os.environ):
                patched.delenv(name)
            with answering(self.gh, **stated):
                return ended("propose", call)


def outputs(text: str) -> dict[str, str]:
    """Read what a step wrote to its GITHUB_OUTPUT.

    Returns:
        Each output's value by its name.

    """
    return dict(line.split("=", 1) for line in text.splitlines())


FILES: st.SearchStrategy[dict[str, bytes]] = st.dictionaries(st.text(), st.binary())


@given(FILES, FILES, st.lists(st.text()))
def test_a_branch_reads_back_as_what_was_committed(
    before: dict[str, bytes], added: dict[str, bytes], gone: list[str]
) -> None:
    """Through the same calls the belt makes, and on the branch's own head."""
    held = Held({"main": "a" * 40}, {"a" * 40: before})
    change = proposal.Addition("main", "a" * 40, "a title", added, gone)
    want = {path: text for path, text in before.items() if path not in gone} | added

    def commit_twice() -> None:
        proposal.add(REPO, "org-propose", change)
        listed = proposal.blobs(REPO, forge.head(REPO, "main"))
        assert listed == {path: proposal.blob_id(text) for path, text in want.items()}
        for path, oid in listed.items():
            assert proposal.blob(REPO, path, oid) == want[path]
        proposal.add(REPO, "org-propose", change)

    said = held.run(commit_twice, {})
    assert (said.status, said.err) == (0, "")
    assert "main has moved from" in said.out
    assert held.files("main") == want
