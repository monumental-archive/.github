"""Table tests for lint:biome-domains (#2191).

Each row stands in its own git tree with the two tables and the org
config planted and tracked, and a stub `biome` first on PATH that
answers `--version` and `explain RULE` from the row's own answers, then
asserts the exit status and every line printed: no biome, each way a
domain row or a nursery row disagrees with biome, the two directions of
nursery drift, a config that is not JSON, no nursery table, and the
pass. Two rows run the task's own file: its skip with no domain table,
and its one belt start; the rest call the command's `main` in this
process.
"""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import biome_domains
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:biome-domains"
VERSION = "2.5.7"
DOMAINS = "mise/biome-domains.tsv"
NURSERY = "mise/biome-nursery-domains.tsv"
CONFIG = "mise/biome-org.json"
ARGV = [DOMAINS, NURSERY, CONFIG]
DOMAIN_TABLE = """\
# a comment naming nothing
react\tidentity\tuseHook\treact,preact

project\torg\tnoCycles
"""
NURSERY_TABLE = "# rule, domain\nnoA\treact\nnoB\t-\n"
DOMAINS_ADVICE = (
    "  re-derive it from `biome explain` — a repo claims domains through this file"
)
NURSERY_ADVICE = (
    "  re-derive it from `biome explain` — a wrong row is a rule in the wrong repo"
)
STUB = """\
import json, pathlib, sys
said = json.loads(pathlib.Path(__file__).with_name("answers.json").read_text())
if sys.argv[1:] == ["--version"]:
    sys.stdout.write(said["version"])
    sys.exit(0)
text = said["explain"].get(sys.argv[2])
if text is None:
    sys.stderr.write("no such rule\\n")
    sys.exit(1)
sys.stdout.write(text)
"""


def explanation(domain: str = "", triggers: tuple[str, ...] = ()) -> str:
    """Write what `biome explain` prints, as far as this reads it.

    A `- Name:` line under Summary comes first, which is not a domain,
    and a second domain with its own triggers follows, which is not read.

    Returns:
        The text.

    """
    text = "Summary\n\n- Name: decoy\n- No fix available.\n\n"
    if domain:
        text += f"Domains\n\n- Name: {domain}\n- The rule is recommended\n"
        if triggers:
            text += "- The rule is enabled when one of these dependencies"
            text += " are detected:\n"
            text += "".join(f"  - {t}\n" for t in triggers)
        text += "\n- Name: second\n- The rule is enabled when one of these"
        text += " dependencies are detected:\n  - second@>=1.0.0\n"
    return f"{text}\nDescription\n\n- Name: prose\n"


AGREED = {
    "useHook": explanation("react", ("react@>=16.0.0", "preact@>=10.0.0")),
    "noCycles": explanation("project"),
    "noA": explanation("react"),
    "noB": explanation(),
}


class Planted:
    """A tracked tree with both tables and the config, and a stub biome."""

    def __init__(self, root: Path, stubs: Path) -> None:
        """Plant tables and answers that agree, and track the tree."""
        self.root = root
        self.stubs = stubs
        self.answers: dict[str, str] = dict(AGREED)
        self.version = f"Version: {VERSION}\n"
        self.write(DOMAINS, DOMAIN_TABLE)
        self.write(NURSERY, NURSERY_TABLE)
        self.name(["noA", "noB"])
        biome = stubs / "biome"
        biome.write_text(f"#!{sys.executable}\n{STUB}", encoding="utf-8")
        biome.chmod(0o755)
        self.answer()

    def write(self, name: str, text: str) -> None:
        """Write one file of the tree."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def name(self, rules: list[str]) -> None:
        """Write the org config, naming these nursery rules."""
        doc = {"linter": {"rules": {"nursery": dict.fromkeys(rules, "error")}}}
        self.write(CONFIG, json.dumps(doc))

    def answer(self) -> None:
        """Write what the stub biome answers."""
        said = {"version": self.version, "explain": self.answers}
        (self.stubs / "answers.json").write_text(json.dumps(said), encoding="utf-8")


@fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> Planted:
    """Stand each row in its own tracked tree, its stub biome on PATH.

    Returns:
        The row's Planted.

    """
    as_task(TASK)
    tree = tmp_path / "tree"
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    here = Planted(tree, stubs)
    track(tree)
    monkeypatch.chdir(tree)
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ.get('PATH', '')}")
    return here


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], list[str]]:
    """Run the command on the planted tree.

    Returns:
        Its status, and the lines of its stdout and stderr.

    """
    status = biome_domains.main(ARGV)
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


def domain_red(*lines: str) -> tuple[int, list[str], list[str]]:
    """Expect the domain table's finding with these rows.

    Returns:
        The status and lines the command should give.

    """
    head = f"{TASK}: the table no longer matches the pinned biome"
    return 1, [], [head, *(f"  {line}" for line in lines), DOMAINS_ADVICE]


def nursery_red(*lines: str) -> tuple[int, list[str], list[str]]:
    """Expect the nursery table's finding with these rows.

    Returns:
        The status and lines the command should give.

    """
    head = f"{TASK}: the nursery table no longer matches the pinned biome"
    return 1, [], [head, *(f"  {line}" for line in lines), NURSERY_ADVICE]


@pytest.mark.usefixtures("planted")
def test_agreeing_tables_pass(capfd: pytest.CaptureFixture[str]) -> None:
    """Both tables agree: both counts and the version; no Summary decoy read."""
    said = f"{TASK}: 2 domains and 2 nursery rules agree with biome {VERSION}"
    assert run(capfd) == (0, [said], [])


def test_no_biome_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No biome on PATH: red by name, before any row is read."""
    monkeypatch.setenv("PATH", str(planted.stubs / "none"))
    assert run(capfd) == (1, [], [f"{TASK}: biome missing from the belt"])


def test_an_unknown_domain_rule_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A row whose rule biome does not know: the row and the rule named."""
    del planted.answers["noCycles"]
    planted.answer()
    want = domain_red("project: biome does not know the rule noCycles")
    assert run(capfd) == want


@pytest.mark.parametrize(
    ("domain", "said"),
    [pytest.param("next", "next", id="moved"), pytest.param("", "none", id="none")],
)
def test_a_moved_domain_is_red(
    domain: str, said: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A row's rule reports another domain, or none: what biome says now."""
    planted.answers["noCycles"] = explanation(domain)
    planted.answer()
    want = domain_red(f'project: noCycles now reports domain "{said}"')
    assert run(capfd) == want


def test_changed_triggers_are_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An identity row's triggers changed: both lists, versions dropped."""
    planted.answers["useHook"] = explanation("react", ("react@>=17.0.0",))
    planted.answer()
    want = domain_red('react: triggers are now "react", the table says "react,preact"')
    assert run(capfd) == want


def test_a_bumped_floor_is_not_a_change(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only the floors moved, and an org row grew triggers: still agreed."""
    planted.answers["useHook"] = explanation(
        "react", ("react@>=19.0.0", "preact@>=11.0.0")
    )
    planted.answers["noCycles"] = explanation("project", ("anything@>=1.0.0",))
    planted.answer()
    assert run(capfd)[0] == 0


def test_every_disagreeing_row_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two rows wrong: both named in table order, the nursery never read."""
    planted.answers = {}
    planted.answer()
    planted.write(NURSERY, "not\ta\ttable\n")
    want = domain_red(
        "react: biome does not know the rule useHook",
        "project: biome does not know the rule noCycles",
    )
    assert run(capfd) == want


@pytest.mark.usefixtures("planted")
def test_no_nursery_table_counts_the_domains(capfd: pytest.CaptureFixture[str]) -> None:
    """No tracked nursery table, though a file stands there: the domains only."""
    subprocess.run(
        [support.tool("git"), "rm", "-q", "--cached", NURSERY],
        env=support.environment(),
        check=True,
    )
    said = f"{TASK}: 2 domains agree with biome {VERSION}; no nursery table"
    assert run(capfd) == (0, [said], [])


def test_drift_names_both_directions_grouped(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each side's rule named, every enforced one before every mapped one.

    `noA` sorts before `noZ`, so a merged sorted list would put the
    table's rule first: the finding still groups the config's ahead.
    A rule the table lists twice is mapped once more than it is enforced.
    """
    planted.name(["noB", "noZ"])
    planted.write(NURSERY, "noA\treact\nnoB\t-\nnoB\t-\n")
    assert run(capfd) == (
        1,
        [],
        [
            f"{TASK}: the nursery table and the org config name different rules",
            "  enforced but unmapped: noZ",
            "  mapped but not enforced: noA",
            "  mapped but not enforced: noB",
            (
                "  an unmapped rule escapes its domain and runs in every repo"
                " whatever the repo is"
            ),
        ],
    )


def test_a_config_with_no_nursery_maps_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A config with no nursery block: every table row is unenforced."""
    planted.write(CONFIG, "{}")
    status, out, err = run(capfd)
    assert (status, out) == (1, [])
    assert err[1:3] == [
        "  mapped but not enforced: noA",
        "  mapped but not enforced: noB",
    ]


def test_a_config_that_is_not_json_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The org config does not decode: red, the file and the fault named."""
    planted.write(CONFIG, "not json")
    want = f"{TASK}: {CONFIG}: Expecting value: line 1 column 1 (char 0)"
    assert run(capfd) == (1, [], [want])


def test_an_unknown_nursery_rule_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A nursery rule biome does not know: the rule named."""
    del planted.answers["noB"]
    planted.answer()
    assert run(capfd) == nursery_red("noB: biome does not know it")


def test_a_moved_nursery_rule_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nursery rules whose domain moved, to none and to one: both named."""
    planted.answers["noA"] = explanation()
    planted.answers["noB"] = explanation("vue")
    planted.answer()
    assert run(capfd) == nursery_red(
        'noA: biome says domain "-", the table says "react"',
        'noB: biome says domain "vue", the table says "-"',
    )


def test_the_version_is_the_second_word(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`biome --version` printing one word: the count, with no version."""
    planted.version = "nightly\n"
    planted.answer()
    said = f"{TASK}: 2 domains and 2 nursery rules agree with biome "
    assert run(capfd) == (0, [said], [])


def test_no_config_argument_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two arguments: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        biome_domains.main([DOMAINS, NURSERY])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt biome-domains: error: the following arguments are required: CONFIG"
    )


def task_env(planted: Planted, env: support.Env) -> dict[str, str]:
    """Give the task's file what mise gives it, the stub biome first on PATH.

    Returns:
        The environment.

    """
    return env(
        ORG_CANON_DIR=str(support.CANON),
        ORG_PYTHON=sys.executable,
        PATH=f"{planted.stubs}{os.pathsep}{env().get('PATH', '')}",
    )


def test_the_task_skips_with_no_domain_table(
    planted: Planted, env: support.Env, task_run: support.TaskRunner
) -> None:
    """No tracked domain table: the task's file says it skipped."""
    subprocess.run(
        [support.tool("git"), "rm", "-q", "--cached", DOMAINS],
        env=support.environment(),
        check=True,
    )
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        env=task_env(planted, env) | as_mise.env,
        cwd=planted.root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.splitlines() == [
        f"{TASK}: the domain table is delivered, not tracked here, skipped"
    ]


def test_the_task_starts_the_belt(
    planted: Planted, env: support.Env, task_run: support.TaskRunner
) -> None:
    """A tracked domain table: the task's file runs the command on the tree."""
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        env=task_env(planted, env) | as_mise.env,
        cwd=planted.root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.splitlines() == [
        f"{TASK}: 2 domains and 2 nursery rules agree with biome {VERSION}"
    ]
