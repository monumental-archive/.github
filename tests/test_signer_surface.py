"""Table tests for belt/signer_surface.py, audit:signer-surface (#349 S5, #2191).

A row per branch, each asserting its message: the declaration missing,
gh missing, the signer unreadable, no signer in the identity, a
declaration that is not well formed, every input that cannot be read
said in one run, an allowlist arm with no row, a row not on the
allowlist, a caller gone, a caller that no longer requests its type,
an empty declaration, every disagreement reported together, and
agreement. Two rows run the task's file: its guard skips a tree with
no identity, and on a canon tree it starts the command.

The planted tree is a git repository (the `track` fixture), because the
command asks git whether a caller is tracked. `gh` is a stand-in first
on PATH that answers only the signer's raw contents endpoint, so a row whose
endpoint is wrong fails on the read. SIGNER is the case statement of
monumental-archive/signer's sign.yml as `gh api` served it on
2026-12-04, its comment cut to one line.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import signer_surface
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "audit:signer-surface"
WORKFLOW = "monumental-archive/signer/.github/workflows/sign.yml"
ENDPOINT = "repos/monumental-archive/signer/contents/.github/workflows/sign.yml"
VEX = "https://openvex.dev/ns/v0.2.0"
VSA = "https://slsa.dev/verification_summary/v1"
CALLER = ".github/workflows/vex-attest.yml"
SIGNER = """\
          if [[ -n ${UNTRUSTED_PREDICATE_TYPE} ]]; then
            case "${UNTRUSTED_PREDICATE_TYPE}" in
              # The org's declared surface lives in the canon.
              https://openvex.dev/ns/v0.2.0) ;; # OpenVEX
              *)
                echo "::error::predicate-type is not on this signer's allowlist"
                exit 1
                ;;
            esac
          fi
"""
ROW = f'[[surface]]\ntype = "{VEX}"\ncaller = "{CALLER}"\nreason = "x"\n'
REQUESTS = f"      predicate-type: {VEX}\n"
ADVICE = [
    "  reconcile security/signing-surface.toml with the signer's case",
    "  statement and the callers' predicate-type lines (#349 S5)",
]
DISAGREE = f"{TASK}: the surface and its callers disagree:"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


class Planted:
    """A canon tree, its identity, and a stand-in gh serving the signer."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        track: support.Track,
    ) -> None:
        """Plant an agreeing tree; nothing is tracked until `run`."""
        self.monkeypatch = monkeypatch
        self.track = track
        self.tree = tmp_path / "tree"
        self.canon = tmp_path / "canon"
        self.bin = tmp_path / "bin"
        for d in (self.tree / "security", self.canon / "security", self.bin):
            d.mkdir(parents=True)
        self.write("security/identity.toml", f'signer-workflow = "{WORKFLOW}"\n')
        self.write("security/signing-surface.toml", ROW)
        self.write(CALLER, REQUESTS)
        self.identity(f'signer-workflow = "{WORKFLOW}"\n')
        self.signer = self.bin / "sign.yml"
        self.signer.write_text(SIGNER)
        self.serve(ENDPOINT)
        self.gh_missing = False
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("ORG_CANON_DIR", str(self.canon))
        monkeypatch.chdir(self.tree)

    def serve(self, endpoint: str) -> None:
        """Stand in for gh: the signer at `endpoint`, raw, and nothing else."""
        gh = self.bin / "gh"
        gh.write_text(
            "#!/bin/sh\n"
            f'[ "$1 $2 $3 $4" = "api {endpoint} -H '
            'Accept: application/vnd.github.raw" ] || exit 1\n'
            f'cat "{self.signer}"\n'
        )
        gh.chmod(0o755)

    def write(self, path: str, text: str) -> None:
        """Write one file of the tree."""
        dest = self.tree / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)

    def identity(self, text: str) -> None:
        """Write the canon's identity declaration, which the command reads."""
        (self.canon / "security" / "identity.toml").write_text(text)

    def run(self, capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], str]:
        """Track the tree and run the command in process.

        Returns:
            The status, stderr's lines, and stdout.

        """
        self.track(self.tree)
        if self.gh_missing:
            # One directory can hold git beside gh: git comes back alone.
            self.monkeypatch.setenv(
                "PATH",
                os.pathsep.join((
                    support.git_only(self.tree.parent / "git"),
                    *(
                        entry
                        for entry in os.environ["PATH"].split(os.pathsep)
                        if not (Path(entry) / "gh").exists()
                    ),
                )),
            )
        status = signer_surface.main([])
        out, err = capfd.readouterr()
        return status, err.splitlines(), out


@fixture
def planted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> Planted:
    """Plant a canon tree whose surface, signer and caller agree.

    Returns:
        The planted tree.

    """
    return Planted(tmp_path, monkeypatch, track)


def test_agreement_passes(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """The live arm, the row and the caller agree: one line, green."""
    same(
        planted.run(capfd),
        (0, [], f"{TASK}: 1 declared type(s), allowlist and callers agree\n"),
    )


def test_a_missing_declaration_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """On the canon, a missing input is red by name, never a skip (#738)."""
    (planted.tree / "security" / "signing-surface.toml").unlink()
    same(
        planted.run(capfd),
        (
            1,
            [
                (
                    f"{TASK}: on the canon, and the input this leg reads is"
                    " missing: security/signing-surface.toml"
                ),
                "  the declaration is one half of the reconciliation, so without it",
                "  there is nothing to compare the signer against; a canon-only audit",
                "  reds on a missing input, never skips (#738).",
            ],
            "",
        ),
    )


def test_an_untracked_declaration_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A declaration on disk that git does not track is missing too."""
    planted.track(planted.tree)
    subprocess.run(
        ["git", "rm", "-q", "--cached", "security/signing-surface.toml"],
        cwd=planted.tree,
        env=support.environment(),
        check=True,
    )
    status = signer_surface.main([])
    same(
        (status, capfd.readouterr().err.splitlines()[0]),
        (
            1,
            (
                f"{TASK}: on the canon, and the input this leg reads is"
                " missing: security/signing-surface.toml"
            ),
        ),
    )


def test_gh_missing_reds(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """No gh, no read: red, never a pass."""
    planted.gh_missing = True
    same(planted.run(capfd), (1, [f"{TASK}: gh missing"], ""))


def test_an_unreadable_signer_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A signer gh cannot read is said: no comparison was made."""
    planted.identity('signer-workflow = "o/r/.github/workflows/sign.yml"\n')
    same(
        planted.run(capfd),
        (
            1,
            [f"{TASK}: could not read the signer's sign.yml — no comparison was made"],
            "",
        ),
    )


def test_no_signer_in_the_identity_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An identity naming no signer workflow is refused, never defaulted."""
    planted.identity('owner = "o"\n')
    path = planted.canon / "security" / "identity.toml"
    same(
        planted.run(capfd),
        (
            1,
            [
                (
                    f"{TASK}: field 'signer-workflow' missing from {path} —"
                    " declare it; a task never defaults an identity (#579)"
                )
            ],
            "",
        ),
    )


def test_every_missing_input_is_said(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No declaration, no gh, no signer in the identity: all three said."""
    (planted.tree / "security" / "signing-surface.toml").unlink()
    planted.gh_missing = True
    planted.identity('owner = "o"\n')
    path = planted.canon / "security" / "identity.toml"
    status, err, out = planted.run(capfd)
    same(
        (status, err[0], err[4:], out),
        (
            1,
            (
                f"{TASK}: on the canon, and the input this leg reads is"
                " missing: security/signing-surface.toml"
            ),
            [
                f"{TASK}: gh missing",
                (
                    f"{TASK}: field 'signer-workflow' missing from {path} —"
                    " declare it; a task never defaults an identity (#579)"
                ),
            ],
            "",
        ),
    )


def test_a_malformed_declaration_does_not_hide_the_signer(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A declaration that is not rows and a signer gh cannot read: both."""
    planted.write("security/signing-surface.toml", "surface = 1\n")
    planted.identity('signer-workflow = "o/r/.github/workflows/sign.yml"\n')
    same(
        planted.run(capfd),
        (
            1,
            [
                f"{TASK}: surface is not a list",
                (
                    f"{TASK}: could not read the signer's sign.yml —"
                    " no comparison was made"
                ),
            ],
            "",
        ),
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "[[surface]\n",
            "Expected ']]' at the end of an array declaration (at line 1, column 10)",
        ),
        ("surface = 1\n", "surface is not a list"),
        ("surface = [1]\n", "surface[0] is not an object"),
        (f'[[surface]]\ncaller = "{CALLER}"\n', "surface[0].type is not a string"),
        (f'[[surface]]\ntype = "{VEX}"\n', "surface[0].caller is not a string"),
    ],
)
def test_a_malformed_declaration_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str], text: str, message: str
) -> None:
    """A declaration that is not rows of type and caller is refused by name."""
    planted.write("security/signing-surface.toml", text)
    same(planted.run(capfd), (1, [f"{TASK}: {message}"], ""))


def test_an_undeclared_arm_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An allowlist arm with no declared row is an undeclared capability."""
    planted.signer.write_text(
        SIGNER.replace(f"{VEX})", f"{VEX}) ;;\n              {VSA})")
    )
    same(
        planted.run(capfd),
        (
            1,
            [DISAGREE, f"  allowlist arm has no declared row: {VSA}", *ADVICE],
            "",
        ),
    )


def test_a_row_off_the_allowlist_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A declared type the signer refuses: its caller is about to break."""
    planted.signer.write_text(SIGNER.replace(VEX, VSA))
    same(
        planted.run(capfd),
        (
            1,
            [
                DISAGREE,
                f"  allowlist arm has no declared row: {VSA}",
                f"  declared type is not on the signer's allowlist: {VEX}",
                *ADVICE,
            ],
            "",
        ),
    )


def test_a_missing_caller_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A row whose caller is not tracked names it and its type."""
    (planted.tree / CALLER).unlink()
    same(
        planted.run(capfd),
        (
            1,
            [
                DISAGREE,
                f"  declared caller does not exist: {CALLER} (for {VEX})",
                *ADVICE,
            ],
            "",
        ),
    )


def test_a_dead_capability_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A caller that no longer requests its type is a dead capability."""
    planted.write(CALLER, f"      predicate-type: {VSA}\n")
    same(
        planted.run(capfd),
        (
            1,
            [
                DISAGREE,
                f"  declared caller {CALLER} does not request {VEX} — dead capability",
                *ADVICE,
            ],
            "",
        ),
    )


def test_an_empty_declaration_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No rows declares nothing, and the live arm is then undeclared."""
    planted.write("security/signing-surface.toml", "# no rows\n")
    same(
        planted.run(capfd),
        (
            1,
            [
                DISAGREE,
                f"  allowlist arm has no declared row: {VEX}",
                (
                    "  signing-surface.toml declares no rows — an empty"
                    " declaration declares nothing"
                ),
                *ADVICE,
            ],
            "",
        ),
    )


def test_every_disagreement_is_reported(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """One red never hides another: each row's defect is its own line."""
    gone = ".github/workflows/gone.yml"
    planted.write(
        "security/signing-surface.toml",
        f'{ROW}\n[[surface]]\ntype = "{VSA}"\ncaller = "{gone}"\n',
    )
    planted.write(CALLER, "nothing\n")
    same(
        planted.run(capfd),
        (
            1,
            [
                DISAGREE,
                f"  declared type is not on the signer's allowlist: {VSA}",
                f"  declared caller {CALLER} does not request {VEX} — dead capability",
                f"  declared caller does not exist: {gone} (for {VSA})",
                *ADVICE,
            ],
            "",
        ),
    )


def test_a_signer_in_a_repository_named_github_is_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The workflow path is after the last `/.github/` (the path wart)."""
    canon = "monumental-archive/.github"
    planted.identity(f'signer-workflow = "{canon}/.github/workflows/sign.yml"\n')
    planted.serve(f"repos/{canon}/contents/.github/workflows/sign.yml")
    same(
        planted.run(capfd),
        (0, [], f"{TASK}: 1 declared type(s), allowlist and callers agree\n"),
    )


def test_usage_names_the_command(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        signer_surface.main(["--help"])
    same(ended.value.code, 0)
    same(
        capfd.readouterr(),
        (
            (
                "usage: belt signer-surface [-h]\n"
                "\n"
                "Reconcile the signer's live allowlist with the declared surface"
                " (#349 S5).\n"
                "\n"
                "options:\n"
                "  -h, --help  show this help message and exit\n"
            ),
            "",
        ),
    )


def test_a_stray_argument_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The command takes no argument; argparse refuses one."""
    with pytest.raises(SystemExit) as cm:
        signer_surface.main(["x"])
    same(cm.value.code, 2)
    assert "unrecognized arguments: x" in capfd.readouterr().err


def test_the_task_skips_a_tree_with_no_identity(
    tmp_path: Path,
    env: support.Env,
    task_run: support.TaskRunner,
    track: support.Track,
) -> None:
    """Off the canon the task's guard skips clean, before the belt starts."""
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=env(ORG_FINDINGS="") | as_mise.env,
        capture_output=True,
        text=True,
    )
    same(
        (done.returncode, done.stdout),
        (0, f"{TASK}: no tracked security/identity.toml, not the canon, skipped\n"),
        done.stderr,
    )


def test_the_task_runs_the_command(
    planted: Planted, env: support.Env, task_run: support.TaskRunner
) -> None:
    """On a canon tree the task's file starts the command, which agrees."""
    planted.track(planted.tree)
    as_mise = task_run(TASK)
    environ = env(ORG_PYTHON=sys.executable, ORG_FINDINGS="")
    environ["PATH"] = f"{planted.bin}:{environ['PATH']}"
    done = subprocess.run(
        as_mise.argv,
        cwd=planted.tree,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )
    same(
        (done.returncode, done.stdout),
        (0, f"{TASK}: 1 declared type(s), allowlist and callers agree\n"),
        done.stderr,
    )
