"""proposal.py, the one proposer, on artifacts and forges nobody wrote.

The properties of `test_proposal.py`'s fixed rows (#3650). The artifact
was written by a job that ran the repository's code, and what the forge
answers is another party's word:

- Conservation (P): `check` returns every file of an artifact with its own
  bytes, in byte order of its path, or refuses the artifact whole, naming
  each entry that is no readable file at a path the caller's rule takes,
  and nothing else; or refuses one it cannot list.
- Oracle (O): `blobs` lists a tree's regular files, each by its path, and
  no other entry; a tree the forge cut short is refused.
- Round trip (T): `blob` gives back the bytes the forge encoded, however
  its lines are broken, and the call `open_pull` makes names the branches
  it was asked for, whatever characters they hold.
- Model (O): after `propose` the proposal's branch is the default branch's
  head plus the files that branch does not hold, with one pull request
  open from it, or neither is there; the default branch never moves.
- Refusal (R): whatever one call of the forge answers, a run ends or is
  refused by name, never with another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import base64
import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt.release import proposal
from tests.support import answering, prop_artifact, prop_gh, prop_held_forge
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    import contextlib

MAIN = "a" * 40
OLD = "b" * 40
BRANCH = "some-branch"
AT = proposal.Job(
    prop_held_forge.REPO, "main", "org-propose", "https://forge.example/1"
)

FILES: st.SearchStrategy[dict[str, bytes]] = st.dictionaries(
    st.sampled_from(["a", "b", "d/c"]), st.sampled_from([b"", b"one", b"\xfftwo"])
)
MODES = ["100644", "100755", "040000", "120000", "160000"]
TREE: st.SearchStrategy[dict[str, tuple[str, str]]] = st.dictionaries(
    st.text(), st.tuples(st.sampled_from(MODES), st.text())
)
FIELDS: st.SearchStrategy[object] = st.fixed_dictionaries(
    {}, optional={"path": JSON, "mode": st.sampled_from(MODES) | JSON, "sha": JSON}
)
DOCUMENT: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "truncated": st.booleans() | JSON,
        "tree": st.lists(FIELDS | JSON, max_size=4) | JSON,
    },
)
# What git lets a branch's name hold, and an address gives a meaning to.
REF: st.SearchStrategy[str] = st.text(
    st.sampled_from("ab/#&%+=;") | st.characters(categories=["L", "N"]), min_size=1
)


def served(said: str) -> contextlib.AbstractContextManager[answering.Tools]:
    """Answer every call of the forge the same.

    Returns:
        The block's programs, to enter.

    """
    answer = answering.Answer(0, f"{prop_held_forge.HEADERS}{said}".encode())
    return answering.answering(lambda _: answer)


def no_dash(path: str) -> str:
    """Refuse a path with a dash, as a caller's rule refuses some.

    Returns:
        The reason, or the empty string.

    """
    return "a dash" if "-" in path else ""


def refused_for(entry: prop_artifact.Entry) -> str:
    """Say why an entry other than a directory is refused under `no_dash`.

    Returns:
        The reason, or the empty string.

    """
    kinds = {"link": "a symbolic link", "pipe": "not a regular file"}
    sealed = "a file that cannot be read" if entry.kind == "sealed" else ""
    return kinds.get(entry.kind) or no_dash(entry.path) or sealed


@given(prop_artifact.entries(prop_artifact.PATH))
def test_an_artifact_is_read_whole_or_refused_by_name(
    drawn: list[prop_artifact.Entry],
) -> None:
    """Each file's bytes in byte order, or each refused entry in that order."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        laid = [e for e in prop_artifact.lay(root, drawn) if e.kind != "directory"]
        laid.sort(key=lambda entry: os.fsencode(entry.path))
        refused = [f"refused {e.path}: {why}" for e in laid if (why := refused_for(e))]
        if any(entry.kind == "closed" for entry in laid):
            with pytest.raises(findings.RefusedError, match=r"^could not list "):
                proposal.check(root, no_dash)
        elif refused:
            with pytest.raises(findings.RefusedError) as raised:
                proposal.check(root, no_dash)
            assert list(raised.value.detail) == refused
        else:
            read = list(proposal.check(root, no_dash).items())
            assert read == [(entry.path, entry.text) for entry in laid]


@given(st.none() | prop_artifact.KIND)
def test_what_stands_where_the_artifact_goes_is_read_or_refused(
    kind: prop_artifact.Kind | None,
) -> None:
    """Nothing there is an artifact with no file; only a directory is one."""
    with tempfile.TemporaryDirectory() as scratch:
        candidates = Path(scratch) / "download" / "candidates"
        if kind is not None:
            entry = prop_artifact.Entry("download/candidates", kind, b"x")
            assert prop_artifact.lay(Path(scratch), [entry]) == [entry]
        proposal.make_absent(candidates)
        if kind in {None, "directory"}:
            assert proposal.check(candidates, no_dash) == {}
        else:
            why = "could not list" if kind == "closed" else "is not the downloaded"
            with pytest.raises(findings.RefusedError, match=why):
                proposal.check(candidates, no_dash)


@given(st.text(), st.dictionaries(st.sampled_from(["writes", "staged"]), st.booleans()))
def test_step_outputs_are_added_to_what_is_there(
    before: str, said: dict[str, bool]
) -> None:
    """Each value given, after every byte the step already wrote."""
    with tempfile.TemporaryDirectory() as scratch:
        outputs = Path(scratch) / "output"
        outputs.write_bytes(before.encode())
        proposal.write_outputs(outputs, **said)
        after = outputs.read_bytes().decode()
    assert after.startswith(before)
    assert prop_held_forge.outputs(after.removeprefix(before)) == {
        name: json.dumps(yes) for name, yes in said.items()
    }


@given(tree=TREE, truncated=st.booleans())
def test_a_tree_s_regular_files_are_listed(
    *, tree: dict[str, tuple[str, str]], truncated: bool
) -> None:
    """Every regular file and nothing else, or a refusal of a tree cut short."""
    listed = [{"path": p, "mode": mode, "sha": sha} for p, (mode, sha) in tree.items()]
    said = json.dumps({"truncated": truncated, "tree": listed})
    with served(said):
        if truncated:
            with pytest.raises(findings.RefusedError, match="truncated"):
                proposal.blobs(prop_held_forge.REPO, MAIN)
        else:
            assert proposal.blobs(prop_held_forge.REPO, MAIN) == {
                path: sha
                for path, (mode, sha) in tree.items()
                if mode in {"100644", "100755"}
            }


@given(prop_gh.single(DOCUMENT | JSON).map(bytes.decode) | st.text())
def test_any_answer_for_a_tree_is_read_or_refused(said: str) -> None:
    """A path to an id for each file, or the reader's own refusal."""
    with served(said):
        listed = prop_held_forge.answered(
            lambda: proposal.blobs(prop_held_forge.REPO, MAIN)
        )
    if isinstance(listed, findings.RefusedError):
        assert str(listed)
    else:
        assert all(isinstance(oid, str) for oid in listed.values())


@given(st.binary(), st.integers(1, 80))
def test_a_blob_is_the_bytes_the_forge_encoded(text: bytes, width: int) -> None:
    """Wherever the answer's lines are broken."""
    encoded = base64.b64encode(text).decode()
    broken = "\n".join(encoded[at : at + width] for at in range(0, len(encoded), width))
    with served(broken):
        assert proposal.blob(prop_held_forge.REPO, "a", MAIN) == text


@given(st.text())
@example("abc")
@example("{!}YWJj")
@example("\u00e9")
def test_any_answer_for_a_blob_is_read_or_refused(said: str) -> None:
    """Bytes that encode to the answer, or a refusal that names the file."""
    with served(said):
        text = prop_held_forge.answered(
            lambda: proposal.blob(prop_held_forge.REPO, "d/a", MAIN)
        )
    if isinstance(text, findings.RefusedError):
        assert str(text) == f"the forge's answer for d/a, blob {MAIN}, is not base64"
    else:
        assert len(base64.b64encode(text)) == len("".join(said.split()))


@given(REF, REF, st.from_regex(r"[a-z-]{1,8}(/[a-z.-]{1,8})?", fullmatch=True))
@example("release#1", "a&base=b", "owner/name")
def test_the_open_pull_request_is_asked_for_by_its_two_branches(
    default: str, branch: str, repo: str
) -> None:
    """Whatever the names hold, the address asks for those and no others."""
    with served("17\n") as asked:
        assert proposal.open_pull(repo, default, branch) == "17"
    url = urlsplit(asked.calls[0].argv[2])
    assert url.path == f"repos/{repo}/pulls"
    assert not url.fragment
    assert parse_qs(url.query, strict_parsing=True) == {
        "state": ["open"],
        "base": [default],
        "head": [f"{repo.partition('/')[0]}:{branch}"],
    }


def held(
    main: dict[str, bytes], old: dict[str, bytes] | None, *, opened: bool, left: bool
) -> prop_held_forge.Held:
    """Hold a repository, its proposal's branch at `old` where there is one.

    `opened` is whether that branch has its pull request, and `left`
    whether a run that died left its `-next` branch.

    Returns:
        The repository.

    """
    forge_held = prop_held_forge.Held({"main": MAIN}, {MAIN: main})
    if old is not None:
        forge_held.refs[BRANCH] = OLD
        forge_held.commits[OLD] = old
        if opened:
            forge_held.pulls[BRANCH] = prop_held_forge.Pull("17")
    if left:
        forge_held.refs[f"{BRANCH}-next"] = MAIN
    return forge_held


@given(
    st.builds(held, FILES, st.none() | FILES, opened=st.booleans(), left=st.booleans()),
    FILES,
    prop_held_forge.BROKEN,
)
def test_a_proposal_is_the_default_branch_plus_what_it_lacks(
    repository: prop_held_forge.Held,
    files: dict[str, bytes],
    broken: prop_held_forge.Broken | None,
) -> None:
    """One commit and one pull request, or neither; or a call broke the run."""
    main = dict(repository.commits[MAIN])
    repository.broken = broken
    asked = proposal.Proposal(BRANCH, "a title", "a body", files)
    ended = repository.run(lambda: proposal.propose(AT, asked), {})
    assert repository.refs["main"] == MAIN
    assert repository.commits[MAIN] == main
    if repository.struck:
        assert ended.status in {0, 1}
        assert ended.out or ended.err
        return
    assert (ended.status, ended.err) == (0, "")
    if files.items() <= main.items():
        assert BRANCH not in repository.refs
        assert not repository.pulls
        return
    assert repository.files(BRANCH) == main | files
    assert f"{BRANCH}-next" not in repository.refs
    pull = repository.pulls[BRANCH]
    assert (pull.title, pull.body) == ("a title", "a body")
