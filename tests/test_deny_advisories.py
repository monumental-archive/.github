"""A Rust advisory decision is written once (#1926).

Two halves, one table each.

`belt/deny_advisories.py`'s `refused`, which `lint:deny`
(belt/deny_lint.py) calls in the gate over a tracked deny.toml: an
`[advisories] ignore` entry that names an advisory, a bare string or a
table with `id`, is red, named, with the remedy; an entry keyed by
`crate` (a yanked version) is green, and so are an empty array and no
`[advisories]` table. Each red row asserts the exact message.
`test_a_bare_id_is_red_by_name` fails before #1926, when there was no
such rule.

`audit:deny`'s command, belt/deny_audit.py, run in this process in a
planted git tree (the no-lock row runs the task's own file, whose
guard it is), over stub `cargo`, `cargo-deny` and `stele` (the form
test_semver_audit.py uses). The stubs log their arguments; cargo hands
`cargo deny` to cargo-deny; cargo-deny writes its JSON to
stderr and exits 1, as the real one does for a finding; stele prints the
row's report and exits the row's status. The real belt/stele_findings.py
reads it. So a row asserts that cargo-deny's status is not the verdict
and stele's is.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, deny_audit, rust_workspaces, stele_findings
from belt import deny_advisories as da
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

BELT = support.MISE
BASH = support.tool("bash")
GIT = support.tool("git")
TASK = "audit:deny"
ADVISORY = "RUSTSEC-2021-0127"

# What the audit body reaches for besides the stubs, linked into a PATH
# of its own so a row cannot reach a real cargo or stele; cp is the
# stele stub's, keeping the scan the task deletes.
TOOLS = ("bash", "git", "mktemp", "rm", "cp")


def refused(*advisories: str) -> str:
    """Spell the helper's exact stderr for `advisories`, in order.

    Returns:
        The text.

    """
    return "".join(
        f"lint:deny: {advisory}: an advisory ignore in deny.toml\n"
        "  delete the entry: the decision is the canon's security/vex/ file\n"
        "  for that advisory and package version, which audit:deny reads\n"
        for advisory in advisories
    )


@fixture
def deny(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env: support.Env
) -> Callable[[str | None], None]:
    """Write a row's deny.toml and step into its tree, as lint:deny runs.

    Returns:
        A function that writes `text` (None writes an empty file).

    """

    def write(text: str | None) -> None:
        (tmp_path / "deny.toml").write_text(text or "")
        environ = env(MISE_TASK_NAME="lint:deny", ORG_FINDINGS="")
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(tmp_path)

    return write


# An advisory ignore is red by name; a crate ignore and none are green.
def assert_red(
    text: str,
    *advisories: str,
    capfd: pytest.CaptureFixture[str],
    deny: Callable[[str | None], None],
) -> None:
    """Assert exit 1 with exactly the message naming `advisories`."""
    deny(text)
    status = da.refused("deny.toml")
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == refused(*advisories)
    assert not out


def assert_green(
    text: str, *, capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """Assert exit 0 with nothing said."""
    deny(text)
    status = da.refused("deny.toml")
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out, err) == ("", "")


def test_a_bare_id_is_red_by_name(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """`ignore = ["RUSTSEC-…"]`, edtf's and release-lab's shape."""
    assert_red(
        f'[advisories]\nignore = ["{ADVISORY}"]\n', ADVISORY, capfd=capfd, deny=deny
    )


def test_a_table_with_an_id_is_red(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """The scaffold's old commented shape, written out."""
    assert_red(
        f'[advisories]\nignore = [{{ id = "{ADVISORY}", reason = "x" }}]\n',
        ADVISORY,
        capfd=capfd,
        deny=deny,
    )


def test_every_advisory_is_named(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """Two entries, both named, in the file's order; a crate between."""
    assert_red(
        "[advisories]\nignore = [\n"
        '  "RUSTSEC-2026-0543",\n'
        '  { crate = "a@1.0.0", reason = "x" },\n'
        '  { id = "RUSTSEC-2026-0542", reason = "x" },\n'
        "]\n",
        "RUSTSEC-2026-0543",
        "RUSTSEC-2026-0542",
        capfd=capfd,
        deny=deny,
    )


def test_a_crate_entry_is_green(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """A yanked version names no advisory, so no decision could stand for it."""
    assert_green(
        '[advisories]\nignore = [{ crate = "a@1.0.0", reason = "x" }]\n',
        capfd=capfd,
        deny=deny,
    )


def test_an_empty_array_is_green(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """`ignore = []` keeps nothing."""
    assert_green("[advisories]\nignore = []\n", capfd=capfd, deny=deny)


def test_no_advisories_table_is_green(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """A deny.toml with no `[advisories]` keeps nothing."""
    assert_green('[bans]\nwildcards = "deny"\n', capfd=capfd, deny=deny)


def test_the_scaffold_is_green(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """The stub every repository copies passes the rule it is held to."""
    assert_green(
        (BELT.parent / "scaffold" / "deny.toml").read_text(),
        capfd=capfd,
        deny=deny,
    )


def test_an_ignore_that_is_not_an_array_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """A shape cargo-deny would refuse is never read as no ignore."""
    deny('[advisories]\nignore = "x"\n')
    status = da.refused("deny.toml")
    err = capfd.readouterr().err
    assert status == 1
    assert err == "lint:deny: deny.toml: advisories.ignore is not a list\n"


def test_an_advisories_that_is_not_a_table_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """`advisories = "x"` is named as the key it is (#1872)."""
    deny('advisories = "x"\n')
    status = da.refused("deny.toml")
    assert (status, capfd.readouterr()) == (
        1,
        ("", "lint:deny: deny.toml: advisories is not an object\n"),
    )


def test_a_file_not_utf8_is_refused_by_name(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    deny: Callable[[str | None], None],
) -> None:
    """Bytes that are not UTF-8 are decoded's refusal, never a traceback.

    Fails before #1872, when the file was read as text and the decode
    error escaped the reader.
    """
    deny(None)
    (tmp_path / "deny.toml").write_bytes(b"[advisories]\nignore = ['\xff']\n")
    status = da.refused("deny.toml")
    assert (status, capfd.readouterr()) == (
        1,
        ("", "lint:deny: deny.toml: not UTF-8: byte 24 cannot be decoded\n"),
    )


def test_each_finding_is_recorded(
    capfd: pytest.CaptureFixture[str], env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ORG_FINDINGS set: one record per advisory, through findings.py."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "deny.toml"
        text = f'[advisories]\nignore = ["{ADVISORY}"]\n'
        path.write_text(text)
        records = Path(tmp) / "findings.jsonl"
        environ = env(MISE_TASK_NAME="lint:deny", ORG_FINDINGS=str(records))
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(tmp)
        status = da.refused("deny.toml")
        _out, _err = capfd.readouterr()
        lines = records.read_text().splitlines()
    assert status == 1
    detail = [line.strip() for line in refused(ADVISORY).splitlines()[1:]]
    want: list[object] = [
        {
            "v": 1,
            "task": "lint:deny",
            "subject": ADVISORY,
            "message": "an advisory ignore in deny.toml",
            "detail": detail,
        }
    ]
    got = [decoded.load_json(line) for line in lines]
    assert got == want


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
    doc: dict[str, object] = {
        "schema": 9,
        "target": "assert advisories",
        "subject": "Cargo.lock",
        "verdict": verdict,
        "findings": found,
    }
    return json.dumps(doc)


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
        canon: support.Canon,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Plant a checkout, a canon with security/vex/, the stubs and tools."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.plant_canon = canon
        self.make_env = env
        self.tmp = tmp_path
        self.root = self.tmp / "tree"
        self.root.mkdir()
        # The canon the task reads: the belt package the launcher runs,
        # and an empty security/vex/ of the row's own.
        self.canon = self.plant_canon(self.tmp / "canon")
        (self.canon / "security" / "vex").mkdir(parents=True)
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
        subprocess.run([GIT, *args], cwd=self.root, env=self.make_env(), check=True)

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
        self.monkeypatch.setattr(rust_workspaces, "CARGO", str(self.bin / "cargo"))
        self.monkeypatch.setattr(stele_findings, "STELE", str(self.bin / "stele"))
        self.capfd.readouterr()
        status = deny_audit.main([])
        out, err = self.capfd.readouterr()
        return subprocess.CompletedProcess([], status, out, err)

    def audit(
        self,
        *,
        rc: int = 0,
        verdict: str = "PASS",
        found: list[dict[str, str]] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """Run the task body with stele answering `verdict` and exiting `rc`.

        Returns:
            The finished process and the stubs' logged calls.

        """
        env = self.make_env(
            PATH=str(self.bin),
            PLANT_LOG=str(self.log),
            PLANT_REPORT=report(verdict, found or []),
            PLANT_STELE_RC=str(rc),
            ORG_BELT_DIR=str(BELT),
            ORG_CANON_DIR=str(self.canon),
            ORG_PYTHON=sys.executable,
            ORG_PYTHON_UNSET="unset",
            ORG_FINDINGS="",
            MISE_TASK_NAME=TASK,
        )
        done = self.in_process(env)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        return done, calls


@fixture
def audit_deny(
    tmp_path: Path,
    canon: support.Canon,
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
        canon=canon,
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


def test_no_lock_prints_the_skip_line(
    tmp_path: Path, env: support.Env, task_run: support.TaskRunner
) -> None:
    """No tracked Cargo.lock: the task's own guard skips, and nothing runs.

    The locks are the belt's selection (`belt selections cargo-locks`,
    #2295), so the belt starts; the audit it guards never does.
    """
    subprocess.run([GIT, "init", "-q", str(tmp_path)], check=True, env=env())
    as_mise = task_run(TASK)
    overrides = {"ORG_BELT_DIR": str(BELT), "ORG_PYTHON": str(support.tool("python3"))}
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=env() | overrides | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout) == (
        0,
        f"{TASK}: no Cargo.lock tracked, skipped\n",
    )


def test_no_vex_directory_is_red_by_name(audit_deny: AuditDeny) -> None:
    """The canon's decisions did not arrive: red before any scan."""
    audit_deny.plant()
    (audit_deny.canon / "security" / "vex").rmdir()
    done, calls = audit_deny.audit()
    assert done.returncode == 1
    vex = audit_deny.canon / "security" / "vex"
    assert done.stderr == (
        f"{TASK}: {vex} is not a directory,"
        " so the org's triage decisions cannot be read\n"
        "  the org belt did not arrive: CI sets MISE_GLOBAL_CONFIG_FILE,"
        " locally run: lefthook run post-checkout\n"
    )
    assert len(calls) == 0, calls


def test_every_missing_input_is_said(audit_deny: AuditDeny) -> None:
    """No stele and no security/vex/: both are said, then red once."""
    audit_deny.plant()
    (audit_deny.bin / "stele").unlink()
    vex = audit_deny.canon / "security" / "vex"
    vex.rmdir()
    done, calls = audit_deny.audit()
    assert done.returncode == 1
    assert f"{TASK}: stele missing from the belt\n" in done.stderr
    assert f"{TASK}: {vex} is not a directory," in done.stderr
    assert len(calls) == 0, calls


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
