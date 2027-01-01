"""python_types.py's verdict, on trees and a mypy nobody wrote down.

The properties of `test_python_types.py`'s fixed rows (#3658):

- Refusal (R): `pinned` is the version a belt's file pins mypy at, or a
  refusal naming the pin where it is no string.
- Invariance (V): `running` is the second word mypy's version line says,
  and None where it fails or says fewer; a line that is not UTF-8 is
  refused by name.
- Invariance (V): `check` finds a mypy that reports type errors, refuses
  one that could not judge with its status, and finds one that names the
  config it was given, apart from either, and shows its output whatever
  its bytes.
- Invariance (V): the command skips with no Python, refuses a mypy that is
  missing or not the pin, refuses two files of one module, and is
  otherwise red exactly when a file holds a seam or a run is red.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import shutil
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, python_types
from belt.tree import MISE
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

TASK = "lint:python-types"
VERSION = st.from_regex(r"[0-9]\.[0-9]{1,2}", fullmatch=True)


@given(st.one_of(st.none(), VERSION, st.integers(), st.booleans(), st.lists(VERSION)))
def test_the_pin_is_a_string_or_refused(
    value: str | int | list[str] | None,
) -> None:
    """Whichever of the belt's files holds it."""
    text = "[tools]\n"
    if value is not None:
        text += f'"pipx:mypy" = {json.dumps(value)}\n'
    with trees.standing({"include/python.toml": text}) as root:
        if isinstance(value, str):
            assert python_types.pinned(root) == value
        else:
            with pytest.raises(decoded.UndecodableError, match="pipx:mypy"):
                python_types.pinned(root)


WORDS = st.lists(
    st.sampled_from([b"mypy", b"2.4", b"(compiled:", b"\xff", b"\xc3\xa9"])
)


@given(WORDS, st.sampled_from([b" ", b"\n"]), st.sampled_from([0, 1, 2]))
@example([b"mypy", b"2.4", b"\xff"], b" ", 0)
def test_the_version_mypy_says(words: list[bytes], gap: bytes, status: int) -> None:
    """The second word of a run that ended 0."""
    with answering(lambda _: Answer(status, gap.join(words))):
        if status == 0 and b"\xff" in words:
            with pytest.raises(findings.RefusedError, match=r"^`mypy --version` "):
                python_types.running()
            return
        found = python_types.running()
    assert found == (None if status or len(words) < 2 else words[1].decode())


@given(
    said=st.binary(max_size=30), warned=st.booleans(), status=st.sampled_from([0, 1, 2])
)
@example(said=b"a\xff.py:1: error\n", warned=False, status=1)
def test_a_red_run_and_a_config_not_loaded(
    *, said: bytes, warned: bool, status: int
) -> None:
    """The config's finding and the run's ending, neither hiding the other."""
    cfg = Path("/belt/mypy.ini")
    out = said + f"{cfg}: unknown key\n".encode() * warned
    with answering(lambda _: Answer(status, out)):
        ran = ended(TASK, lambda: python_types.check(cfg, "python3", ["a.py"], ""))
    assert ran.status == max(status, int(warned))
    assert ("did not load" in ran.err) == warned
    assert ("mypy exited 1; findings above" in ran.err) == (status == 1)
    assert ("mypy exited 2: it could not judge" in ran.err) == (status == 2)
    lines = decoded.lines(decoded.shown_text(out))
    assert ran.out == "".join(f"{line}\n" for line in lines)


SEAM = "x = 1  # type: ignore\n"
NAMES = ("a.py", "c.pyi", "d/a.py", "test_b.py")
STALE = "0.0.1"


@given(
    files=st.dictionaries(st.sampled_from(NAMES), st.booleans()),
    mypy=st.sampled_from(["pinned", "stale", "failing", "missing"]),
    statuses=st.fixed_dictionaries({
        "python3": st.sampled_from([0, 1]),
        "python": st.sampled_from([0, 1]),
    }),
    environment=st.booleans(),
)
@example(files={}, mypy="missing", statuses={}, environment=False)
@example(files={"a.py": False}, mypy="missing", statuses={}, environment=False)
@example(
    files={"test_b.py": True},
    mypy="pinned",
    statuses={"python3": 1, "python": 0},
    environment=True,
)
@example(
    files={"a.py": False, "test_b.py": False},
    mypy="pinned",
    statuses={"python3": 0, "python": 0},
    environment=True,
)
@example(
    files={"a.py": False, "d/a.py": False},
    mypy="pinned",
    statuses={"python3": 0, "python": 0},
    environment=True,
)
def test_the_command_is_red_by_name(
    *,
    files: dict[str, bool],
    mypy: str,
    statuses: dict[str, int],
    environment: bool,
) -> None:
    """A mypy to ask, its version, the modules, the seams, then its verdict."""
    pin = python_types.pinned(MISE)
    planted = {name: SEAM if seam else "x = 1\n" for name, seam in files.items()}
    if environment:
        planted["mise.python.toml"] = ""

    def answer(call: Call) -> Answer | None:
        if call.program == "uv":
            return Answer()
        if "--version" in call.argv:
            version = STALE if mypy == "stale" else pin
            return Answer(int(mypy == "failing"), f"mypy {version} (compiled)".encode())
        return Answer(statuses[Path(call.after("--python-executable")).name])

    def which(program: str) -> str | None:
        return None if (program, mypy) == ("mypy", "missing") else program

    with (
        trees.standing(planted),
        answering(answer, real=["git"]),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(shutil, "which", which)
        ran = ended(TASK, lambda: python_types.main([]))
    if not files:
        assert ran == (0, f"{TASK}: no Python tracked, skipped\n", "")
        return
    refused = {
        "missing": "mypy is missing",
        "stale": f"mypy {STALE} is running",
        "failing": "mypy unknown is running",
    }
    if mypy in refused:
        assert ran.status == 1
        assert refused[mypy] in ran.err
        assert ("the tree tracks no mise.python.toml" in ran.err) != environment
        return
    seams = [f"  {name}:1: " for name, seam in files.items() if seam]
    clash = {"a.py", "d/a.py"} <= {*files}
    runs = {"python" if name == "test_b.py" else "python3" for name in files}
    red = 0 if clash else sum(statuses[each] for each in runs)
    assert all(seam in ran.err for seam in seams)
    assert ("  a: a, d/a\n" in ran.err) == clash
    assert ran.err.count("mypy exited 1") == red
    assert ran.status == int(clash or bool(seams) or red > 0)
    clean = f"{len(files)} file(s) clean under mypy {pin}"
    assert (clean in ran.out) == (ran.status == 0)
