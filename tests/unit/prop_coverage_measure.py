"""coverage_measure.py's legs, on trees, runs and reports nobody wrote down.

The properties of `test_coverage_measure.py`'s fixed rows (#3662). A leg's
property draws what the tree tracks, what the test run left, what each
tool prints and, at most, one step that fails, and asserts the one answer:

- Invariance (V): each leg gives the figure of the report it was handed,
  as the report states it, and says nothing for a run that measured none.
- Refusal (R): a step that fails, a report that is no document and one
  that counts nothing are each refused in their own words, and no bytes a
  tool prints end otherwise.
- Invariance (V): the legs named, and the legs measured, are the ones the
  tree's files, its `test` task and its floor's record call for; and what
  `reports` keeps beside the reports is the lines it gave.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import os
import shlex
import tempfile
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import (
    coverage_floor,
    coverage_measure,
    coverage_run,
    decoded,
    findings,
    launcher,
    pgrx_test,
    pytest_env,
)
from belt import coverage_merge as cm
from tests.support import shared as support
from tests.support.answering import Answer, Call, Tools, answering
from tests.support.measured import VENV
from tests.support.prop_json import JSON
from tests.support.prop_lcov import JUNK, TRACEFILES, Tracefile

if TYPE_CHECKING:
    from collections.abc import Callable

LABEL = "coverage:check"
STATUS = st.sampled_from([0, 0, 1, 101])
NIGHTLY = "nightly-2026-07-20"
EMPTY = Tracefile("", {}, {})


def percent(report: Tracefile) -> str:
    """Spell a report's figure as a leg line does.

    Returns:
        The percentage of the lines found that were hit, "" for no line.

    """
    return f"{report.hit * 100 / report.found:.16g}" if report.found else ""


# The three ways a tool is started.
@given(st.binary(max_size=8), STATUS)
def test_a_query_answers_in_text_or_not_at_all(printed: bytes, status: int) -> None:
    """Nothing for a tool that failed; bytes that are no text are refused."""
    text = None
    with contextlib.suppress(decoded.UndecodableError):
        text = "" if status else decoded.load_text(printed)
    with answering(lambda _: Answer(status, printed)):
        if text is None:
            with pytest.raises(decoded.UndecodableError, match="not UTF-8"):
                coverage_measure.quiet(["go"])
        else:
            assert coverage_measure.quiet(["go"]) == text


@given(st.binary(max_size=8), STATUS)
def test_a_tool_answers_or_is_refused_with_its_status(
    printed: bytes, status: int
) -> None:
    """Its output where it is read, and its status where it failed."""
    argv = ["/opt/go", "tool"]
    with answering(lambda _: Answer(status, printed)) as tools:
        if not status:
            coverage_measure.to_stderr(argv)
            assert coverage_measure.read(argv) == printed
            assert tools.out == ""
            return
        for start in (coverage_measure.to_stderr, coverage_measure.read):
            with pytest.raises(findings.RefusedError) as refused:
                start(argv)
            assert (str(refused.value), refused.value.status) == (
                f"go tool exited {status}",
                status,
            )


KEYS = st.lists(st.one_of(st.integers(0, 3), st.sampled_from(["a", "b"])), max_size=3)


@given(value=JSON, keys=KEYS, whole=st.booleans())
def test_a_path_leads_to_its_value_or_to_none(
    *,
    value: object,
    keys: list[int | str],
    whole: bool,
) -> None:
    """A document built around a value gives it back; past its end is none."""
    document = value
    for key in reversed(keys):
        document = (
            [None] * key + [document] if isinstance(key, int) else {key: document}
        )
    assert coverage_measure.at(document, *keys) == value
    if keys and not whole:
        other = "z" if isinstance(keys[-1], str) else keys[-1] + 1
        assert coverage_measure.at(document, *keys[:-1], other) is None
        assert (
            coverage_measure.at(document, *keys[:-1], "z" if other != "z" else 0)
            is None
        )


@given(text=st.one_of(JSON.map(json.dumps), st.text(max_size=6)), there=st.booleans())
def test_a_report_is_a_document_or_named(*, text: str, there: bool) -> None:
    """Printed or written, it reads the same, and a refusal says which it is."""
    source = text.encode()
    # One of them, or none: a document can itself be null.
    documents: list[object] = []
    with contextlib.suppress(decoded.UndecodableError):
        documents.append(decoded.load_json(source))
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch, "report")
        if there:
            path.write_bytes(source)
        for document in documents:
            read = coverage_measure.report_document(source, "the report")
            assert read == document
            found = coverage_measure.json_file(path, "the report")
            assert found == (read if there else None)
            return
        with pytest.raises(findings.RefusedError) as refused:
            coverage_measure.report_document(source, "the report")
        assert str(refused.value).startswith("the report could not be read: ")
        if there:
            with pytest.raises(findings.RefusedError) as written:
                coverage_measure.json_file(path, "the report")
            assert str(written.value) == str(refused.value)
            assert written.value.subject == str(path)


@given(
    TRACEFILES,
    st.one_of(st.none(), JUNK),
    st.sampled_from(["there", "there", "none", "bytes"]),
)
def test_a_reports_figure_is_its_lines(
    report: Tracefile, junk: str | None, how: str
) -> None:
    """Lines hit of those found; a report with none has no figure."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch, "lcov.info")
        if how == "bytes":
            path.write_bytes(b"\xff")
            with pytest.raises(findings.RefusedError, match="not UTF-8"):
                coverage_measure.lcov_percent(path)
            return
        # A line of its own that counts no line changes no figure.
        passed = "" if junk is None or junk.startswith(("LF:", "LH:")) else junk
        if how == "there":
            path.write_text(report.text + passed, errors="replace")
        got = coverage_measure.lcov_percent(path)
    assert got == (percent(report) if how == "there" and "\nLF:" not in passed else "")


@given(
    marked=st.booleans(),
    named=st.booleans(),
    left=st.sampled_from(["", "x.profraw", "x.txt"]),
)
def test_profiles_count_beside_the_runs_own_marker(
    *,
    marked: bool,
    named: bool,
    left: str,
) -> None:
    """The marker, the variable and a profile where it points: all three."""
    with tempfile.TemporaryDirectory() as scratch:
        run = Path(scratch)
        if marked:
            (run / "rust").mkdir()
        if left:
            (run / left).touch()
        env = {"LLVM_PROFILE_FILE": f"{run}/%p.profraw"} if named else {}
        got = coverage_measure.profiled(run, env)
    assert got == (marked and named and left == "x.profraw")


# What a Go tool prints of a profile, in bytes a file's name may hold.
FUNC = st.sampled_from([
    b"example/a.go:3:\tF\t100.0%",
    b"example/\xff.go:3:\tG\t50.0%",
    b"total:",
    b"",
])


@dataclass(frozen=True)
class Machine:
    """A tree, what its test run left, what its tools print, and one fault."""

    tracked: frozenset[str] = frozenset()
    # The `test` task mise lists, or none.
    test: bool = True
    fault: str = ""
    lock: str = "  vitest@4.1.12:\n  '@vitest/coverage-v8@4.1.12':\n"
    go: bytes = b"total:\t(statements)\t92.0%\n"
    report: Tracefile = EMPTY
    # coverage.py's totals and cargo-llvm-cov's, as each prints them.
    totals: object = field(default_factory=dict[str, object])
    branches: object = field(default_factory=dict[str, object])
    majors: tuple[int, ...] = ()
    # The extension's directory from the workspace's root; "" where cargo
    # names no manifest.
    where: str = "crates/ext/"

    def metadata(self, root: Path) -> bytes:
        """Print cargo's account of a crate, an extension where majors are named.

        Returns:
            The JSON.

        """
        ext = {
            "id": "ext",
            "name": "ext",
            "version": "1.0.0",
            "manifest_path": f"{root}/{self.where}Cargo.toml" if self.where else None,
            "features": {f"pg{major}": list[str]() for major in self.majors},
            "dependencies": [{"name": "pgrx"}],
        }
        target = {"no target": "", "bad target": 7}.get(self.fault, f"{root}/target")
        document = {
            "packages": [ext],
            "workspace_members": ["ext"],
            "workspace_root": str(root),
            "target_directory": target,
        }
        return json.dumps(document).encode()

    def failing(self, step: str, out: bytes = b"", err: bytes = b"") -> Answer:
        """Answer one step, which fails where it is the fault.

        Returns:
            Its status, 9 for the fault, and what it prints.

        """
        return Answer(9 if self.fault == step else 0, out, err)

    def cargo(self, call: Call, root: Path) -> Answer:
        """Answer the cargo commands the Rust legs start.

        Returns:
            What each prints.

        """
        if "metadata" in call.argv:
            return self.failing("metadata", self.metadata(root))
        if "show-env" in call.argv:
            line = f"export LLVM_PROFILE_FILE={shlex.quote(f'{root}/run/x.profraw')}\n"
            return self.failing("show-env", line.encode())
        if "--branch" in call.argv:
            document = {"data": [{"totals": {"branches": self.branches}}]}
            printed = (
                b"not json"
                if self.fault == "no json"
                else json.dumps(document).encode()
            )
            return self.failing("branches", printed)
        Path(call.after("--output-path")).write_text(self.report.text)
        return self.failing("report")

    def python(self, call: Call) -> Answer:
        """Answer coverage.py, which writes the report it is asked for.

        Returns:
            What it prints.

        """
        step = call.argv[3]
        if step != "combine" and self.fault not in {step, "unwritten"}:
            text = (
                "not json"
                if self.fault == "no json"
                else json.dumps({"totals": self.totals})
            )
            Path(call.after("-o")).write_text(text)
        said = (
            b"No source for code: '/t/\xff.py'.\n"
            if self.fault == step
            else b"Wrote it\n"
        )
        return self.failing(step, said)

    def git(self, call: Call) -> Answer:
        """Answer whether a file is tracked, or list the Python that is.

        Returns:
            git's yes or no, or the listing.

        """
        if "--error-unmatch" in call.argv:
            return Answer(int(call.argv[-1] not in self.tracked))
        return Answer(out=b"a.py\0" if "*.py" in self.tracked else b"")

    def rustup(self, call: Call) -> Answer:
        """List the components, or the toolchains.

        Returns:
            The listing, less what the fault says is missing.

        """
        listed = b"llvm-tools-x\n" if "component" in call.argv else NIGHTLY.encode()
        missing = "llvm-tools" if "component" in call.argv else "not installed"
        return Answer(out=b"stable\n" + (b"" if self.fault == missing else listed))

    def gotool(self, call: Call) -> Answer:
        """Answer the go commands the leg starts.

        Returns:
            The profile's functions for `go tool cover`.

        """
        step = next(w for w in ("covdata", "cover", "test") if w in call.argv)
        return self.failing(step, self.go if step == "cover" else b"")

    def answer(self, call: Call, root: Path) -> Answer:
        """Answer every command a leg starts.

        Returns:
            What it prints, and how it ends.

        """
        tasks = support.listing(*(["test"] if self.test else []))
        by_program: dict[str, Callable[[], Answer]] = {
            "git": lambda: self.git(call),
            "mise": lambda: Answer(out=tasks.encode()),
            "rustc": lambda: Answer(out=support.rustc_verbose().encode()),
            "rustup": lambda: self.rustup(call),
            "go": lambda: self.gotool(call),
            "cargo": lambda: self.cargo(call, root),
            "python": lambda: self.python(call),
            # No mise above.
            "ps": Answer,
        }
        return by_program[call.program]()


@dataclass
class Ended:
    """How a command ended: its status, its lines, and what it started."""

    status: int
    lines: list[str]
    tools: Tools

    @property
    def err(self) -> str:
        """Read what it wrote to standard error."""
        return self.tools.err


def written(root: Path, files: dict[str, str]) -> None:
    """Write files under a directory, each one's own directory made."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def ended(machine: Machine, root: Path, selector: str, **env: str) -> Ended:
    """Run `belt coverage-measure` in the machine's tree.

    Returns:
        How it ended.

    """
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda call: machine.answer(call, root), **env) as tools,
    ):
        patched.chdir(root)
        patched.setattr(pytest_env, "python", lambda **_: VENV)
        (root / "pnpm-lock.yaml").write_text(machine.lock)
        status = launcher.ended(lambda: coverage_measure.main([LABEL, selector]))
    return Ended(status, tools.out.splitlines(), tools)


def refused(done: Ended, words: str, status: int = 1) -> None:
    """Hold a refusal to its words, its status, and no line given."""
    assert words in done.err
    assert (done.status, done.lines) == (status, [])


@given(
    before=st.lists(FUNC, max_size=2),
    total=st.one_of(
        st.just(b"92.0%"), st.just(b"100.0%"), st.sampled_from([b"", b"%"])
    ),
    test=st.booleans(),
    counters=st.sampled_from(["left", "left", "empty", "none"]),
    fault=st.sampled_from(["", "", "", "covdata", "cover", "test"]),
)
@example(
    before=[b"example/\xff.go:3:\tG\t50.0%"],
    total=b"92.0%",
    test=True,
    counters="left",
    fault="",
)
def test_the_go_leg_gives_the_profiles_total(
    *,
    before: list[bytes],
    total: bytes,
    test: bool,
    counters: str,
    fault: str,
) -> None:
    """From the run's counters, or `go test` where no task names the suite."""
    printed = b"\n".join([*before, b"total:\t(statements)\t" + total, b""])
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        if counters != "none":
            (root / "run" / "go").mkdir(parents=True)
        if counters == "left":
            (root / "run" / "go" / "covcounters.x").touch()
        machine = Machine(frozenset({"go.mod"}), test=test, fault=fault, go=printed)
        done = ended(machine, root, "all", ORG_COVERAGE_RUN=f"{root}/run")
    if test and counters != "left":
        refused(done, "the test task ran no measured Go")
    elif fault in {"cover", "covdata" if test else "test"}:
        refused(done, " exited 9", 9)
    elif b"\xff" in printed:
        refused(done, "not UTF-8")
    elif total in {b"", b"%"}:
        refused(done, "could not read a total from the Go profile")
    else:
        assert (done.status, done.lines) == (0, [f"go {total.decode()[:-1]}"])


RUST_FAULTS = {
    "metadata": ("exited 9", 9),
    "show-env": ("exited 9", 9),
    "report": ("exited 9", 9),
    "llvm-tools": ("llvm-tools component missing", 1),
    "no target": ("named no target_directory", 1),
    "bad target": ("target_directory is not a string", 1),
    "excluded": ("COVERAGE_EXCLUDE is set (ext)", 1),
}
MAJORS = st.lists(st.integers(14, 19), max_size=3, unique=True).map(tuple)


@given(
    TRACEFILES,
    st.sampled_from(["profiles", "profiles", "merged", "nothing", "no run"]),
    st.sampled_from(["", "", *RUST_FAULTS]),
    st.tuples(MAJORS, st.sampled_from(["crates/ext/", "./", ""])),
    st.sampled_from(["all", "rust-export"]),
)
def test_the_rust_leg_gives_the_runs_report(
    report: Tracefile,
    left: str,
    fault: str,
    extension: tuple[tuple[int, ...], str],
    selector: str,
) -> None:
    """Rendered from the run's profiles, or the rows' merge; or kept by a row."""
    majors, where = extension
    machine = Machine(
        frozenset({"Cargo.toml"}),
        fault=fault,
        report=report,
        majors=majors,
        where=where,
    )
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        if left == "profiles":
            written(root, {"run/rust/x": "", "run/x.profraw": ""})
        if left == "merged":
            written(root, {"run/rust-lcov.info": report.text})
        env = {} if left == "no run" else {"ORG_COVERAGE_RUN": f"{root}/run"}
        env |= {"COVERAGE_EXCLUDE": "ext"} if fault == "excluded" else {}
        done = ended(machine, root, selector, **env)
        kept = root / "run" / "rust-lcov.info"
        export = kept.read_text() if kept.exists() else None
    if fault and (fault != "report" or left == "profiles"):
        refused(done, *RUST_FAULTS[fault])
    elif selector == "rust-export":
        assert (done.status, done.lines) == (0, [])
        assert ("this row ran no measured Rust" in done.err) == (left != "profiles")
        assert export == (report.text if left in {"profiles", "merged"} else None)
    elif left in {"nothing", "no run"}:
        refused(done, "the test task ran no measured Rust")
    elif not report.found:
        refused(done, "could not read a total from the Rust report")
    else:
        assert (done.status, done.lines) == (0, [f"rust {percent(report)}"])
        held_elsewhere(done, majors, where)


def held_elsewhere(done: Ended, majors: tuple[int, ...], where: str) -> None:
    """Hold an extension to its own suite: named, and its files left out."""
    said = [line for line in done.err.splitlines() if "held by test:pgrx" in line]
    assert said == [
        f"{LABEL}: pgrx-pg{major}: measured and held by test:pgrx"
        for major in sorted(majors)
    ]
    held_out = {"crates/ext/": "^crates/ext/", "./": ROOTS}.get(where)
    for call in done.tools.calls:
        if "report" in call.argv:
            assert (held_out in call.argv) == bool(majors and where)


ROOTS = r"^(src|tests|benches|examples)/|^build\.rs$"
FIGURE = st.one_of(st.integers(0, 100), st.floats(0, 100), JSON)
BRANCH_FAULTS = {
    "undeclared": ("FUZZ_TOOLCHAIN is not declared", 1),
    "not installed": ("is declared but not installed", 1),
    "llvm-tools": (f"llvm-tools component missing on {NIGHTLY}", 1),
    "metadata": ("exited 9", 9),
    "no target": ("named no target_directory", 1),
    "branches": ("exited 9", 9),
    "no json": ("the Rust report could not be read", 1),
}


def numeral(value: object) -> str:
    """Spell a number as JSON does; anything else is none.

    Returns:
        The number, or "".

    """
    return json.dumps(value) if type(value) in {int, float} else ""


@given(
    st.one_of(JSON, st.fixed_dictionaries({"count": FIGURE, "percent": FIGURE})),
    st.sampled_from(["", "", *BRANCH_FAULTS]),
    MAJORS,
)
def test_the_nightlys_branches_or_why_there_are_none(
    branches: object, fault: str, majors: tuple[int, ...]
) -> None:
    """The report's own percentage, for a count above none."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        machine = Machine(
            frozenset({"Cargo.toml"}), fault=fault, branches=branches, majors=majors
        )
        env = {} if fault == "undeclared" else {"FUZZ_TOOLCHAIN": NIGHTLY}
        done = ended(machine, root, "rust-branches", **env)
    if fault:
        refused(done, *BRANCH_FAULTS[fault])
        return
    fields = branches if isinstance(branches, dict) else {}
    count, pct = numeral(fields.get("count")), numeral(fields.get("percent"))
    if count in {"", "0"} or not pct:
        refused(
            done, f"the Rust report counted no branches (count '{count or 'absent'}')"
        )
        return
    assert (done.status, done.lines) == (0, [f"rust-branches {pct}"])
    (measured,) = [call for call in done.tools.calls if "--branch" in call.argv]
    assert measured.env["RUSTUP_TOOLCHAIN"] == NIGHTLY
    assert ("--exclude" in measured.argv) == bool(majors)


PYTHON_FAULTS = {
    "combine": "the test task ran no measured Python",
    "json": "coverage recorded '/t/\\xff.py', which no file in the tree matches",
    "xml": "coverage recorded '/t/\\xff.py', which no file in the tree matches",
    "no json": "the Python report could not be read",
    "unwritten": "could not read a total from the Python report",
}
PYTHON_TOTALS = st.one_of(
    JSON,
    st.fixed_dictionaries({
        "percent_statements_covered": FIGURE,
        "percent_branches_covered": FIGURE,
    }),
)


@given(
    PYTHON_TOTALS,
    st.sampled_from(["", "", "", *PYTHON_FAULTS]),
    st.sampled_from(["all", "all", "rc", "data", "nothing"]),
)
def test_the_python_leg_gives_coverages_totals(
    totals: object, fault: str, left: str
) -> None:
    """Both figures as the report has them; nothing for half a run."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        if left in {"all", "rc"}:
            written(root, {"run/coverage.rc": "[run]\n"})
        if left in {"all", "data"}:
            written(root, {"run/python/.coverage.h.1": ""})
        machine = Machine(frozenset({"*.py"}), fault=fault, totals=totals)
        done = ended(machine, root, "all", ORG_COVERAGE_RUN=f"{root}/run")
    if left != "all":
        assert (done.status, done.lines) == (0, [])
        assert "the test run measured no Python" in done.err
        return
    fields = totals if isinstance(totals, dict) else {}
    lines = numeral(fields.get("percent_statements_covered"))
    branches = numeral(fields.get("percent_branches_covered"))
    if fault == "xml" and not (lines and branches):
        fault = "unwritten"
    if fault:
        refused(done, PYTHON_FAULTS[fault])
    elif not (lines and branches):
        refused(done, "could not read a total from the Python report")
    else:
        assert (done.status, done.lines) == (
            0,
            [f"python {lines}", f"python-branches {branches}"],
        )


@given(st.binary(max_size=8))
def test_a_report_that_fails_unnamed_is_in_coverages_words(said: bytes) -> None:
    """Any bytes it prints; its status is in the refusal."""
    with (
        answering(lambda _: Answer(3, said)),
        pytest.raises(findings.RefusedError) as failed,
    ):
        coverage_measure.py_report("python", "xml")
    assert str(failed.value) == "python -m coverage xml exited 3"


SUMMARY = st.one_of(
    JSON,
    st.fixed_dictionaries({
        "total": st.fixed_dictionaries({
            "lines": st.fixed_dictionaries({
                "pct": st.one_of(FIGURE, st.just("Unknown"))
            }),
            "branches": st.fixed_dictionaries({"pct": FIGURE}),
        })
    }),
)
# What one vitest task left: its summary, its tracefile, or neither.
TASKS = st.lists(
    st.tuples(
        st.one_of(st.none(), SUMMARY, SUMMARY),
        st.one_of(st.none(), TRACEFILES, TRACEFILES),
    ),
    max_size=3,
)


def stated(summary: object) -> list[str]:
    """Read a summary's two percentages as a leg line spells one.

    Returns:
        Both, or none where either is no plain number.

    """
    out: list[str] = []
    for part in ("lines", "branches"):
        here = summary
        for key in ("total", part, "pct"):
            here = here.get(key) if isinstance(here, dict) else None
        out.append(numeral(here))
    return out if all(pct and set(pct) <= set("0123456789.") for pct in out) else []


def planted_tasks(root: Path, tasks: list[tuple[object, Tracefile | None]]) -> None:
    """Leave what each vitest task's run did, in a directory of its own."""
    for at, (summary, report) in enumerate(tasks):
        where = f"run/typescript/t{at}"
        (root / where).mkdir(parents=True)
        if summary is not None:
            written(root, {f"{where}/coverage-summary.json": json.dumps(summary)})
        if report is not None:
            written(root, {f"{where}/lcov.info": report.text})


def unmeasured(tasks: list[tuple[object, Tracefile | None]], provider: str) -> str:
    """Name what keeps a vitest run from having a figure.

    Returns:
        The words it is said in, "" for a run that has both reports of
        every task.

    """
    summaries = [summary is not None for summary, _ in tasks]
    reports = [report is not None for summary, report in tasks if summary is not None]
    why = (
        (provider == "none", "pins no coverage provider"),
        (provider == "both", "the lockfile pins both"),
        (provider == "no run" or not any(summaries), "run measured no TypeScript"),
        (not all(summaries), "left no coverage-summary.json"),
        (not all(reports), "wrote a summary and no lcov.info"),
    )
    return next((words for holds, words in why if holds), "")


LOCKS = {
    "none": "  vitest@4.1.12:\n",
    "v8": "  vitest@4.1.12:\n  '@vitest/coverage-v8@4.1.12':\n",
    "both": (
        "  vitest@4.1.12:\n  '@vitest/coverage-v8@4.1.12':\n"
        "  '@vitest/coverage-istanbul@4.1.12':\n"
    ),
}


@given(TASKS, st.sampled_from(["v8", "v8", "v8", "none", "both", "no run"]))
def test_the_typescript_leg_gives_every_tasks_figure(
    tasks: list[tuple[object, Tracefile | None]], provider: str
) -> None:
    """One task's own summary, or several tasks' reports merged into one."""
    lock = LOCKS.get(provider, LOCKS["v8"])
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        planted_tasks(root, tasks)
        env = {} if provider == "no run" else {"ORG_COVERAGE_RUN": f"{root}/run"}
        done = ended(
            Machine(frozenset({"pnpm-lock.yaml"}), lock=lock),
            root,
            "all",
            ORG_COVERAGE_REPORTS=f"{root}/out",
            **env,
        )
        upload = root / "out" / "lcov-typescript.info"
        kept = upload.read_text() if upload.exists() else ""
    why = unmeasured(tasks, provider)
    if why:
        # A run that measured none is no refusal: the floor's record judges it.
        refused(done, why, status=int(why != "run measured no TypeScript"))
        return
    merged = cm.read_lcov("".join(report.text for _, report in tasks if report))
    assert cm.read_lcov(kept) == merged
    figures = stated(tasks[0][0] if len(tasks) == 1 else cm.summary(merged))
    if not figures:
        refused(done, "could not read a total from the vitest report")
        return
    lines, branches = figures
    want = [f"typescript {lines}", f"typescript-branches {branches}"]
    assert (done.status, done.lines) == (0, want)


TRACKED = st.frozensets(
    st.sampled_from(["go.mod", "Cargo.toml", "*.py", "pnpm-lock.yaml"])
)
RECORDED = st.lists(
    st.sampled_from(["go", "python", "python-branches", "plpgsql"]),
    unique=True,
    max_size=3,
)


@given(
    tracked=TRACKED,
    test=st.booleans(),
    recorded=st.one_of(st.none(), RECORDED),
    discovers=st.booleans(),
    vitest=st.booleans(),
)
def test_the_legs_named_are_the_trees_and_the_records(
    *,
    tracked: frozenset[str],
    test: bool,
    recorded: list[str] | None,
    discovers: bool,
    vitest: bool,
) -> None:
    """By its manifests, its `test` task, its lockfile, and its floor."""
    machine = Machine(tracked, test=test, lock="  vitest@4.1.12:\n" if vitest else "")
    env = {"ORG_COVERAGE_DISCOVER": "1"} if discovers else {}
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        legs = {leg: coverage_floor.fresh(Decimal(50)) for leg in recorded or []}
        if recorded is not None:
            # A floor with no leg is off its law, and names none.
            (root / ".coverage-floor").write_text(coverage_floor.render(legs, "v1"))
        done = ended(machine, root, "probe", **env)
    want = [
        leg
        for leg, holds in (
            ("go", "go.mod" in tracked),
            ("rust", "Cargo.toml" in tracked),
            ("python", "*.py" in tracked and test),
            ("typescript", "pnpm-lock.yaml" in tracked and vitest and test),
            ("plpgsql", discovers and test),
        )
        if holds
    ]
    want += [leg.removesuffix("-branches") for leg in legs]
    assert (done.status, done.lines) == (0, want)


HALF = Tracefile("SF:a\nLF:2\nLH:1\n", {"a": {1: 1, 2: 0}}, {})
TOTALS = {"percent_statements_covered": 80.5, "percent_branches_covered": 70}
HALF_SUMMARY = {"total": {"lines": {"pct": 50}, "branches": {"pct": 25}}}
DATABASE: dict[str, object] = {
    "profiler": "on",
    "preload": "plpgsql_check",
    "functions": [
        {
            "function": "f()",
            "statement_count": 2,
            "ran": [1],
            "branches": list[object](),
            "source": "x",
            "findings": list[object](),
            "suppressions": list[object](),
        }
    ],
}


@dataclass(frozen=True)
class Left:
    """What one language's suite leaves, its leg lines, and its report's name."""

    files: dict[str, str]
    lines: list[str]
    report: str = ""


# In the order the legs are measured. The Go stand-in writes no profile, so
# its report is never there; PL/pgSQL has none by nature.
LEFT = {
    "go.mod": Left({"run/go/covcounters.x": ""}, ["go 92.0"]),
    "Cargo.toml": Left(
        {"run/rust/x": "", "run/x.profraw": ""}, ["rust 50"], "lcov.info"
    ),
    "*.py": Left(
        {"run/coverage.rc": "", "run/python/.coverage.1": ""},
        ["python 80.5", "python-branches 70"],
        "coverage.xml",
    ),
    "pnpm-lock.yaml": Left(
        {
            "run/typescript/t/coverage-summary.json": json.dumps(HALF_SUMMARY),
            "run/typescript/t/lcov.info": HALF.text,
        },
        ["typescript 50", "typescript-branches 25"],
        "lcov-typescript.info",
    ),
    "plpgsql": Left(
        {"run/plpgsql-coverage/database-1.json": json.dumps(DATABASE)},
        ["plpgsql 50.00"],
    ),
}
LEGS_LEFT = st.frozensets(st.sampled_from(sorted(LEFT)))


@given(LEGS_LEFT)
def test_every_leg_is_measured_in_order(left: frozenset[str]) -> None:
    """Each language's lines, one after another, and no report kept."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        for name in left:
            written(root, LEFT[name].files)
        machine = Machine(left, report=HALF, totals=TOTALS)
        done = ended(machine, root, "all", ORG_COVERAGE_RUN=f"{root}/run")
    lines = [line for name in LEFT if name in left for line in LEFT[name].lines]
    assert (done.status, done.lines) == (0, lines)


@given(LEGS_LEFT, st.one_of(st.none(), RECORDED))
def test_the_reports_kept_are_the_runs_own(
    left: frozenset[str], recorded: list[str] | None
) -> None:
    """Named after the lines and kept beside them; a stale one gone."""
    swept: list[str] = []
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        root = Path(scratch).resolve()
        for name in left:
            written(root, LEFT[name].files)
        written(root, {"out/coverage.txt": "stale", "out/lcov.info": "stale"})
        if recorded:
            legs = {leg: coverage_floor.fresh(Decimal(50)) for leg in recorded}
            (root / ".coverage-floor").write_text(coverage_floor.render(legs, "v1"))
        patched.setattr(coverage_run, "sweep", swept.append)
        done = ended(
            Machine(left, report=HALF, totals=TOTALS),
            root,
            "reports",
            ORG_COVERAGE_RUN=f"{root}/run",
            ORG_COVERAGE_REPORTS=f"{root}/out",
        )
        kept = {path.name: path.read_text() for path in (root / "out").iterdir()}
    assert swept == [f"{root}/run"]
    lines = [line for name in LEFT if name in left for line in LEFT[name].lines]
    wrote = {LEFT[name].report for name in left} - {""}
    if not lines:
        lost = f"the floor was derived with {recorded[0]} and" if recorded else ""
        refused(done, lost or "no leg was measured")
    elif "go.mod" in left and not wrote:
        refused(done, "the legs measured wrote no report")
    else:
        assert done.status == 0
        assert done.lines[:-1] == lines
        named = {Path(word).name for word in done.lines[-1].split(" ")[2].split(",")}
        assert named == (wrote or {"none"})
        assert kept.pop("coverage-figures.txt").splitlines() == lines
        assert set(kept) == wrote


@given(
    majors=MAJORS,
    rust=st.booleans(),
    selector=st.sampled_from(["pgrx-majors", "pgrx"]),
    status=STATUS,
)
def test_an_extensions_majors_and_its_own_measurement(
    *,
    majors: tuple[int, ...],
    rust: bool,
    selector: str,
    status: int,
) -> None:
    """test:pgrx's lines alone on standard output, or its refusal's status."""
    lines = [f"pgrx-pg{major} 50" for major in majors]

    def measure(_env: dict[str, str]) -> list[str]:
        print("the suite's own words")
        if status:
            raise findings.RefusedError("planted", status=status)
        return lines

    machine = Machine(frozenset({"Cargo.toml"} if rust else set[str]()), majors=majors)
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(pgrx_test, "measure", measure)
        done = ended(machine, Path(scratch).resolve(), selector)
    if not rust:
        assert (done.status, done.lines) == (0, [])
    elif selector == "pgrx-majors":
        assert (done.status, done.lines) == (
            0,
            [str(major) for major in sorted(majors)],
        )
    else:
        assert "the suite's own words" in done.err
        assert (done.status, done.lines) == (status, [] if status else lines)


@given(st.sampled_from(["", "lint:x"]), st.sampled_from(["", "a label"]))
def test_a_finding_is_the_task_mise_named_or_the_label(mise: str, label: str) -> None:
    """Named in the block, and put back after it."""
    env = {"MISE_TASK_NAME": mise} if mise else {}
    with answering(lambda _: Answer(), **env):
        base = dict(os.environ)
        with coverage_measure.task_named(label):
            assert os.environ["MISE_TASK_NAME"] == (mise or label)
        assert dict(os.environ) == base
