"""coverage_run.py's readers of `ps`, cargo and the directories runs left.

The properties of `test_coverage_run.py`'s fixed rows (#3662), over
generated process listings, run directories, exports and answers:

- Invariance (V): `outermost_mise` is the last mise met climbing from
  this process by the parents `ps` lists, whatever else is listed and
  however the climb ends, a parent that is its own child included.
- Refusal (R): a `ps` that fails, or lists what is no process, is a
  refusal that says so.
- Invariance (V): `sweep` removes the directories named for a pid no
  process holds, and nothing else.
- Round trip (T): what a shell would read from an export, `exports`
  reads; any other bytes are read or refused.
- Invariance (V): `overriding` puts the environment back as it was,
  whatever the block did.
- Refusal (R): `rust_env` answers with the target directory first, or
  refuses with the status of the step that failed.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import os
import shlex
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_run, findings
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering
from tests.support.prop_json import JSON

ME = 7
PID = st.integers(0, 9)
COMMAND = st.sampled_from(["mise", "/opt/my tools/mise", "bash", "not-mise", ""])
LISTED = st.dictionaries(PID, st.tuples(PID, COMMAND), max_size=10)
STATUS = st.sampled_from([0, 0, 0, 1, 101])


def climbed(listed: dict[int, tuple[int, str]]) -> int | None:
    """Climb from this process by its parents, as `ps` lists them.

    Returns:
        The pid of the last mise met, or None where none was.

    """
    found, at, seen = None, ME, set[int]()
    while at in listed and at not in seen:
        seen.add(at)
        parent, command = listed[at]
        if command.rpartition("/")[2] == "mise":
            found = at
        at = parent
    return found


@given(LISTED, STATUS, st.sampled_from(["", "", "", "7", "x 1 mise", "7 x mise"]))
@example({ME: (ME, "mise")}, 0, "")
@example({ME: (3, ""), 3: (0, "mise")}, 0, "")
def test_the_run_is_the_outermost_mise(
    listed: dict[int, tuple[int, str]], status: int, strange: str
) -> None:
    """The last mise above, or a refusal that quotes what ps got wrong."""
    lines = [f"{pid:>5} {up:>5} {name}" for pid, (up, name) in listed.items()]
    printed = "".join(f"{line}\n" for line in [*lines, *filter(None, [strange])])
    with (
        answering(lambda _: Answer(status, printed.encode())),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(os, "getpid", lambda: ME)
        if status or strange:
            with pytest.raises(findings.RefusedError) as refused:
                coverage_run.outermost_mise()
            said = str(refused.value)
            assert said.startswith("ps cannot say which mise this runs under: ")
            assert status or repr(strange) in said
            return
        assert coverage_run.outermost_mise() == climbed(listed)


# One a process can hold, and one no process can.
PIDS = st.one_of(st.integers(1, 99999), st.integers(2**31, 2**70))
HELD = st.sampled_from([None, ProcessLookupError, PermissionError])


@given(
    st.dictionaries(PIDS, HELD, max_size=5),
    st.sampled_from([
        "org-coverage-x",
        "org-coverage-",
        "coverage-1",
        "org-coverage-1.k",
    ]),
    st.sampled_from(["org-coverage-0", "gate-run", ""]),
)
def test_only_a_dead_runs_directory_goes(
    pids: dict[int, type[OSError] | None], other: str, mine: str
) -> None:
    """Dead pids' go, and only for a run whose own directory has the shape."""

    def kill(pid: int, _signal: int) -> None:
        if pid >= 2**31:
            msg = "Python int too large to convert to C int"
            raise OverflowError(msg)
        held = pids[pid]
        if held is not None:
            raise held

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(os, "kill", kill)
        base = Path(scratch)
        names = {*(f"org-coverage-{pid}" for pid in pids), other, *filter(None, [mine])}
        for name in names:
            (base / name / "python").mkdir(parents=True)
        coverage_run.sweep(str(base / mine) if mine else "")
        dead = {
            f"org-coverage-{p}"
            for p, held in pids.items()
            if held is ProcessLookupError or p >= 2**31
        }
        gone = dead if mine == "org-coverage-0" else set[str]()
        assert {path.name for path in base.iterdir()} == names - gone


NAME = st.from_regex(r"[A-Z][A-Z0-9_]{0,8}", fullmatch=True)
VALUE = st.text(
    # A carriage return is a line's end to the reader, and in no path here.
    st.characters(blacklist_characters="\x00\r", blacklist_categories=["Cs"]),
    max_size=12,
)
EXPORTED = st.dictionaries(NAME, VALUE, max_size=4)


@given(EXPORTED, st.sampled_from(["export ", ""]))
def test_an_export_reads_as_a_shell_reads_it(
    values: dict[str, str], export: str
) -> None:
    """Each variable's value, whatever it holds."""
    lines = [f"{export}{name}={shlex.quote(value)}\n" for name, value in values.items()]
    assert coverage_run.exports("".join(lines).encode()) == values


@given(st.one_of(st.binary(max_size=20), st.sampled_from([b"A='", b'A="b', b"A=\\"])))
@example(b"export LLVM_PROFILE_FILE=/t/\xff.profraw\n")
def test_any_bytes_are_exports_or_refused(printed: bytes) -> None:
    """Read, or refused in the shell reader's words."""
    found, said = None, ""
    try:
        found = coverage_run.exports(printed)
    except findings.RefusedError as refused:
        said = str(refused)
    if found is None:
        assert "printed what no shell reads: " in said
    else:
        assert not found or b"=" in printed


@given(before=EXPORTED, values=EXPORTED, within=EXPORTED, fails=st.booleans())
def test_the_environment_is_put_back(
    *,
    before: dict[str, str],
    values: dict[str, str],
    within: dict[str, str],
    fails: bool,
) -> None:
    """The names overridden, in the block and after it, a block that raises too."""
    with answering(lambda _: Answer(), **before):
        base = dict(os.environ)
        assert base.items() >= before.items()
        with contextlib.suppress(InterruptedError), coverage_run.overriding(values):
            assert dict(os.environ) == base | values
            os.environ.update({k: v for k, v in within.items() if k in values})
            if fails:
                raise InterruptedError
        assert dict(os.environ) == base


DOCUMENT = st.one_of(
    st.fixed_dictionaries({"target_directory": st.one_of(st.just("/t/target"), JSON)}),
    JSON,
)


@given(
    DOCUMENT,
    st.fixed_dictionaries({"metadata": STATUS, "llvm-cov": STATUS, "-vV": STATUS}),
    EXPORTED,
)
def test_the_rust_environment_or_the_step_that_failed(
    document: object, statuses: dict[str, int], values: dict[str, str]
) -> None:
    """The target directory, then what show-env adds, each step's status kept."""
    exported = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in values.items())
    printed = {
        "metadata": json.dumps(document),
        "-vV": support.rustc_verbose(),
        "llvm-cov": exported,
    }

    def answer(call: Call) -> Answer:
        return Answer(statuses[call.argv[1]], printed[call.argv[1]].encode())

    named = document.get("target_directory") if isinstance(document, dict) else None
    # rustc's own failure is a finding, with no status of its own to keep.
    ends = [
        statuses["metadata"],
        int(not isinstance(named, str) or not named),
        min(statuses["-vV"], 1),
        statuses["llvm-cov"],
    ]
    failed = next(filter(None, ends), 0)
    with answering(answer) as tools:
        if failed:
            with pytest.raises(findings.RefusedError) as refused:
                coverage_run.rust_env(subject="rust")
            assert refused.value.status == failed
            return
        derived = coverage_run.rust_env(subject="rust")
    target = f"{named}/llvm-cov-target-{support.stand_in_digest()}/target"
    assert derived == {"CARGO_TARGET_DIR": target} | values
    assert tools.calls[-1].env["CARGO_TARGET_DIR"] == target
