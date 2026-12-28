"""arbitre_findings.py's reader, on output nobody wrote down (#3569).

- Refusal (R): whatever arbitre prints as its report is read or refused
  by name, and never a traceback.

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
RESULT = st.fixed_dictionaries(
    {}, optional={"ruleId": JSON, "message": JSON, "locations": JSON}
)
REPORT = st.fixed_dictionaries({
    "version": st.just(arbitre_findings.VERSION),
    "runs": JSON | st.lists(st.fixed_dictionaries({"results": st.lists(RESULT)})),
})
PRINTED = st.binary(max_size=40) | (JSON | REPORT).map(
    lambda value: json.dumps(value).encode()
)


@given(PRINTED)
@example(b'{"version": "2.1.0", "runs": [{"results": [{"locations": [0]}]}]}')
def test_any_output_is_read_or_refused(printed: bytes) -> None:
    """R."""
    with contextlib.suppress(findings.RefusedError):
        arbitre_findings.read_report(printed)
