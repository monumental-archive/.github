"""Table tests for lint:biome-domains (#2191).

Each row stands in its own git tree with the two tables and the org
config planted and tracked, and a stub `biome` first on PATH that
answers `--version` and `explain RULE` from the row's own answers, then
asserts the exit status and every line printed: no biome, each way a
domain row or a nursery row disagrees with biome, the two directions of
nursery drift, a config that is not JSON, no nursery table, and the
pass. Each refusal of the typed table readers and each branch of the
version reader has its own row (#2448), each a `findings.RefusedError`.
Every row calls the command's `main` in this process, ended as the
launcher ends it; the task's file starting the command is
tests/repo/test_biome_domains.py's.
"""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import biome_domains, decoded, findings, launcher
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
    sys.exit(said["status"])
if sys.argv[1] != "explain":
    sys.exit(2)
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
        self.status = 0
        self.write(DOMAINS, DOMAIN_TABLE)
        self.write(NURSERY, NURSERY_TABLE)
        self.name(["noA", "noB"])
        biome = stubs / "biome"
        biome.write_text(f"#!{sys.executable}\n{STUB}")
        biome.chmod(0o755)
        self.answer()

    def write(self, name: str, text: str) -> None:
        """Write one file of the tree."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def name(self, rules: list[str]) -> None:
        """Write the org config, naming these nursery rules."""
        doc = {"linter": {"rules": {"nursery": dict.fromkeys(rules, "error")}}}
        self.write(CONFIG, json.dumps(doc))

    def answer(self) -> None:
        """Write what the stub biome answers."""
        said = {"version": self.version, "status": self.status}
        said["explain"] = self.answers
        (self.stubs / "answers.json").write_text(json.dumps(said))


@pytest.fixture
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
    status = launcher.ended(lambda: biome_domains.main(ARGV))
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
    monkeypatch.setenv("PATH", support.git_only(planted.stubs / "none"))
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
    """Two rows wrong: both named in table order."""
    del planted.answers["useHook"]
    del planted.answers["noCycles"]
    planted.answer()
    want = domain_red(
        "react: biome does not know the rule useHook",
        "project: biome does not know the rule noCycles",
    )
    assert run(capfd) == want


@pytest.mark.usefixtures("planted")
def test_no_nursery_table_counts_the_domains(capfd: pytest.CaptureFixture[str]) -> None:
    """No tracked nursery table, though a file stands there: the domains only."""
    subprocess.run(
        ["git", "rm", "-q", "--cached", NURSERY],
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


# A finding hides no other check that can run without it (#2500).
def test_a_domain_finding_does_not_hide_the_nursery(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A moved domain and an unknown nursery rule: both findings, red once."""
    planted.answers["noCycles"] = explanation("next")
    del planted.answers["noB"]
    planted.answer()
    status, out, err = domain_red('project: noCycles now reports domain "next"')
    nursery = nursery_red("noB: biome does not know it")[2]
    assert run(capfd) == (status, out, [*err, *nursery])


def test_a_malformed_domain_table_does_not_hide_the_nursery(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A domain row of the wrong shape and an unknown nursery rule: both."""
    planted.write(DOMAINS, "react\n")
    del planted.answers["noB"]
    planted.answer()
    refused = f"{TASK}: {DOMAINS}:1: the second column is identity or org: react"
    nursery = nursery_red("noB: biome does not know it")[2]
    assert run(capfd) == (1, [], [refused, *nursery])


def test_drift_does_not_hide_the_nursery_rows(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A rule the config does not enforce and a moved nursery rule: both."""
    planted.name(["noA"])
    planted.answers["noA"] = explanation("vue")
    planted.answer()
    nursery = nursery_red('noA: biome says domain "vue", the table says "react"')[2]
    assert run(capfd) == (
        1,
        [],
        [
            f"{TASK}: the nursery table and the org config name different rules",
            "  mapped but not enforced: noB",
            (
                "  an unmapped rule escapes its domain and runs in every repo"
                " whatever the repo is"
            ),
            *nursery,
        ],
    )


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


def test_no_domain_table_tracked_is_the_task_s_skip(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No tracked domain table, though a file stands there: the task's skip.

    Before biome is asked anything: with none on PATH it still skips.
    """
    subprocess.run(
        ["git", "rm", "-q", "--cached", DOMAINS],
        env=support.environment(),
        check=True,
    )
    monkeypatch.setenv("PATH", support.git_only(planted.stubs / "none"))
    assert run(capfd) == (
        0,
        [f"{TASK}: the domain table is delivered, not tracked here, skipped"],
        [],
    )


# Each row past the first, each name, and the command's own help (#1872).
def test_every_moved_row_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both rows report another domain: both named, in table order."""
    planted.answers["useHook"] = explanation("vue")
    planted.answers["noCycles"] = explanation("next")
    planted.answer()
    want = domain_red(
        'react: useHook now reports domain "vue"',
        'project: noCycles now reports domain "next"',
    )
    assert run(capfd) == want


def test_an_identity_row_after_an_org_row_is_still_judged(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The org row comes first; the identity row's triggers are still read."""
    planted.write(DOMAINS, "project\torg\tnoCycles\nreact\tidentity\tuseHook\tvue\n")
    want = domain_red('react: triggers are now "react,preact", the table says "vue"')
    assert run(capfd) == want


def test_a_domain_line_with_no_name_reports_none(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`- Name:` with nothing after it names no domain."""
    planted.answers["noCycles"] = "Domains\n\n- Name:\n"
    planted.answer()
    want = domain_red('project: noCycles now reports domain "none"')
    assert run(capfd) == want


def test_every_unknown_nursery_rule_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both nursery rules unknown: both named, in table order."""
    del planted.answers["noA"]
    del planted.answers["noB"]
    planted.answer()
    assert run(capfd) == nursery_red(
        "noA: biome does not know it", "noB: biome does not know it"
    )


@pytest.mark.parametrize(
    ("config", "said"),
    [
        pytest.param("[]", f"{CONFIG} is not an object", id="document"),
        pytest.param('{"linter": []}', "linter is not an object", id="linter"),
        pytest.param(
            '{"linter": {"rules": []}}', "linter.rules is not an object", id="rules"
        ),
        pytest.param(
            '{"linter": {"rules": {"nursery": []}}}',
            "linter.rules.nursery is not an object",
            id="nursery",
        ),
    ],
)
def test_a_config_of_the_wrong_shape_is_red_by_name(
    config: str, said: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Which part of the org config is not an object is named."""
    planted.write(CONFIG, config)
    assert run(capfd) == (1, [], [f"{TASK}: {CONFIG}: {said}"])


def test_the_help_names_the_three_files(capfd: pytest.CaptureFixture[str]) -> None:
    """The usage line and the description, as argparse prints them."""
    with pytest.raises(SystemExit) as ended:
        biome_domains.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    lines = out.splitlines()
    assert lines[0] == "usage: belt biome-domains [-h] DOMAINS NURSERY CONFIG"
    assert lines[2] == "Hold the org's biome domain tables against the pinned biome"


@pytest.mark.parametrize("table", [True, False], ids=["nursery", "no nursery"])
@pytest.mark.usefixtures("planted")
def test_the_count_is_flushed_as_it_is_printed(
    *, table: bool, flushed: Callable[[], support.Flushed]
) -> None:
    """Either pass line is out before the task goes on."""
    if not table:
        subprocess.run(
            ["git", "rm", "-q", "--cached", NURSERY],
            env=support.environment(),
            check=True,
        )
    out = flushed()
    assert biome_domains.main(ARGV) == 0
    assert out.at[-1] == out.getvalue()
    assert out.getvalue().startswith(f"{TASK}: 2 domains ")


def test_an_unreadable_version_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`biome --version` printing no `Version: X.Y.Z`: red, what it said named."""
    planted.version = "nightly\n"
    planted.answer()
    said = f'{TASK}: biome --version printed "nightly", not "Version: X.Y.Z"'
    assert run(capfd) == (1, [], [said])


@pytest.mark.parametrize(
    ("table", "said"),
    [
        pytest.param(
            "# a note\nreact\tidentity\n",
            "2: an identity row has four columns: react\tidentity",
            id="two columns",
        ),
        pytest.param(
            "react\tidentity\tuseHook\n",
            "1: an identity row has four columns: react\tidentity\tuseHook",
            id="identity of three",
        ),
        pytest.param(
            "react\tidentity\tuseHook\treact\tpreact\n",
            "1: an identity row has four columns:"
            " react\tidentity\tuseHook\treact\tpreact",
            id="identity of five",
        ),
        pytest.param(
            "project\torg\tnoCycles\tx\n",
            "1: an org row has three columns: project\torg\tnoCycles\tx",
            id="org of four",
        ),
        pytest.param(
            "react\tframework\tuseHook\treact\n",
            "1: the second column is identity or org: react\tframework\tuseHook\treact",
            id="kind",
        ),
        pytest.param(
            "react\n",
            "1: the second column is identity or org: react",
            id="one column",
        ),
        pytest.param(
            "react\tidentity\t\treact\n",
            "1: a column is empty: react\tidentity\t\treact",
            id="empty column",
        ),
    ],
)
def test_a_malformed_domain_row_is_refused_by_name(
    table: str, said: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A domain row of the wrong shape: red, its line and text, biome unasked."""
    planted.write(DOMAINS, table)
    assert run(capfd) == (1, [], [f"{TASK}: {DOMAINS}:{said}"])


@pytest.mark.parametrize(
    ("table", "said"),
    [
        pytest.param(
            "noA\treact\nnoB\n",
            "2: a nursery row has two columns: noB",
            id="one column",
        ),
        pytest.param(
            "# rule, domain\nnoA\treact\textra\nnoB\t-\n",
            "2: a nursery row has two columns: noA\treact\textra",
            id="three columns",
        ),
        pytest.param(
            "noA\t\t-\nnoB\t-\n",
            "1: a column is empty: noA\t\t-",
            id="empty column",
        ),
    ],
)
def test_a_malformed_nursery_row_is_refused_by_name(
    table: str, said: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A nursery row of the wrong shape: red, its line and text."""
    planted.write(NURSERY, table)
    assert run(capfd) == (1, [], [f"{TASK}: {NURSERY}:{said}"])


def test_a_field_is_everything_between_tabs(tmp_path: Path) -> None:
    """A space inside a field does not split it; `#` starts a comment."""
    table = tmp_path / "table.tsv"
    table.write_text("a b\tc # note\n  # only a note\n")
    rows = [biome_domains.Nursery("a b", "c")]
    assert biome_domains.nursery(table) == rows


def test_an_identity_row_reads_every_trigger(tmp_path: Path) -> None:
    """The fourth column splits on commas; an org row has no triggers."""
    table = tmp_path / "table.tsv"
    table.write_text("vue\tidentity\tuseVue\tvue,nuxt\nt\torg\tuseT\n")
    rows = [
        biome_domains.Domain("vue", "identity", "useVue", ("vue", "nuxt")),
        biome_domains.Domain("t", "org", "useT", ()),
    ]
    assert biome_domains.domains(table) == rows


@pytest.mark.parametrize(
    ("output", "status", "said"),
    [
        pytest.param("Version: 2.5.7\n", 3, "biome --version exited 3", id="exit 3"),
        pytest.param(
            "2.5.7\n",
            0,
            'biome --version printed "2.5.7", not "Version: X.Y.Z"',
            id="alone",
        ),
        pytest.param(
            "Version: nightly\n",
            0,
            'biome --version printed "Version: nightly", not "Version: X.Y.Z"',
            id="nightly",
        ),
    ],
)
def test_a_version_that_is_not_one_is_refused(
    output: str, status: int, said: str, planted: Planted
) -> None:
    """A failing exit, or no `Version: X.Y.Z`: the refusal, what it did named."""
    planted.version = output
    planted.status = status
    planted.answer()
    with pytest.raises(findings.RefusedError) as raised:
        biome_domains.version()
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        said,
        "",
        1,
    )


def test_a_missing_biome_has_no_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No biome on PATH: the refusal, the reason named."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as raised:
        biome_domains.version()
    said = "biome --version cannot start: No such file or directory"
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        said,
        "",
        1,
    )


@pytest.mark.usefixtures("planted")
def test_the_version_is_read() -> None:
    """`Version: 2.5.7` is the version 2.5.7."""
    assert biome_domains.version() == VERSION


@pytest.mark.parametrize(
    ("config", "said"),
    [
        pytest.param({"linter": []}, "linter", id="linter"),
        pytest.param({"linter": {"rules": []}}, "linter.rules", id="rules"),
        pytest.param(
            {"linter": {"rules": {"nursery": []}}},
            "linter.rules.nursery",
            id="nursery",
        ),
    ],
)
def test_a_level_that_is_not_an_object_is_refused_by_name(
    config: dict[str, object], said: str
) -> None:
    """The level of the nursery block's walk that is the wrong shape is named."""
    with pytest.raises(decoded.UndecodableError) as raised:
        biome_domains.nursery_block(config)
    assert str(raised.value) == f"{said} is not an object"


def test_the_nursery_block_is_the_config_s_own() -> None:
    """The block handed back is the one in the config, not a copy."""
    block: dict[str, object] = {"aRule": "on"}
    config: dict[str, object] = {"linter": {"rules": {"nursery": block}}}
    assert biome_domains.nursery_block(config) is block


def test_every_domain_of_a_rule_is_read() -> None:
    """Both domains under the heading, neither Summary's nor Description's."""
    assert biome_domains.domains_of(explanation("tailwind")) == ["tailwind", "second"]


def test_a_rule_with_no_domains_heading_carries_none() -> None:
    """No `Domains` heading: no domain, whatever `- Name:` lines follow."""
    assert biome_domains.domains_of(explanation()) == []


@pytest.mark.parametrize(
    ("reader", "table", "said"),
    [
        pytest.param(
            biome_domains.domains,
            "react\tidentity\n",
            "1: an identity row has four columns: react\tidentity",
            id="domains",
        ),
        pytest.param(
            biome_domains.nursery,
            "noA\n",
            "1: a nursery row has two columns: noA",
            id="nursery",
        ),
    ],
)
def test_a_malformed_row_raises_the_refusal(
    reader: Callable[[Path], object], table: str, said: str, tmp_path: Path
) -> None:
    """Each table's reader refuses a row of the wrong shape: words, no subject."""
    path = tmp_path / "table.tsv"
    path.write_text(table)
    with pytest.raises(findings.RefusedError) as raised:
        reader(path)
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        f"{path}:{said}",
        "",
        1,
    )


def test_a_config_that_is_not_json_raises_the_refusal_naming_it(
    tmp_path: Path,
) -> None:
    """The drift judge names the config the loader could not read."""
    config = tmp_path / "biome-org.json"
    config.write_text("not json")
    with pytest.raises(findings.RefusedError) as raised:
        biome_domains.judge_drift(config, [])
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        "Expecting value: line 1 column 1 (char 0)",
        str(config),
        1,
    )
