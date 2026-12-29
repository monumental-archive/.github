"""bestpractices_lint.py's rules, on answer files nobody wrote down.

The properties of `test_bestpractices_lint.py`'s fixed rows
(.github#3659), over generated `.bestpractices.json` files, at each place
the badge app reads one and at the stub's:

- Invariance (V): each rule is red for a file exactly where the file breaks
  it, whatever the others say: a key in the display-ID form, a file past
  the size cap, and, in the stub alone, an answer that cites nothing under
  the canon.
- Refusal (R): any bytes under one of the names are clean or refused, one
  refusal a rule.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
import json
from contextlib import redirect_stdout
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import bestpractices_lint as lint
from belt import findings, launcher
from tests.support import prop_json, trees

CANON = "https://github.com/monumental-archive/.github/"
PLACES = st.sampled_from([
    ".bestpractices.json",
    "a/.bestpractices.json",
    ".project.d/bestpractices.json",
    lint.STUB,
])
CRITERION = st.from_regex(r"[a-z]{1,4}(_[a-z]{1,4})?", fullmatch=True)
DISPLAY = st.from_regex(
    r"OSPS-[A-Z]{2}-[0-9]{2}\.[0-9]{2}_(status|justification)", fullmatch=True
)
STATUS = st.sampled_from(["Met", "Unmet", "?", None])
SOURCED = st.just(f"the org's own control: {CANON}blob/main/x")
JUSTIFICATION = st.none() | SOURCED | st.text(max_size=12)
# Keys near the display-ID form that the app does read, or never had.
NEAR = st.sampled_from(["osps_ac_01_01_status", "OSPS-AC-1.01_status", "OSPS-AC-01.01"])


class Answers(NamedTuple):
    """A file: each criterion's status and justification, and its other keys."""

    criteria: dict[str, tuple[str | None, str | None]]
    display: set[str]
    near: set[str]
    size: int

    def text(self) -> str:
        """Write the file, padded with blanks past its cap or to it.

        Returns:
            The JSON text.

        """
        document: dict[str, str | None] = dict.fromkeys(self.near | self.display, "?")
        for name, (status, justification) in self.criteria.items():
            document[f"{name}_status"] = status
            if justification is not None:
                document[f"{name}_justification"] = justification
        return json.dumps(document).ljust(self.size)

    def broken(self, path: str) -> list[str]:
        """Say which rules the file breaks, apart from the module.

        Returns:
            A word a rule, in the module's order.

        """
        unsourced = [
            name
            for name, (status, justification) in self.criteria.items()
            if status in {"Met", "Unmet"} and CANON not in (justification or "")
        ]
        rules = {
            "display-ID": bool(self.display),
            "bytes": self.size > lint.MAX_FILE_SIZE,
            "pre-set": path == lint.STUB and bool(unsourced),
        }
        return [rule for rule, red in rules.items() if red]


ANSWERS = st.builds(
    Answers,
    st.dictionaries(CRITERION, st.tuples(STATUS, JUSTIFICATION), max_size=4),
    st.sets(DISPLAY, max_size=3),
    st.sets(NEAR),
    st.sampled_from([0, 0, lint.MAX_FILE_SIZE, lint.MAX_FILE_SIZE + 1]),
)


def refusals(files: dict[str, str | bytes]) -> list[findings.RefusedError]:
    """Judge a tree tracking these files.

    Returns:
        Each refusal, in the order raised; none for a clean tree.

    """
    with trees.standing(files):
        try:
            with redirect_stdout(io.StringIO()) as out:
                assert lint.main([]) == 0
        except ExceptionGroup as group:
            refused, others = group.split(findings.RefusedError)
            if refused is None or others is not None:
                raise
            return list(launcher.leaves(refused))
    said = f"{len(files)} file(s) clean" if files else "no .bestpractices.json, skipped"
    assert out.getvalue().endswith(f": {said}\n")
    return []


@given(st.dictionaries(PLACES, ANSWERS, max_size=3))
@example({})
def test_a_rule_is_red_exactly_where_it_is_broken(files: dict[str, Answers]) -> None:
    """Every file, every rule, each named once on its file."""
    found = refusals({path: answers.text() for path, answers in files.items()})
    broken = [
        (path, rule)
        for path, answers in sorted(files.items())
        for rule in answers.broken(path)
    ]
    assert [refused.subject for refused in found] == [path for path, _ in broken]
    for refused, (path, rule) in zip(found, broken, strict=True):
        assert rule in str(refused)
        if rule == "display-ID":
            keys = sorted(f'"{key}"' for key in files[path].display)
            assert list(refused.detail[:-1]) == keys


@given(
    PLACES,
    st.binary()
    | prop_json.JSON.map(lambda value: json.dumps(value).encode())
    | st.dictionaries(CRITERION.map(lambda name: f"{name}_status"), prop_json.JSON).map(
        lambda value: json.dumps(value).encode()
    ),
)
@example(lint.STUB, b"[]")
def test_any_file_is_judged(path: str, content: bytes) -> None:
    """Refused on the file or clean, one refusal a rule."""
    found = refusals({path: content})
    assert len(found) <= 3
