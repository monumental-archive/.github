"""arbitre_findings.py's two readers, on output nobody wrote down (#3569).

- Selection (S): the rules read from arbitre's list are those it marks
  online, each once for each entry and in the list's order.
- Refusal (R): whatever arbitre prints, as its list of rules or as its
  report, is read or refused by name, and never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json

from hypothesis import example, given
from hypothesis import strategies as st

from belt import arbitre_findings, findings

JSON: st.SearchStrategy[object] = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=5),
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(st.text(max_size=5), inner, max_size=3)
    ),
    max_leaves=8,
)
RULE = st.fixed_dictionaries({"id": st.text(max_size=8), "online": st.booleans()})
# A list of rules, or a report, with any value where one of its fields is.
LISTED = st.lists(st.fixed_dictionaries({}, optional={"id": JSON, "online": JSON}))
RESULT = st.fixed_dictionaries(
    {}, optional={"ruleId": JSON, "message": JSON, "locations": JSON}
)
REPORT = st.fixed_dictionaries({
    "version": st.just(arbitre_findings.VERSION),
    "runs": JSON | st.lists(st.fixed_dictionaries({"results": st.lists(RESULT)})),
})
PRINTED = st.binary(max_size=40) | (JSON | LISTED | REPORT).map(
    lambda value: json.dumps(value).encode()
)


@given(st.lists(RULE))
def test_the_rules_marked_online_are_the_ones_read(
    listed: list[dict[str, object]],
) -> None:
    """S."""
    read = arbitre_findings.online_rules(json.dumps(listed).encode())
    assert read == [rule["id"] for rule in listed if rule["online"]]


@given(PRINTED)
@example(b'[{"online": 1}]')
@example(b'{"version": "2.1.0", "runs": [{"results": [{"locations": [0]}]}]}')
def test_any_output_is_read_or_refused(printed: bytes) -> None:
    """R."""
    for read in (arbitre_findings.online_rules, arbitre_findings.read_report):
        with contextlib.suppress(findings.RefusedError):
            read(printed)
