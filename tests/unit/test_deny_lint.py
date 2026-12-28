"""lint:deny and audit:deny run once per workspace (#2009).

Both checked the root lockfile only, so a second lockfile in the tree (a
cargo-fuzz crate's `fuzz/Cargo.lock`, before #2930) met no licence, ban,
source or advisory policy. Each now takes the tree's roots from
belt/rust_workspaces.py (#2004) and runs once per root, against the
`deny.toml` beside that root's manifest, past a red root.

Each row runs the command the task starts (belt/deny_lint.py or
belt/deny_audit.py) in this process, ended as the launcher ends it,
in a planted git tree with two
roots: `Cargo.toml`, and `fuzz/Cargo.toml` as its own workspace, each
with its lock and its deny.toml. cargo, cargo-deny and stele are stubs
that log their arguments: cargo answers `locate-project` by path; the
command starts cargo-deny as `cargo deny` does; cargo-deny refuses the
root PLANT_DENY_FAILS names and otherwise passes (its advisories scan
writes JSON to stderr and exits 1, as the real one does for a finding);
stele prints a PASS report. The real rust_workspaces.py,
deny_advisories.py, deny_skips.py and stele_findings.py run. Each
refusing row asserts its message (#650).
"""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import deny_audit, deny_lint, findings, launcher
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

BASH = support.tool("bash")
ADVISORY = "RUSTSEC-2021-0127"

# What the bodies reach for besides the stubs, linked into a PATH of
# their own so a row cannot reach a real cargo or stele.
TOOLS = ("bash", "git", "mktemp", "rm")

POLICY = '[bans]\nwildcards = "deny"\n'
# The two roots: each manifest, lock and policy, tracked.
TREE = {
    "Cargo.toml": "[workspace]\n",
    "Cargo.lock": "# planted\n",
    "deny.toml": POLICY,
    "fuzz/Cargo.toml": "[package]\nname = 'a-fuzz'\n\n[workspace]\n",
    "fuzz/Cargo.lock": "# planted\n",
    "fuzz/deny.toml": POLICY,
}
ROOTS = ("Cargo.toml", "fuzz/Cargo.toml")

CARGO_STUB = """#!{bash}
case "$1" in
  locate-project)
    [[ $4 != "${PLANT_LOCATE_FAILS:-}" ]] || {
      echo "error: planted: failed to locate $4" >&2
      exit 101
    }
    case "$4" in
      fuzz/*) echo "${PWD}/fuzz/Cargo.toml" ;;
      *) echo "${PWD}/Cargo.toml" ;;
    esac
    exit 0
    ;;
esac
printf 'cargo %s\\n' "$*" >> "${PLANT_LOG}"
case "$1" in
  fetch) [[ ${!#} != "${PLANT_FETCH_FAILS:-}" ]] || exit 101 ;;
  deny) exec cargo-deny "$@" ;;
  *) exit 99 ;;
esac
"""
DENY_STUB = """#!{bash}
printf 'cargo-deny %s\\n' "$*" >> "${PLANT_LOG}"
if [[ $* == *" bans" ]]; then
  echo "planted: bans pass"
  echo "planted: bans pass" >&2
fi
if [[ $3 == "${PLANT_DENY_FAILS:-}" ]]; then
  echo "error: planted: rejected licence in $3"
  exit 6
fi
if [[ $* == *advisories* ]]; then
  printf '%s\\n' '{"type":"diagnostic"}' >&2
  exit 1
fi
"""
STELE_STUB = """#!{bash}
printf 'stele %s\\n' "$*" >> "${PLANT_LOG}"
printf '%s' "${PLANT_REPORT}"
"""
REPORT = json.dumps({
    "target": "assert advisories",
    "subject": "Cargo.lock",
    "verdict": "PASS",
    "findings": [],
})


NO_POLICY = (
    "lint:deny: fuzz: Cargo.lock present but no deny.toml"
    " — copy scaffold/deny.toml from the canon\n"
)


# How the gate starts every check (#3279).
GATE = "--offline check -A replaced-in-std"


def checks(calls: list[str]) -> list[str]:
    """Pick out the policy checks cargo was asked for.

    Returns:
        Each `cargo-deny deny … bans licenses sources` call, in order.

    """
    return [
        c
        for c in calls
        if c.startswith("cargo-deny deny ") and c.endswith(" bans licenses sources")
    ]


def lint_call(root: str) -> str:
    """Spell the policy check for one root.

    Returns:
        The logged cargo call.

    """
    config = root.replace("Cargo.toml", "deny.toml")
    return (
        f"cargo-deny deny --manifest-path {root} --config {config}"
        f" {GATE} bans licenses sources"
    )


def both() -> list[str]:
    """Spell the policy checks of both roots, top first.

    Returns:
        The logged cargo calls.

    """
    return [lint_call(r) for r in ROOTS]


def top_only() -> list[str]:
    """Spell the policy check of the top root alone.

    Returns:
        The logged cargo call.

    """
    return [lint_call("Cargo.toml")]


class Planted:
    """A two-root tree, the stubs and the tools, per row."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        store: standins.Store,
    ) -> None:
        """Plant the stubs and the tools; the tree is planted per row."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.make_env = env
        self.tmp = tmp_path
        self.root = self.tmp / "tree"
        self.root.mkdir()
        self.bin = self.tmp / "bin"
        stubs = {"cargo": CARGO_STUB, "cargo-deny": DENY_STUB, "stele": STELE_STUB}
        for name, body in stubs.items():
            store.plant(self.bin / name, body.replace("{bash}", BASH))
        for tool in TOOLS:
            (self.bin / tool).symlink_to(support.tool(tool))
        self.log = self.tmp / "calls.log"

    def plant(self, files: dict[str, str]) -> None:
        """Track `files` in the planted checkout."""
        env = self.make_env()
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        subprocess.run(["git", "init", "-q"], cwd=self.root, env=env, check=True)
        subprocess.run(["git", "add", "--", *files], cwd=self.root, env=env, check=True)

    def in_process(
        self, task: str, env: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        """Run the command the task starts, in this process, in the tree.

        Returns:
            Its status and both streams.

        """
        self.monkeypatch.chdir(self.root)
        for name in list(os.environ):
            self.monkeypatch.delenv(name)
        for name, value in env.items():
            self.monkeypatch.setenv(name, value)
        command = deny_lint.main if task == "lint:deny" else deny_audit.main
        self.capfd.readouterr()
        status = launcher.ended(lambda: command([]))
        out, err = self.capfd.readouterr()
        return subprocess.CompletedProcess([], status, out, err)

    def run_task(
        self,
        task: str,
        files: dict[str, str],
        deny_fails: str = "",
        locate_fails: str = "",
        fetch_fails: str = "",
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """Plant `files` and run the task's body over them.

        Returns:
            The finished process and the stubs' logged calls.

        """
        self.plant(files)
        env = self.make_env(
            PATH=str(self.bin),
            PLANT_LOG=str(self.log),
            PLANT_REPORT=REPORT,
            PLANT_DENY_FAILS=deny_fails,
            PLANT_LOCATE_FAILS=locate_fails,
            PLANT_FETCH_FAILS=fetch_fails,
            ORG_PYTHON=sys.executable,
            ORG_PYTHON_UNSET="unset",
            ORG_FINDINGS="",
            MISE_TASK_NAME=task,
        )
        done = self.in_process(task, env)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        return done, calls


@pytest.fixture
def planted(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(
        tmp_path,
        env=env,
        monkeypatch=monkeypatch,
        capfd=capfd,
        store=store,
    )


def test_both_roots_are_checked_each_with_its_own_policy(planted: Planted) -> None:
    """One policy check per root, each with its manifest and config."""
    done, calls = planted.run_task("lint:deny", TREE)
    assert done.returncode == 0, done.stdout + done.stderr
    assert both() == checks(calls)
    fetches = [c for c in calls if c.startswith("cargo fetch")]
    want = [f"cargo fetch --locked --manifest-path {r}" for r in ROOTS]
    assert want == fetches


def test_every_call_of_the_gate_is_offline_and_allows_replaced_in_std(
    planted: Planted,
) -> None:
    """The policy check and a skip variant: neither fetches or judges the list."""
    files = {k: v for k, v in TREE.items() if not k.startswith("fuzz/")}
    files["deny.toml"] = (
        POLICY + 'skip = [\n  { crate = "jobserver@0.1.0", reason = "x" },\n]\n'
    )
    _done, calls = planted.run_task("lint:deny", files)
    denied = [c.split(" ")[6:] for c in calls if c.startswith("cargo-deny ")]
    gate = ["--offline", "check", "-A", "replaced-in-std"]
    assert denied == [[*gate, "bans", "licenses", "sources"], [*gate, "bans"]]


def test_a_missing_fuzz_policy_is_red_naming_fuzz(planted: Planted) -> None:
    """No fuzz/deny.toml: the finding names `fuzz`; the top is still checked."""
    files = {k: v for k, v in TREE.items() if k != "fuzz/deny.toml"}
    done, calls = planted.run_task("lint:deny", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == NO_POLICY
    assert top_only() == checks(calls)


def test_a_red_second_root_does_not_hide_the_first(planted: Planted) -> None:
    """The stub refuses fuzz only: red, and the top was still checked."""
    done, calls = planted.run_task("lint:deny", TREE, deny_fails="fuzz/Cargo.toml")
    assert done.returncode == 1, done.stdout + done.stderr
    assert both() == checks(calls)
    assert "rejected licence in fuzz/Cargo.toml" in done.stdout


def test_a_red_first_root_does_not_hide_the_second(planted: Planted) -> None:
    """The stub refuses the top: red, and fuzz is still checked."""
    done, calls = planted.run_task("lint:deny", TREE, deny_fails="Cargo.toml")
    assert done.returncode == 1, done.stdout + done.stderr
    assert both() == checks(calls)


def test_an_advisory_ignore_in_the_fuzz_policy_is_refused_by_file(
    planted: Planted,
) -> None:
    """deny_advisories.py names fuzz/deny.toml, and fuzz is still checked."""
    files = dict(TREE)
    files["fuzz/deny.toml"] = f'[advisories]\nignore = ["{ADVISORY}"]\n'
    done, calls = planted.run_task("lint:deny", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert (
        f"lint:deny: {ADVISORY}: an advisory ignore in fuzz/deny.toml\n"
        "  delete the entry: the decision is the canon's security/vex/ file\n"
        "  for that advisory and package version, which audit:deny reads\n"
    ) == done.stderr
    assert both() == checks(calls)


def test_an_advisory_ignore_does_not_hide_a_rejected_licence(
    planted: Planted,
) -> None:
    """One root with both: the ignore and the licence are each said."""
    files = dict(TREE)
    files["fuzz/deny.toml"] = f'[advisories]\nignore = ["{ADVISORY}"]\n'
    done, _ = planted.run_task("lint:deny", files, deny_fails="fuzz/Cargo.toml")
    assert done.returncode == 1, done.stdout + done.stderr
    ignore = f"lint:deny: {ADVISORY}: an advisory ignore in fuzz/deny.toml\n"
    assert ignore in done.stderr
    assert "rejected licence in fuzz/Cargo.toml" in done.stdout


def test_a_stale_skip_in_the_fuzz_policy_is_named_with_its_root(
    planted: Planted,
) -> None:
    """A skip the fuzz graph no longer needs: the variant runs there."""
    files = dict(TREE)
    files["fuzz/deny.toml"] = (
        POLICY + 'skip = [\n  { crate = "jobserver@0.1.0", reason = "x" },\n]\n'
    )
    done, calls = planted.run_task("lint:deny", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert (
        "lint:deny: fuzz: duplicate-version skip no longer needed: jobserver@0.1.0\n"
    ) in done.stderr
    assert "  delete the entry from fuzz/deny.toml" in done.stderr
    variant = [
        c for c in calls if c.startswith("cargo-deny deny ") and c.endswith(" bans")
    ]
    assert len(variant) == 1, calls
    fuzz = "cargo-deny deny --manifest-path fuzz/Cargo.toml"
    assert variant[0].startswith(fuzz), variant


def test_a_lock_with_no_manifest_is_red(planted: Planted) -> None:
    """A tracked lock and no Cargo.toml: nothing to check is a finding."""
    done, calls = planted.run_task("lint:deny", {"Cargo.lock": "# planted\n"})
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        "lint:deny: Cargo.lock tracked but no Cargo.toml"
        " — a lock with no manifest is checked by nothing\n"
    )
    assert calls == []


def test_each_root_is_scanned_and_judged_against_its_lock(planted: Planted) -> None:
    """Two scans, two stele calls, `--subject` each root's lock."""
    done, calls = planted.run_task("audit:deny", TREE)
    assert done.returncode == 0, done.stdout + done.stderr
    scans = [
        c
        for c in calls
        if c.startswith("cargo-deny deny ") and c.endswith("check advisories")
    ]
    want = [
        f"cargo-deny deny --manifest-path {r} --config"
        f" {r.replace('Cargo.toml', 'deny.toml')} --format json check advisories"
        for r in ROOTS
    ]
    assert want == scans
    stele = [c.split(" ") for c in calls if c.startswith("stele ")]
    subjects = [args[args.index("--subject") + 1] for args in stele]
    assert subjects == ["Cargo.lock", "fuzz/Cargo.lock"]
    assert done.stdout == "audit:deny: stele: PASS\n" * 2


def test_a_missing_fuzz_policy_is_red_and_the_top_still_scanned(
    planted: Planted,
) -> None:
    """No fuzz/deny.toml: its finding; the top root judged as before."""
    files = {k: v for k, v in TREE.items() if k != "fuzz/deny.toml"}
    done, calls = planted.run_task("audit:deny", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert NO_POLICY.replace("lint:deny", "audit:deny") == done.stderr
    stele = [c for c in calls if c.startswith("stele ")]
    assert len(stele) == 1, calls
    assert "--subject Cargo.lock" in stele[0]


def test_no_cargo_is_red_by_name(planted: Planted) -> None:
    """A tracked lock and no cargo: the pin to add, for both tasks."""
    (planted.bin / "cargo").unlink()
    for task in ("lint:deny", "audit:deny"):
        done, calls = planted.run_task(task, TREE)
        assert done.returncode == 1
        assert done.stderr == (
            f"{task}: Cargo.lock present but cargo missing — pin rust in"
            " mise.rust.toml\n"
        )
        assert calls == []


@pytest.mark.parametrize("task", ["lint:deny", "audit:deny"])
def test_no_lock_tracked_is_the_task_s_skip(planted: Planted, task: str) -> None:
    """No Cargo.lock tracked: the task's skip line, before cargo is looked for."""
    (planted.bin / "cargo").unlink()
    done, calls = planted.run_task(task, {"README.md": "# planted\n"})
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        f"{task}: no Cargo.lock tracked, skipped\n",
        "",
    )
    assert calls == []


def test_no_cargo_raises_the_refusal(planted: Planted) -> None:
    """lint:deny's missing cargo is one refusal, its words and status 1."""
    (planted.bin / "cargo").unlink()
    planted.plant(TREE)
    planted.monkeypatch.chdir(planted.root)
    planted.monkeypatch.setenv("PATH", str(planted.bin))
    with pytest.raises(findings.RefusedError) as refused:
        deny_lint.main([])
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "Cargo.lock present but cargo missing — pin rust in mise.rust.toml",
        "",
        1,
    )


def test_a_root_with_no_policy_raises_the_refusal_on_its_directory(
    planted: Planted,
) -> None:
    """lint_root on a root whose deny.toml is not tracked: refused, on `fuzz`."""
    planted.plant({k: v for k, v in TREE.items() if k != "fuzz/deny.toml"})
    planted.monkeypatch.chdir(planted.root)
    with pytest.raises(findings.RefusedError) as refused:
        deny_lint.lint_root("fuzz/Cargo.toml")
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "Cargo.lock present but no deny.toml — copy scaffold/deny.toml from the canon",
        "fuzz",
        1,
    )


def test_a_walk_passes_a_red_root_and_a_refused_one(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """1 is a check's red; a refusal is its finding, and 0 for the launcher."""
    as_task("lint:deny")
    asked: list[str] = []

    def check(root: str) -> bool:
        asked.append(root)
        if root == "refused":
            raise findings.RefusedError("planted", subject=root)
        return root != "red"

    assert deny_lint.walked(["refused", "green"], check) == 0
    assert capfd.readouterr() == ("", "lint:deny: refused: planted\n")
    assert deny_lint.walked(["red", "green"], check) == 1
    assert capfd.readouterr() == ("", "")
    assert asked == ["refused", "green", "red", "green"]


def test_no_stele_is_red_by_name(planted: Planted) -> None:
    """audit:deny with no stele: red before any scan."""
    (planted.bin / "stele").unlink()
    done, calls = planted.run_task("audit:deny", TREE)
    assert done.returncode == 1
    assert done.stderr == "audit:deny: stele missing from the belt\n"
    assert calls == []


def test_roots_that_cannot_be_derived_are_red(planted: Planted) -> None:
    """locate-project refused: cargo's words, and nothing checked."""
    for task in ("lint:deny", "audit:deny"):
        done, calls = planted.run_task(task, TREE, locate_fails="fuzz/Cargo.toml")
        assert done.returncode == 1
        assert done.stderr == (
            f"{task}: cargo locate-project failed for fuzz/Cargo.toml\n"
            "  error: planted: failed to locate fuzz/Cargo.toml\n"
        )
        assert calls == []


def test_a_lock_with_no_manifest_is_not_scanned(planted: Planted) -> None:
    """audit:deny's own words for a lock nothing scans."""
    done, calls = planted.run_task("audit:deny", {"Cargo.lock": "# planted\n"})
    assert done.returncode == 1
    assert done.stderr == (
        "audit:deny: Cargo.lock tracked but no Cargo.toml"
        " — a lock with no manifest is scanned by nothing\n"
    )
    assert calls == []


def test_a_failed_fetch_reds_the_root_and_the_next_is_still_run(
    planted: Planted,
) -> None:
    """Cargo fetch refused for the top: no check there; fuzz still checked."""
    for task in ("lint:deny", "audit:deny"):
        planted.log.unlink(missing_ok=True)
        done, calls = planted.run_task(task, TREE, fetch_fails="Cargo.toml")
        assert done.returncode == 1
        scans = [c for c in calls if c.startswith("cargo-deny deny --manifest-path")]
        assert [c.split(" ")[3] for c in scans] == ["fuzz/Cargo.toml"]


def test_a_skip_that_cannot_be_isolated_is_red(planted: Planted) -> None:
    """A one-line skip array: deny_skips.py says so, and the root is red."""
    files = dict(TREE)
    files["fuzz/deny.toml"] = POLICY + 'skip = ["jobserver@0.1.0"]\n'
    done, _ = planted.run_task("lint:deny", files)
    assert done.returncode == 1
    assert done.stderr == "lint:deny: cannot isolate skip 'jobserver@0.1.0'\n"


def test_stale_skips_are_named_together_and_their_checks_kept_quiet(
    planted: Planted,
) -> None:
    """Two needless skips: one finding names both; the variants say nothing."""
    files = dict(TREE)
    files["deny.toml"] = POLICY + (
        "skip = [\n"
        '  { crate = "jobserver@0.1.0", reason = "x" },\n'
        '  { crate = "cc@1.0.0", reason = "y" },\n'
        "]\n"
    )
    done, calls = planted.run_task("lint:deny", files)
    assert done.returncode == 1
    said = (
        "lint:deny: duplicate-version skip no longer needed: jobserver@0.1.0"
        " cc@1.0.0\n"
        "  the check passes without it, so the upstream lag it was written"
        " for is over\n"
        "  delete the entry from deny.toml — an exception that outlives its"
        " cause is not a decision\n"
    )
    assert (done.stdout, done.stderr) == ("", said)
    variant = [c.split(" ") for c in calls if c.endswith(" bans")]
    head = ["cargo-deny", "deny", "--manifest-path", "Cargo.toml", "--config"]
    assert [(v[:5], v[6:]) for v in variant] == [(head, [*GATE.split(" "), "bans"])] * 2
    names = [v[5].rpartition("/")[2] for v in variant]
    assert names == ["without-0.toml", "without-1.toml"]


def test_a_quiet_run_says_nothing_and_a_loud_one_everything(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Quiet sends both streams nowhere; otherwise both are this process's."""
    status = 3
    script = f"echo out; echo err >&2; exit {status}"
    assert deny_lint.run(BASH, "-c", script, quiet=True) == status
    assert capfd.readouterr() == ("", "")
    assert deny_lint.run(BASH, "-c", script) == status
    assert capfd.readouterr() == ("out\n", "err\n")


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse refuses one by name."""
    with pytest.raises(SystemExit) as ended:
        deny_lint.main(["extra"])
    _out, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert err.startswith("usage: belt deny-lint "), err
    assert "unrecognized arguments: extra" in err, err
