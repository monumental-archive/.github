"""Table tests for belt/own_audits.py, the `audit` task (#704, #2191).

A row per branch, each asserting its message: a belt config
missing, not TOML, or defining no audit task, a task list mise cannot
give or that does not decode, no task of the repository's own, an
own task mise hides, every
own task green, a red one beside a green one (both run), and a stray
argument. Each refusal is raised by the reader that finds it, and
written once, by the launcher (#2706). One row reads the real belt
config, through belt/tree.py, so the belt's own audit tasks are what is
subtracted. The belt is belt/tree.py's `MISE`, planted on the module,
and one row shows the environment's ORG_BELT_DIR is not read (#2638).
The row that runs the task's file is tests/repo/test_own_audits.py's.

mise is a stand-in first on PATH (support.mise_stub): it lists what the
row names, and records each task it is asked to run.
"""

import json
import os
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, own_audits, tree
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "audit"
BELT_AUDITS = ("audit:fuzz", "audit:mutants")
CONFIG = '[tasks."audit:fuzz"]\nrun = "x"\n\n[tasks."audit:mutants"]\nrun = "x"\n'
SKIPPED = "audit: no repo-defined audit:* tasks, skipped"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


class Planted:
    """A planted belt config and a stand-in mise; the command's verdict."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Plant a belt config defining two audit tasks."""
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.belt = tmp_path / "belt"
        self.belt.mkdir()
        self.config = self.belt / "config.toml"
        self.config.write_text(CONFIG)
        self.bin = tmp_path / "bin"
        monkeypatch.setattr(own_audits, "MISE", self.belt)

    def mise(self, listing: str, *, status: int = 0, red: tuple[str, ...] = ()) -> None:
        """Put a stand-in mise first on PATH."""
        support.mise_stub(self.bin, listing, status=status, red=red)
        self.monkeypatch.setenv("PATH", f"{self.bin}:{os.environ['PATH']}")

    def ran(self) -> list[str]:
        """Name the tasks the stand-in ran.

        Returns:
            Each, in order.

        """
        log = self.bin / "ran"
        return log.read_text().splitlines() if log.exists() else []


def run(
    capfd: pytest.CaptureFixture[str], argv: tuple[str, ...] = ()
) -> tuple[int, list[str], list[str]]:
    """Call the command's main in this process, ended as the launcher ends it.

    Returns:
        Its status, then its stdout and stderr lines.

    """
    status = launcher.ended(lambda: own_audits.main(list(argv)))
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


@pytest.fixture
def planted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch)


def test_the_variable_is_not_read(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ORG_BELT_DIR and ORG_CANON_DIR naming an empty tree: the planted belt."""
    empty = planted.tmp / "empty"
    empty.mkdir()
    monkeypatch.setenv("ORG_BELT_DIR", str(empty))
    monkeypatch.setenv("ORG_CANON_DIR", str(empty))
    planted.mise(support.listing(*BELT_AUDITS, "audit:custom"))
    status, out, err = run(capfd)
    assert (status, err) == (0, [])
    assert out == [
        "audit: running audit:custom",
        "audit: 1 repo-defined audit task(s), all green",
    ]
    assert planted.ran() == ["audit:custom"]


def test_a_missing_belt_config_is_refused(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No config.toml in the belt: refused, nothing called the repo's own."""
    planted.config.unlink()
    planted.mise(support.listing("audit:custom"))
    status, out, err = run(capfd)
    assert (status, out) == (1, [])
    assert err == [
        f"audit: {planted.config} missing — the belt's own task list is what",
        "  every other audit task is measured against; without it nothing can be",
        "  called this repository's own",
    ]
    assert planted.ran() == []


def test_a_belt_config_not_toml_is_refused(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A config that is not TOML: refused by name, with the decoder's fault."""
    planted.config.write_text("[tasks\n")
    planted.mise(support.listing("audit:custom"))
    status, out, err = run(capfd)
    assert (status, out, len(err)) == (1, [], 1)
    assert err[0].startswith(f"audit: {planted.config} is not TOML: "), err
    assert planted.ran() == []


@pytest.mark.parametrize(
    "text",
    ['[tasks."lint:x"]\nrun = "x"\n', 'tasks = "audit:x"\n', ""],
    ids=["no-audit-task", "tasks-not-a-table", "empty"],
)
def test_a_belt_config_with_no_audit_task_is_refused(
    planted: Planted, text: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Zero belt audit tasks: the file is not the one meant; refused."""
    planted.config.write_text(text)
    planted.mise(support.listing("audit:custom"))
    status, out, err = run(capfd)
    assert (status, out) == (1, [])
    assert err == [
        f"audit: no audit:* tasks found in {planted.config} — the belt config is",
        "  unreadable or has changed shape; refusing to call every audit task this",
        "  repository's own",
    ]
    assert planted.ran() == []


def refusal(refused: findings.RefusedError) -> tuple[str, tuple[str, ...], str, int]:
    """Read what a refusal carries.

    Returns:
        Its words, its detail, its subject and its status.

    """
    return str(refused), refused.detail, refused.subject, refused.status


def test_a_missing_belt_config_is_raised_by_its_reader(planted: Planted) -> None:
    """`belt_audits` raises the refusal; it writes nothing itself."""
    planted.config.unlink()
    with pytest.raises(findings.RefusedError) as refused:
        own_audits.belt_audits(planted.config)
    assert refusal(refused.value) == (
        f"{planted.config} missing — the belt's own task list is what",
        (
            "every other audit task is measured against; without it nothing can be",
            "called this repository's own",
        ),
        "",
        1,
    )


def test_a_belt_config_with_no_audit_task_is_raised_by_its_reader(
    planted: Planted,
) -> None:
    """`belt_audits` raises: no audit task is not an empty set."""
    planted.config.write_text("")
    with pytest.raises(findings.RefusedError) as refused:
        own_audits.belt_audits(planted.config)
    assert refusal(refused.value) == (
        f"no audit:* tasks found in {planted.config} — the belt config is",
        (
            "unreadable or has changed shape; refusing to call every audit task this",
            "repository's own",
        ),
        "",
        1,
    )


def test_a_failed_listing_is_raised_by_its_reader(planted: Planted) -> None:
    """`listed` raises mise's words and why no list is the answer."""
    planted.mise(support.listing("audit:custom"), status=3)
    with pytest.raises(findings.RefusedError) as refused:
        own_audits.listed()
    assert refusal(refused.value) == (
        "'mise tasks ls --hidden --json' failed (exit 3) — refusing to report an empty",
        ("audit set, which would read as 'this repository defines none'",),
        "",
        1,
    )


def test_a_failed_listing_is_refused(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A listing mise cannot give: refused, never an empty set."""
    planted.mise(support.listing("audit:custom"), status=3)
    status, out, err = run(capfd)
    assert (status, out) == (1, [])
    assert err == [
        (
            "audit: 'mise tasks ls --hidden --json' failed (exit 3) — refusing"
            " to report an empty"
        ),
        "  audit set, which would read as 'this repository defines none'",
    ]
    assert planted.ran() == []


@pytest.mark.parametrize(
    "listing",
    ["not json", '{"name": "audit:x"}', '[{"nom": "audit:x"}]', '[{"name": 1}]'],
    ids=["not-json", "not-an-array", "no-name", "name-not-a-string"],
)
def test_an_unreadable_listing_is_refused(
    planted: Planted, listing: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A listing that does not decode to named tasks: refused, with why."""
    planted.mise(listing)
    status, out, err = run(capfd)
    assert (status, out, len(err)) == (1, [], 2)
    unread = "audit: 'mise tasks ls --hidden --json' printed no task listing: "
    assert err[0].startswith(unread), err
    assert err[1].startswith("  "), err
    assert planted.ran() == []


def test_no_own_task_is_skipped(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only the belt's audit tasks, and others: skipped, nothing run."""
    planted.mise(support.listing(*BELT_AUDITS, "lint:x", "audit"))
    status, out, err = run(capfd)
    assert (status, out, err) == (0, [SKIPPED], [])
    assert planted.ran() == []


def test_an_own_task_mise_hides_is_not_run(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A hidden own audit task is not listed, as `mise tasks ls` hides it."""
    entries: list[dict[str, object]] = [{"name": n} for n in BELT_AUDITS]
    entries.append({"name": "audit:hidden", "hide": True})
    planted.mise(json.dumps(entries))
    status, out, err = run(capfd)
    assert (status, out, err) == (0, [SKIPPED], [])
    assert planted.ran() == []


def test_every_own_task_runs_green(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Own tasks, a two-colon name among them, each run once, sorted."""
    own = ("audit:web:links", "audit:custom")
    planted.mise(support.listing(*own, *BELT_AUDITS, "audit:custom"))
    status, out, err = run(capfd)
    assert (status, err) == (0, [])
    assert out == [
        "audit: running audit:custom",
        "audit: running audit:web:links",
        "audit: 2 repo-defined audit task(s), all green",
    ]
    assert planted.ran() == ["audit:custom", "audit:web:links"]


def test_each_running_line_reaches_the_log_before_its_task(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """The line naming a task is flushed before the task writes its own."""
    planted.mise(support.listing("audit:a", "audit:b"))
    out = flushed()
    assert own_audits.main([]) == 0
    assert out.at == [
        "audit: running audit:a\n",
        "audit: running audit:a\naudit: running audit:b\n",
    ]


def test_a_red_task_hides_none_of_the_rest(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every own task runs; the red ones are named after, and it is red."""
    planted.mise(
        support.listing("audit:a", "audit:b", "audit:c"), red=("audit:a", "audit:c")
    )
    status, out, err = run(capfd)
    assert status == 1
    assert out == [f"audit: running audit:{t}" for t in "abc"]
    assert err == ["audit: repo-defined audit task(s) failed: audit:a audit:c"]
    assert planted.ran() == ["audit:a", "audit:b", "audit:c"]


def test_the_real_belt_config_is_subtracted(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Against the belt's own config: every belt audit task is not the repo's."""
    config = decoded.load_toml((tree.MISE / "config.toml").read_bytes())
    tasks = decoded.as_object(config["tasks"], "tasks")
    belt = [t for t in tasks if t.startswith("audit:")]
    planted.mise(support.listing(*belt, "audit:custom"))
    monkeypatch.setattr(own_audits, "MISE", tree.MISE)
    assert own_audits.tasks() == ["audit:custom"]
    assert capfd.readouterr().err == ""


def test_a_stray_argument_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An argument: argparse refuses, exit 2, nothing run."""
    planted.mise(support.listing("audit:custom"))
    with pytest.raises(SystemExit) as ended:
        run(capfd, ("audit:custom",))
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert (
        err.splitlines()[-1]
        == "belt own-audits: error: unrecognized arguments: audit:custom"
    )
    assert planted.ran() == []


def test_the_help_names_the_command_and_its_purpose(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is argparse's, for `belt own-audits`."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        own_audits.main(["--help"])
    out, _err = capfd.readouterr()
    assert ended.value.code == 0
    assert out == (
        "usage: belt own-audits [-h]\n\n"
        "Run this repository's own audit:* tasks\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )
