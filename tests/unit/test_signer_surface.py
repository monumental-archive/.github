"""Table tests for belt/signer_surface.py, audit:signer-surface (#349 S5, #2191).

A row per branch, each asserting its message: the declaration missing,
no gh, the signer unreadable, no signer in the identity, a
declaration that is not well formed, every input that cannot be read
said in one run, an allowlist arm with no row, a row not on the
allowlist, a caller gone, a caller that no longer requests its type,
an empty declaration, every disagreement reported together, and
agreement; and off the canon, a tree with no identity, the skip. Each
row ends the command as the launcher ends it: every red is a refusal
(#2706). The task's file is tests/repo/test_signer_surface.py's.

The planted tree is a git repository (the `track` fixture), because the
command asks git whether a caller is tracked. `gh` is a stand-in first
on PATH that answers only the signer's raw contents endpoint, so a row whose
endpoint is wrong fails on the read. SIGNER is the case statement of
monumental-archive/signer's sign.yml as `gh api` served it on
2026-12-04, its comment cut to one line.
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, identity, launcher, pinned, signer_surface
from tests.support import shared as support
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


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
ADVICE = [
    "  reconcile security/signing-surface.toml with the signer's case",
    "  statement and the callers' predicate-type lines (#349 S5)",
]
DISAGREE = f"{TASK}: the surface and its callers disagree:"


def requesting(predicate_type: str) -> str:
    """Write a caller whose one job asks the signer for a type.

    Returns:
        The workflow's text.

    """
    return (
        "jobs:\n  sign:\n    uses: o/signer/.github/workflows/sign.yml@v1\n"
        f"    with:\n      predicate-type: {predicate_type}\n"
    )


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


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
        self.write(CALLER, requesting(VEX))
        self.identity(f'signer-workflow = "{WORKFLOW}"\n')
        self.signer = self.bin / "sign.yml"
        self.signer.write_text(SIGNER)
        self.serve(ENDPOINT)
        self.gh_missing = False
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setattr(identity, "ROOT", self.canon)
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
            (self.bin / "gh").unlink()
            self.monkeypatch.setenv("PATH", support.git_only(self.bin))
        status = launcher.ended(lambda: signer_surface.main([]))
        out, err = capfd.readouterr()
        return status, err.splitlines(), out


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
) -> Planted:
    """Plant a canon tree whose surface, signer and caller agree.

    Returns:
        The planted tree.

    """
    return Planted(tmp_path, monkeypatch, track)


def test_agreement_passes(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """The live arm, the row and the caller agree: one line, green."""
    assert planted.run(capfd) == (
        0,
        [],
        f"{TASK}: 1 declared type(s), allowlist and callers agree\n",
    )


def test_a_missing_declaration_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """On the canon, a missing input is red by name, never a skip (#738)."""
    (planted.tree / "security" / "signing-surface.toml").unlink()
    assert planted.run(capfd) == (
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
    status = launcher.ended(lambda: signer_surface.main([]))
    assert (status, capfd.readouterr().err.splitlines()[0]) == (
        1,
        (
            f"{TASK}: on the canon, and the input this leg reads is"
            " missing: security/signing-surface.toml"
        ),
    )


def test_gh_missing_reds(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """No gh, no read: red, never a pass."""
    planted.gh_missing = True
    assert planted.run(capfd) == (
        1,
        [f"{TASK}: gh is not on PATH", f"  {pinned.FIX}"],
        "",
    )


def test_an_unreadable_signer_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A signer gh cannot read is said: no comparison was made."""
    planted.identity('signer-workflow = "o/r/.github/workflows/sign.yml"\n')
    assert planted.run(capfd) == (
        1,
        [f"{TASK}: could not read the signer's sign.yml — no comparison was made"],
        "",
    )


def test_no_signer_in_the_identity_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An identity naming no signer workflow is refused, never defaulted."""
    planted.identity('owner = "o"\n')
    path = planted.canon / "security" / "identity.toml"
    assert planted.run(capfd) == (
        1,
        [
            (
                f"{TASK}: field 'signer-workflow' missing from {path} —"
                " declare it; a task never defaults an identity (#579)"
            )
        ],
        "",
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
    assert (status, err[0], err[4:], out) == (
        1,
        (
            f"{TASK}: on the canon, and the input this leg reads is"
            " missing: security/signing-surface.toml"
        ),
        [
            f"{TASK}: gh is not on PATH",
            f"  {pinned.FIX}",
            (
                f"{TASK}: field 'signer-workflow' missing from {path} —"
                " declare it; a task never defaults an identity (#579)"
            ),
        ],
        "",
    )


def test_an_unread_input_is_a_refusal_in_a_group(planted: Planted) -> None:
    """The group says what its refusals are of; this one holds the one."""
    planted.write("security/signing-surface.toml", "surface = 1\n")
    planted.track(planted.tree)
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r"^surface is not a list$"),
        match=r"^an input cannot be read$",
    ):
        signer_surface.judge()


def test_a_malformed_declaration_does_not_hide_the_signer(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A declaration that is not rows and a signer gh cannot read: both."""
    planted.write("security/signing-surface.toml", "surface = 1\n")
    planted.identity('signer-workflow = "o/r/.github/workflows/sign.yml"\n')
    assert planted.run(capfd) == (
        1,
        [
            f"{TASK}: surface is not a list",
            (f"{TASK}: could not read the signer's sign.yml — no comparison was made"),
        ],
        "",
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "[[surface]\n",
            (
                "security/signing-surface.toml: Expected ']]' at the end of an array"
                " declaration (at line 1, column 10)"
            ),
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
    assert planted.run(capfd) == (1, [f"{TASK}: {message}"], "")


def test_an_undeclared_arm_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An allowlist arm with no declared row is an undeclared capability."""
    planted.signer.write_text(
        SIGNER.replace(f"{VEX})", f"{VEX}) ;;\n              {VSA})")
    )
    assert planted.run(capfd) == (
        1,
        [DISAGREE, f"  allowlist arm has no declared row: {VSA}", *ADVICE],
        "",
    )


def test_a_row_off_the_allowlist_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A declared type the signer refuses: its caller is about to break."""
    planted.signer.write_text(SIGNER.replace(VEX, VSA))
    assert planted.run(capfd) == (
        1,
        [
            DISAGREE,
            f"  allowlist arm has no declared row: {VSA}",
            f"  declared type is not on the signer's allowlist: {VEX}",
            *ADVICE,
        ],
        "",
    )


def test_a_missing_caller_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A row whose caller is not tracked names it and its type."""
    (planted.tree / CALLER).unlink()
    assert planted.run(capfd) == (
        1,
        [
            DISAGREE,
            f"  declared caller does not exist: {CALLER} (for {VEX})",
            *ADVICE,
        ],
        "",
    )


def test_a_dead_capability_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A caller that no longer requests its type is a dead capability."""
    planted.write(CALLER, requesting(VSA))
    assert planted.run(capfd) == (
        1,
        [
            DISAGREE,
            f"  declared caller {CALLER} does not request {VEX} — dead capability",
            *ADVICE,
        ],
        "",
    )


def test_a_predicate_type_in_a_comment_requests_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A type a comment names is not asked for: only a `with` value is."""
    planted.write(CALLER, f"# predicate-type: {VEX}\n{requesting(VSA)}")
    assert planted.run(capfd) == (
        1,
        [
            DISAGREE,
            f"  declared caller {CALLER} does not request {VEX} — dead capability",
            *ADVICE,
        ],
        "",
    )


@pytest.mark.parametrize(
    "caller",
    [
        pytest.param(
            "jobs:\n  sign:\n    uses: o/s@v1\n"
            f'    with: {{"predicate-type": "{VEX}"}}\n',
            id="a job's, in flow style, quoted",
        ),
        pytest.param(
            "jobs:\n  sign:\n    steps:\n      - run: true\n"
            f"      - uses: o/s@v1\n        with:\n          predicate-type: {VEX}\n",
            id="a step's",
        ),
    ],
)
def test_a_with_value_requests_its_type(
    caller: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A job's `with` and a step's each ask, however the YAML spells it."""
    planted.write(CALLER, caller)
    status, err, _out = planted.run(capfd)
    assert (status, err) == (0, [])


def test_an_empty_declaration_reds(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No rows declares nothing, and the live arm is then undeclared."""
    planted.write("security/signing-surface.toml", "# no rows\n")
    assert planted.run(capfd) == (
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
    assert planted.run(capfd) == (
        1,
        [
            DISAGREE,
            f"  declared type is not on the signer's allowlist: {VSA}",
            f"  declared caller {CALLER} does not request {VEX} — dead capability",
            f"  declared caller does not exist: {gone} (for {VSA})",
            *ADVICE,
        ],
        "",
    )


def test_a_signer_in_a_repository_named_github_is_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The workflow path is after the last `/.github/` (the path wart)."""
    canon = "monumental-archive/.github"
    planted.identity(f'signer-workflow = "{canon}/.github/workflows/sign.yml"\n')
    planted.serve(f"repos/{canon}/contents/.github/workflows/sign.yml")
    assert planted.run(capfd) == (
        0,
        [],
        f"{TASK}: 1 declared type(s), allowlist and callers agree\n",
    )


def test_a_stray_argument_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The command takes no argument; argparse refuses one."""
    with pytest.raises(SystemExit) as cm:
        signer_surface.main(["x"])
    assert cm.value.code == support.USAGE
    assert "unrecognized arguments: x" in capfd.readouterr().err


def test_a_tree_with_no_identity_is_skipped(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Off the canon the command skips clean, and reads nothing."""
    (tmp_path / "README.md").write_text("x\n")
    (tmp_path / "security").mkdir()
    (tmp_path / "security/identity.toml").write_text("")
    track(tmp_path)
    subprocess.run(
        ["git", "rm", "-q", "--cached", "security/identity.toml"],
        cwd=tmp_path,
        env=support.environment(),
        check=True,
    )
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: signer_surface.main([]))
    assert (status, *capfd.readouterr()) == (
        0,
        f"{TASK}: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )


@pytest.mark.usefixtures("planted")
def test_a_signer_gh_cannot_read_is_a_refusal() -> None:
    """The read itself: a refusal of no subject, status 1."""
    with pytest.raises(findings.RefusedError) as caught:
        signer_surface.gh_raw("o/r/.github/workflows/sign.yml")
    refused = caught.value
    assert (str(refused), refused.subject, refused.status, refused.detail) == (
        "could not read the signer's sign.yml — no comparison was made",
        "",
        1,
        (),
    )


def test_a_signer_that_is_no_text_is_a_refusal() -> None:
    """What gh read is not UTF-8: said, with the byte (#3667)."""
    with (
        answering(lambda _call: Answer(0, b"  https://a.dev/x) ;;\n\xff")),
        pytest.raises(findings.RefusedError) as caught,
    ):
        signer_surface.gh_raw(WORKFLOW)
    assert str(caught.value) == (
        "could not read the signer's sign.yml: not UTF-8: byte 22 cannot be"
        " decoded — no comparison was made"
    )


def test_an_arm_is_on_an_indented_line_of_its_own() -> None:
    """A blank line is no indent of the line after it (#3667)."""
    assert signer_surface.allowlist("\nhttps://a.dev/x) ;;\n  https://a.dev/y) ;;") == {
        "https://a.dev/y"
    }
