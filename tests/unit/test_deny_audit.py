"""audit:deny's command, belt/deny_audit.py (#1926, #2009).

Run in this process in a planted git tree, ended as the launcher ends
it, over stub `cargo`, `cargo-deny` and `stele` (the form
test_semver_audit.py uses). The stubs log their arguments; cargo
hands `cargo deny` to cargo-deny; cargo-deny writes its JSON to
stderr and exits 1, as the real one does for a finding;
stele prints the row's report and exits the row's status. The real
belt/stele_findings.py reads it. So a row asserts that cargo-deny's
status is not the verdict and stele's is. The canon's decisions are
the belt's own tree's security/vex/, planted by setting the module's
ROOT.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from belt import deny_audit, findings, launcher, stele_findings
from belt.deny_lint import NO_CARGO
from belt.skipped import Skip
from tests.support import shared as support

BASH = support.tool("bash")
TASK = "audit:deny"

# What the audit body reaches for besides the stubs, linked into a PATH
# of its own so a row cannot reach a real cargo or stele; cp is the
# stele stub's, keeping the scan the task deletes.
TOOLS = ("bash", "git", "mktemp", "rm", "cp")


# locate-project answers that the one manifest is its own root, unlogged:
# the rows are about the scan, and #2009's rows (test_deny_lint.py) about
# the roots.
CARGO_STUB = """#!{bash}
[[ $1 != locate-project ]] || {
  echo "${PWD}/Cargo.toml"
  exit 0
}
printf 'cargo %s\\n' "$*" >> "${PLANT_LOG}"
case "$1" in
  fetch) ;;
  deny) exec cargo-deny "$@" ;;
  *) exit 99 ;;
esac
"""
# cargo-deny 0.20.2's JSON goes to stderr and stdout is empty (probed on
# #1926); it exits 1 for a finding. The line is a stand-in: the stele
# stub does not read it, and the row asserts stele was handed its path.
DENY_STUB = """#!{bash}
printf 'cargo-deny %s\\n' "$*" >> "${PLANT_LOG}"
printf '%s\\n' '{"type":"diagnostic"}' >&2
exit 1
"""
STELE_STUB = """#!{bash}
printf 'stele %s\\n' "$*" >> "${PLANT_LOG}"
for ((i = 1; i <= $#; i++)); do
  [[ ${!i} != --scan ]] || {
    next=$((i + 1))
    cp "${!next}" "${PLANT_LOG}.scan"
  }
done
printf '%s' "${PLANT_REPORT}"
exit "${PLANT_STELE_RC}"
"""


def report(verdict: str, found: list[dict[str, str]]) -> str:
    """Spell stele's report for the stub to print.

    Returns:
        One JSON document of the schema stele_findings.py reads.

    """
    return json.dumps({
        "schema": stele_findings.SCHEMA,
        "target": "assert advisories",
        "subject": "Cargo.lock",
        "verdict": verdict,
        "findings": found,
    })


UNDECIDED = {
    "subject": "chrono@0.4.45",
    "assertion": "decided",
    "detail": "RUSTSEC-2026-0543 is undecided",
}


class AuditDeny:
    """stele's status is the verdict; cargo-deny's is not read."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Plant a checkout, a canon with security/vex/, the stubs and tools."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.make_env = env
        self.tmp = tmp_path
        self.root = self.tmp / "tree"
        self.root.mkdir()
        # The belt's own tree, as the command reads it: an empty
        # security/vex/ of the row's own.
        self.canon = self.tmp / "canon"
        (self.canon / "security" / "vex").mkdir(parents=True)
        monkeypatch.setattr(deny_audit, "ROOT", self.canon)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, body in {
            "cargo": CARGO_STUB,
            "cargo-deny": DENY_STUB,
            "stele": STELE_STUB,
        }.items():
            stub = self.bin / name
            stub.write_text(body.replace("{bash}", BASH))
            stub.chmod(0o755)
        for tool in TOOLS:
            (self.bin / tool).symlink_to(support.tool(tool))
        self.log = self.tmp / "calls.log"
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted checkout."""
        subprocess.run(["git", *args], cwd=self.root, env=self.make_env(), check=True)

    def plant(self) -> None:
        """Track a Cargo.toml, a Cargo.lock and a deny.toml."""
        for name in ("Cargo.toml", "Cargo.lock", "deny.toml"):
            (self.root / name).write_text("# planted\n")
        self.git("add", "Cargo.toml", "Cargo.lock", "deny.toml")

    def in_process(self, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        """Run belt deny-audit, in this process, in the tree.

        Returns:
            Its status and both streams.

        """
        self.monkeypatch.chdir(self.root)
        for name in list(os.environ):
            self.monkeypatch.delenv(name)
        for name, value in env.items():
            self.monkeypatch.setenv(name, value)
        self.capfd.readouterr()
        status = launcher.ended(lambda: deny_audit.main([]))
        out, err = self.capfd.readouterr()
        return subprocess.CompletedProcess([], status, out, err)

    def audit(
        self,
        *,
        rc: int = 0,
        verdict: str = "PASS",
        found: list[dict[str, str]] | None = None,
        **overrides: str,
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """Run the task body with stele answering `verdict` and exiting `rc`.

        `overrides` are set in the environment last.

        Returns:
            The finished process and the stubs' logged calls.

        """
        env = self.make_env(
            PATH=str(self.bin),
            PLANT_LOG=str(self.log),
            PLANT_REPORT=report(verdict, found or []),
            PLANT_STELE_RC=str(rc),
            ORG_PYTHON=sys.executable,
            ORG_PYTHON_UNSET="unset",
            ORG_FINDINGS="",
            MISE_TASK_NAME=TASK,
            **overrides,
        )
        done = self.in_process(env)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        return done, calls


@pytest.fixture
def audit_deny(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> AuditDeny:
    """Give each row its own AuditDeny.

    Returns:
        The row's AuditDeny.

    """
    return AuditDeny(
        tmp_path,
        env=env,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )


def stele_call(calls: list[str]) -> str:
    """Find the one stele call.

    Returns:
        Its arguments.

    """
    stele = [c.removeprefix("stele ") for c in calls if c.startswith("stele ")]
    assert len(stele) == 1, calls
    return stele[0]


def test_a_decided_finding_is_green_though_cargo_deny_exits_1(
    audit_deny: AuditDeny,
) -> None:
    """cargo-deny exits 1, stele exits 0: the task is green."""
    audit_deny.plant()
    done, calls = audit_deny.audit()
    assert done.returncode == 0, done.stderr
    assert done.stdout == f"{TASK}: stele: PASS\n"
    scan = "--format json check advisories"
    where = "--manifest-path Cargo.toml --config deny.toml"
    want = [
        "cargo fetch --locked --quiet --manifest-path Cargo.toml",
        f"cargo-deny deny {where} {scan}",
    ]
    assert calls[:2] == want


def test_an_undecided_finding_is_red(audit_deny: AuditDeny) -> None:
    """A stele exit of 1: the task is red, the finding named."""
    audit_deny.plant()
    done, _ = audit_deny.audit(rc=1, verdict="FAIL", found=[UNDECIDED])
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stdout == f"{TASK}: stele: FAIL\n"
    assert (
        f"{TASK}: chrono@0.4.45: decided: RUSTSEC-2026-0543 is undecided\n"
        in done.stderr
    )


def test_stele_is_handed_the_scan_the_vex_and_the_lock(audit_deny: AuditDeny) -> None:
    """The call names cargo-deny, the scan, the canon's security/vex, Cargo.lock."""
    audit_deny.plant()
    done, calls = audit_deny.audit()
    assert done.returncode == 0, done.stderr
    args = stele_call(calls).split(" ")
    head = ["assert", "advisories", "--json"]
    assert args[:3] == head
    assert args[args.index("--scanner") + 1] == "cargo-deny"
    assert args[args.index("--vex") + 1] == str(audit_deny.canon / "security" / "vex")
    assert args[args.index("--subject") + 1] == "Cargo.lock"
    scan = args[args.index("--scan") + 1]
    assert not Path(scan).exists(), "the scan outlived the task"
    assert Path(f"{audit_deny.log}.scan").read_text() == '{"type":"diagnostic"}\n'


def test_no_vex_directory_is_stele_s_refusal(audit_deny: AuditDeny) -> None:
    """The belt's tree without security/vex: stele is handed it and refuses.

    The directory is the canon's own, so the command does not look for
    it; a tree without one is stele's to refuse, in stele's words.
    """
    audit_deny.plant()
    vex = audit_deny.canon / "security" / "vex"
    vex.rmdir()
    refusal = {
        "subject": "Cargo.lock",
        "assertion": "advisories",
        "detail": f"cannot read decisions: {vex}",
    }
    done, calls = audit_deny.audit(rc=4, verdict="CANNOT_JUDGE", found=[refusal])
    assert done.returncode == 1
    args = stele_call(calls).split(" ")
    assert args[args.index("--vex") + 1] == str(vex)
    assert done.stdout == f"{TASK}: stele: CANNOT_JUDGE\n"
    assert done.stderr == (
        f"{TASK}: Cargo.lock: advisories: cannot read decisions: {vex}\n"
    )


def test_every_missing_input_is_said(audit_deny: AuditDeny) -> None:
    """No cargo and no stele: both are said, then red once."""
    audit_deny.plant()
    (audit_deny.bin / "cargo").unlink()
    (audit_deny.bin / "stele").unlink()
    done, calls = audit_deny.audit()
    assert (done.returncode, done.stderr) == (
        1,
        f"{TASK}: {NO_CARGO}\n{TASK}: stele missing from the belt\n",
    )
    assert len(calls) == 0, calls


def test_every_missing_input_raises_one_refusal_each(
    audit_deny: AuditDeny,
) -> None:
    """No cargo, no stele: a group of two refusals, in that order, status 1 each."""
    audit_deny.plant()
    (audit_deny.bin / "cargo").unlink()
    (audit_deny.bin / "stele").unlink()
    audit_deny.monkeypatch.chdir(audit_deny.root)
    audit_deny.monkeypatch.setenv("PATH", str(audit_deny.bin))
    with pytest.RaisesGroup(
        findings.RefusedError,
        findings.RefusedError,
        match=r"^audit:deny cannot scan$",
    ) as group:
        deny_audit.main([])
    assert [
        (type(each), str(each), each.subject, each.status)
        for each in group.value.exceptions
        if isinstance(each, findings.RefusedError)
    ] == [
        (findings.RefusedError, NO_CARGO, "", 1),
        (findings.RefusedError, "stele missing from the belt", "", 1),
    ]
    assert len(group.value.exceptions) == 2


def test_a_root_with_no_policy_raises_the_refusal_on_its_directory(
    audit_deny: AuditDeny, tmp_path: Path
) -> None:
    """audit_root on a root whose deny.toml is not tracked: refused, on `fuzz`."""
    audit_deny.plant()
    audit_deny.monkeypatch.chdir(audit_deny.root)
    with pytest.raises(findings.RefusedError) as refused:
        deny_audit.audit_root("fuzz/Cargo.toml", tmp_path, tmp_path / "scan.json")
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "Cargo.lock present but no deny.toml — copy scaffold/deny.toml from the canon",
        "fuzz",
        1,
    )


def test_audit_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """audit:deny's command: its prog and its description (#1872)."""
    with pytest.raises(SystemExit) as ended:
        deny_audit.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said == (
        "usage: belt deny-audit [-h]"
        " Judge each Rust workspace's advisories against the canon's VEX"
        " options: -h, --help show this help message and exit"
    )


def test_stele_alone_missing_is_red_before_any_scan(audit_deny: AuditDeny) -> None:
    """No stele, every other input present: said, red, nothing run."""
    audit_deny.plant()
    (audit_deny.bin / "stele").unlink()
    done, calls = audit_deny.audit()
    assert (done.returncode, done.stderr) == (
        1,
        f"{TASK}: stele missing from the belt\n",
    )
    assert len(calls) == 0, calls


def test_the_variable_is_not_read(audit_deny: AuditDeny, tmp_path: Path) -> None:
    """Both belt variables name an empty directory: the planted tree answers.

    The decisions are the package's own tree's, never a tree the
    environment names (#2638, section F).
    """
    audit_deny.plant()
    empty = tmp_path / "empty"
    empty.mkdir()
    done, calls = audit_deny.audit(
        ORG_BELT_DIR=str(empty),
        ORG_CANON_DIR=str(empty),
    )
    assert done.returncode == 0, done.stderr
    args = stele_call(calls).split(" ")
    assert args[args.index("--vex") + 1] == str(audit_deny.canon / "security" / "vex")


def test_the_tracked_locks_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): what the command works on, or its skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert deny_audit.locks() == Skip("no Cargo.lock tracked")
    planted = tmp_path / "Cargo.lock"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("")
    track(tmp_path)
    assert deny_audit.locks() == ["Cargo.lock"]
