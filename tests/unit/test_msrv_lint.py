"""Table tests for belt/msrv_lint.py, lint:msrv's body (#1911).

One row per branch of the body, each asserting the message it prints and
the commands it ran, in order. The helper runs in this process; `cargo`
and `mise` are stubs on PATH that log what they were asked, the belt code
the helper calls in process stands in by monkeypatch, and belt/pgrx_env.py's
check and a major's environment are replaced by marks (the
tests/repo/test_pgrx_task_majors.py shape). Every stream is captured at
the descriptor, so a stub's or a belt function's line lands beside the
helper's own. Every row calls `main` in this process, ended as the
launcher ends it (#2706): the skip when no Cargo.toml is tracked, which
the task file decided before, is the command's, and a refusal is the
finding it carries.

`PLANT_FAIL` names the one step that fails: `cargo-<subcommand>`,
`mise-<what>`, `plan`, `pgrx-postgres` or `prepare`; `PLANT_GRAPH` is
what `cargo metadata` prints in place of its planted object, and
`PLANT_PINS` what `mise ls` prints in place of an empty list.
`PLANT_REFUSED` is the one member `cargo tree` ends 101 for, its line printed.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    decoded,
    findings,
    gate_surface,
    launcher,
    msrv_lint,
    msrv_plan,
    pgrx_env,
    pgrx_postgres,
    rust_workspaces,
)
from belt.tree import MISE
from tests.support import shared as support
from tests.support import standins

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
spec="$*"
spec=${spec##* -p }
spec=${spec%% *}
[[ $1 != tree ]] || printf '%s\n' "${spec/@/ v}"
[[ $1 != tree || ${spec} != "${PLANT_REFUSED:-}" ]] || exit 101
exit 0
"""
MISE_STUB = (
    standins.NAMING
    + r"""printf 'mise %s\n' "$*" >> "${PLANT_LOG}"
[[ ${PLANT_FAIL:-} != "mise-$2" ]] || exit 3
printf '%s\n' "${PLANT_PINS:-[]}"
"""
)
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
WORKSPACE = "[workspace]\n"
# The real derivation and plan, for the rows that replace neither.
SURFACE = gate_surface.surface
CHECKS = msrv_plan.checks
# Nothing printed, or nothing called, typed for the comparison.
NONE: list[str] = []


class Planted:
    """The planted belt, stubs and log every in-process row runs in."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant the stubs, git beside them, the tracked tree, the surface and plan."""
        self.make_env = env
        self.tmp = tmp_path
        self.bins = self.tmp / "bin"
        for name, text in {
            "cargo": CARGO_STUB,
            "mise": MISE_STUB,
        }.items():
            store.plant(self.bins / name, text)
        (self.bins / "git").symlink_to(support.tool("git"))
        self.belt = MISE
        self.log = self.tmp / "log"
        self.log.touch()
        self.tree = self.tmp / "repo"
        (self.tree / "fuzz").mkdir(parents=True)
        for manifest in ("Cargo.toml", "fuzz/Cargo.toml"):
            (self.tree / manifest).write_text(WORKSPACE)
        self.crates: list[gate_surface.Crate] = []
        self.plan = msrv_plan.Plan(())
        self.plant(PLAIN, planned_as(CHECK))
        environ = self.make_env()
        self.env = environ | {
            "PATH": f"{self.bins}:{environ['PATH']}",
            "ORG_FINDINGS": "",
            "MISE_TASK_NAME": TASK,
            "PLANT_LOG": str(self.log),
        }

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
        """Stand in the tracked tree as the task runs the helper in this process.

        `roots` is what rust_workspaces.resolved answers, None for a tree
        it refuses (a group of one planted refusal): the root manifest
        alone unless a row says otherwise
        (tests/unit/test_msrv_roots.py runs the real one).
        """
        monkeypatch.chdir(self.tree)
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        for argv in (["init", "-q"], ["add", "--", "Cargo.toml", "fuzz/Cargo.toml"]):
            subprocess.run(["git", *argv], check=True)
        monkeypatch.setattr(gate_surface, "surface", self.surfaced)
        monkeypatch.setattr(msrv_plan, "checks", self.checks)
        monkeypatch.setattr(msrv_plan, "compile_failed", self.compile_failed)
        monkeypatch.setattr(pgrx_postgres, "resolved", pinned)
        monkeypatch.setattr(pgrx_env, "check", checked)
        monkeypatch.setattr(pgrx_env, "major_env", at)

        def resolved() -> list[str]:
            if roots is None:
                raise ExceptionGroup("planted", [findings.RefusedError(PLANTED)])
            return list(roots)

        monkeypatch.setattr(rust_workspaces, "resolved", resolved)

    def logged(self) -> list[str]:
        """Read the stubs' log, the belt masked.

        Returns:
            One line per call, in order.

        """
        text = self.log.read_text()
        return text.replace(str(self.belt), "<belt>").splitlines()


@pytest.fixture
def planted(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    store: standins.Store,
) -> Planted:
    """Give each row its own Planted, dropping what planting printed.

    Returns:
        The planted world.

    """
    world = Planted(tmp_path, env=env, store=store)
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
    status = launcher.ended(lambda: msrv_lint.main([]))
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, err) == (0, NONE)
    check = f"cargo check --locked {ROOT} --all-features -p plain@0.1.0 -p other@0.1.0"
    assert [*planned(), f"{check} {{1.85.0}}"] == planted.logged()
    want = [
        "lint:msrv: compiling at 1.85.0: plain@0.1.0 other@0.1.0",
        "lint:msrv: 1 declared minimum(s) compiled at the toolchain they name",
    ]
    assert want == said


def test_the_gates_features_are_clippy_features(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLIPPY_FEATURES reaches the compile, and not the read of the packages."""
    planted.env |= {"CLIPPY_FEATURES": "--features a"}
    planted.enter(monkeypatch)
    status = launcher.ended(lambda: msrv_lint.main([]))
    assert status == 0
    logged = planted.logged()
    assert logged[2] == METADATA
    check = f"cargo check --locked {ROOT} --features a -p plain@0.1.0 -p other@0.1.0"
    assert f"{check} {{1.85.0}}" == logged[5]


def test_a_run_where_no_member_publishes_says_so(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No check planned, since no member promises a minimum: said, and green."""
    planted.plant(PLAIN, planned_as())
    planted.enter(monkeypatch)
    status = launcher.ended(lambda: msrv_lint.main([]))
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, err) == (0, NONE)
    assert planned() == planted.logged()
    nothing = "no member publishes: no minimum is promised, nothing compiled"
    assert [f"lint:msrv: {nothing}"] == said


def test_an_extension_is_registered_and_compiled_at_its_major(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its own flags in place of the gate's, prepared, at its major."""
    planted.plant(PLAIN + EXTENSION, planned_as(CHECK, PG_CHECK))
    planted.enter(monkeypatch)
    status = launcher.ended(lambda: msrv_lint.main([]))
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
    said_want = [
        "lint:msrv: compiling at 1.85.0: plain@0.1.0 other@0.1.0",
        "lint:msrv: compiling at 1.85.0: ext@0.2.0",
        "lint:msrv: 2 declared minimum(s) compiled at the toolchain they name",
    ]
    assert said_want == said


def test_an_extension_the_plan_never_compiles_registers_nothing(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An extension on the surface but no pg check in the plan: no prepare."""
    planted.plant(PLAIN + EXTENSION, planned_as(CHECK))
    planted.enter(monkeypatch)
    status = launcher.ended(lambda: msrv_lint.main([]))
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
    status = launcher.ended(lambda: msrv_lint.main([]))
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert status == support.CARGO_FAILED
    failed = [line for line in planted.logged() if line.startswith("failed")]
    assert failed == [
        "failed 1.85.0 plain@0.1.0 other@0.1.0 --root Cargo.toml",
        "failed 1.90.0 other@0.1.0 --root Cargo.toml",
    ]
    assert len(planted.logged()) == REMEDY_CALLS + 2
    compiling = [
        "lint:msrv: compiling at 1.85.0: plain@0.1.0 other@0.1.0",
        "lint:msrv: compiling at 1.90.0: other@0.1.0",
    ]
    assert compiling == said
    remedies = ["lint:msrv: remedy for 1.85.0", "lint:msrv: remedy for 1.90.0"]
    assert remedies == err


def test_no_cargo_is_red(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No cargo pinned with a Cargo.toml tracked is the vacuous-success failure."""
    (planted.bins / "cargo").unlink()
    (planted.bins / "bash").symlink_to(support.tool("bash"))
    planted.env["PATH"] = str(planted.bins)
    planted.enter(monkeypatch)
    status = launcher.ended(lambda: msrv_lint.main([]))
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, said) == (1, NONE)
    assert standins.refused("lint:msrv", "cargo").splitlines() == err
    assert planted.logged() == NONE


def test_no_mise_is_red(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Mise absent: a check that sees no pins would call a repo unpinned."""
    (planted.bins / "mise").unlink()
    planted.env["PATH"] = str(planted.bins)
    planted.enter(monkeypatch)
    status = launcher.ended(lambda: msrv_lint.main([]))
    captured = capfd.readouterr()
    said, err = captured.out.splitlines(), captured.err.splitlines()
    assert (status, said) == (1, NONE)
    missing = "lint:msrv: mise is not on PATH, so nothing names this repository's cargo"
    assert [missing] == err
    assert planted.logged() == NONE


def test_a_graph_that_names_no_workspace_is_red_and_the_next_root_runs(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not an object: the finding and 1 for the root, every root still run."""
    planted.env["PLANT_GRAPH"] = "[]"
    planted.enter(monkeypatch, roots=("Cargo.toml", "fuzz/Cargo.toml"))
    status = launcher.ended(lambda: msrv_lint.main([]))
    captured = capfd.readouterr()
    assert (status, captured.out) == (1, "")
    refused = "lint:msrv: cargo metadata is not a JSON object"
    assert [refused, refused] == captured.err.splitlines()
    fetched = [line for line in planted.logged() if line.startswith("cargo fetch")]
    assert fetched == [FETCH, "cargo fetch --locked --manifest-path fuzz/Cargo.toml"]


def test_a_graph_that_is_not_json_is_red_with_the_readers_words(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Metadata that is not JSON: its finding, the reader's reason, and 1."""
    planted.env["PLANT_GRAPH"] = "not json"
    planted.enter(monkeypatch)
    status = launcher.ended(lambda: msrv_lint.main([]))
    captured = capfd.readouterr()
    assert (status, captured.out) == (1, "")
    assert captured.err == (
        "lint:msrv: cargo metadata did not give JSON\n"
        "  Expecting value: line 1 column 1 (char 0)\n"
    )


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
    """A refused check is 1, the Postgres check's its own; no group compiled."""
    step, code, last = row
    planted.plant(PLAIN + EXTENSION, planned_as(PG_CHECK))
    planted.log.write_text("")
    planted.env["PLANT_FAIL"] = step
    planted.enter(monkeypatch)
    status = launcher.ended(lambda: msrv_lint.main([]))
    said = capfd.readouterr().out.splitlines()
    assert (code, NONE) == (status, said)
    assert last == planted.logged()[-1]
    assert msrv_lint.workspace("Cargo.toml", b"[]") == msrv_lint.Compiled(code, 0)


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
    status = launcher.ended(lambda: msrv_lint.main([]))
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
    status = launcher.ended(lambda: msrv_lint.main([]))
    said = capfd.readouterr().out.splitlines()
    assert status == 0
    count = "lint:msrv: 2 declared minimum(s) compiled at the toolchain they name"
    assert count == said[-1]
    assert len(said) == SAID_FOR_TWO_ROOTS


def test_a_tree_whose_roots_cannot_be_named_is_red(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """rust_workspaces.resolved refused: its refusal, status 1, no workspace run.

    The pins are still read, since they do not need the roots; a run
    whose pins also fail says both, the roots' first, and ends with
    mise's status.
    """
    planted.enter(monkeypatch, roots=None)
    status = launcher.ended(lambda: msrv_lint.main([]))
    out, err = capfd.readouterr()
    assert (status, out, err) == (1, "", f"{TASK}: {PLANTED}\n")
    assert planted.logged() == [PINS]
    planted.log.write_text("")
    planted.env["PLANT_FAIL"] = "mise-rust"
    planted.enter(monkeypatch, roots=None)
    assert launcher.ended(lambda: msrv_lint.main([])) == MISE_FAILED
    assert capfd.readouterr().err == (
        f"{TASK}: {PLANTED}\n{TASK}: {PINS} exited {MISE_FAILED}\n"
    )
    assert planted.logged() == [PINS]


def test_unread_roots_and_pins_are_one_group(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The roots' group then the pins' refusal; the pins' alone where roots are."""
    pins = pytest.RaisesExc(
        findings.RefusedError,
        match=rf"^{PINS} exited {MISE_FAILED}$",
        check=lambda refused: refused.status == MISE_FAILED,
    )
    planted.env["PLANT_FAIL"] = "mise-rust"
    planted.enter(monkeypatch, roots=None)
    with pytest.RaisesGroup(
        pytest.RaisesGroup(findings.RefusedError),
        pins,
        match=r"^the roots could not be named$",
    ):
        msrv_lint.verified()
    planted.enter(monkeypatch)
    with pytest.RaisesGroup(pins, match=r"^the pins could not be read$"):
        msrv_lint.verified()


def test_a_refused_root_compiles_no_group_and_the_next_is_counted(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """The refusal's status is the walk's, and the count is the other root's."""
    as_task(TASK)

    def workspace(root: str, _listing: bytes) -> msrv_lint.Compiled:
        if root == "Cargo.toml":
            raise findings.RefusedError(PLANTED, status=support.CARGO_FAILED)
        return msrv_lint.Compiled(0, 2)

    monkeypatch.setattr(msrv_lint, "workspace", workspace)
    walked = msrv_lint.every_root(["Cargo.toml", "fuzz/Cargo.toml"], b"[]")
    assert walked == msrv_lint.Compiled(support.CARGO_FAILED, 2)
    assert capfd.readouterr() == ("", f"{TASK}: {PLANTED}\n")


def crate(name: str, promise: str, **more: object) -> dict[str, object]:
    """Write one member as cargo metadata reports it.

    Returns:
        The package.

    """
    return {
        "id": f"{name} 0.1.0",
        "name": name,
        "version": "0.1.0",
        "rust_version": promise,
        **more,
    }


class Harness(Planted):
    """A workspace planned by the real msrv_plan.py, one member maybe a harness."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, store: standins.Store
    ) -> None:
        """Pin the one toolchain every member's derived minimum names."""
        super().__init__(tmp_path, env=env, store=store)
        floor = msrv_plan.read_floor(decoded.toml_file(MISE / "rust-floor.toml"))
        self.toolchain = ".".join(str(part) for part in floor.version)
        self.env["PLANT_PINS"] = json.dumps([
            {"version": self.toolchain, "active": True, "installed": True}
        ])

    def compiles(
        self, monkeypatch: pytest.MonkeyPatch, **members: dict[str, object]
    ) -> tuple[int, list[str]]:
        """Run the task over members, each named with what its package adds.

        Returns:
            Its status, and the log's `cargo check` lines past the flags
            every compile has.

        """
        packages = [
            crate(name, self.toolchain, **more) for name, more in members.items()
        ]
        self.env["PLANT_GRAPH"] = json.dumps({
            "workspace_root": "/ws",
            "workspace_members": [package["id"] for package in packages],
            "packages": packages,
        })
        self.enter(monkeypatch)
        monkeypatch.setattr(gate_surface, "surface", SURFACE)
        monkeypatch.setattr(msrv_plan, "checks", CHECKS)
        status = launcher.ended(lambda: msrv_lint.main([]))
        head = f"cargo check --locked {ROOT} "
        return status, [
            line.removeprefix(head) for line in self.logged() if line.startswith(head)
        ]

    def trees(self) -> list[str]:
        """Read what `cargo tree` was asked.

        Returns:
            Each call past the words every one has, in order.

        """
        head = (
            "cargo tree --locked -e normal,build --target all --prefix none"
            " --format {p} -p "
        )
        asked = [line for line in self.logged() if line.startswith("cargo tree")]
        assert all(line.startswith(head) for line in asked), asked
        return [line.removeprefix(head) for line in asked]


@pytest.fixture
def harness(tmp_path: Path, env: support.Env, store: standins.Store) -> Harness:
    """Give each row its own Harness.

    Returns:
        The planted world.

    """
    return Harness(tmp_path, env=env, store=store)


# What a package adds: cargo-fuzz's marker, or what makes it an extension.
MARKER: dict[str, object] = {"metadata": {"cargo-fuzz": True}}
PGRX: dict[str, object] = {
    "dependencies": [{"name": "pgrx"}],
    "features": {"pg16": [], "pg17": []},
}


def test_a_marked_member_is_compiled_with_cfg_fuzzing(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The harness's compile has the cfg; the other members' has no RUSTFLAGS."""
    status, compiles = harness.compiles(monkeypatch, a={}, parse=MARKER, b={})
    assert status == 0
    at = f"{{{harness.toolchain}}}"
    assert compiles == [
        f"--all-features -p a@0.1.0 -p b@0.1.0 {at}",
        f"--all-features -p parse@0.1.0 {at} (--cfg fuzzing)",
    ]
    assert "RUSTFLAGS" not in os.environ


@pytest.mark.parametrize("last", ["parse", "b"])
def test_a_workspace_with_no_marked_member_compiles_once(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, last: str
) -> None:
    """No marker, or no fuzz crate at all: one compile, without the cfg."""
    status, compiles = harness.compiles(monkeypatch, a={}, **{last: {}})
    assert status == 0
    want = f"--all-features -p a@0.1.0 -p {last}@0.1.0 {{{harness.toolchain}}}"
    assert compiles == [want]


@pytest.mark.parametrize("features", ["--all-features", "--features x,y"])
def test_cargo_is_asked_what_each_member_is_built_with(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, features: str
) -> None:
    """One `cargo tree` a member, with the features it is compiled with.

    Those are CLIPPY_FEATURES, `--all-features` where it is unset, and a
    pgrx extension's are its highest major's alone. The packages are read
    with every feature on, whatever each member is asked with.
    """
    if features != "--all-features":
        harness.env["CLIPPY_FEATURES"] = features
    status, compiles = harness.compiles(monkeypatch, a={}, ext=PGRX, b={})
    assert status == 0
    pg = "--no-default-features --features pg17"
    at = f"{{{harness.toolchain}}}"
    assert compiles == [
        f"{features} -p a@0.1.0 -p b@0.1.0 {at}",
        f"{pg} -p ext@0.1.0 [-Iicu-pg17-sdk] {at}",
    ]
    assert harness.logged()[:3] == [PINS, FETCH, METADATA]
    assert harness.trees() == [
        f"a@0.1.0 {ROOT} {features}",
        f"ext@0.1.0 {ROOT} {pg}",
        f"b@0.1.0 {ROOT} {features}",
    ]


def test_a_tree_that_fails_for_one_member_refuses_the_workspace(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Cargo's status, and no number from the listing it printed in part.

    What cargo does for a member that lacks a feature CLIPPY_FEATURES
    names (101, cargo 1.100.1).
    """
    harness.env |= {"CLIPPY_FEATURES": "--features x", "PLANT_REFUSED": "b@0.1.0"}
    status, compiles = harness.compiles(monkeypatch, a={}, b={}, c={})
    assert (status, compiles) == (support.CARGO_FAILED, NONE)
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: cargo tree --locked -e normal,build --target all --prefix none"
            f" --format {{p}} -p b@0.1.0 {ROOT} --features x exited 101\n"
        ),
    )
    assert [line.split()[0] for line in harness.trees()] == ["a@0.1.0", "b@0.1.0"]


def test_a_marked_member_keeps_the_rustflags_it_had(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RUSTFLAGS=-Dwarnings set: the harness's has the cfg appended."""
    harness.env["RUSTFLAGS"] = "-Dwarnings"
    status, compiles = harness.compiles(monkeypatch, a={}, parse=MARKER)
    assert status == 0
    at = f"{{{harness.toolchain}}}"
    assert compiles == [
        f"--all-features -p a@0.1.0 {at} (-Dwarnings)",
        f"--all-features -p parse@0.1.0 {at} (-Dwarnings --cfg fuzzing)",
    ]


def test_no_cargo_toml_tracked_is_the_task_s_skip(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked Cargo.toml: the skip line, green, before cargo or mise is asked.

    The selection is the belt's (`cargo-manifests`, #2295).
    """
    (planted.bins / "cargo").unlink()
    (planted.bins / "mise").unlink()
    planted.env["PATH"] = str(planted.bins)
    planted.enter(monkeypatch)
    subprocess.run(["git", "rm", "-q", "--cached", "-r", "."], check=True)
    assert launcher.ended(lambda: msrv_lint.main([])) == 0
    assert capfd.readouterr() == (f"{TASK}: no Cargo.toml tracked, skipped\n", "")
    assert planted.logged() == NONE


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
