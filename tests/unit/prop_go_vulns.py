"""go_vulns.py's walk, on whatever go, govulncheck and stele answer.

The properties of `test_go_vulns.py`'s fixed rows (#3665), the three
tools answered in this process:

- Conservation (C): every module is judged past a red one, and the
  command ends with the first red module's status.
- Refusal (R): a go.mod go cannot read, or an account of it that is not
  go's, ends the run by name with status 1, and no input ends it in a
  traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import go_vulns, lazy_tools
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON

TASK = "audit:go-vulns"
STATUS = st.just(0) | st.integers(min_value=-15, max_value=255)


class Module(NamedTuple):
    """What each tool answers for one module."""

    read: int
    account: bytes | None
    scanned: int
    judged: int
    verdict: str | None


MODULE = st.builds(
    Module,
    read=STATUS,
    account=st.one_of(
        st.none(),
        st.none(),
        JSON.map(lambda value: json.dumps(value).encode()),
        JSON.map(lambda value: json.dumps({"Module": value}).encode()),
        JSON.filter(lambda value: not isinstance(value, str)).map(
            lambda value: json.dumps({"Module": {"Path": value}}).encode()
        ),
        st.binary(),
    ),
    scanned=STATUS,
    judged=STATUS,
    verdict=st.sampled_from(["PASS", "PASS", "FAIL", None]),
)


@given(
    st.dictionaries(st.sampled_from([".", "a", "a/b", "é d"]), MODULE, max_size=4),
    st.binary(max_size=20),
)
def test_every_module_is_judged(modules: dict[str, Module], words: bytes) -> None:
    """Up to one that go cannot name, which ends the walk."""

    def answer(call: Call) -> Answer:
        if call.program == "git":
            names = [f"{d}/go.mod".removeprefix("./") for d in modules]
            return git_lists.listed(call, names)
        if call.program == "stele":
            module = modules[call.after("--subject").removeprefix("example.com/")]
            document = {"subject": "s", "verdict": module.verdict}
            return Answer(module.judged, json.dumps(document).encode())
        assert call.cwd is not None
        module = modules[call.cwd]
        if call.program == "go":
            named = {"Module": {"Path": f"example.com/{call.cwd}"}}
            account = (
                json.dumps(named).encode() if module.account is None else module.account
            )
            return Answer(module.read, account, words)
        return Answer(module.scanned, b"{}")

    with (
        tempfile.TemporaryDirectory() as tree,
        answering(answer) as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.chdir(tree)
        for directory in modules:
            Path(directory).mkdir(parents=True, exist_ok=True)
        patched.setattr(lazy_tools, "tool", str)
        got = ended(TASK, lambda: go_vulns.main([]))
    if not modules:
        assert got == (0, f"{TASK}: no go.mod tracked, skipped\n", "")
        return
    red: list[int] = []
    asked: list[str] = []
    for module in modules.values():
        asked.append("go")
        if module.read or module.account is not None:
            red = [1]
            break
        asked.append("govulncheck")
        if module.scanned:
            red.append(module.scanned)
            continue
        asked.append("stele")
        # No verdict is no report; a red verdict stele ends 0 on is 1.
        unread = module.verdict is None
        red += [1] if unread else [module.judged] if module.judged else []
    said = any(line.startswith(TASK) for line in got.err.splitlines())
    assert got.status == (red[0] if red else int(said))
    assert [name for name in tools.programs() if name != "git"] == asked
