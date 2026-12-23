"""Run `belt inventory-digests`, continuous.yml's inventory step (#2191).

WHAT RUNS. The command's `main`, called in this process, from a scratch
workspace holding digests/<arch>, with stub `docker`, `trivy` and
`stele` first on PATH, each appending its argv to $STUB_LOG; `docker`
and `stele` keep their stdin beside it, as <name>.stdin. The tool
$STUB_FAIL names fails with status 3, after recording its call.
GITHUB_OUTPUT is a real file the command writes and the row reads back.

THE TRIVY STUB IS TRIVY'S SHAPE: it writes `{"name": <reference>}` to
its --output, the reference it was given stamped as the document name.
A row can make it fail, or write a document with no name.
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytest

from belt import findings, launcher
from belt.release import inventory_digests
from tests.support import shared as support

COMMAND = "inventory-digests"
SHA = "sha256:" + "a" * 64
REF = f"ghcr.io/org/repo@{SHA}"
TOOL_FAILED = 3

RECORDER = """#!/usr/bin/env bash
{ printf '%s\\n' "$(basename "$0")" "$@"; echo; } >> "${STUB_LOG}"
cat > "${STUB_LOG%/*}/$(basename "$0").stdin"
[[ ${STUB_FAIL-} != "$(basename "$0")" ]] || exit 3
"""

TRIVY = """#!/usr/bin/env bash
{ printf '%s\\n' trivy "$@"; echo; } >> "${STUB_LOG}"
out="" ref=""
while (($#)); do
  case $1 in --output) out=$2; shift ;; *) ref=$1 ;; esac
  shift
done
[[ ${STUB_FAIL-} != trivy ]] || exit 3
case ${STUB_MODE} in
  nameless) printf '{}' > "${out}" ;;
  garbled) printf 'not json' > "${out}" ;;
  listed) printf '[]' > "${out}" ;;
  *) printf '{"name": "%s"}' "${ref}" > "${out}" ;;
esac
"""


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the command by itself, as a run outside mise does (#1934)."""
    monkeypatch.setattr(sys, "argv", [COMMAND])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


@dataclass
class Workspace:
    """One step's world: where the command writes, and what it ran."""

    log: Path
    output: Path

    def calls(self) -> list[list[str]]:
        """Read the stubs' recorded calls.

        Returns:
            One argv per call, the tool's name first.

        """
        text = self.log.read_text()
        return [block.split("\n") for block in text.split("\n\n") if block.strip()]


class Lay(Protocol):
    """What the `lay` fixture hands a row."""

    def __call__(
        self, digests: dict[str, str], mode: str = ..., fail: str = ...
    ) -> Workspace:
        """Lay out the workspace."""
        ...


@pytest.fixture
def lay(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Lay:
    """Lay out the stub tools and the build legs' digests.

    Returns:
        A function that plants the digests and returns the workspace.

    """

    def planted(digests: dict[str, str], mode: str = "ok", fail: str = "") -> Workspace:
        stubs, work = tmp_path / "bin", tmp_path / "work"
        (work / "digests").mkdir(parents=True)
        stubs.mkdir()
        for name, body in (("docker", RECORDER), ("stele", RECORDER), ("trivy", TRIVY)):
            (stubs / name).write_text(body)
            (stubs / name).chmod(0o755)
        for arch, digest in digests.items():
            (work / "digests" / arch).write_text(digest)
        log, output = tmp_path / "stub.log", tmp_path / "output"
        log.write_text("")
        output.write_text("")
        monkeypatch.setenv("PATH", f"{stubs}:/usr/bin:/bin")
        monkeypatch.setenv("STUB_LOG", str(log))
        monkeypatch.setenv("STUB_MODE", mode)
        monkeypatch.setenv("STUB_FAIL", fail)
        monkeypatch.setenv("GITHUB_REPOSITORY", "Org/Repo")
        monkeypatch.setenv("GITHUB_ACTOR", "bot")
        monkeypatch.setenv("GH_TOKEN", support.FAKE_CREDENTIAL)
        monkeypatch.setenv("GITHUB_OUTPUT", str(output))
        monkeypatch.chdir(work)
        return Workspace(log, output)

    return planted


def test_both_arches_are_inventoried_and_judged(
    capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """Login, each digest's document, then stele over both, then subjects."""
    space = lay({"amd64": f"{SHA}\n", "arm64": SHA})
    assert inventory_digests.main([]) == 0, capfd.readouterr()
    expected = [
        ["docker", "login", "ghcr.io", "-u", "bot", "--password-stdin"],
        *(
            [
                "trivy",
                "image",
                "--config",
                "/dev/null",
                "--format",
                "spdx-json",
                "--output",
                f"dist/{arch}.spdx.json",
                REF,
            ]
            for arch in ("amd64", "arm64")
        ),
        [
            "stele",
            "assert",
            "inventory",
            "dist/amd64.spdx.json",
            "dist/arm64.spdx.json",
        ],
    ]
    assert space.calls() == expected
    assert (space.log.parent / "docker.stdin").read_text() == support.FAKE_CREDENTIAL
    assert (
        space.output.read_text()
        == f"subjects={REF}=dist/amd64.spdx.json,{REF}=dist/arm64.spdx.json\n"
    )


def test_a_dist_an_earlier_step_left_is_written_into(
    capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """dist/ is made when absent and used as it is when present."""
    space = lay({"amd64": SHA, "arm64": SHA})
    Path("dist").mkdir()
    assert inventory_digests.main([]) == 0, capfd.readouterr()
    assert space.output.read_text().startswith(f"subjects={REF}=dist/amd64")


@pytest.mark.parametrize("name", ["GITHUB_REPOSITORY", "GITHUB_ACTOR", "GH_TOKEN"])
def test_an_input_not_set_is_refused(name: str, lay: Lay) -> None:
    """A name the mapping lacks is refused before any tool runs.

    The environment holds it: the mapping handed over is the one read.
    """
    space = lay({"amd64": SHA, "arm64": SHA})
    given = {k: v for k, v in os.environ.items() if k != name}
    with pytest.raises(findings.RefusedError, match=f"^{name} must be set$"):
        inventory_digests.inventory(given)
    assert space.calls() == []


def test_no_output_file_is_refused(
    capfd: pytest.CaptureFixture[str], lay: Lay, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The `subjects` output has nowhere to go: refused by name."""
    space = lay({"amd64": SHA, "arm64": SHA})
    monkeypatch.delenv("GITHUB_OUTPUT")
    assert launcher.ended(lambda: inventory_digests.main([])) == 1
    assert capfd.readouterr() == (
        "",
        "inventory-digests: GITHUB_OUTPUT must be set\n",
    )
    assert not space.output.read_text()


@pytest.mark.parametrize(
    "digests",
    [
        {"amd64": SHA},
        {"amd64": SHA, "arm64": "sha256:" + "A" * 64},
        {"amd64": SHA, "arm64": f"{SHA}X"},
        {"amd64": SHA, "arm64": f"{SHA} \n"},
        {"amd64": SHA, "arm64": ""},
    ],
    ids=["missing", "uppercase", "trailing", "spaced", "empty"],
)
def test_a_partial_image_is_refused_by_name(
    digests: dict[str, str], capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """No arm64 digest that is one: one error command, no stele, no output."""
    space = lay(digests)
    assert launcher.ended(lambda: inventory_digests.main([])) == 1
    out, err = capfd.readouterr()
    assert (out, err) == (
        "",
        (
            "::error::inventory-digests: no arm64 digest to inventory; refusing"
            " to decide about a partial image\n"
        ),
    )
    assert [argv[0] for argv in space.calls()] == ["docker", "trivy"]
    assert not space.output.read_text()


@pytest.mark.parametrize(
    "held", [None, SHA.encode() + b"\xff"], ids=["missing", "not-utf-8"]
)
def test_no_digest_raises_its_refusal(held: bytes | None, lay: Lay) -> None:
    """No file, or bytes that are not UTF-8: refused, annotated, status 1."""
    lay({"amd64": SHA})
    if held is not None:
        (Path("digests") / "arm64").write_bytes(held)
    with pytest.raises(findings.RefusedError) as refused:
        inventory_digests.digest("arm64")
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        "no arm64 digest to inventory; refusing to decide about a partial image",
        "",
        1,
        True,
    )


@pytest.mark.parametrize(
    ("tool", "ran"),
    [
        ("docker", ["docker"]),
        ("trivy", ["docker", "trivy"]),
        ("stele", ["docker", "trivy", "trivy", "stele"]),
    ],
)
def test_a_failing_tool_is_the_steps_status(
    tool: str, ran: list[str], capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """A tool's status ends the step: nothing runs after it, no output."""
    space = lay({"amd64": SHA, "arm64": SHA}, fail=tool)
    assert inventory_digests.main([]) == TOOL_FAILED
    assert capfd.readouterr() == ("", "")
    assert [argv[0] for argv in space.calls()] == ran
    assert not space.output.read_text()


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("nameless", "dist/amd64.spdx.json .name is not a string"),
        ("garbled", "dist/amd64.spdx.json is not JSON: "),
        ("listed", "dist/amd64.spdx.json is not an object"),
    ],
)
def test_an_export_with_no_name_is_refused(
    mode: str, message: str, capfd: pytest.CaptureFixture[str], lay: Lay
) -> None:
    """A document that names no reference is no subject."""
    space = lay({"amd64": SHA, "arm64": SHA}, mode=mode)
    assert launcher.ended(lambda: inventory_digests.main([])) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(f"::error::inventory-digests: {message}")
    assert [argv[0] for argv in space.calls()] == ["docker", "trivy"]
    assert not space.output.read_text()


def test_an_export_with_no_name_raises_its_refusal(tmp_path: Path) -> None:
    """The export's reader names the document, annotated, status 1."""
    document = tmp_path / "amd64.spdx.json"
    document.write_text("{}")
    with pytest.raises(findings.RefusedError) as refused:
        inventory_digests.subject(str(document))
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        f"{document} .name is not a string",
        "",
        1,
        True,
    )


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage under the command's name, then the description."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        inventory_digests.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt inventory-digests [-h]",
        "",
        "Inventory each pushed digest from the registry",
    ]
