"""mise_tasks.py's query, on anything mise could answer with.

- `decode` (T, R): a listing of named tasks is read by name, each as mise
  has it, the later of two of one name; any other bytes are a refusal that
  says the query.
- `tasks` (V): mise's status decides, before its output is read; its own
  words are the refusal's, and the system's where mise is not started.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, mise_tasks
from tests.support import prop_json
from tests.support.answering import Answer, Call, answering

TASK: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"name": st.text(max_size=8)}, optional={"hide": prop_json.JSON}
)
LISTING: st.SearchStrategy[object] = (
    st.lists(TASK, max_size=4) | st.lists(TASK | prop_json.JSON) | prop_json.JSON
)


def named(listing: object) -> dict[str, dict[str, object]] | None:
    """Read a listing's tasks by name.

    Returns:
        Each task; None for a listing that is not one of named tasks.

    """
    if not decoded.is_array(listing):
        return None
    found: dict[str, dict[str, object]] = {}
    for task in listing:
        name = task.get("name") if decoded.is_object(task) else None
        if not decoded.is_object(task) or not isinstance(name, str):
            return None
        found[name] = task
    return found


@given(LISTING)
def test_a_listing_is_read_by_name_or_refused(listing: object) -> None:
    """Whatever the document is."""
    want = named(listing)
    source = json.dumps(listing).encode()
    if want is not None:
        assert mise_tasks.decode(source) == want
        return
    with pytest.raises(findings.RefusedError) as refused:
        mise_tasks.decode(source)
    assert str(refused.value).startswith(
        "'mise tasks ls --hidden --json' printed no task listing: "
    )


@given(st.binary(max_size=30))
@example(b"[]\xff")
def test_any_bytes_are_a_listing_or_a_refusal(source: bytes) -> None:
    """Never another exception."""
    said = "printed no task listing"
    try:
        mise_tasks.decode(source)
    except findings.RefusedError as refused:
        said = str(refused)
    assert "printed no task listing" in said


@given(
    st.sampled_from([
        FileNotFoundError(2, "No such file or directory"),
        NotADirectoryError(20, "Not a directory"),
        PermissionError(13, "Permission denied"),
    ])
)
@example(FileNotFoundError(2, "No such file or directory"))
@example(PermissionError(13, "Permission denied"))
def test_a_mise_that_is_not_started_is_refused(why: OSError) -> None:
    """Whatever the system's reason, mise is named."""

    def mise(_: Call) -> Answer:
        raise why

    with answering(mise), pytest.raises(findings.RefusedError) as refused:
        mise_tasks.tasks()
    assert "mise" in f"{refused.value.subject}: {refused.value}"


@given(st.integers(0, 3), LISTING, st.binary(max_size=12))
@example(1, None, b"why")
def test_a_mise_that_failed_is_refused_in_its_words(
    status: int, listing: object, said: bytes
) -> None:
    """Its output is read only where it ended 0."""

    def mise(call: Call) -> Answer:
        assert call.argv[1:] == ["tasks", "ls", "--hidden", "--json"]
        return Answer(status, json.dumps(listing).encode(), said)

    want = named(listing)
    with answering(mise):
        if not status and want is not None:
            assert mise_tasks.tasks() == want
            return
        with pytest.raises(findings.RefusedError) as refused:
            mise_tasks.tasks()
    shown = decoded.shown_text(said).strip()
    words = f": {shown}" if shown else ""
    failed = f"'mise tasks ls --hidden --json' failed (exit {status}){words}"
    if status:
        assert str(refused.value) == failed
    else:
        assert "printed no task listing" in str(refused.value)
