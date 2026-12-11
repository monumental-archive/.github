"""Table tests for belt/msrv_lint.py, lint:msrv's body (#1911).

One row per branch of the body, each asserting the message it prints and
the commands it ran, in order. The helper runs in this process; `cargo`
and `mise` are stubs on PATH that log what they were asked, the belt code
the helper calls in process stands in by monkeypatch, and belt/pgrx_env.py's
check and a major's environment are replaced by marks (the
tests/repo/test_pgrx_task_majors.py shape). Every stream is captured at
the descriptor, so a stub's or a belt function's line lands beside the
helper's own. One row runs the task's own file, for the guard and the
script contract.

`PLANT_FAIL` names the one step that fails: `cargo-<subcommand>`,
`mise-<what>`, `plan`, `pgrx-postgres` or `prepare`; `PLANT_GRAPH` is
what cargo's graph read prints in place of its planted object.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    findings,
    gate_surface,
    launcher,
    msrv_lint,
    msrv_plan,
    pgrx_env,
    pgrx_postgres,
    rust_task,
    rust_workspaces,
)
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"

# The calls and lines rows count: a run that registers nothing, and one
# that ends in the remedy; what a red root leaves said, and what two
# roots compiled say.
UNREGISTERED_CALLS = 6
REMEDY_CALLS = 7
SAID_FOR_A_RED_ROOT = 2
SAID_FOR_TWO_ROOTS = 3
# What the mise stub exits with for a planted failure.
MISE_FAILED = 3

BELT = support.MISE
TASK = "lint:msrv"

CARGO_STUB = r"""#!/usr/bin/env bash
line="cargo $*"
[[ -z ${BINDGEN_EXTRA_CLANG_ARGS:-} ]] || line="${line} [${BINDGEN_EXTRA_CLANG_ARGS}]"
[[ -z ${RUSTUP_TOOLCHAIN:-} ]] || line="${line} {${RUSTUP_TOOLCHAIN}}"
[[ -z ${RUSTFLAGS+set} ]] || line="${line} (${RUSTFLAGS})"
printf '%s\n' "${line}" >> "${PLANT_LOG}"
[[ ${PLANT_FAIL:-} != "cargo-$1" ]] || exit 101
planted='{"planted": true}'
[[ $1 != metadata ]] || printf '%s\n' "${PLANT_GRAPH:-${planted}}"
exit 0
"""
MISE_STUB = r"""#!/usr/bin/env bash
printf 'mise %s\n' "$*" >> "${PLANT_LOG}"
[[ ${PLANT_FAIL:-} != "mise-$2" ]] || exit 3
echo '[]'
"""
# The belt code lint:msrv calls in process stands in: each logs what it
# was handed and refuses when PLANT_FAIL names it; the compile failure's
# finding says the remedy.
PG_CONFIG = [Path("/pg17/pg_config")]


def pinned(majors: str, listing: bytes) -> list[Path]:
    """Stand in for pgrx_postgres.resolved: log, refuse, or a plan.

    Returns:
        The plan.

    Raises:
        findings.RefusedError: PLANT_FAIL names `pgrx-postgres`.

    """
    with Path(os.environ["PLANT_LOG"]).open("a") as log:
        log.write(f"resolved {majors} <{listing.decode().rstrip()}>\n")
    if os.environ.get("PLANT_FAIL") == "pgrx-postgres":
        raise findings.RefusedError(PLANTED)
    return PG_CONFIG


def checked(majors: str, _env: object) -> dict[str, str]:
    """Stand in for pgrx_env.check: log, refuse when the row says so.

    Returns:
        A mark for the correction.

    Raises:
        findings.RefusedError: PLANT_FAIL names the check.

    """
    with Path(os.environ["PLANT_LOG"]).open("a") as log:
        log.write(f"prepare {majors}\n")
    if os.environ.get("PLANT_FAIL") == "prepare":
        raise findings.RefusedError(PLANTED)
    return {"PLANT_PREPARED": "sdk"}


def at(major: str, env: Mapping[str, str]) -> dict[str, str]:
    """Stand in for pgrx_env.major_env: a mark of the major and the check.

    Returns:
        The mark the stub cargo prints.

    """
    return {"BINDGEN_EXTRA_CLANG_ARGS": f"-Iicu-pg{major}-{env['PLANT_PREPARED']}"}


PLAIN = [gate_surface.Crate("plain", "plain@0.1.0", (), "plain")]
EXTENSION = [gate_surface.Crate("ext", "ext@0.2.0", (15, 16, 17), "ext")]
CHECK = msrv_plan.Check("1.85.0", ("plain@0.1.0", "other@0.1.0"), None)
PG_CHECK = msrv_plan.Check("1.85.0", ("ext@0.2.0",), 17)
META = '<{"planted": true}>'
ROOT = "--manifest-path Cargo.toml"
FETCH = f"cargo fetch --locked {ROOT}"
METADATA = f"cargo metadata --format-version 1 --locked {ROOT} --all-features"
PINS = "mise ls rust --json"
# A root crate, and a crate under fuzz/ carrying the marker
# `cargo fuzz init` writes: compiled with `--cfg fuzzing`, as cargo-fuzz
# builds it (#2093).
WORKSPACE = "[workspace]\n"
MARKED = '[package]\nname = "parse"\n\n[package.metadata]\ncargo-fuzz = true\n'
TWO_ROOTS = ("Cargo.toml", "fuzz/Cargo.toml")
# Nothing printed, or nothing called, typed for the comparison.
NONE: list[str] = []


def lines(*text: str) -> list[str]:
    """Name the lines a row expects, typed for the comparison.

    Returns:
        The lines, as a list.

    """
    return list(text)


class Planted:
    """The planted belt, stubs and log every in-process row runs in."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        belt: support.Belt,
        env: support.Env,
    ) -> None:
        """Plant the stubs, the surface, the plan and the belt."""
        self.plant_belt = belt
        self.make_env = env
        self.tmp = tmp_path
        self.bins = self.tmp / "bin"
        self.bins.mkdir()
        for name, text in {
            "cargo": CARGO_STUB,
            "mise": MISE_STUB,
        }.items():
            stub = self.bins / name
            stub.write_text(text)
            stub.chmod(0o755)
        self.belt = self.plant_belt(self.tmp / "belt")
        self.log = self.tmp / "log"
        self.log.touch()
        # The tree each root's manifest is read from: the root's, and an
        # unmarked one under fuzz/ unless a row plants the marker.
        self.tree = self.tmp / "repo"
        self.manifests(WORKSPACE)
        self.crates: list[gate_surface.Crate] = []
        self.plan = msrv_plan.Plan(())
        self.plant(PLAIN, planned_as(CHECK))
        environ = self.make_env()
        self.env = environ | {
            "PATH": f"{self.bins}:{environ['PATH']}",
            "ORG_FINDINGS": "",
            "MISE_TASK_NAME": TASK,
            "BASH_ENV": str(BELT / "findings.sh"),
            "PLANT_LOG": str(self.log),
        }

    def manifests(self, fuzz: str) -> None:
        """Write the tree's root manifest and fuzz/Cargo.toml."""
        (self.tree / "fuzz").mkdir(parents=True, exist_ok=True)
        (self.tree / "Cargo.toml").write_text(WORKSPACE)
        (self.tree / "fuzz" / "Cargo.toml").write_text(fuzz)

    def plant(self, surface: list[gate_surface.Crate], plan: msrv_plan.Plan) -> None:
        """Hold the surface gate_surface.py answers and msrv_plan.py's plan."""
        self.crates = surface
        self.plan = plan

    def log_line(self, line: str) -> None:
        """Append one line to the stubs' log."""
        with self.log.open("a") as log:
            log.write(f"{line}\n")

    def checks(
        self,
        inputs: msrv_plan.Inputs,
        extensions: Sequence[tuple[gate_surface.Crate, int]],
    ) -> msrv_plan.Plan:
        """Stand in for msrv_plan.checks: log, refuse, or the planted plan.

        Returns:
            The planted plan.

        Raises:
            findings.RefusedError: PLANT_FAIL names `plan`.

        """
        pgrx = ",".join(f"{crate.name}:{major}" for crate, major in extensions)
        self.log_line(
            f"plan --root {inputs.root} --pgrx {pgrx} --floor {inputs.floor}"
            f" --listing {inputs.listing.decode().strip()}"
            f" <{json.dumps(inputs.metadata)}>"
        )
        if os.environ.get("PLANT_FAIL") == "plan":
            raise findings.RefusedError(PLANTED)
        return self.plan

    def compile_failed(self, root: str, toolchain: str, specs: Sequence[str]) -> None:
        """Stand in for msrv_plan.compile_failed: log, then the remedy."""
        self.log_line(f"failed {toolchain} {' '.join(specs)} --root {root}")
        sys.stderr.write(f"lint:msrv: remedy for {toolchain}\n")

    def surfaced(self, document: dict[str, object]) -> list[gate_surface.Crate]:
        """Stand in for gate_surface.surface: log, then the planted crates.

        Returns:
            The planted crates.

        """
        self.log_line(f"surface <{json.dumps(document)}>")
        return self.crates

    def enter(
        self,
        monkeypatch: pytest.MonkeyPatch,
        roots: tuple[str, ...] | None = ("Cargo.toml",),
    ) -> None:
        """Stand in the tree as the task runs the helper in this process.

        `roots` is what rust_workspaces.resolved answers, None for a tree
        it refused: the root manifest alone unless a row says otherwise
        (tests/unit/test_msrv_roots.py runs the real one).
        """
        monkeypatch.chdir(self.tree)
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(msrv_lint, "MISE", self.belt)
        monkeypatch.setattr(gate_surface, "surface", self.surfaced)
        monkeypatch.setattr(msrv_plan, "checks", self.checks)
        monkeypatch.setattr(msrv_plan, "compile_failed", self.compile_failed)
        monkeypatch.setattr(pgrx_postgres, "resolved", pinned)
        monkeypatch.setattr(pgrx_env, "check", checked)
        monkeypatch.setattr(pgrx_env, "major_env", at)

        def resolved() -> list[str] | None:
            return None if roots is None else list(roots)

        monkeypatch.setattr(rust_workspaces, "resolved", resolved)

    def logged(self) -> list[str]:
        """Read the stubs' log, the belt masked.

        Returns:
            One line per call, in order.

        """
        text = self.log.read_text()
        return text.replace(str(self.belt), "<belt>").splitlines()


@fixture
def planted(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    belt: support.Belt,
    env: support.Env,
) -> Planted:
    """Give each row its own Planted, dropping what planting printed.

    Returns:
        The planted world.

    """
    world = Planted(tmp_path, belt=belt, env=env)
    capfd.readouterr()
    return world


def planned(pgrx: str = "") -> list[str]:
    """Name the calls up to and including the plan.

    Returns:
        The log lines every row that plans begins with.

    """
    plan = (
        f"plan --root Cargo.toml --pgrx {pgrx}"
        f" --floor <belt>/rust-floor.toml --listing [] {META}"
    )
    return [PINS, FETCH, METADATA, f"surface {META}", plan]


def planned_as(*checks: msrv_plan.Check) -> msrv_plan.Plan:
    """Name the plan msrv_plan.py answers for a row.

    Returns:
        The plan: its checks.

    """
    return msrv_plan.Plan(checks)


def test_one_group_compiles_at_its_toolchain_and_is_counted(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A plain group: one `-p` per spec, the gate's features, the count."""
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, err) == (0, NONE)
    check = f"cargo check --locked {ROOT} --all-features -p plain@0.1.0 -p other@0.1.0"
    assert lines(*planned(), f"{check} {{1.85.0}}") == planted.logged()
    want = [
        "lint:msrv: compiling at 1.85.0: plain@0.1.0 other@0.1.0",
        "lint:msrv: 1 declared minimum(s) compiled at the toolchain they name",
    ]
    assert want == said


def test_the_gates_features_are_clippy_features(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLIPPY_FEATURES reaches every step that reads it."""
    planted.env |= {"CLIPPY_FEATURES": "--features a"}
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    assert status == 0
    logged = planted.logged()
    assert (
        f"cargo metadata --format-version 1 --locked {ROOT} --features a" == logged[2]
    )
    check = f"cargo check --locked {ROOT} --features a -p plain@0.1.0 -p other@0.1.0"
    assert f"{check} {{1.85.0}}" == logged[5]


def test_nothing_verified_says_so(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No check planned: both lines, and green."""
    planted.plant(PLAIN, planned_as())
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, err) == (0, NONE)
    assert planned() == planted.logged()
    want = [
        "lint:msrv: every declared minimum sits outside the gate's compile surface",
        "lint:msrv: nothing verified — the exclusions above are what to remove",
    ]
    assert want == said


def test_an_extension_is_registered_and_compiled_at_its_major(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its own flags in place of the gate's, prepared, at its major."""
    planted.plant(PLAIN + EXTENSION, planned_as(CHECK, PG_CHECK))
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, err) == (0, NONE)
    own = (
        f"cargo check --locked {ROOT} --no-default-features --features pg17"
        " -p ext@0.2.0"
    )
    want = [
        *planned("ext:17"),
        "prepare 17",
        "mise ls aqua:theseus-rs/postgresql-binaries --json",
        "resolved 17 <[]>",
        (
            f"cargo check --locked {ROOT} --all-features"
            " -p plain@0.1.0 -p other@0.1.0 {1.85.0}"
        ),
        f"{own} [-Iicu-pg17-sdk] {{1.85.0}}",
    ]
    assert want == planted.logged()
    said_want = lines(
        "lint:msrv: compiling at 1.85.0: plain@0.1.0 other@0.1.0",
        "lint:msrv: compiling at 1.85.0: ext@0.2.0",
        "lint:msrv: 2 declared minimum(s) compiled at the toolchain they name",
    )
    assert said_want == said


def test_an_extension_the_plan_never_compiles_registers_nothing(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An extension on the surface but no pg check in the plan: no prepare."""
    planted.plant(PLAIN + EXTENSION, planned_as(CHECK))
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    assert status == 0
    assert "prepare 17" not in planted.logged()
    assert len(planted.logged()) == UNREGISTERED_CALLS


def test_a_red_compile_says_the_rule_and_keeps_cargos_status(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """msrv_plan.py's finding for each red group, every group compiled.

    No group reads another's result, so a red one stops none after it:
    two red groups say two remedies, and the status is cargo's 101.
    """
    later = msrv_plan.Check("1.90.0", ("other@0.1.0",), None)
    planted.plant(PLAIN, planned_as(CHECK, later))
    planted.env["PLANT_FAIL"] = "cargo-check"
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert status == support.CARGO_FAILED
    failed = [line for line in planted.logged() if line.startswith("failed")]
    assert failed == [
        "failed 1.85.0 plain@0.1.0 other@0.1.0 --root Cargo.toml",
        "failed 1.90.0 other@0.1.0 --root Cargo.toml",
    ]
    assert len(planted.logged()) == REMEDY_CALLS + 2
    compiling = lines(
        "lint:msrv: compiling at 1.85.0: plain@0.1.0 other@0.1.0",
        "lint:msrv: compiling at 1.90.0: other@0.1.0",
    )
    assert compiling == said
    remedies = lines("lint:msrv: remedy for 1.85.0", "lint:msrv: remedy for 1.90.0")
    assert remedies == err


def test_no_cargo_is_red(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Cargo absent with a Cargo.toml tracked is the vacuous-success failure."""
    (planted.bins / "cargo").unlink()
    planted.env["PATH"] = str(planted.bins)
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, said) == (1, NONE)
    missing = "lint:msrv: Cargo.toml present but cargo missing — pin rust in mise.toml"
    assert lines(missing) == err
    assert planted.logged() == NONE


def test_no_mise_is_red(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Mise absent: a check that sees no pins would call a repo unpinned."""
    (planted.bins / "mise").unlink()
    planted.env["PATH"] = str(planted.bins)
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, said) == (1, NONE)
    missing = "lint:msrv: mise missing — the toolchain pins this reads are mise's"
    assert lines(missing) == err
    assert planted.logged() == NONE


def test_no_cargo_and_no_mise_are_both_said(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Neither tool needs the other: both findings, then red once."""
    (planted.bins / "cargo").unlink()
    (planted.bins / "mise").unlink()
    planted.env["PATH"] = str(planted.bins)
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, said) == (1, NONE)
    no_cargo = "lint:msrv: Cargo.toml present but cargo missing — pin rust in mise.toml"
    no_mise = "lint:msrv: mise missing — the toolchain pins this reads are mise's"
    assert lines(no_cargo, no_mise) == err
    assert planted.logged() == NONE


def test_a_graph_that_names_no_workspace_is_red_and_the_next_root_runs(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not an object: the finding and 1 for the root, every root still run."""
    planted.env["PLANT_GRAPH"] = "[]"
    planted.enter(monkeypatch, roots=("Cargo.toml", "fuzz/Cargo.toml"))
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    assert (status, captured.out) == (1, "")
    refused = "lint:msrv: cargo metadata is not a JSON object"
    assert lines(refused, refused) == captured.err.splitlines()
    fetched = [line for line in planted.logged() if line.startswith("cargo fetch")]
    assert fetched == [FETCH, "cargo fetch --locked --manifest-path fuzz/Cargo.toml"]


def test_a_graph_that_is_not_json_is_red_with_the_readers_words(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Metadata that is not JSON: its finding, the reader's reason, and 1."""
    planted.env["PLANT_GRAPH"] = "not json"
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    captured = capfd.readouterr()
    assert (status, captured.out) == (1, "")
    assert captured.err == (
        "lint:msrv: cargo metadata did not give JSON\n"
        "  Expecting value: line 1 column 1 (char 0)\n"
    )


def test_the_variable_is_not_read(
    planted: Planted,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Both variables name an empty directory: the floor is the belt's."""
    empty = tmp_path / "empty"
    empty.mkdir()
    planted.env |= {"ORG_BELT_DIR": str(empty), "ORG_CANON_DIR": str(empty)}
    planted.enter(monkeypatch)
    assert msrv_lint.main([]) == 0
    capfd.readouterr()
    assert planted.logged()[:5] == planned()


def test_each_step_that_fails_stops_the_run_with_its_status(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The first failure's own status and words, and no step after it."""
    rows = {
        "mise-rust": (MISE_FAILED, 1, f"{PINS} exited {MISE_FAILED}"),
        "cargo-fetch": (101, 2, f"{FETCH} exited 101"),
        "cargo-metadata": (101, 3, f"{METADATA} exited 101"),
    }
    for step, (code, calls, words) in rows.items():
        planted.log.write_text("")
        planted.env["PLANT_FAIL"] = step
        planted.enter(monkeypatch)
        status = launcher.ended(lambda: msrv_lint.main([]))
        assert (code, ("", f"{TASK}: {words}\n")) == (status, capfd.readouterr())
        assert planned()[:calls] == planted.logged()
    planted.log.write_text("")
    planted.env["PLANT_FAIL"] = "plan"
    planted.enter(monkeypatch)
    assert launcher.ended(lambda: msrv_lint.main([])) == 1
    assert not capfd.readouterr().out
    assert planned() == planted.logged()


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(("prepare", 1, "prepare 17"), id="prepare"),
        pytest.param(
            ("pgrx-postgres", 1, "resolved 17 <[]>"),
            id="pgrx-postgres",
        ),
        pytest.param(
            (
                "mise-aqua:theseus-rs/postgresql-binaries",
                3,
                "resolved 17 <>",
            ),
            id="mise-aqua:theseus-rs/postgresql-binaries",
        ),
    ],
)
def test_a_failed_registration_stops_before_any_compile(
    row: tuple[str, int, str],
    planted: Planted,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A refused check is 1, the Postgres check's its own; nothing compiled."""
    step, code, last = row
    planted.plant(PLAIN + EXTENSION, planned_as(PG_CHECK))
    planted.log.write_text("")
    planted.env["PLANT_FAIL"] = step
    planted.enter(monkeypatch)
    status = msrv_lint.main([])
    said = capfd.readouterr().out.splitlines()
    assert (code, NONE) == (status, said)
    assert last == planted.logged()[-1]


def test_a_workspace_manifest_reaches_every_cargo_call(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`workspace` at a manifest: the fetch, the graph and each compile name it."""
    planted.plant(PLAIN, planned_as(CHECK))
    planted.enter(monkeypatch)
    assert msrv_lint.workspace("fuzz/Cargo.toml", b"[]") == msrv_lint.Compiled(0, 1)
    at = "--manifest-path fuzz/Cargo.toml"
    logged = planted.logged()
    assert f"cargo fetch --locked {at}" == logged[0]
    assert (
        f"cargo metadata --format-version 1 --locked {at} --all-features" == logged[1]
    )
    check = f"cargo check --locked {at} --all-features -p plain@0.1.0 -p other@0.1.0"
    assert f"{check} {{1.85.0}}" == logged[-1]


def test_every_root_runs_past_a_red_one(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two roots, every compile refused: both roots run, the first red kept."""
    planted.env["PLANT_FAIL"] = "cargo-check"
    planted.enter(monkeypatch, roots=("Cargo.toml", "fuzz/Cargo.toml"))
    status = msrv_lint.main([])
    said = capfd.readouterr().out.splitlines()
    assert status == support.CARGO_FAILED
    fetched = [line for line in planted.logged() if line.startswith("cargo fetch")]
    want = [FETCH, "cargo fetch --locked --manifest-path fuzz/Cargo.toml"]
    assert want == fetched
    assert len(said) == SAID_FOR_A_RED_ROOT


def test_the_count_covers_every_root(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two roots of one group each: one count line, of both."""
    planted.enter(monkeypatch, roots=("Cargo.toml", "fuzz/Cargo.toml"))
    status = msrv_lint.main([])
    said = capfd.readouterr().out.splitlines()
    assert status == 0
    count = "lint:msrv: 2 declared minimum(s) compiled at the toolchain they name"
    assert count == said[-1]
    assert len(said) == SAID_FOR_TWO_ROOTS


def test_a_tree_whose_roots_cannot_be_named_is_red(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """rust_workspaces.resolved said why: status 1, no workspace run.

    The pins are still read, since they do not need the roots; a run
    whose pins also fail ends with mise's status and words.
    """
    planted.enter(monkeypatch, roots=None)
    status = msrv_lint.main([])
    said = capfd.readouterr().out.splitlines()
    assert (status, said) == (1, NONE)
    assert planted.logged() == [PINS]
    planted.log.write_text("")
    planted.env["PLANT_FAIL"] = "mise-rust"
    planted.enter(monkeypatch, roots=None)
    assert launcher.ended(lambda: msrv_lint.main([])) == MISE_FAILED
    assert capfd.readouterr().err == f"{TASK}: {PINS} exited {MISE_FAILED}\n"
    assert planted.logged() == [PINS]


class Fuzzing(Planted):
    """A cargo-fuzz root is compiled as cargo-fuzz builds it (#2093)."""

    def compiles(self) -> list[str]:
        """Read the log's `cargo check` lines.

        Returns:
            One per compile, the root's first.

        """
        return [line for line in self.logged() if line.startswith("cargo check")]


@fixture
def fuzzing(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    belt: support.Belt,
    env: support.Env,
) -> Fuzzing:
    """Give each row its own Fuzzing, dropping what planting printed.

    Returns:
        The planted world.

    """
    world = Fuzzing(tmp_path, belt=belt, env=env)
    capfd.readouterr()
    return world


def compile_at(root: str, flags: str | None) -> str:
    """Write the log line of one compile at the plan's check.

    Returns:
        The line, with RUSTFLAGS in parentheses when it was set.

    """
    at = f"--manifest-path {root} --all-features -p plain@0.1.0 -p other@0.1.0"
    line = f"cargo check --locked {at} {{1.85.0}}"
    return line if flags is None else f"{line} ({flags})"


def test_a_marked_root_is_compiled_with_cfg_fuzzing(
    fuzzing: Fuzzing, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The marker: its compile has the cfg, the root's has no RUSTFLAGS."""
    fuzzing.manifests(MARKED)
    fuzzing.enter(monkeypatch, roots=TWO_ROOTS)
    status = msrv_lint.main([])
    assert status == 0
    want = [
        compile_at("Cargo.toml", None),
        compile_at("fuzz/Cargo.toml", "--cfg fuzzing"),
    ]
    assert want == fuzzing.compiles()
    assert "RUSTFLAGS" not in os.environ


def test_a_fuzz_directory_without_the_marker_gets_no_cfg(
    fuzzing: Fuzzing, monkeypatch: pytest.MonkeyPatch
) -> None:
    """fuzz/Cargo.toml with no marker: neither compile has RUSTFLAGS."""
    fuzzing.enter(monkeypatch, roots=TWO_ROOTS)
    status = msrv_lint.main([])
    assert status == 0
    want = [
        compile_at("Cargo.toml", None),
        compile_at("fuzz/Cargo.toml", None),
    ]
    assert want == fuzzing.compiles()


def test_a_marked_root_keeps_the_rustflags_it_had(
    fuzzing: Fuzzing, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RUSTFLAGS=-Dwarnings set: the marked root's has the cfg appended."""
    fuzzing.manifests(MARKED)
    fuzzing.env["RUSTFLAGS"] = "-Dwarnings"
    fuzzing.enter(monkeypatch, roots=TWO_ROOTS)
    status = msrv_lint.main([])
    assert status == 0
    want = [
        compile_at("Cargo.toml", "-Dwarnings"),
        compile_at("fuzz/Cargo.toml", "-Dwarnings --cfg fuzzing"),
    ]
    assert want == fuzzing.compiles()


class Task:
    """The task's own body: its guard, and the call that starts the helper."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path


@fixture
def task(tmp_path: Path) -> Task:
    """Give each row its own Task.

    Returns:
        The row's Task.

    """
    return Task(tmp_path)


def run_body(
    tree: Path,
    overrides: dict[str, str],
    *,
    env: support.Env,
    task_run: support.TaskRunner,
) -> subprocess.CompletedProcess[str]:
    """Run lint:msrv's body in a tree, as mise runs it.

    Returns:
        The finished process.

    """
    as_mise = task_run(TASK)
    return subprocess.run(
        as_mise.argv,
        cwd=tree,
        env=env() | overrides | as_mise.env,
        capture_output=True,
        text=True,
    )


@pytest.mark.belt_child
@pytest.mark.usefixtures("task")
def test_no_cargo_toml_tracked_is_skipped(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """No tracked Cargo.toml: the skip line, green, and no helper.

    The selection is the belt's (`belt selections`, #2295); the helper
    it guards never starts.
    """
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        subprocess.run(["git", "init", "-q", tmp], check=True, env=env())
        overrides = {
            "ORG_BELT_DIR": str(BELT),
            "ORG_PYTHON": str(support.tool("python3")),
        }
        done = run_body(tree, overrides, env=env, task_run=task_run)
    assert (done.returncode, done.stdout) == (
        0,
        "lint:msrv: no Cargo.toml tracked, skipped\n",
    )


@pytest.mark.belt_child
@pytest.mark.usefixtures("task")
def test_the_body_starts_the_helper_which_exits_with_its_status(
    env: support.Env,
    task_run: support.TaskRunner,
) -> None:
    """A tracked Cargo.toml, no cargo and no mise: both findings and 1."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        subprocess.run(["git", "init", "-q", tmp], check=True, env=env())
        (tree / "Cargo.toml").write_text("")
        subprocess.run(["git", "-C", tmp, "add", "Cargo.toml"], check=True, env=env())
        bins = tree.parent / f"{tree.name}-bin"
        bins.mkdir()
        for tool in ("git", "bash", "dirname", "cat", "mktemp", "rm"):
            (bins / tool).symlink_to(support.tool(tool))
        overrides = {
            "PATH": str(bins),
            "ORG_BELT_DIR": str(BELT),
            "ORG_PYTHON": sys.executable,
            "ORG_FINDINGS": "",
        }
        done = run_body(tree, overrides, env=env, task_run=task_run)
    want = f"lint:msrv: {rust_task.NO_CARGO}\nlint:msrv: {msrv_lint.NO_MISE}\n"
    assert (1, "", want) == (done.returncode, done.stdout, done.stderr)


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        msrv_lint.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt msrv-lint [-h]",
        "",
        "Run the body after the task's guard",
    ]


def test_a_line_is_flushed_before_any_command_writes(
    flushed: Callable[[], support.Flushed],
) -> None:
    """The task's line reaches the stream before cargo's own output."""
    out = flushed()
    msrv_lint.say("compiling")
    assert out.at == ["lint:msrv: compiling\n"]


def test_no_root_is_green_with_nothing_compiled() -> None:
    """No workspace to run: status 0, no group."""
    assert msrv_lint.every_root([], b"[]") == msrv_lint.Compiled(0, 0)
