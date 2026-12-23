"""lint:signer-pin holds the signer identity to one statement (#317).

The signer was stated twice: in every `uses:` line that calls sign.yml,
and in security/signer.pin, which the verifier read. The two had no
Renovate manager in common, so a signer bump moved them on separate
branches, each red against the other until a human joined them, and
the gate stuck. #317 deleted the file and made the `uses:` lines the
single statement; the lint now refuses the second copy coming back,
and any workflow that still reads it.

Each row calls belt/signer_pin.py's `main` in this process, standing
in a planted git tree whose workflows it tracks, with the canon's
identity planted as the package's tree: one row per branch, each
message asserted whole (#1911, #2706).
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, identity, launcher, signer_pin
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER = "fedcba9876543210fedcba9876543210fedcba98"
TASK = "lint:signer-pin"
CANON_NAME = "monumental-archive/.github"
SIGNER = "monumental-archive/signer/.github/workflows/sign.yml"
FLOWS = ".github/workflows"


def workflow(extra: str = "") -> str:
    """Render a workflow whose one job calls the signer at SHA.

    Returns:
        The workflow text.

    """
    return f"on: push\njobs:\n  sign:\n    uses: {SIGNER}@{SHA} # main\n" + extra


def literal_message(*found: str) -> list[str]:
    """Build the literal finding's lines.

    Returns:
        Its lines.

    """
    return [
        (
            "lint:signer-pin: hand-written --signer-digest literal — nothing"
            " bumps it, so it drifts from the uses: pin the certificate will"
            " carry (#314):"
        ),
        *(f"  {line}" for line in found),
        f"  derive it instead: uses: {CANON_NAME}/.github/actions/verify-signed",
        "  ($/.github/actions/verify-signed from a canon-owned workflow)",
    ]


class Branches:
    """Each branch of the helper, its whole message asserted."""

    def __init__(self, tree: Path, env: support.Env) -> None:
        """Plant an empty repository: the pin is asked of git (#2013)."""
        self.tree = tree
        self.env = env()
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(["git", *args], cwd=self.tree, env=self.env, check=True)

    def plant(self, name: str, text: str | bytes, *, track: bool = True) -> str:
        """Write one file into the tree, and track it unless told not to.

        Returns:
            Its path from the tree's top.

        """
        path = self.tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        if track:
            self.git("add", "--", name)
        return name


@pytest.fixture
def branches(
    tmp_path_factory: pytest.TempPathFactory,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Branches:
    """Give a row a tree to stand in and a canon tree declaring the signer.

    Returns:
        The row's Branches.

    """
    as_task(TASK)
    canon = tmp_path_factory.mktemp("canon")
    (canon / "security").mkdir()
    (canon / "security" / "identity.toml").write_text(
        'owner = "monumental-archive"\nrepo = ".github"\n'
        f'signer-workflow = "{SIGNER}"\n'
    )
    monkeypatch.setattr(identity, "ROOT", canon)
    tree = tmp_path_factory.mktemp("tree")
    monkeypatch.chdir(tree)
    return Branches(tree, env)


def test_no_workflow_is_skipped_by_name(
    branches: Branches, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked workflow, an untracked one beside: the task's skip, 0 (#2706)."""
    branches.plant("README", "x\n")
    branches.plant(f"{FLOWS}/sign.yml", workflow(), track=False)
    assert signer_pin.main([]) == 0
    assert capfd.readouterr() == ("lint:signer-pin: no workflows, skipped\n", "")


def test_agreeing_references_pass(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every reference at one digest, across files: ok, the digest named."""
    branches.plant(f"{FLOWS}/a.yml", workflow())
    branches.plant(f"{FLOWS}/b.yaml", workflow(f"  x:\n    uses: {SIGNER}@{SHA}\n"))
    status = signer_pin.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    want = [f"lint:signer-pin: all signer references agree on {SHA}"]
    assert want == out.splitlines()
    assert not err


def test_no_reference_is_skipped_by_name(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
) -> None:
    """No signer reference, and its dots are literal: skipped."""
    near = SIGNER.replace(".github", "xgithub", 1)
    branches.plant(f"{FLOWS}/a.yml", f"x: {near}@{SHA}\n")
    said = flushed()
    status = signer_pin.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert not out
    assert (
        said.at
        == [said.getvalue()]
        == ["lint:signer-pin: no signer references, skipped\n"]
    )


def test_two_digests_are_red(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two digests, even on one line: each named once, sorted."""
    line = f"x: {SIGNER}@{SHA} {SIGNER}@{OTHER} {SIGNER}@{SHA}\n"
    branches.plant(f"{FLOWS}/a.yml", line)
    status = signer_pin.main([])
    _out, err = capfd.readouterr()
    assert status == 1
    want = [
        (
            "lint:signer-pin: sign.yml pinned at more than one digest — a tree"
            " states the trusted signer once:"
        ),
        f"  {SIGNER}@{SHA}",
        f"  {SIGNER}@{OTHER}",
        (
            "  a partial bump left the tree disagreeing with itself; move every"
            " uses: line together"
        ),
    ]
    assert want == err.splitlines()


def test_a_literal_in_one_file_is_red_without_its_name(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One file searched: grep -n's `line:text`, no file name."""
    branches.plant(f"{FLOWS}/a.yml", f"a\n  run: v --signer-digest  {SHA}")
    status = signer_pin.main([])
    _out, err = capfd.readouterr()
    assert status == 1
    found = f"2:  run: v --signer-digest  {SHA}"
    assert literal_message(found) == err.splitlines()


def test_literals_in_two_files_are_red_with_their_names(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two files searched: `file:line:text`."""
    branches.plant(f"{FLOWS}/a.yml", workflow())
    two = branches.plant(f"{FLOWS}/b.yml", f"x: --signer-digest\t{OTHER}\n")
    status = signer_pin.main([])
    _out, err = capfd.readouterr()
    assert status == 1
    found = f"{two}:1:x: --signer-digest\t{OTHER}"
    assert literal_message(found) == err.splitlines()


def pin_file_message() -> list[str]:
    """Build the pin file finding's lines.

    Returns:
        Its lines.

    """
    return [
        (
            "lint:signer-pin: security/signer.pin exists — the second copy of"
            " the signer identity was deleted (#316 finding 2)"
        ),
        (
            "  the uses: lines are the single statement of the trusted signer;"
            " verifiers derive from them"
        ),
        (
            "  (a standalone pin file has no Renovate manager the first-party"
            " group can match, so it"
        ),
        (
            "  bumps on a separate branch that can never pass this lint — the"
            " two-branch split)"
        ),
    ]


def test_the_pin_file_is_red(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The pin file back, agreeing or not: red, the split explained."""
    branches.plant(f"{FLOWS}/a.yml", workflow())
    branches.plant(signer_pin.PIN_FILE, f"{SHA}\n")
    status = signer_pin.main([])
    _out, err = capfd.readouterr()
    assert status == 1
    assert pin_file_message() == err.splitlines()


def test_the_pin_file_is_asked_of_the_tree_not_the_environment(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A GIT_DIR set elsewhere, as a hook sets one, does not hide the pin."""
    branches.plant(f"{FLOWS}/a.yml", workflow())
    branches.plant(signer_pin.PIN_FILE, f"{SHA}\n")
    monkeypatch.setenv("GIT_DIR", str(branches.tree / "nowhere"))
    status = signer_pin.main([])
    _out, err = capfd.readouterr()
    assert status == 1
    assert pin_file_message() == err.splitlines()


def test_an_untracked_pin_file_is_no_second_copy(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """On disk and untracked, the pin states nothing: green (#2013)."""
    branches.plant(f"{FLOWS}/a.yml", workflow())
    branches.plant(signer_pin.PIN_FILE, f"{SHA}\n", track=False)
    status = signer_pin.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    want = [f"lint:signer-pin: all signer references agree on {SHA}"]
    assert want == out.splitlines()


def test_readers_are_red_and_named(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Readers on non-comment lines named, one a line; a comment is not a reader."""
    reader = workflow("      - run: cat security/signer.pin\n")
    one = branches.plant(f"{FLOWS}/a.yml", reader)
    branches.plant(f"{FLOWS}/b.yml", workflow("# security/signer.pin is gone\n"))
    two = branches.plant(f"{FLOWS}/c.yml", "x: security/signer.pin\n")
    status = signer_pin.main([])
    _out, err = capfd.readouterr()
    assert status == 1
    want = [
        (
            "lint:signer-pin: workflows read security/signer.pin (on a"
            " non-comment line) but the file is deleted (#316 finding 2) —"
            " derive from the sign.yml uses: pin instead:"
        ),
        f"  {one}",
        f"  {two}",
    ]
    assert want == err.splitlines()


def test_not_utf8_is_the_one_refusal(branches: Branches) -> None:
    """A workflow that is not UTF-8: refused, the file its subject, 2 (#2706)."""
    rel = branches.plant(f"{FLOWS}/bad.yml", b"on: \xff\n")
    with pytest.RaisesGroup(
        pytest.RaisesExc(
            findings.RefusedError,
            match="^not UTF-8: byte 4 cannot be decoded$",
            check=lambda refused: (refused.subject, refused.status) == (rel, 2),
        ),
        match=r"^workflows that cannot be read$",
    ):
        signer_pin.main([])


def test_not_utf8_is_the_launchers_finding(
    branches: Branches, capfd: pytest.CaptureFixture[str]
) -> None:
    """Ended as the launcher ends it: refused by name, exit 2."""
    rel = branches.plant(f"{FLOWS}/bad.yml", b"on: \xff\n")
    assert launcher.ended(lambda: signer_pin.main([])) == 2
    err = capfd.readouterr().err
    assert err == f"lint:signer-pin: {rel}: not UTF-8: byte 4 cannot be decoded\n"


def test_a_workflow_gone_from_the_disk_is_refused(
    branches: Branches, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked workflow gone from the tree is refused by name, exit 2."""
    rel = branches.plant(f"{FLOWS}/gone.yml", workflow())
    (branches.tree / rel).unlink()
    assert launcher.ended(lambda: signer_pin.main([])) == 2
    assert capfd.readouterr().err == (
        f"lint:signer-pin: {rel}: [Errno 2] No such file or directory: '{rel}'\n"
    )


def test_every_finding_is_said_in_one_red_run(
    branches: Branches,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A literal, the pin file, a reader and two digests: all four said (#2500)."""
    one = branches.plant(f"{FLOWS}/a.yml", f"x: {SIGNER}@{SHA} --signer-digest {SHA}\n")
    two = branches.plant(f"{FLOWS}/b.yml", f"x: {SIGNER}@{OTHER} security/signer.pin\n")
    branches.plant(signer_pin.PIN_FILE, f"{SHA}\n")
    status = signer_pin.main([])
    _out, err = capfd.readouterr()
    assert status == 1
    want = [
        *literal_message(f"{one}:1:x: {SIGNER}@{SHA} --signer-digest {SHA}"),
        *pin_file_message(),
        (
            "lint:signer-pin: workflows read security/signer.pin (on a"
            " non-comment line) but the file is deleted (#316 finding 2) —"
            " derive from the sign.yml uses: pin instead:"
        ),
        f"  {two}",
        (
            "lint:signer-pin: sign.yml pinned at more than one digest — a tree"
            " states the trusted signer once:"
        ),
        f"  {SIGNER}@{SHA}",
        f"  {SIGNER}@{OTHER}",
        (
            "  a partial bump left the tree disagreeing with itself; move every"
            " uses: line together"
        ),
    ]
    assert want == err.splitlines()


def test_every_unreadable_workflow_is_named(
    branches: Branches, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two workflows that are not UTF-8: both named, exit 2 once (#2500)."""
    one = branches.plant(f"{FLOWS}/a.yml", b"on: \xff\n")
    two = branches.plant(f"{FLOWS}/b.yml", b"on: \xfe\n")
    assert launcher.ended(lambda: signer_pin.main([])) == 2
    assert capfd.readouterr().err.splitlines() == [
        f"lint:signer-pin: {one}: not UTF-8: byte 4 cannot be decoded",
        f"lint:signer-pin: {two}: not UTF-8: byte 4 cannot be decoded",
    ]


def test_no_signer_declared_is_the_launchers_finding(
    branches: Branches, capfd: pytest.CaptureFixture[str]
) -> None:
    """The signer is the identity's, never a default: its refusal, exit 1 (#579)."""
    branches.plant(f"{FLOWS}/sign.yml", workflow())
    declaration = identity.declaration()
    declaration.write_text('owner = "monumental-archive"\nrepo = ".github"\n')
    assert launcher.ended(lambda: signer_pin.main([])) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: field 'signer-workflow' missing from {declaration} — declare"
            " it; a task never defaults an identity (#579)\n"
        ),
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command reads its own workflows: one named is argparse's exit 2."""
    with pytest.raises(SystemExit) as ended:
        signer_pin.main(["a.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (support.USAGE, "")
    assert err.splitlines() == [
        "usage: belt signer-pin [-h]",
        "belt signer-pin: error: unrecognized arguments: a.yml",
    ]


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        pytest.param("a\nb\n", ["a", "b"], id="ended"),
        pytest.param("a\nb", ["a", "b"], id="unended"),
        pytest.param("a\n\n", ["a", ""], id="blank-last"),
        pytest.param("", [], id="empty"),
        pytest.param("a\rb\n", ["a\rb"], id="carriage-return"),
    ],
)
def test_a_file_is_split_into_greps_lines(text: str, lines: list[str]) -> None:
    """On newline alone, with no empty line after the last."""
    assert signer_pin.lines_of(text) == lines


def test_usage_names_every_argument(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        signer_pin.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (HELP, "")


HELP = (
    "usage: belt signer-pin [-h]\n"
    "\n"
    "Check the signer references in every tracked workflow\n"
    "\n"
    "options:\n"
    "  -h, --help  show this help message and exit\n"
)
