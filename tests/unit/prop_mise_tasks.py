"""mise_tasks.py's query, on anything mise could answer with.

- `decode` (T, R): a listing of named tasks is read by name, each as mise
  has it, the later of two of one name; any other bytes are a refusal that
  says the query.
- `tasks` (V): mise's status decides, before its output is read; its own
  words are the refusal's.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, mise_tasks
from tests.support import planted, prop_json

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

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


@given(st.integers(0, 3), LISTING, st.text(max_size=12))
def test_a_mise_that_failed_is_refused_in_its_words(
    status: int, listing: object, said: str
) -> None:
    """Its output is read only where it ended 0."""

    def mise(
        args: list[str], *, env: Mapping[str, str] | None, cwd: Path
    ) -> tuple[int, str, str]:
        del env, cwd
        assert args == ["tasks", "ls", "--hidden", "--json"]
        return status, json.dumps(listing), said

    want = named(listing)
    with planted.answering(mise=mise):
        if not status and want is not None:
            assert mise_tasks.tasks() == want
            return
        with pytest.raises(findings.RefusedError) as refused:
            mise_tasks.tasks()
    words = f": {said.strip()}" if said.strip() else ""
    failed = f"'mise tasks ls --hidden --json' failed (exit {status}){words}"
    if status:
        assert str(refused.value) == failed
    else:
        assert "printed no task listing" in str(refused.value)
