"""Run `belt wasm-inventory-plan`, build-wasm-npm.yml's plan step (#2191).

WHAT RUNS. The command's `main`, called in this process, from a scratch
checkout holding the crate's Cargo.toml, with a stub `cargo` first on
PATH that prints the metadata a row planted (or fails).
"""

import json
import sys
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import findings, launcher
from belt.release import wasm_inventory_plan
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

COMMAND = "wasm-inventory-plan"
CARGO_FAILED = 101

CARGO = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}"
case ${STUB_MODE} in
  fail) echo "error: failed to parse manifest" >&2; exit 101 ;;
  *) cat "${STUB_META}" ;;
esac
"""


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the command by itself, as a run outside mise does (#1934)."""
    monkeypatch.setattr(sys, "argv", [COMMAND])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


class Lay(Protocol):
    """What the `lay` fixture hands a row."""

    def __call__(self, packages: object, mode: str = ...) -> Path:
        """Lay out the checkout."""
        ...


@pytest.fixture
def lay(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Lay:
    """Lay out the stub cargo and the crate; the step's env is set.

    Returns:
        A function that plants `.packages` and returns the checkout,
        `CRATE_MANIFEST` as a manifest path standing for the crate's own.

    """

    def planted(packages: object, mode: str = "ok") -> Path:
        stubs, work = tmp_path / "bin", tmp_path / "work"
        crate = work / "crates" / "edtf-wasm"
        crate.mkdir(parents=True)
        stubs.mkdir()
        (crate / "Cargo.toml").write_text("[package]\n")
        mine = str((crate / "Cargo.toml").resolve())
        meta = tmp_path / "meta.json"
        text = json.dumps({"packages": packages}).replace("CRATE_MANIFEST", mine)
        meta.write_text(text)
        (stubs / "cargo").write_text(CARGO)
        (stubs / "cargo").chmod(0o755)
        monkeypatch.setenv("PATH", f"{stubs}:/usr/bin:/bin")
        monkeypatch.setenv("STUB_LOG", str(tmp_path / "cargo.log"))
        monkeypatch.setenv("STUB_META", str(meta))
        monkeypatch.setenv("STUB_MODE", mode)
        monkeypatch.setenv("UNTRUSTED_CRATE_DIR", "crates/edtf-wasm")
        monkeypatch.setenv("PLAN_DOC_PREFIX", "sbom-npm-")
        monkeypatch.chdir(work)
        return work

    return planted


def package(name: str, manifest: str = "CRATE_MANIFEST") -> dict[str, object]:
    """Write one `.packages[]` entry of cargo's metadata.

    Returns:
        The entry.

    """
    return {"name": name, "manifest_path": manifest}


def test_the_plan_and_its_notice(capfd: pytest.CaptureFixture[str], lay: Lay) -> None:
    """One package, one entry, one notice; another package is not it."""
    work = lay([package("edtf-wasm"), package("other", "/elsewhere/Cargo.toml")])
    assert wasm_inventory_plan.main([]) == 0
    written = (work / "plan" / "plan.json").read_text()
    plan = [
        {
            "class": "wasm-npm",
            "doc": "sbom-npm-edtf-wasm",
            "params": {"cargoPackage": "edtf-wasm"},
        }
    ]
    assert written == json.dumps(plan, indent=2) + "\n"
    assert capfd.readouterr() == (
        "::notice::plans inventory sbom-npm-edtf-wasm for package edtf-wasm\n",
        "",
    )
    log = (work.parent / "cargo.log").read_text()
    assert log == (
        "metadata --no-deps --format-version 1 --locked"
        " --manifest-path crates/edtf-wasm/Cargo.toml\n"
    )


def test_a_newline_stays_inside_its_notice(
    capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """A field's own newline is escaped, one notice still."""
    lay([package("a\nb")])
    assert wasm_inventory_plan.main([]) == 0
    assert capfd.readouterr() == (
        "::notice::plans inventory sbom-npm-a%0Ab for package a%0Ab\n",
        "",
    )


def test_a_name_outside_ascii_is_written_as_itself(
    capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """The plan holds the package's name as UTF-8, not escaped."""
    work = lay([package("édtf")])
    assert wasm_inventory_plan.main([]) == 0
    written = (work / "plan" / "plan.json").read_text()
    assert '"cargoPackage": "édtf"' in written
    assert capfd.readouterr() == (
        "::notice::plans inventory sbom-npm-édtf for package édtf\n",
        "",
    )


def test_a_plan_directory_already_there_is_written_into(
    capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """A checkout that already holds plan/ keeps its files beside the plan."""
    work = lay([package("edtf-wasm")])
    (work / "plan").mkdir()
    (work / "plan" / "kept").write_text("x")
    assert wasm_inventory_plan.main([]) == 0
    assert sorted(p.name for p in (work / "plan").iterdir()) == ["kept", "plan.json"]
    assert not capfd.readouterr().err


@pytest.mark.parametrize(
    ("packages", "count"),
    [
        ([package("other", "/elsewhere/Cargo.toml")], 0),
        ([package("edtf-wasm"), package("twin")], 2),
    ],
)
def test_a_crate_dir_that_is_not_one_package_is_refused(
    packages: list[dict[str, object]],
    count: int,
    capfd: pytest.CaptureFixture[str],
    lay: Lay,
) -> None:
    """No plan, and the count by name."""
    work = lay(packages)
    assert launcher.ended(lambda: wasm_inventory_plan.main([])) == 1
    assert capfd.readouterr() == (
        "",
        f"wasm-inventory-plan: crate-dir resolves to {count} packages\n",
    )
    assert not (work / "plan").exists()


@pytest.mark.parametrize("names", [[], ["edtf-wasm", "twin"]])
def test_a_crate_dir_that_is_not_one_package_raises_its_refusal(
    names: list[str],
) -> None:
    """The count is the refusal's words, status 1, naming no file."""
    with pytest.raises(findings.RefusedError) as refused:
        wasm_inventory_plan.the_package(names)
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        f"crate-dir resolves to {len(names)} packages",
        "",
        1,
        False,
    )


@pytest.mark.parametrize(
    ("packages", "message"),
    [
        ("x", "cargo metadata .packages is not a list"),
        (["x"], "cargo metadata .packages[] is not an object"),
        (
            [{"name": 1, "manifest_path": "CRATE_MANIFEST"}],
            "cargo metadata .packages[].name is not a string",
        ),
    ],
)
def test_metadata_out_of_shape_is_refused(
    packages: object, message: str, capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """The shape cargo documents, or a refusal naming where it broke."""
    work = lay(packages)
    assert launcher.ended(lambda: wasm_inventory_plan.main([])) == 1
    assert capfd.readouterr() == ("", f"wasm-inventory-plan: {message}\n")
    assert not (work / "plan").exists()


def test_cargos_status_is_the_steps(
    capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """A failing cargo ends the step with its own status and words."""
    work = lay([], mode="fail")
    with pytest.raises(findings.RefusedError) as failed:
        wasm_inventory_plan.main([])
    assert (str(failed.value), failed.value.status) == (
        (
            f"{support.METADATA} --manifest-path crates/edtf-wasm/Cargo.toml"
            f" exited {CARGO_FAILED}"
        ),
        CARGO_FAILED,
    )
    assert capfd.readouterr() == ("", "error: failed to parse manifest\n")
    assert not (work / "plan").exists()


@pytest.mark.parametrize("value", [None, ""])
def test_an_unset_prefix_is_refused(
    value: str | None,
    capfd: pytest.CaptureFixture[str],
    lay: Lay,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The step states the prefix; without it nothing runs."""
    work = lay([package("edtf-wasm")])
    if value is None:
        monkeypatch.delenv("PLAN_DOC_PREFIX")
    else:
        monkeypatch.setenv("PLAN_DOC_PREFIX", value)
    assert launcher.ended(lambda: wasm_inventory_plan.main([])) == 1
    assert capfd.readouterr() == (
        "",
        (
            "wasm-inventory-plan: PLAN_DOC_PREFIX must be set (the step states"
            " the planned prefix of the class)\n"
        ),
    )
    assert not (work / "plan").exists()
    assert not (work.parent / "cargo.log").exists()


def test_no_crate_directory_is_refused(
    capfd: pytest.CaptureFixture[str], lay: Lay, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The step states the crate's directory; without it nothing runs (#2909)."""
    work = lay([package("edtf-wasm")])
    monkeypatch.delenv("UNTRUSTED_CRATE_DIR")
    assert launcher.ended(lambda: wasm_inventory_plan.main([])) == 1
    assert capfd.readouterr() == (
        "",
        "wasm-inventory-plan: UNTRUSTED_CRATE_DIR must be set\n",
    )
    assert not (work / "plan").exists()
    assert not (work.parent / "cargo.log").exists()


def test_the_help_names_the_command(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        wasm_inventory_plan.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt wasm-inventory-plan [-h]\n\n"
            "Emit the wasm-npm inventory plan\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )
