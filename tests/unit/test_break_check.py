"""Table tests for break:check, belt/break_check.py (#1906).

Each row runs the command in this process, ended as the launcher ends it
(#2706), in a planted real git repository: a base commit, the pull
request's commit on a branch, and the merge commit the gate checks out,
whose first parent is the base. Each commit tracks a `metadata.json`,
and the stub `cargo` answers `metadata` with the one in its working
directory — so the base's answer is whatever `git archive HEAD^1` really
wrote, and the head's is the checkout's. `cargo-semver-checks` is a stub
that logs its arguments and `CARGO_TARGET_DIR`, and exits with the
status the row plants for the crate. Each red row asserts its message.
The skip when no Cargo.toml and no compatibility record is tracked is
the command's. The gate step that runs the task is held where the
workflow is read, tests/repo/test_break_check.py.

The declaration is the belt's own stele's to read, so every row that
reaches it runs that stele, and none skips where it is missing (#3221).
A stub stands in for it only where the row is about a stele that fails.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    break_check,
    decoded,
    findings,
    launcher,
    tracked,
)
from belt.cargo_env import NO_DEBUG
from tests.support import shared as support
from tests.support import standins

if TYPE_CHECKING:
    from collections.abc import Callable


LABEL = "break:check"
DECLARED = f"{LABEL}: declared breaking, nothing to hold\n"
REMEDY = (
    f"{LABEL}: red — the change breaks what the base offered and the title"
    " does not say so: declare it in the TITLE (type(scope)!: …) or with a"
    " 'BREAKING CHANGE: ' footer in the BODY, and the release notes then list it"
)
UNMEASURED = (
    f"{LABEL}: red — a crate above could not be measured, and an unmeasured"
    " crate is never a pass"
)
ROOT = "/planted"
# Two lines of a pgrx schema snapshot, one statement per line.
FN_A = "CREATE FUNCTION a();\n"
FN_B = "CREATE FUNCTION b();\n"

CARGO_STUB = """#!/usr/bin/env bash
printf 'cargo %s\\n' "$*" >> "${PLANT_LOG}"
case "$*" in
  "metadata --no-deps --format-version 1 --locked") cat metadata.json ;;
  *) exit 99 ;;
esac
"""
SEMVER_STUB = """#!/usr/bin/env bash
printf 'cargo-semver-checks %s\\n' "$*" >> "${PLANT_LOG}"
printf '%s\\n' "${CARGO_TARGET_DIR:-unset}" >> "${PLANT_LOG}.target"
debug="${CARGO_PROFILE_DEV_DEBUG:-unset} ${CARGO_PROFILE_TEST_DEBUG:-unset}"
printf '%s\\n' "${debug}" >> "${PLANT_LOG}.debug"
status=0
[[ ! -f ${PLANT_EXITS}/$3 ]] || status=$(cat "${PLANT_EXITS}/$3")
exit "${status}"
"""
# A stele that prints an answer, then fails in two lines of its own.
STELE_STUB = """#!/bin/sh
echo breaking=true
printf 'no such mode\\nsee help\\n' >&2
exit 2
"""


def package(
    name: str,
    *,
    publish: list[str] | None = None,
    majors: tuple[int, ...] = (),
    kinds: tuple[list[str], ...] = (["lib"],),
) -> dict[str, object]:
    """Plant one workspace member as `cargo metadata` reports it.

    A crate with `majors` is a pgrx extension: it depends on `pgrx` and
    carries a `pgNN` feature for each.

    Returns:
        The package record.

    """
    features: dict[str, list[str]] = {"default": []}
    deps: list[dict[str, str]] = []
    if majors:
        features |= {"pg_test": [], **{f"pg{m}": [f"pgrx/pg{m}"] for m in majors}}
        deps = [{"name": "pgrx"}]
    return {
        "id": f"path+file://{ROOT}/{name}#{name}@1.0.0",
        "name": name,
        "version": "1.0.0",
        "publish": publish,
        "dependencies": deps,
        "features": features,
        "targets": [{"kind": kind, "crate_types": kind} for kind in kinds],
        "manifest_path": f"{ROOT}/{name}/Cargo.toml",
    }


def metadata(*packages: dict[str, object]) -> str:
    """Render a workspace's `cargo metadata` document.

    Returns:
        The JSON text.

    """
    members: list[object] = [p["id"] for p in packages]
    document: dict[str, object] = {
        "packages": list(packages),
        "workspace_members": members,
        "workspace_root": ROOT,
    }
    return json.dumps(document)


def measured(crate: str) -> str:
    """Spell one cargo-semver-checks call the way the stub logs it.

    Returns:
        The log line.

    """
    return (
        f"cargo-semver-checks check-release -p {crate}"
        " --baseline-rev HEAD^1 --release-type minor"
    )


class Planted:
    """A planted repository, stub PATH and belt; the rows are below."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        store: standins.Store,
    ) -> None:
        """Plant an empty repository and the stubs."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.make_env = env
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        bins = self.tmp / "bin"
        for name, text in {
            "cargo": CARGO_STUB,
            "cargo-semver-checks": SEMVER_STUB,
        }.items():
            store.toolchain(bins / name, text)
        self.exits = self.tmp / "exits"
        self.exits.mkdir()
        self.log = self.tmp / "log"
        self.log.touch()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = self.make_env(self.home) | {
            "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
            "PLANT_LOG": str(self.log),
            "PLANT_EXITS": str(self.exits),
            "MISE_TASK_NAME": LABEL,
            "ORG_FINDINGS": "",
        }
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> None:
        """Run git in the planted tree, scrubbed of the caller's git state."""
        subprocess.run(
            ["git", "-c", "commit.gpgsign=false", *args],
            cwd=self.tree,
            env=self.make_env(self.home),
            check=True,
            capture_output=True,
        )

    def commit(self, files: dict[str, str | None], subject: str) -> None:
        """Write (or, for None, remove) each file, and commit the tree."""
        for name, text in files.items():
            path = self.tree / name
            if text is None:
                self.git("rm", "-q", name)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            self.git("add", name)
        self.git("commit", "-q", "--allow-empty", "-m", subject)

    def merge(self, base: dict[str, str | None], head: dict[str, str | None]) -> None:
        """Plant the base, the pull request on a branch, and their merge."""
        self.commit(base, "chore: base")
        self.git("switch", "-q", "-c", "change")
        self.commit(head, "feat: the change")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge the change", "change")

    def crates(
        self,
        base: list[dict[str, object]],
        head: list[dict[str, object]],
        *,
        base_files: dict[str, str | None] | None = None,
        head_files: dict[str, str | None] | None = None,
    ) -> None:
        """Plant a merge whose base and head are these workspaces."""
        base_tree: dict[str, str | None] = {
            "Cargo.toml": "[workspace]\n",
            "metadata.json": metadata(*base),
        }
        head_tree: dict[str, str | None] = {"metadata.json": metadata(*head)}
        self.merge(base_tree | (base_files or {}), head_tree | (head_files or {}))

    def red(self, crate: str, status: int) -> None:
        """Plant the stub's exit status for one crate."""
        (self.exits / crate).write_text(str(status))

    def without_cargo(self) -> None:
        """Take cargo off PATH, git and stele still on it."""
        bins = self.tmp / "bin"
        (bins / "cargo").unlink()
        self.env["PATH"] = os.pathsep.join([
            str(bins),
            *(str(Path(support.tool(name)).parent) for name in ("git", "stele")),
        ])

    def enter(self, title: str | None = "feat: x", body: str | None = "") -> None:
        """Stand in the planted tree, the pull request in the environment.

        A None title or body leaves its variable unset.
        """
        env = dict(self.env)
        if title is not None:
            env["PR_TITLE"] = title
        if body is not None:
            env["PR_BODY"] = body
        self.monkeypatch.chdir(self.tree)
        for name in list(os.environ):
            self.monkeypatch.delenv(name)
        for name, value in env.items():
            self.monkeypatch.setenv(name, value)
        self.capfd.readouterr()

    def run_check(
        self, title: str | None = "feat: x", body: str | None = ""
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """Run the command in the planted tree, as the task does.

        A None title or body leaves its variable unset.

        Returns:
            Its status and output, and the stubs' call log.

        """
        self.enter(title, body)
        status = launcher.ended(lambda: break_check.main([]))
        out, err = self.capfd.readouterr()
        done = subprocess.CompletedProcess([], status, out, err)
        return done, self.log.read_text().splitlines()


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
    return Planted(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store)


def measurements(log: list[str]) -> list[str]:
    """Keep only the cargo-semver-checks calls from a call log.

    Returns:
        The calls, in order.

    """
    return [line for line in log if line.startswith("cargo-semver-checks")]


class TheDeclaration(Planted):
    """A break the title or body declares is not measured."""

    def assert_declared(self, title: str, body: str = "") -> None:
        """Assert the pull request is declared breaking and nothing ran."""
        self.crates([package("core")], [package("core")])
        self.red("core", 100)
        done, log = self.run_check(title, body)
        assert (done.returncode, done.stdout) == (0, DECLARED), done.stderr
        assert log == []


@pytest.fixture
def the_declaration(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> TheDeclaration:
    """Give each row its own TheDeclaration.

    Returns:
        The row's TheDeclaration.

    """
    return TheDeclaration(
        tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store
    )


def test_an_undeclared_break_is_red(the_declaration: TheDeclaration) -> None:
    """The measured break under `feat: x`, naming the crate and the remedy."""
    the_declaration.crates([package("core")], [package("core")])
    the_declaration.red("core", 100)
    done, log = the_declaration.run_check("feat: x")
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        f"{LABEL}: core: cargo-semver-checks measured a break (above)",
        REMEDY,
    ]
    assert measurements(log) == [measured("core")]


def test_bang_in_the_title(the_declaration: TheDeclaration) -> None:
    """`feat!:` declares the break."""
    the_declaration.assert_declared("feat!: x")


def test_bang_after_a_scope(the_declaration: TheDeclaration) -> None:
    """`feat(scope)!:` declares the break."""
    the_declaration.assert_declared("feat(scope)!: x")


def test_a_footer_in_the_body(the_declaration: TheDeclaration) -> None:
    """A `BREAKING CHANGE: ` footer in the body declares the break."""
    the_declaration.assert_declared(
        "feat: x", "Why.\r\n\r\nBREAKING CHANGE: x is gone.\r\n"
    )


def test_unset_title_is_red_by_name(the_declaration: TheDeclaration) -> None:
    """No PR_TITLE: nothing to hold the change to."""
    the_declaration.crates([package("core")], [package("core")])
    the_declaration.enter(None)
    with pytest.raises(findings.RefusedError) as raised:
        break_check.main([])
    assert (raised.value.subject, raised.value.status) == ("", 1)
    done, log = the_declaration.run_check(None)
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        f"{LABEL}: PR_TITLE must be set (the gate step sets it from the pull"
        " request, and without it there is no declaration to hold)\n"
    )
    assert log == []


def test_a_blank_title_is_measured(the_declaration: TheDeclaration) -> None:
    """PR_TITLE stated blank declares nothing, and is not refused."""
    the_declaration.crates([package("core")], [package("core")])
    done, log = the_declaration.run_check("")
    assert done.returncode == 0, done.stdout + done.stderr
    assert measurements(log) == [measured("core")]


def test_no_break_is_green(planted: Planted) -> None:
    """Exit 0: the crate is named, and the run is green."""
    planted.crates([package("core")], [package("core")])
    done, log = planted.run_check()
    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        done.stdout
        == f"{LABEL}: measuring core against HEAD^1\n{LABEL}: core: no break\n"
    )
    assert measurements(log) == [measured("core")]


def test_any_other_exit_could_not_be_measured(planted: Planted) -> None:
    """Exit 1 is not a pass and not a break: red, by name."""
    planted.crates([package("core")], [package("core")])
    planted.red("core", 1)
    done, _ = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        f"{LABEL}: core: could not be measured (cargo-semver-checks exited 1)",
        UNMEASURED,
    ]


def test_the_call_and_its_target_directory(planted: Planted) -> None:
    """Against HEAD^1 at minor, building outside the checkout."""
    planted.crates([package("core")], [package("core")])
    planted.run_check()
    targets = Path(f"{planted.log}.target").read_text().split()
    assert len(targets) == 1
    target = Path(targets[0]).resolve()
    assert target.is_absolute()
    assert not target.is_relative_to(planted.tree.resolve()), target


def test_the_measurement_builds_no_debugging_information(planted: Planted) -> None:
    """A caller's own CARGO_PROFILE_TEST_DEBUG does not survive (#3399)."""
    planted.crates([package("core")], [package("core")])
    planted.env |= dict.fromkeys(NO_DEBUG, "full")
    planted.run_check()
    assert Path(f"{planted.log}.debug").read_text() == "none none\n"


def test_every_crate_is_measured_before_the_verdict(planted: Planted) -> None:
    """A red crate does not stop the next one."""
    planted.crates([package("a"), package("b")], [package("a"), package("b")])
    planted.red("a", 100)
    done, log = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert measurements(log) == [measured("a"), measured("b")]
    assert f"{LABEL}: b: no break" in done.stdout


def test_a_removed_crate_is_a_break(planted: Planted) -> None:
    """Judged in the base and not in the head."""
    planted.crates([package("core"), package("gone")], [package("core")])
    done, _ = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        (
            f"{LABEL}: gone: judged in the base and not in the head —"
            " crate removed or renamed"
        ),
        REMEDY,
    ]


def test_a_new_crate_is_named(planted: Planted) -> None:
    """Judged in the head and not in the base: nothing to break."""
    planted.crates([package("core")], [package("core"), package("fresh")])
    done, log = planted.run_check()
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"{LABEL}: fresh: new, nothing to break" in done.stdout
    assert measurements(log) == [measured("core")]


def test_unjudged_crates_are_not_measured(planted: Planted) -> None:
    """`publish = false` and no library target: named, never measured."""
    both = [
        package("core"),
        package("private", publish=[]),
        package("cli", kinds=(["bin"],)),
    ]
    planted.crates(both, both)
    done, log = planted.run_check()
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.splitlines() == [
        f"{LABEL}: measuring core against HEAD^1",
        f"{LABEL}: core: no break",
        f"{LABEL}: private: publish = false, not judged",
        f"{LABEL}: cli: no library target, not judged",
    ]
    assert measurements(log) == [measured("core")]


def test_a_base_without_rust(planted: Planted) -> None:
    """The pull request adds the workspace: every crate is new."""
    planted.merge(
        {"README.md": "x\n"},
        {
            "Cargo.toml": "[workspace]\n",
            "metadata.json": metadata(package("core")),
        },
    )
    done, log = planted.run_check()
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == f"{LABEL}: core: new, nothing to break\n"
    assert measurements(log) == []


def test_a_removed_major_is_a_break(planted: Planted) -> None:
    """pg14 and pg15 in the base, pg15 in the head; no Rust build."""
    planted.crates(
        [package("core"), package("ext", majors=(14, 15))],
        [package("core"), package("ext", majors=(15,))],
    )
    done, log = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [f"{LABEL}: ext: feature pg14 removed", REMEDY]
    assert measurements(log) == [measured("core")]


def test_kept_features_are_green(planted: Planted) -> None:
    """An added major is not a break."""
    planted.crates([package("ext", majors=(15,))], [package("ext", majors=(15, 16))])
    done, log = planted.run_check()
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == f"{LABEL}: ext: every feature of the base kept\n"
    assert measurements(log) == []


def test_a_snapshot_that_loses_a_line(planted: Planted) -> None:
    """The lost line is named."""
    planted.crates(
        [],
        [],
        base_files={"ext/schema.snapshot.sql": f"{FN_A}{FN_B}"},
        head_files={"ext/schema.snapshot.sql": "CREATE FUNCTION a();\n"},
    )
    done, _ = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        f"{LABEL}: ext/schema.snapshot.sql: lost CREATE FUNCTION b();",
        REMEDY,
    ]


def test_a_snapshot_that_gains_a_line(planted: Planted) -> None:
    """An added line is not a break."""
    planted.crates(
        [],
        [],
        base_files={"schema.snapshot.sql": "CREATE FUNCTION a();\n"},
        head_files={"schema.snapshot.sql": f"{FN_A}{FN_B}"},
    )
    done, _ = planted.run_check()
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == f"{LABEL}: schema.snapshot.sql: every line of the base kept\n"


def test_a_snapshot_no_longer_tracked(planted: Planted) -> None:
    """The file is gone from the head."""
    planted.crates(
        [],
        [],
        base_files={"ext/schema.snapshot.sql": "CREATE FUNCTION a();\n"},
        head_files={"ext/schema.snapshot.sql": None},
    )
    done, _ = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        (f"{LABEL}: ext/schema.snapshot.sql: tracked in the base and not in the head"),
        REMEDY,
    ]


def test_a_record_of_any_name_that_loses_a_line_is_red(planted: Planted) -> None:
    """A record of any name that loses a line is red, naming the line."""
    planted.crates(
        [],
        [],
        base_files={"core.snapshot.jsonl": '{"in":"a"}\n{"in":"b"}\n'},
        head_files={"core.snapshot.jsonl": '{"in":"a"}\n{"in":"c"}\n'},
    )
    done, _ = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        f'{LABEL}: core.snapshot.jsonl: lost {{"in":"b"}}',
        REMEDY,
    ]


def test_a_record_that_gains_a_line_is_green(planted: Planted) -> None:
    """An added line asks nothing, in a record named as only disk spells it."""
    record = "données d'été/core.snapshot.jsonl"
    planted.crates([], [], base_files={record: "a\n"}, head_files={record: "a\nb\n"})
    done, _ = planted.run_check()
    assert (done.returncode, done.stdout) == (
        0,
        f"{LABEL}: {record}: every line of the base kept\n",
    ), done.stderr


def test_a_record_no_longer_tracked_is_red(planted: Planted) -> None:
    """The change removes the tree's only record, and is no skip for it."""
    planted.merge({"core.snapshot.jsonl": "a\n"}, {"core.snapshot.jsonl": None})
    done, _ = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        f"{LABEL}: core.snapshot.jsonl: tracked in the base and not in the head",
        REMEDY,
    ]


def test_a_re_sorted_record_is_green(planted: Planted) -> None:
    """A record is a set of promises: a new order loses none."""
    planted.crates(
        [],
        [],
        base_files={"core.snapshot.jsonl": "a\nb\n"},
        head_files={"core.snapshot.jsonl": "b\na\n"},
    )
    done, _ = planted.run_check()
    assert (done.returncode, done.stdout) == (
        0,
        f"{LABEL}: core.snapshot.jsonl: every line of the base kept\n",
    ), done.stderr


@pytest.mark.parametrize(
    ("base", "head"),
    [
        pytest.param("a\r\nb\r\n", "a\nb\n", id="CRLF to LF"),
        pytest.param("a\nb\n", "a\r\nb\r\n", id="LF to CRLF"),
        pytest.param("a\rb\n", "a\nb\n", id="a lone CR to LF"),
        pytest.param("a\n\nb\n", "a\nb", id="an empty line and the last end gone"),
    ],
)
def test_a_record_whose_line_ends_change_is_green(
    base: str, head: str, planted: Planted
) -> None:
    """How a line ends is no promise, and neither is an empty line."""
    record = "core.snapshot.jsonl"
    planted.crates([], [], base_files={record: base}, head_files={record: head})
    done, _ = planted.run_check()
    assert (done.returncode, done.stdout) == (
        0,
        f"{LABEL}: {record}: every line of the base kept\n",
    ), done.stderr


@pytest.mark.parametrize(
    ("base", "lost"),
    [
        pytest.param("a\rb\n", "b", id="a carriage return alone ends a line"),
        pytest.param("a\nb\fa\n", "b\fa", id="a form feed is part of its line"),
    ],
)
def test_a_lost_line_is_named_whole(base: str, lost: str, planted: Planted) -> None:
    """The line ends where the engine ends it, and nowhere else."""
    record = "core.snapshot.jsonl"
    planted.crates([], [], base_files={record: base}, head_files={record: "a\n"})
    done, _ = planted.run_check()
    assert (done.returncode, done.stderr) == (
        1,
        f"{LABEL}: {record}: lost {lost}\n{REMEDY}\n",
    ), done.stdout


def test_a_record_of_lone_carriage_returns_is_read_as_stele_reads_it(
    planted: Planted,
) -> None:
    """Each one ends a line: the one line lost is named, and no other."""
    record = "core.snapshot.jsonl"
    planted.crates(
        [], [], base_files={record: "a\rb\rc\r"}, head_files={record: "c\ra\r"}
    )
    done, _ = planted.run_check()
    assert (done.returncode, done.stderr) == (
        1,
        f"{LABEL}: {record}: lost b\n{REMEDY}\n",
    ), done.stdout


def test_a_new_record_is_named(planted: Planted) -> None:
    """A record the base does not hold breaks nothing, and the next is read."""
    planted.crates(
        [],
        [],
        base_files={"b.snapshot.txt": "a\n"},
        head_files={"a.snapshot.txt": "a\n", "b.snapshot.txt": "a\nb\n"},
    )
    done, _ = planted.run_check()
    assert (done.returncode, done.stdout) == (
        0,
        (
            f"{LABEL}: a.snapshot.txt: new, nothing to break\n"
            f"{LABEL}: b.snapshot.txt: every line of the base kept\n"
        ),
    ), done.stderr


@pytest.mark.parametrize("name", ["core.jsonl", "snapshot.jsonl", "core.snapshot"])
def test_a_file_whose_name_lacks_snapshot_is_not_compared(
    name: str, planted: Planted
) -> None:
    """A file whose name lacks .snapshot. is not compared."""
    planted.crates([], [], base_files={name: "a\nb\n"}, head_files={name: "a\n"})
    done, _ = planted.run_check()
    assert (done.returncode, done.stdout) == (
        0,
        f"{LABEL}: no crate or changed record to hold\n",
    ), done.stderr


@pytest.mark.parametrize("cargo", [True, False], ids=["cargo", "no cargo"])
def test_a_record_and_no_cargo_toml_is_compared(
    planted: Planted, *, cargo: bool
) -> None:
    """A record and no Cargo.toml is compared, and cargo is not called.

    With no cargo on PATH it is not asked for either.
    """
    planted.merge({"core.snapshot.jsonl": "a\nb\n"}, {"core.snapshot.jsonl": "a\n"})
    if not cargo:
        planted.without_cargo()
    done, log = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        f"{LABEL}: core.snapshot.jsonl: lost b",
        REMEDY,
    ]
    assert log == []


def test_an_unchanged_record_and_no_cargo_toml_is_no_skip(planted: Planted) -> None:
    """The tree holds a record the change leaves alone: read, nothing to hold."""
    planted.merge({"core.snapshot.jsonl": "a\n"}, {"README.md": "x\n"})
    done, log = planted.run_check()
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        f"{LABEL}: no crate or changed record to hold\n",
        "",
    )
    assert log == []


def test_one_parent_is_red_by_name(planted: Planted) -> None:
    """HEAD is not a merge commit: there is no base to measure against."""
    planted.commit({"Cargo.toml": "[workspace]\n", "metadata.json": metadata()}, "x")
    planted.commit({"README.md": "y\n"}, "y")
    done, log = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        f"{LABEL}: HEAD has 1 parent(s), not 2 — the gate checks out the pull"
        " request's merge commit, whose first parent is the base it is"
        " measured against\n"
    )
    assert log == []


def test_no_cargo_toml_and_no_record_is_the_skip(planted: Planted) -> None:
    """Neither, in the head or its base: the skip line, before the title.

    The selection is the belt's (`cargo-manifests`, #2295); a vendored
    Cargo.toml is not the repository's.
    """
    planted.merge({"vendor/up/Cargo.toml": "[package]\n"}, {"core.jsonl": "a\n"})
    done, log = planted.run_check(None)
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        f"{LABEL}: no Cargo.toml or compatibility record tracked, skipped\n",
        "",
    )
    assert log == []


def test_nothing_to_hold_is_said(planted: Planted) -> None:
    """A workspace with no crate and no record: one line, green."""
    planted.crates([], [])
    done, log = planted.run_check()
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == f"{LABEL}: no crate or changed record to hold\n"
    assert measurements(log) == []


def test_no_cargo_is_red_by_name(planted: Planted) -> None:
    """A tracked Cargo.toml and no cargo on PATH: the pin to add."""
    planted.crates([package("core")], [package("core")])
    planted.without_cargo()
    done, log = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == standins.refused(LABEL, "cargo")
    assert log == []


def test_one_parent_and_no_cargo_are_both_named(planted: Planted) -> None:
    """A non-merge HEAD does not hide a missing cargo: both, one red."""
    planted.commit({"Cargo.toml": "[workspace]\n", "metadata.json": metadata()}, "x")
    planted.commit({"README.md": "y\n"}, "y")
    planted.without_cargo()
    planted.enter()
    with pytest.RaisesGroup(
        pytest.RaisesExc(
            findings.RefusedError, match=r"^HEAD has 1 parent\(s\), not 2"
        ),
        pytest.RaisesExc(findings.RefusedError, match=r"^mise names no cargo"),
        match=r"^HEAD or cargo cannot be measured$",
    ):
        break_check.main([])
    done, log = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        f"{LABEL}: HEAD has 1 parent(s), not 2 — the gate checks out the pull"
        " request's merge commit, whose first parent is the base it is"
        " measured against\n" + standins.refused(LABEL, "cargo")
    )
    assert log == []


def test_a_head_cargo_cannot_read_raises_its_status(planted: Planted) -> None:
    """Cargo's own refusal is the status, and nothing is measured."""
    planted.crates([package("core")], [package("core")])
    planted.git("rm", "-q", "metadata.json")
    planted.git("commit", "-q", "--amend", "--no-edit")
    planted.enter()
    with pytest.raises(findings.RefusedError) as failed:
        break_check.main([])
    assert (str(failed.value), failed.value.status) == (
        f"{support.METADATA} exited 1",
        1,
    )
    assert not planted.capfd.readouterr().out
    assert measurements(planted.log.read_text().splitlines()) == []


def test_a_base_cargo_cannot_read_raises_its_status(planted: Planted) -> None:
    """The base's refusal too: an unread base is never a new workspace."""
    planted.merge(
        {"Cargo.toml": "[workspace]\n"}, {"metadata.json": metadata(package("core"))}
    )
    planted.enter()
    with pytest.raises(findings.RefusedError) as failed:
        break_check.main([])
    assert (str(failed.value), failed.value.status) == (
        f"{support.METADATA} exited 1",
        1,
    )
    assert not planted.capfd.readouterr().out
    assert measurements(planted.log.read_text().splitlines()) == []


def test_an_unset_body_declares_nothing(planted: Planted) -> None:
    """No PR_BODY at all is no body: measured, not declared."""
    planted.crates([package("core")], [package("core")])
    done, _ = planted.run_check("feat: x", None)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == (
        f"{LABEL}: measuring core against HEAD^1\n{LABEL}: core: no break\n"
    )


def test_an_unset_body_is_handed_to_stele_empty(
    planted: Planted, store: standins.Store
) -> None:
    """The message ends at its blank line: no word stands in for the body."""
    planted.crates([package("core")], [package("core")])
    store.plant(
        planted.tmp / "bin" / "stele",
        '#!/bin/sh\ncat "$4" > "${PLANT_LOG}.message"\n',
    )
    done, _ = planted.run_check("feat: x", None)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (planted.tmp / "log.message").read_bytes() == b"feat: x\n\n"


def test_a_removed_unpublished_crate_is_no_break(planted: Planted) -> None:
    """A `publish = false` crate was never judged, so removing it breaks nothing."""
    planted.crates([package("core"), package("private", publish=[])], [package("core")])
    done, log = planted.run_check()
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == (
        f"{LABEL}: measuring core against HEAD^1\n{LABEL}: core: no break\n"
    )
    assert measurements(log) == [measured("core")]


def test_every_break_is_kept(planted: Planted) -> None:
    """A removed crate, a lost feature and a lost line: each named."""
    planted.crates(
        [package("gone"), package("ext", majors=(14, 15))],
        [package("ext", majors=(15,))],
        base_files={"schema.snapshot.sql": f"{FN_A}{FN_B}"},
        head_files={"schema.snapshot.sql": FN_A},
    )
    done, _ = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        (
            f"{LABEL}: gone: judged in the base and not in the head —"
            " crate removed or renamed"
        ),
        f"{LABEL}: ext: feature pg14 removed",
        f"{LABEL}: schema.snapshot.sql: lost CREATE FUNCTION b();",
        REMEDY,
    ]


def test_a_red_verdict_raises_each_refusal_and_its_remedy(planted: Planted) -> None:
    """What could not be measured, what broke, then the remedy of each."""
    both = [package("a"), package("b")]
    planted.crates(both, both)
    planted.red("a", 100)
    planted.red("b", 1)
    planted.enter()
    with pytest.RaisesGroup(*(findings.RefusedError,) * 4) as raised:
        break_check.main([])
    assert raised.value.message == "the change breaks or was not measured"
    assert [str(refused) for refused in raised.value.exceptions] == [
        "could not be measured (cargo-semver-checks exited 1)",
        "cargo-semver-checks measured a break (above)",
        REMEDY.removeprefix(f"{LABEL}: "),
        UNMEASURED.removeprefix(f"{LABEL}: "),
    ]


def test_every_snapshot_is_held(planted: Planted) -> None:
    """One snapshot gone does not stop the next being read."""
    planted.crates(
        [],
        [],
        base_files={
            "a/schema.snapshot.sql": FN_A,
            "b/schema.snapshot.sql": f"{FN_A}{FN_B}",
        },
        head_files={"a/schema.snapshot.sql": None, "b/schema.snapshot.sql": FN_A},
    )
    done, _ = planted.run_check()
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr.splitlines() == [
        f"{LABEL}: a/schema.snapshot.sql: tracked in the base and not in the head",
        f"{LABEL}: b/schema.snapshot.sql: lost CREATE FUNCTION b();",
        REMEDY,
    ]


def test_a_git_that_fails_ends_the_run(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refusal from git is raised, never read as empty output."""
    monkeypatch.chdir(planted.tree)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not read no-such-ref:x \(exit 128\): ",
    ):
        break_check.shown("no-such-ref:x")


def test_a_base_git_cannot_read_is_named_by_what_was_asked(planted: Planted) -> None:
    """A root commit has no HEAD^1: no read of the base is taken as empty."""
    planted.commit({"a": "x\n"}, "chore: root")
    planted.enter()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not compare the records with the base's \(exit 128\): ",
    ):
        break_check.snapshots(break_check.Verdict([]))
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the head's and the base's records \(exit 128\): ",
    ):
        break_check.recorded()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not archive the base \(exit 128\): fatal: ",
    ):
        break_check.workspaces(planted.tmp)


def test_a_line_is_flushed_as_it_is_said(
    flushed: Callable[[], support.Flushed],
) -> None:
    """Each of the task's lines is out before any command's own output."""
    out = flushed()
    break_check.say("measuring core against HEAD^1")
    assert out.at == [f"{LABEL}: measuring core against HEAD^1\n"]


def test_a_name_cannot_begin_a_workflow_command(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A record's name holding a newline and a command is one line (#3700)."""
    break_check.say("x: a\n::error::planted")
    assert capfd.readouterr().out == f"{LABEL}: x: a\\n::error::planted\n"


def member(name: str, features: object = None, *, member_id: object = "") -> object:
    """Write one package record of a metadata document.

    Returns:
        The record; `features` absent when None.

    """
    record: dict[str, object] = {"name": name, "id": member_id or name}
    if features is not None:
        record["features"] = features
    return record


@pytest.mark.parametrize(
    ("document", "keys"),
    [
        pytest.param(
            {
                "packages": [member("core", {"b": [], "a": []})],
                "workspace_members": ["core"],
            },
            ["a", "b"],
            id="sorted",
        ),
        pytest.param(
            {"packages": [member("core", {"a": []})]}, [], id="no members listed"
        ),
        pytest.param(
            {"packages": [member("core")], "workspace_members": ["core"]},
            [],
            id="no features",
        ),
        pytest.param(
            {
                "packages": [member("core", {"a": []}, member_id="dep")],
                "workspace_members": ["core"],
            },
            [],
            id="a namesake outside the workspace",
        ),
        pytest.param(
            {
                "packages": [
                    member("core", {"a": []}, member_id="one"),
                    member("core", {"b": []}, member_id="two"),
                ],
                "workspace_members": ["one", "two"],
            },
            ["a", "b"],
            id="each member of the name, as jq lists them",
        ),
        pytest.param(
            {
                "packages": [member("core", {"a": []}, member_id=["core"])],
                "workspace_members": [{}, "core"],
            },
            [],
            id="an id that is a list",
        ),
    ],
)
def test_features(document: object, keys: list[str]) -> None:
    """A member's `[features]` keys, from the workspace's members only."""
    assert break_check.features(document, "core") == keys


@pytest.mark.parametrize(
    ("document", "message"),
    [
        pytest.param([], "the metadata is not an object", id="not an object"),
        pytest.param(
            {"packages": [], "workspace_members": {}}, "members is not a list"
        ),
        pytest.param({"packages": {}}, "packages is not a list", id="packages"),
        pytest.param({"packages": [1]}, "packages[0] is not an object", id="a package"),
        pytest.param(
            {"packages": [member("core", [])], "workspace_members": ["core"]},
            "core is not an object",
            id="features",
        ),
    ],
)
def test_a_malformed_document_is_named(document: object, message: str) -> None:
    """Each part that is the wrong shape is refused by name."""
    with pytest.raises(decoded.UndecodableError) as refused:
        break_check.features(document, "core")
    assert str(refused.value) == message


# The declarations the engine is asked about: a title and body, and
# whether the pull request declares a break.
DECLARATIONS: dict[str, tuple[str, str, bool]] = {
    "bang": ("feat!: x", "", True),
    "bang after a scope": ("feat(scope)!: x", "", True),
    "footer": ("feat: x", "Why.\n\nBREAKING CHANGE: x is gone.", True),
    "hyphened footer after another": ("feat: x", "Refs #1\nBREAKING-CHANGE: y", True),
    "nothing": ("feat: x", "", False),
    "lower-case footer": ("feat: x", "breaking change: x is gone.", False),
    "a bang in the description": ("feat: x! y", "", False),
    "the first colon ends the header": ("feat!: a: b", "", True),
    "a later colon is description": ("feat: a!: b", "", False),
    "a CRLF body's footer": ("feat: x", "Why.\r\n\r\nBREAKING CHANGE: y\r\n", True),
    "a lone CR opens the footer's line": (
        "feat: x",
        "Why.\r\n\rBREAKING CHANGE: y",
        False,
    ),
    "a break whose text starts under its token is declared": (
        "feat: x",
        "Why.\n\nBREAKING CHANGE:\nx is gone.",
        True,
    ),
    "a title that is not conventional declares nothing": (
        "Remove x",
        "BREAKING CHANGE: x is gone.",
        False,
    ),
    "a body that is not UTF-8": ("feat: x", "\udcff\n\nBREAKING CHANGE: y", True),
}


@pytest.mark.parametrize(
    ("title", "body", "breaking"),
    [pytest.param(*row, id=name) for name, row in DECLARATIONS.items()],
)
def test_the_reading(title: str, body: str, *, breaking: bool) -> None:
    """Each declaration, as the belt's stele reads it."""
    assert break_check.declared(title, body) is breaking


def test_no_stele_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A belt with no stele cannot read a declaration, so none is judged."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as refused:
        break_check.declared("feat!: x", "")
    assert str(refused.value) == "stele is not on PATH"


def test_a_stele_that_fails_is_red_in_its_own_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """A failed stele is never a "not declared", whatever it printed first."""
    store.plant(tmp_path / "stele", STELE_STUB)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as refused:
        break_check.declared("feat!: x", "")
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        "stele derive commit exited 2",
        ("no such mode", "see help"),
        2,
    )
