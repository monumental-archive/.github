"""record_draft.py, on any inputs and any release the forge gives.

The properties of `test_record_draft.py`'s fixed rows (#3649):

- V: a job that succeeded made its registry public, one that failed or
  was cancelled may have, and one that did not run is in no list; a line
  that is no result is refused by itself, and so is a list with no run.
- V: a draft with no record gets one above its notes, which it keeps;
  a published release and a draft that has one are left as they are.
- R: any answer to the read ends in a status and the belt's words, and
  nothing is written where the release could not be read.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt.release import record_draft
from tests.support import answering, prop_gh
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON

TASK = "record-draft"
RUN = "https://github.com/org/repo/actions/runs/1"
REGISTRY = st.from_regex(r"[a-z][a-z. =-]{0,10}", fullmatch=True)
# A variable of the environment, which holds no NUL.
TEXT = st.text(st.characters(codec="utf-8", exclude_characters="\0"))
# What GitHub reports of a job, the empty one for a job not in the run.
KNOWN = ("success", "failure", "cancelled", "skipped", "")
RESULTS = st.lists(st.tuples(REGISTRY, st.sampled_from(KNOWN)), max_size=5)


def unreadable(line: str) -> bool:
    """Say whether a line is no result of a registry's job.

    Returns:
        True where it names no registry or no result GitHub reports.

    """
    name, _, result = line.rpartition("=")
    return not name or result not in KNOWN


# Not one line of a list: an empty line is passed over, and is no stranger.
STRANGER = st.text(
    st.characters(exclude_categories=("Cs", "Cc", "Zl", "Zp")), min_size=1
).filter(unreadable)


def draft(registries: str | None, kind: str = "burn") -> record_draft.Draft:
    """Describe a draft with a run to cite.

    Returns:
        The draft.

    """
    return record_draft.Draft("org/repo", "v1.0.0", kind, RUN, registries=registries)


# V: each job's result says which list its registry is in.
@given(RESULTS, st.lists(st.just(""), max_size=2))
def test_each_result_is_read(results: list[tuple[str, str]], blank: list[str]) -> None:
    """Public, partly public or neither, in the list's order."""
    lines = [*blank, *(f"{name}={result}" for name, result in results), *blank]
    public, partial = record_draft.became_public(draft("\n".join(lines)))
    assert public == [name for name, result in results if result == "success"]
    assert partial == [n for n, result in results if result in {"failure", "cancelled"}]


# V: one line nobody can read refuses the list, naming it.
@given(RESULTS, STRANGER, RESULTS)
@example([], "=success", [])
@example([], "npm=Success", [])
def test_a_line_that_is_no_result_is_named(
    before: list[tuple[str, str]], stranger: str, after: list[tuple[str, str]]
) -> None:
    """Known lines around it do not hide it."""
    name, _, result = stranger.rpartition("=")
    lines = [f"{n}={r}" for n, r in before]
    listed = "\n".join([*lines, stranger, *(f"{n}={r}" for n, r in after)])
    with pytest.raises(findings.RefusedError) as refused:
        record_draft.became_public(draft(listed))
    if not name:
        assert f"'{stranger}'" in str(refused.value)
    else:
        assert str(refused.value).startswith(f"{name} has job result '{result}'")


class Run:
    """One run of the command: its environment, its forge and its ending."""

    def __init__(
        self, view: answering.Answer, edit: int, env: dict[str, str | None]
    ) -> None:
        """Run it."""

        def forge(call: answering.Call) -> answering.Answer:
            return view if call.argv[2] == "view" else answering.Answer(edit)

        given_: dict[str, str | None] = {
            "GITHUB_REPOSITORY": "org/repo",
            "REPO": None,
            "TAG": "v1.0.0",
            "KIND": "burn",
            "RUN_URL": RUN,
            "FIXED_FORWARD": None,
            "REGISTRIES": None,
            **env,
        }
        with (
            pytest.MonkeyPatch.context() as patched,
            answering.answering(forge) as tools,
        ):
            for name, value in given_.items():
                if value is None:
                    patched.delenv(name, raising=False)
                else:
                    patched.setenv(name, value)
            self.said: Ended = ended(TASK, lambda: record_draft.main([]))
        self.written = [c.stdin for c in tools.calls if c.argv[2] == "edit"]


def view(*, is_draft: bool, body: str) -> answering.Answer:
    """Answer the read of a release.

    Returns:
        gh's answer.

    """
    return answering.Answer(0, json.dumps({"isDraft": is_draft, "body": body}).encode())


class Evidence(NamedTuple):
    """What a run says of the draft it left."""

    kind: str
    cited: str | None
    fixed: str | None
    results: list[tuple[str, str]] | None


EVIDENCE = st.builds(
    Evidence,
    kind=st.sampled_from(["burn", "rehearsal", "other"]),
    cited=st.none() | st.just("") | st.just(RUN),
    fixed=st.none() | st.just("v1.0.1"),
    results=st.none() | RESULTS,
)


# V: the record goes above the notes, once, on a draft alone.
@given(
    evidence=EVIDENCE,
    is_draft=st.booleans(),
    body=TEXT | TEXT.map("<!-- draft-record: burn -->{}".format),
    edit=st.sampled_from([0, 0, 1, 4]),
)
def test_a_draft_gets_its_record(
    *, evidence: Evidence, is_draft: bool, body: str, edit: int
) -> None:
    """Refused, left alone, or written with what the evidence says."""
    kind, cited, fixed, results = evidence
    registries = None if results is None else "\n".join(f"{n}={r}" for n, r in results)
    run = Run(
        view(is_draft=is_draft, body=body),
        edit,
        {
            "KIND": kind,
            "RUN_URL": cited,
            "FIXED_FORWARD": fixed,
            "REGISTRIES": registries,
        },
    )
    if kind == "other" or (registries and (kind != "burn" or not cited)):
        assert (run.said.status, run.written) == (1, [])
        assert run.said.err.count("\n") == 1
        return
    if not is_draft or "<!-- draft-record:" in body:
        assert (run.said.status, run.written) == (0, [])
        return
    (notes,) = run.written
    assert isinstance(notes, bytes)
    text = notes.decode()
    assert text.startswith(f"<!-- draft-record: {kind} -->\n")
    assert text.endswith(f"\n\n---\n\n{body.rstrip('\n')}")
    assert (cited or "no run recorded") in text
    assert (f"- Fixed forward in: {fixed or 'pending'}" in text) == (kind == "burn")
    public = {n for n, r in results or [] if r not in {"skipped", ""}}
    assert ("became public, and they remain" in text) == bool(public)
    assert all(f"- {name}" in text for name in public)
    assert run.said.status == edit
    assert bool(run.said.err) == bool(edit)


# R: whatever the read gives, an ending by name and no blind write.
@given(
    prop_gh.answers(
        prop_gh.single(
            JSON
            | st.fixed_dictionaries({"isDraft": st.booleans() | JSON, "body": JSON})
        )
    )
)
def test_any_read_ends_by_name(answer: prop_gh.Answer) -> None:
    """What could not be read is never "no record yet"."""
    run = Run(answering.Answer(answer.status, answer.out, answer.err), 0, {})
    if run.said.status:
        assert run.said.status == 1
        assert f"{TASK}: no release at org/repo@v1.0.0, or it" in run.said.err
        assert run.written == []
    else:
        assert answer.status == 0
