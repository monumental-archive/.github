"""Table tests for belt/rust_task.py, the Rust task helpers' shared steps.

One row per branch, in this process. The belt is a directory of this
file's own scripts, named by ORG_BELT_DIR: a `clippy-ladder.sh` whose
functions answer from the row's variables. belt/pgrx_env.py's check and
per-major provisioning are stand-ins that log and answer from them too,
so a row says what each call was given and what it returned without a
Mac or a Postgres; its derivation of the majors is the real one.
`mise` is a stub on PATH and ORG_PYTHON a stub interpreter; both log
what they were asked.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    belt_scripts,
    gate_surface,
    pgrx_env,
    pgrx_postgres,
    rust_task,
    tree,
    typed_std,
)
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# Statuses the planted commands exit with, each its own: a command's,
# the contradiction count's, and a compile under at_major's.
FAILED = 3
COUNT_FAILED = 4
FAILED_AT_MAJOR = 7

ALL: list[str] = ["--all-features"]
PREPARED: list[str] = ["prepare 17"]
NOTHING: list[str] = []

MISE_STUB = r"""#!/usr/bin/env bash
printf 'mise %s\n' "$*" >> "${PLANT_DIR}/log"
echo '[installed]'
exit "${PLANT_MISE_STATUS:-0}"
"""
LADDER = r"""
org_plant_stdin() {
  cat > "${PLANT_DIR}/stdin"
  printf '%s\n' "${PLANT_STDOUT:-}"
  return "${PLANT_STDIN_STATUS:-0}"
}
org_clippy_ladder() { echo "-D warnings  -W x"; return "${PLANT_LADDER_STATUS:-0}"; }
org_clippy_contradiction_count() {
  echo " 2 "
  return "${PLANT_COUNT_STATUS:-0}"
}
"""
RUSTUP_STUB = r"""#!/usr/bin/env bash
[[ $* == "component list --installed" ]] || exit 99
printf 'clippy-host\nrustfmt-host\n'
exit "${PLANT_RUSTUP_STATUS:-0}"
"""
CARGO_STUB = r"""#!/usr/bin/env bash
printf 'cargo %s\n' "$*" >> "${PLANT_DIR}/log"
echo '{"meta": 1}'
exit "${PLANT_CARGO_STATUS:-0}"
"""


def stand_in(command: str) -> Callable[[list[str]], int]:
    """Stand in for a belt command `rust_task` calls in process.

    It logs `belt <command> <argv> <stdin>` beside the planted stubs and
    answers PLANT_PYTHON_STATUS.

    Returns:
        The command's `main`.

    """

    def main(argv: list[str]) -> int:
        line = f"belt {command} {' '.join(argv)} <{typed_std.stdin_text().rstrip()}>\n"
        with Path(os.environ["PLANT_DIR"], "log").open("a", encoding="utf-8") as log:
            log.write(line)
        return int(os.environ.get("PLANT_PYTHON_STATUS", "0"))

    return main


def log(line: str) -> None:
    """Append one line to the stubs' log."""
    with Path(os.environ["PLANT_DIR"], "log").open("a", encoding="utf-8") as out:
        out.write(f"{line}\n")


def checked(majors: str, _env: object) -> dict[str, str]:
    """Stand in for pgrx_env.check: log, then answer PLANT_PREPARE_STATUS.

    Returns:
        The SDK correction.

    Raises:
        pgrx_env.RefusedError: the row planted a refusal.

    """
    log(f"prepare {majors}")
    if os.environ.get("PLANT_PREPARE_STATUS", "0") != "0":
        raise pgrx_env.RefusedError
    return {"PLANT_SDK": "sdk"}


def at(major: str, _env: object) -> dict[str, str]:
    """Stand in for pgrx_env.major_env: the major, unless refused.

    Returns:
        The major's one variable.

    Raises:
        pgrx_env.RefusedError: the row planted a refusal.

    """
    log(f"major {major}")
    if os.environ.get("PLANT_MAJOR_REFUSED"):
        raise pgrx_env.RefusedError
    return {"PLANT_MAJOR": major}


# Prints what a compile under at_major would see.
SHOW = 'echo "major=${PLANT_MAJOR-unset} sdk=${PLANT_SDK-unset}"; exit "${1:-0}"'


class Planted:
    """A planted belt, the stubs, and the row's environment."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, env: support.Env
    ) -> None:
        """Plant the belt, the stubs and the row's environment."""
        self.make_env = env
        monkeypatch.setattr(gate_surface, "main", stand_in("gate-surface"))
        monkeypatch.setattr(pgrx_postgres, "main", stand_in("pgrx-postgres"))
        monkeypatch.setattr(pgrx_env, "check", checked)
        monkeypatch.setattr(pgrx_env, "major_env", at)
        self.tmp = tmp_path
        self.belt = self.tmp / "belt"
        self.belt.mkdir()
        (self.belt / "clippy-ladder.sh").write_text(LADDER, encoding="utf-8")
        bins = self.tmp / "bin"
        bins.mkdir()
        stubs = {
            "mise": MISE_STUB,
            "rustup": RUSTUP_STUB,
            "cargo": CARGO_STUB,
        }
        for name, text in stubs.items():
            stub = bins / name
            stub.write_text(text, encoding="utf-8")
            stub.chmod(0o755)
        (self.tmp / "log").touch()
        environ = self.make_env()
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in (
            environ
            | {
                "PATH": f"{bins}:{environ['PATH']}",
                "ORG_BELT_DIR": str(self.belt),
                "PLANT_DIR": str(self.tmp),
            }
        ).items():
            monkeypatch.setenv(name, value)

    def logged(self) -> list[str]:
        """Read the stubs' log, the belt masked.

        Returns:
            One line per call, in order.

        """
        text = (self.tmp / "log").read_text(encoding="utf-8")
        return text.replace(str(self.belt), "<belt>").splitlines()


@fixture
def planted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, env=env)


def test_the_belt_is_org_belt_dir_else_the_trees_own(planted: Planted) -> None:
    """ORG_BELT_DIR when set; the package's tree's mise/ unset or empty."""
    assert planted.belt == rust_task.belt()
    os.environ["ORG_BELT_DIR"] = ""
    assert rust_task.belt() == tree.MISE
    del os.environ["ORG_BELT_DIR"]
    assert rust_task.belt() == tree.MISE


@pytest.mark.usefixtures("planted")
def test_a_specs_name_is_before_its_last_at() -> None:
    """`${spec%@*}`: the last `@` only, and a spec with none is whole."""
    rows = {"plain@0.1.0": "plain", "odd@1@2": "odd@1", "bare": "bare", "@1": ""}
    for spec, name in rows.items():
        assert name == rust_task.name_of(spec)


@pytest.mark.usefixtures("planted")
def test_features_are_clippy_features_else_all() -> None:
    """CLIPPY_FEATURES split into words; --all-features unset or empty."""
    assert rust_task.features() == ALL
    os.environ["CLIPPY_FEATURES"] = ""
    assert rust_task.features() == ALL
    os.environ["CLIPPY_FEATURES"] = "--features  a,b\t--locked"
    words: list[str] = ["--features", "a,b", "--locked"]
    assert words == rust_task.features()


@pytest.mark.usefixtures("planted")
def test_run_returns_the_status_and_passes_the_environment() -> None:
    """The command's own status, under the environment it was given."""
    bash = support.tool("bash")
    assert rust_task.run([bash, "-c", f"exit {FAILED}"]) == FAILED
    script = "[[ $PLANT_X == y ]] && [[ -z ${PLANT_DIR-} ]]"
    assert rust_task.run([bash, "-c", script], {"PLANT_X": "y"}) == 0


@pytest.mark.usefixtures("planted")
def test_output_reads_stdout_and_feeds_stdin() -> None:
    """The status and what it printed, the input on its stdin."""
    bash = support.tool("bash")
    assert rust_task.output([bash, "-c", 'echo "got:$(cat)"; exit 4'], "in") == (
        4,
        "got:in\n",
    )


def test_installed_components_are_rustups_listing(planted: Planted) -> None:
    """One per line; none when rustup fails or is absent."""
    want: list[str] = ["clippy-host", "rustfmt-host"]
    assert want == rust_task.installed_components()
    os.environ["PLANT_RUSTUP_STATUS"] = "1"
    assert rust_task.installed_components() == NOTHING
    (planted.tmp / "bin" / "rustup").unlink()
    os.environ["PATH"] = str(planted.tmp / "bin")
    assert rust_task.installed_components() == NOTHING


@pytest.mark.usefixtures("planted")
def test_a_component_is_had_when_a_line_starts_with_its_name() -> None:
    """`grep -q "^<name>"`: a prefix of a line, never a middle."""
    listing = ["clippy-host", "rustfmt-host"]
    assert rust_task.has(listing, "rustfmt")
    assert not rust_task.has(listing, "host")
    assert not rust_task.has([], "clippy")


def test_a_belt_call_sources_the_script_and_calls_the_function(
    planted: Planted,
) -> None:
    """The function's status and output; stdin reaches it."""
    os.environ |= {"PLANT_STDOUT": "16,17", "PLANT_STDIN_STATUS": "2"}
    ladder = belt_scripts.script(planted.belt, "clippy-ladder.sh")
    got = rust_task.belt_call(ladder, "org_plant_stdin", stdin="lines")
    assert got == (2, "16,17\n")
    assert (planted.tmp / "stdin").read_text(encoding="utf-8") == "lines"


@pytest.mark.usefixtures("planted")
def test_the_ladder_is_its_flags_and_its_count() -> None:
    """The flags split into words, the count stripped."""
    flags: list[str] = ["-D", "warnings", "-W", "x"]
    assert (0, flags, "2") == rust_task.ladder()


@pytest.mark.usefixtures("planted")
def test_a_failed_ladder_stops_before_the_count() -> None:
    """The ladder's status, no flags; a failed count is its status."""
    os.environ["PLANT_LADDER_STATUS"] = "3"
    assert rust_task.ladder() == (3, NOTHING, "")
    os.environ |= {"PLANT_LADDER_STATUS": "0", "PLANT_COUNT_STATUS": str(COUNT_FAILED)}
    status, _, _ = rust_task.ladder()
    assert status == COUNT_FAILED


def test_the_surface_is_gate_surfaces_reading_of_cargos_metadata(
    planted: Planted,
) -> None:
    """No-deps metadata on the helper's stdin, CLIPPY_EXCLUDE passed."""
    os.environ["CLIPPY_EXCLUDE"] = "held"
    assert rust_task.surface(str(planted.tmp / "bin" / "cargo")) == (0, "")
    want = [
        "cargo metadata --no-deps --format-version 1 --locked",
        'belt gate-surface --exclude held <{"meta": 1}>',
    ]
    assert want == planted.logged()


def test_the_surfaces_status_is_the_helpers_else_cargos(planted: Planted) -> None:
    """gate-surface's status first, as pipefail read the pipe."""
    cargo = str(planted.tmp / "bin" / "cargo")
    rows = {("0", "5"): 5, ("3", "0"): 3, ("3", "5"): 5}
    for (meta, helper), want in rows.items():
        os.environ |= {
            "PLANT_CARGO_STATUS": meta,
            "PLANT_PYTHON_STATUS": helper,
        }
        status, _ = rust_task.surface(cargo)
        assert want == status


@pytest.mark.usefixtures("planted")
def test_pairs_are_each_extension_and_its_major() -> None:
    """Each extension at its highest major, and their union."""
    surface = (
        "crate\ta@1\tpgrx\t16,17\ta\n"
        "crate\tplain@1\tplain\t-\tplain\n"
        "crate\tb@2\tpgrx\t16\tb\n"
    )
    got = rust_task.pgrx_pairs(surface)
    assert got == (0, [["a@1", "17"], ["b@2", "16"]], "16,17")


@pytest.mark.usefixtures("planted")
def test_a_failed_union_is_its_status() -> None:
    """The union's red rides back as 1, so its caller stops."""
    got = rust_task.pgrx_pairs("crate\ta@1\tpgrx\tnext\ta\n")
    assert got == (1, [["a@1", "next"]], "")


def test_registering_prepares_then_checks_every_majors_postgres(
    planted: Planted,
) -> None:
    """The SDK correction, the listing on pgrx-postgres's stdin."""
    assert rust_task.register("16,17") == (0, {"PLANT_SDK": "sdk"})
    want = [
        "prepare 16,17",
        "mise ls aqua:theseus-rs/postgresql-binaries --json",
        "belt pgrx-postgres --majors 16,17 <[installed]>",
    ]
    assert want == planted.logged()


def test_a_failed_prepare_registers_nothing(planted: Planted) -> None:
    """A refused check is 1, no correction, and no Postgres looked at."""
    os.environ["PLANT_PREPARE_STATUS"] = "4"
    assert rust_task.register("17") == (1, {})
    assert planted.logged() == PREPARED


@pytest.mark.usefixtures("planted")
def test_registrations_status_is_the_check_else_the_listing() -> None:
    """pgrx-postgres's status first, as pipefail read the pipe."""
    rows = {("0", "5"): 5, ("3", "0"): 3, ("3", "5"): 5}
    for (listing, check), want in rows.items():
        os.environ |= {
            "PLANT_MISE_STATUS": listing,
            "PLANT_PYTHON_STATUS": check,
        }
        status, _ = rust_task.register("17")
        assert want == status


def test_a_compile_runs_at_its_major_with_what_was_prepared(planted: Planted) -> None:
    """The major's variables and the prepared ones reach the compile."""
    bash = support.tool("bash")
    out = planted.tmp / "out"
    argv = [bash, "-c", f'{{ {SHOW}; }} > "{out}"', "show", str(FAILED_AT_MAJOR)]
    assert rust_task.at_major("17", argv, {"PLANT_SDK": "sdk"}) == FAILED_AT_MAJOR
    assert out.read_text(encoding="utf-8") == "major=17 sdk=sdk\n"
    assert rust_task.at_major("", argv[:-1], {}) == 0
    assert out.read_text(encoding="utf-8") == "major=unset sdk=unset\n"
    want = ["major 17"]
    assert want == planted.logged()
    assert "PLANT_MAJOR" not in os.environ


def test_a_major_that_cannot_be_provisioned_runs_nothing(planted: Planted) -> None:
    """A refused major is 1, and the compile never starts."""
    os.environ["PLANT_MAJOR_REFUSED"] = "1"
    out = planted.tmp / "out"
    argv = [support.tool("bash"), "-c", f'echo ran > "{out}"']
    assert rust_task.at_major("17", argv, {}) == 1
    assert not out.exists()
