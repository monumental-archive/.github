"""pgrx_test.py's runs, on machines, crates and answers nobody wrote down.

The properties of `test_pgrx_test.py`'s fixed rows (#3662). Each draws an
extension, what its suite's report counts, and at most one thing that goes
wrong on the way, and asserts how the task ends:

- Invariance (V): a cell runs the suite once at the major it names,
  measured where the tree has a floor, prints that major's figure and
  holds it to the major's floor; a step that fails ends it in that step's
  words and status, and no later step is started.
- Invariance (V): `measure` gives one figure for every major the crate
  declares, and names every suite that failed.
- Invariance (V): `test:pgrx` starts one cell for each pin where the pins
  are the crate's majors, and is refused where they, or the gate's plan,
  are anything else.
- Invariance (V): `total` is every record's lines hit over those found.

Provisioning a Postgres and its headers is pgrx_env.py's, and stood in.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_floor, launcher, pgrx_env, pgrx_postgres, pgrx_test
from tests.support import shared as support
from tests.support.answering import Answer, Call, Tools, answering
from tests.support.prop_json import JSON
from tests.support.prop_lcov import JUNK, TRACEFILES, Tracefile

if TYPE_CHECKING:
    from collections.abc import Callable

SUITE_FAILED = 101
ONE_LINE = Tracefile("SF:a\nDA:1,1\nLF:1\nLH:1\n", {"a": {1: 1}}, {"a": {}})


def percent(report: Tracefile) -> str:
    """Spell a report's figure as a leg line does.

    Returns:
        The percentage of the lines found that were hit, "" for no line.

    """
    return f"{report.hit * 100 / report.found:.16g}" if report.found else ""


@given(report=TRACEFILES, junk=st.one_of(st.none(), JUNK), there=st.booleans())
def test_a_total_is_the_lines_hit_of_those_found(
    *,
    report: Tracefile,
    junk: str | None,
    there: bool,
) -> None:
    """The figure; nothing for no line, no report or a count that is none."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch, "lcov.info")
        if there:
            path.write_text(report.text + (junk or ""), errors="surrogatepass")
        got = pgrx_test.total(path)
    if junk is None or not junk.startswith(("LF:", "LH:")):
        assert got in {percent(report) if there else "", ""}
    if junk is None:
        assert got == (percent(report) if there else "")


# What can go wrong, by the step it is of: the words it ends in and, where a
# command failed, that command's status.
STEPS = {
    "metadata": ("--locked exited 3", 3),
    "no target": ("cargo metadata's target_directory is not a string", 1),
    "no directory": ("cargo reports no directory for", 1),
    "llvm-tools": ("llvm-tools is missing", 1),
    "no run": ("no mise runs this", 1),
    "fetch": ("cargo fetch --locked exited 4", 4),
    "register": ("could not be readied (above)", 5),
    "show-env": ("exited 6", 6),
    "no shell": ("printed what no shell reads", 1),
    "relative": ("is not absolute", 1),
    "clean": ("llvm-cov clean --workspace exited 7", 7),
    "suite": ("failed", SUITE_FAILED),
    "no profile": ("wrote no coverage profile", 1),
    "report": ("llvm-cov report exited 8", 8),
}
# The steps only a measured run takes.
MEASURED = frozenset({
    "llvm-tools",
    "no run",
    "show-env",
    "no shell",
    "relative",
    "clean",
    "no profile",
    "report",
})
FAULT = st.sampled_from(["", "", "", "", *STEPS])
MAJORS = st.lists(st.integers(14, 19), min_size=1, max_size=3, unique=True)


@dataclass(frozen=True)
class Machine:
    """An extension's workspace, and what each tool does in it."""

    root: Path
    majors: list[int]
    report: Tracefile
    fault: str = ""
    # What mise lists as pinned, and how it ends the cells it runs.
    pins: bytes = b"[]"
    cells: int = 0

    def metadata(self) -> bytes:
        """Print cargo's account: the extension and a plain crate.

        Returns:
            The JSON.

        """
        ext: dict[str, object] = {
            "id": "ext",
            "name": "ext",
            "version": "1.0.0",
            "features": {f"pg{major}": [] for major in self.majors} | {"pg_test": []},
            "dependencies": [{"name": "pgrx"}],
        }
        if self.fault != "no directory":
            ext["manifest_path"] = f"{self.root}/crates/ext/Cargo.toml"
        plain = {"id": "core", "name": "core", "version": "1.0.0"}
        document = {
            "packages": [plain, ext],
            "workspace_members": ["core", "ext"],
            "workspace_root": str(self.root),
            "target_directory": 7
            if self.fault == "no target"
            else f"{self.root}/target",
        }
        return json.dumps(document).encode()

    def exported(self, call: Call) -> bytes:
        """Print what `cargo llvm-cov show-env` does, or what no shell reads.

        Returns:
            The export.

        """
        if self.fault == "no shell":
            return b"export LLVM_PROFILE_FILE='/t"
        where = "target" if self.fault == "relative" else call.env["CARGO_TARGET_DIR"]
        return f"export LLVM_PROFILE_FILE='{where}/x-%p.profraw'\n".encode()

    def cargo(self, call: Call) -> Answer:
        """Answer the cargo commands a run starts.

        Returns:
            What each prints, and its status where it is the one that fails.

        """
        step = next(
            w for w in call.argv if w in {"metadata", "fetch", "show-env", "clean"}
        )
        printed: dict[str, Callable[[], bytes]] = {
            "metadata": self.metadata,
            "show-env": lambda: self.exported(call),
        }
        out = printed[step]() if step in printed else b""
        return Answer(STEPS[step][1] if step == self.fault else 0, out)

    def suite(self, call: Call) -> Answer:
        """Run the suite, which writes a profile where it is instrumented.

        Returns:
            How it ends, and a line that is not UTF-8.

        """
        if self.fault != "no profile" and "LLVM_PROFILE_FILE" in call.env:
            Path(call.env["LLVM_PROFILE_FILE"]).with_name("x-1.profraw").touch()
        failed = self.fault == "suite"
        return Answer(SUITE_FAILED if failed else 0, b"not utf-8: \xff\n")

    def rendered(self, call: Call) -> Answer:
        """Write the suite's report where it is asked for.

        Returns:
            How the render ends.

        """
        Path(call.after("--output-path")).write_text(self.report.text)
        return Answer(STEPS["report"][1] if self.fault == "report" else 0)

    def answer(self, call: Call) -> Answer:
        """Answer every command test:pgrx starts.

        Returns:
            What it prints, and how it ends.

        """
        component = b"" if self.fault == "llvm-tools" else b"llvm-tools-x\n"
        cells = "run" in call.argv
        by_program: dict[str, Callable[[], Answer]] = {
            "git": lambda: Answer(out=b"Cargo.toml\0"),
            "rustc": lambda: Answer(out=support.rustc_verbose().encode()),
            "rustup": lambda: Answer(out=component),
            "cargo": lambda: self.cargo(call),
            "cargo-pgrx": lambda: self.suite(call),
            "cargo-llvm-cov": lambda: self.rendered(call),
            "mise": lambda: Answer(self.cells) if cells else Answer(out=self.pins),
            # No mise above.
            "ps": Answer,
        }
        return by_program[call.program]()

    def register(self, _majors: tuple[int, ...]) -> tuple[int, dict[str, str]]:
        """Stand in for `rust_task.register`: the SDK, headers and pins.

        Returns:
            Its status, and the SDK's correction.

        """
        return (STEPS["register"][1] if self.fault == "register" else 0), {"SDK": "1"}


def major_env(major: str, _env: dict[str, str]) -> dict[str, str]:
    """Stand in for `pgrx_env.major_env`: one major's headers and Postgres.

    Returns:
        A variable that names the major.

    """
    return {"PG": major}


def run(
    machine: Machine, argv: list[str] | None, **env: str
) -> tuple[int, list[str], Tools]:
    """Run the command in the machine's tree, or `measure` for no command line.

    Returns:
        Its status, the lines `measure` gave, and the tools it started.

    """
    lines: list[str] = []

    def measured() -> None:
        lines.extend(pgrx_test.measure(env))

    call = measured if argv is None else (lambda: pgrx_test.main(argv))
    if machine.fault != "no run":
        env["ORG_COVERAGE_RUN"] = f"{machine.root}/run"
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(machine.answer, **env) as tools,
    ):
        patched.chdir(machine.root)
        patched.setattr(pgrx_test, "register", machine.register)
        patched.setattr(pgrx_env, "major_env", major_env)
        status = launcher.ended(call)
    return status, lines, tools


def suites(tools: Tools) -> list[Call]:
    """Take the suites a run started.

    Returns:
        Each `cargo pgrx test`, in order.

    """
    return [call for call in tools.calls if call.program == "cargo-pgrx"]


FLOOR = st.one_of(st.none(), st.decimals(0, 100, allow_nan=False, places=1))


@dataclass(frozen=True)
class Cell:
    """The majors a crate declares, and the one a cell runs."""

    majors: list[int]
    major: int


@st.composite
def cell(draw: st.DrawFn) -> Cell:
    """Draw a crate's majors and one of them.

    Returns:
        The cell.

    """
    majors = draw(MAJORS)
    return Cell(majors, draw(st.sampled_from(majors)))


@given(cell(), TRACEFILES, FAULT, FLOOR)
@example(Cell([18], 18), ONE_LINE, "suite", Decimal(50))
@example(Cell([18], 18), ONE_LINE, "suite", None)
def test_a_cell_runs_its_major_and_holds_it(
    drawn: Cell, report: Tracefile, fault: str, floor: Decimal | None
) -> None:
    """Measured under a floor, plain without; each failure in its own words."""
    held = None if floor is None else coverage_floor.fresh(floor)
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        if held is not None:
            legs = {"rust": held} | {f"pgrx-pg{major}": held for major in drawn.majors}
            (root / ".coverage-floor").write_text(coverage_floor.render(legs, "v1"))
        status, _, tools = run(
            Machine(root, drawn.majors, report, fault),
            ["--cell"],
            MISE_TASK_MATRIX=f"{pgrx_postgres.PACKAGE}@{drawn.major}.2.0",
            ORG_COVERAGE_REPORTS=f"{root}/reports",
        )
        kept = root / "reports" / "coverage-figures.txt"
        figures = kept.read_text() if kept.exists() else ""
    if fault and (held or fault not in MEASURED):
        words, wanted = STEPS[fault]
        # A measured suite that failed is a refusal, not its status.
        assert status == (1 if fault == "suite" and held else wanted)
        assert words in tools.err
        assert not figures
        return
    ran_once(tools, drawn.major, measured=held is not None)
    figure = percent(report)
    holds = held is None or (figure != "" and Decimal(figure) >= held.floor)
    line = f"pgrx-pg{drawn.major} {figure}\n" if held and figure else ""
    assert status == int(not holds)
    assert figures == (line if holds else "")
    assert line in tools.out


def ran_once(tools: Tools, major: int, *, measured: bool) -> None:
    """Hold a cell to one suite, at its major and in that major's environment."""
    (suite,) = suites(tools)
    assert suite.argv == ["cargo-pgrx", "pgrx", "test", f"pg{major}"]
    assert suite.cwd == "crates/ext"
    assert (suite.env["PG"], suite.env["SDK"]) == (str(major), "1")
    assert ("LLVM_PROFILE_FILE" in suite.env) == measured


LABEL = st.one_of(
    # What a variable can hold.
    st.text(
        st.characters(blacklist_characters="\x00", blacklist_categories=["Cs"]),
        max_size=8,
    ),
    st.builds(
        "{}@{}".format,
        st.sampled_from([pgrx_postgres.PACKAGE, "node"]),
        st.sampled_from(["latest", "18.7.0", "13.1.0", "18", "018.1", ""]),
    ),
)


@given(LABEL)
def test_a_cell_names_one_declared_postgres(label: str) -> None:
    """Its major, or refused by the label or by what the crate declares."""
    tool, _, version = label.rpartition("@")
    named = version.partition(".")[0] if tool == pgrx_postgres.PACKAGE else ""
    with tempfile.TemporaryDirectory() as scratch:
        machine = Machine(Path(scratch).resolve(), [17, 18], Tracefile("", {}, {}))
        env = {"MISE_TASK_MATRIX": label} if label else {}
        status, _, tools = run(machine, ["--cell"], **env)
    if named == "18":
        assert (status, len(suites(tools))) == (0, 1)
        return
    assert (status, suites(tools)) == (1, [])
    asked = "asked for pg13" if named == "13" else "names no pinned Postgres"
    assert asked in tools.err


@given(st.one_of(MAJORS, st.just(list[int]())), TRACEFILES, FAULT)
@example([17, 18], ONE_LINE, "suite")
def test_a_measurement_gives_every_declared_majors_figure(
    majors: list[int], report: Tracefile, fault: str
) -> None:
    """One line a major, in order, or every failed suite by name."""
    with tempfile.TemporaryDirectory() as scratch:
        machine = Machine(Path(scratch).resolve(), majors, report, fault)
        status, lines, tools = run(machine, None)
    if not majors and fault not in {"metadata", "no target"}:
        assert (status, lines) == (0, [])
        assert "no pgrx extension tracked, skipped" in tools.out
        return
    if fault or not report.found:
        words, wanted = STEPS[fault] if fault else ("could not read a total", 1)
        assert status == (1 if fault == "suite" else wanted)
        assert words in tools.err
        failed = [major for major in majors if f"at pg{major} failed" in tools.err]
        assert failed == (majors if fault == "suite" else [])
        return
    assert status == 0
    # Whatever the suites print, standard output is the leg lines' alone.
    assert "not utf-8" not in tools.out
    assert lines == [f"pgrx-pg{major} {percent(report)}" for major in sorted(majors)]
    assert sorted(call.env["PG"] for call in suites(tools)) == sorted(map(str, majors))


# The versions one side names, or text that is no listing of any.
NAMED = st.one_of(
    st.lists(st.sampled_from(["17.11.0", "18.6.0", "latest", "19"]), max_size=3),
    st.just(["18.6.0", "17.11.0"]),
    st.one_of(JSON.map(json.dumps), st.just("[")).filter(lambda text: text != "[]"),
)


def majors_of(named: list[str] | str) -> list[str] | None:
    """Read the majors a listing names.

    Returns:
        Each version's, sorted, or None where one is no version's.

    """
    if isinstance(named, str) or "latest" in named:
        return None
    return sorted(version.partition(".")[0] for version in named)


@given(
    pinned=NAMED,
    fanned=st.one_of(st.none(), NAMED),
    extension=st.booleans(),
    cells=st.sampled_from([0, 0, 2]),
)
def test_one_cell_for_each_pin_or_the_gates_plan(
    *,
    pinned: list[str] | str,
    fanned: list[str] | str | None,
    extension: bool,
    cells: int,
) -> None:
    """The cells' status, or refused where the versions are not the crate's."""
    pins = (
        pinned
        if isinstance(pinned, str)
        else json.dumps([{"requested_version": v} for v in pinned])
    )
    env: dict[str, str] = {}
    if fanned is not None:
        planned = [{pgrx_postgres.PACKAGE: version} for version in fanned]
        env["ORG_PGRX_FANNED"] = (
            fanned if isinstance(fanned, str) else json.dumps({"include": planned})
        )
    with tempfile.TemporaryDirectory() as scratch:
        machine = Machine(
            Path(scratch).resolve(),
            [18, 17] if extension else [],
            Tracefile("", {}, {}),
            pins=pins.encode(),
            cells=cells,
        )
        status, _, tools = run(machine, [], **env)
    started = [call.argv for call in tools.calls if "run" in call.argv]
    declared = ["17", "18"] if extension else []
    named = pinned if fanned is None else fanned
    if (extension or fanned is not None) and majors_of(named) != declared:
        assert (status, started) == (1, [])
        return
    if not extension or fanned is not None:
        assert (status, started) == (0, [])
        said = "run by the gate's fan-out" if extension else "no pgrx extension tracked"
        assert said in tools.out
        return
    matrix = f"{pgrx_postgres.PACKAGE}={','.join(pinned)}"
    assert started == [
        ["mise", "run", "--continue-on-error", "--matrix", matrix, "test:pgrx:major"]
    ]
    assert status == cells


@given(cell=st.booleans(), status=st.sampled_from([0, 128]))
def test_a_tree_with_no_manifest_asks_nothing_of_cargo(
    *,
    cell: bool,
    status: int,
) -> None:
    """Skipped where git tracks none; red where git cannot say."""
    with answering(lambda _: Answer(status, err=b"fatal: no")) as tools:
        ended = launcher.ended(lambda: pgrx_test.main(["--cell"] if cell else []))
    assert tools.programs() == ["git"]
    assert ended == int(status != 0)
    assert ("no Cargo.toml tracked, skipped" in tools.out) == (status == 0)
