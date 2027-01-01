"""lint:deny and audit:deny run once per workspace (#2009).

Both checked the root lockfile only, so a second lockfile in the tree (a
cargo-fuzz crate's `fuzz/Cargo.lock`, before #2930) met no licence, ban,
source or advisory policy. Each now takes the tree's roots from
belt/rust_workspaces.py (#2004) and runs once per root, with the lists of
the `deny.toml` beside that root's manifest and the org's policy (#3861),
past a red root.

Each row runs the command the task starts (belt/deny_lint.py or
belt/deny_audit.py) in this process, ended as the launcher ends it,
in a planted git tree with two
roots: `Cargo.toml`, and `fuzz/Cargo.toml` as its own workspace, each
with its lock and its deny.toml. cargo, cargo-deny and stele are stubs
that log their arguments: cargo answers `locate-project` by path, and
`metadata` with the row's account of the workspace; the
command starts cargo-deny as `cargo deny` does; cargo-deny refuses the
root PLANT_DENY_FAILS names and otherwise passes (its advisories scan
writes JSON to stderr and exits 1, as the real one does for a finding),
and keeps the config it was handed; stele prints a PASS report. The real
rust_workspaces.py, deny_config.py, deny_skips.py and stele_findings.py
run. Each refusing row asserts its message (#650). What the real
cargo-deny says of a dead allowance is tests/repo/test_deny_lint.py's.
"""

import functools
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, deny_audit, deny_config, deny_lint, findings, launcher, pinned
from tests.support import shared as support
from tests.support import standins

if TYPE_CHECKING:
    from collections.abc import Callable


BASH = support.tool("bash")

# What the bodies reach for besides the stubs, linked into a PATH of
# their own so a row cannot reach a real cargo or stele.
TOOLS = ("bash", "git")

LISTS = '[[bans.skip]]\ncrate = "syn@2"\nreason = "lag"\n'
# The two roots: each manifest, lock and lists, tracked.
TREE = {
    "Cargo.toml": "[workspace]\n",
    "Cargo.lock": "# planted\n",
    "deny.toml": LISTS,
    "fuzz/Cargo.toml": "[package]\nname = 'a-fuzz'\n\n[workspace]\n",
    "fuzz/Cargo.lock": "# planted\n",
    "fuzz/deny.toml": LISTS,
}
ROOTS = ("Cargo.toml", "fuzz/Cargo.toml")
# Two skip-trees, each its own table.
TREES = (
    '[[bans.skip-tree]]\ncrate = "jobserver@0.1.0"\nreason = "x"\n'
    '[[bans.skip-tree]]\ncrate = "cc"\nreason = "y"\n'
)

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
  metadata) printf '%s' "$(<"${PLANT_METADATA}")" && exit ;;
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
printf '%s\\n' "$(<"$5")" > "${PLANT_LOG}.${3//\\//-}.${5##*/}"
if [[ $* == *" bans" ]]; then
  echo "planted: bans pass"
  echo "planted: bans pass" >&2
fi
if [[ ${5##*/} == "${PLANT_CONFIG_FAILS:-}" ]]; then
  echo "error: planted: rejected under ${5##*/}"
  exit 7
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


NO_LISTS = (
    "lint:deny: fuzz: Cargo.lock present but no deny.toml"
    " — copy scaffold/deny.toml from the canon\n"
)


# How the gate starts every check (#3279).
GATE = "--offline check -D warnings -A replaced-in-std"


def placed(call: str) -> str:
    """Name a call's config by its place in the scratch directory it is in.

    Returns:
        The call, its config the path cargo-deny's words end in.

    """
    words = call.split(" ")
    scratch = Path(words[5]).relative_to(tempfile.gettempdir()).parts[0]
    words[5] = words[5].partition(f"{scratch}/")[2]
    return " ".join(words)


def checks(calls: list[str]) -> list[str]:
    """Pick out the policy checks cargo was asked for.

    Returns:
        Each `cargo-deny deny … bans licenses sources` call, in order.

    """
    return [
        placed(c)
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
            store.toolchain(self.bin / name, body.replace("{bash}", BASH))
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
    """The policy check and a variant: neither fetches or judges the list."""
    files = {k: v for k, v in TREE.items() if not k.startswith("fuzz/")}
    files["deny.toml"] = TREES
    _done, calls = planted.run_task("lint:deny", files)
    denied = [c.split(" ")[6:] for c in calls if c.startswith("cargo-deny ")]
    gate = ["--offline", "check", "-D", "warnings", "-A", "replaced-in-std"]
    assert denied == [
        [*gate, "bans", "licenses", "sources"],
        *[[*gate, "bans"]] * 2,
    ]


def test_a_missing_fuzz_file_is_red_naming_fuzz(planted: Planted) -> None:
    """No fuzz/deny.toml: the finding names `fuzz`; the top is still checked."""
    files = {k: v for k, v in TREE.items() if k != "fuzz/deny.toml"}
    done, calls = planted.run_task("lint:deny", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == NO_LISTS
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


def test_a_policy_key_in_the_fuzz_file_is_refused_and_the_top_still_checked(
    planted: Planted,
) -> None:
    """Each key is its own finding, on fuzz/deny.toml, and nothing runs there."""
    files = dict(TREE)
    files["fuzz/deny.toml"] = (
        '[advisories]\nignore = ["RUSTSEC-2021-0127"]\n[licenses]\nallow = ["MIT"]\n'
    )
    done, calls = planted.run_task("lint:deny", files)
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == "".join(
        f"lint:deny: fuzz/deny.toml: {key} is the org's policy — a repository's"
        f" deny.toml holds its lists\n  {deny_config.REMEDY}\n"
        for key in ("advisories", "licenses.allow")
    )
    assert top_only() == checks(calls)
    assert "cargo fetch --locked --manifest-path fuzz/Cargo.toml" not in calls


@pytest.mark.parametrize("task", ["lint:deny", "audit:deny"])
def test_each_root_is_handed_its_own_lists_and_the_policy(
    planted: Planted, task: str
) -> None:
    """The config cargo-deny reads for a root is what deny_config composes."""
    files = TREE | {"fuzz/deny.toml": LISTS.replace("syn", "half")}
    planted.run_task(task, files)
    handed = [
        Path(f"{planted.log}.{root.replace('/', '-')}.deny.toml").read_bytes()
        for root in ROOTS
    ]
    policy = deny_config.policy(["x86_64-unknown-linux-gnu"], scripts=False)
    assert handed == [
        f"{files[name]}\n{policy}".encode() for name in ("deny.toml", "fuzz/deny.toml")
    ]


def test_a_stale_skip_tree_in_the_fuzz_file_is_named_with_its_root(
    planted: Planted,
) -> None:
    """One the fuzz graph no longer needs: the variant runs there."""
    files = dict(TREE)
    files["fuzz/deny.toml"] = '[[bans.skip-tree]]\ncrate = "jobserver"\n'
    done, calls = planted.run_task("lint:deny", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert ("lint:deny: fuzz: skip-tree no longer needed: jobserver\n") in done.stderr
    assert "  delete the entry from fuzz/deny.toml" in done.stderr
    variant = [
        c for c in calls if c.startswith("cargo-deny deny ") and c.endswith(" bans")
    ]
    assert len(variant) == 1, calls
    fuzz = "cargo-deny deny --manifest-path fuzz/Cargo.toml"
    assert variant[0].startswith(fuzz), variant


# A workspace with the crate cargo-hakari generates (#3949).
HACKED = {
    "Cargo.toml": '[workspace]\nmembers = ["hack"]\n',
    "Cargo.lock": "# planted\n",
    "deny.toml": '[[bans.skip-tree]]\ncrate = "cc"\n',
    ".config/hakari.toml": 'hakari-package = "hack"\n',
    "hack/Cargo.toml": '[package]\nname = "hack"\n\n### BEGIN HAKARI SECTION\n',
}
RULE = f"cargo-deny deny --manifest-path Cargo.toml --config {deny_config.RULE}.toml"


def account(planted: Planted) -> None:
    """Give cargo's account of HACKED's one member."""
    path = planted.tmp / "metadata.json"
    package = {
        "id": "path+file:///w/hack#0.1.0",
        "name": "hack",
        "version": "0.1.0",
        "manifest_path": str(planted.root / "hack" / "Cargo.toml"),
    }
    document = {"packages": [package], "workspace_members": [package["id"]]}
    path.write_text(json.dumps(document))
    planted.make_env = functools.partial(planted.make_env, PLANT_METADATA=str(path))


def test_a_generated_crate_has_the_rule_of_its_own_call(planted: Planted) -> None:
    """The check, the rule alone, then the skip-tree's: two of them lifted."""
    account(planted)
    done, calls = planted.run_task("lint:deny", HACKED)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "lint:deny: skip-tree no longer needed: cc\n" in done.stderr
    assert [placed(c) for c in calls if c.startswith("cargo-deny ")] == [
        lint_call("Cargo.toml"),
        f"{RULE} {GATE} bans",
        f"{RULE.replace(deny_config.RULE, 'without-0')} {GATE} bans",
    ]
    duplicates = [
        decoded.as_object(
            decoded.as_object(
                decoded.toml_file(Path(f"{planted.log}.Cargo.toml.{name}.toml"))[
                    "bans"
                ],
                "bans",
            )[deny_config.RULE],
            deny_config.RULE,
        )["duplicates"]
        for name in ("deny", deny_config.RULE, "without-0")
    ]
    assert duplicates == ["allow", "deny", "allow"]


@pytest.mark.parametrize("red", ["deny.toml", f"{deny_config.RULE}.toml"])
def test_either_call_reds_a_workspace_with_a_generated_crate(
    planted: Planted, red: str
) -> None:
    """Both are made whichever is red, and no skip-tree is judged after one."""
    account(planted)
    planted.make_env = functools.partial(planted.make_env, PLANT_CONFIG_FAILS=red)
    done, calls = planted.run_task("lint:deny", HACKED)
    assert (done.returncode, done.stderr.count("no longer needed")) == (1, 0)
    assert f"rejected under {red}" in done.stdout
    assert [placed(c) for c in calls if c.startswith("cargo-deny ")] == [
        lint_call("Cargo.toml"),
        f"{RULE} {GATE} bans",
    ]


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
        placed(c)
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


def test_a_missing_fuzz_file_is_red_and_the_top_still_scanned(
    planted: Planted,
) -> None:
    """No fuzz/deny.toml: its finding; the top root judged as before."""
    files = {k: v for k, v in TREE.items() if k != "fuzz/deny.toml"}
    done, calls = planted.run_task("audit:deny", files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert NO_LISTS.replace("lint:deny", "audit:deny") == done.stderr
    stele = [c for c in calls if c.startswith("stele ")]
    assert len(stele) == 1, calls
    assert "--subject Cargo.lock" in stele[0]


def test_no_cargo_is_red_by_name(planted: Planted) -> None:
    """A tracked lock and no cargo: the pin to add, for both tasks."""
    (planted.bin / "cargo").unlink()
    for task in ("lint:deny", "audit:deny"):
        done, calls = planted.run_task(task, TREE)
        assert done.returncode == 1
        assert done.stderr == standins.refused(task, "cargo")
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
        standins.unpinned("cargo"),
        "",
        1,
    )


def test_a_root_with_no_lists_raises_the_refusal_on_its_directory(
    planted: Planted,
) -> None:
    """lint_root on a root whose deny.toml is not tracked: refused, on `fuzz`."""
    planted.plant({k: v for k, v in TREE.items() if k != "fuzz/deny.toml"})
    planted.monkeypatch.chdir(planted.root)
    with pytest.raises(findings.RefusedError) as refused:
        deny_lint.lint_root("fuzz/Cargo.toml", [])
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "Cargo.lock present but no deny.toml — copy scaffold/deny.toml from the canon",
        "fuzz",
        1,
    )


def test_a_walk_passes_a_red_root_and_a_refused_one(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """1 is a check's red; each refusal is its finding, and 0 for the launcher."""
    as_task("lint:deny")
    asked: list[str] = []

    def check(root: str) -> bool:
        asked.append(root)
        if root == "refused":
            raise ExceptionGroup(
                "two", [findings.RefusedError(why, subject=root) for why in "ab"]
            )
        if root == "alone":
            raise findings.RefusedError("planted", subject=root)
        return root != "red"

    assert deny_lint.walked(["refused", "alone", "green"], check) == 0
    assert capfd.readouterr() == (
        "",
        "lint:deny: refused: a\nlint:deny: refused: b\nlint:deny: alone: planted\n",
    )
    assert deny_lint.walked(["red", "green"], check) == 1
    assert capfd.readouterr() == ("", "")
    assert asked == ["refused", "alone", "green", "red", "green"]


def test_no_stele_is_red_by_name(planted: Planted) -> None:
    """audit:deny with no stele: red before any scan."""
    (planted.bin / "stele").unlink()
    done, calls = planted.run_task("audit:deny", TREE)
    assert done.returncode == 1
    assert done.stderr == f"audit:deny: stele is not on PATH\n  {pinned.FIX}\n"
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


def test_stale_skip_trees_are_named_together_and_their_checks_kept_quiet(
    planted: Planted,
) -> None:
    """Two needless ones: one finding names both; the variants say nothing."""
    done, calls = planted.run_task("lint:deny", TREE | {"deny.toml": TREES})
    assert done.returncode == 1
    said = (
        "lint:deny: skip-tree no longer needed: jobserver@0.1.0 cc\n"
        "  the check passes without it, so the upstream lag it was written"
        " for is over\n"
        "  delete the entry from deny.toml — an exception that outlives its"
        " cause is not a decision\n"
    )
    assert (done.stdout, done.stderr) == ("", said)
    variant = [placed(c) for c in calls if c.endswith(" bans")]
    assert variant == [
        f"cargo-deny deny --manifest-path Cargo.toml --config without-{index}.toml"
        f" {GATE} bans"
        for index in range(2)
    ]
    left = [
        decoded.as_object(
            decoded.toml_file(Path(f"{planted.log}.Cargo.toml.without-{index}.toml"))[
                "bans"
            ],
            "bans",
        )["skip-tree"]
        for index in range(2)
    ]
    assert left == [
        [{"crate": "cc", "reason": "y"}],
        [{"crate": "jobserver@0.1.0", "reason": "x"}],
    ]


def test_a_defect_of_the_platforms_file_is_said_before_any_check(
    planted: Planted,
) -> None:
    """A platform the gate does not have: refused, and no root is checked."""
    files = TREE | {"shards.toml": 'platforms = ["plan9"]\n'}
    done, calls = planted.run_task("lint:deny", files)
    assert done.returncode == 1
    assert "shards.toml: platforms: plan9: not a platform the gate has" in done.stderr
    assert calls == []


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
