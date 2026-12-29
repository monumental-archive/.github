"""Table tests for lint:biome-domains (#2191).

Each row stands in its own git tree with the two tables and the org
config planted and tracked, and a stub `biome` first on PATH that
answers `--version` and `explain RULE` from the row's own answers, then
asserts the exit status and every line printed: no biome, each way a
domain row or a nursery row disagrees with biome, the two directions of
nursery drift, a config that is not JSON, a nursery row whose domain
the domain table has no row for (#2813), no nursery table, and the
pass. Each refusal of the typed table readers and each branch of the
version reader has its own row (#2448), each a `findings.RefusedError`.
Every row calls the command's `main` in this process, ended as the
launcher ends it; the task's file starting the command is
tests/repo/test_biome_domains.py's.
"""

import os
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import biome_domains, decoded, findings, launcher
from tests.support import shared as support
from tests.support.biome_domains import (
    CONFIG,
    DOMAIN_TABLE,
    DOMAINS,
    NURSERY,
    TASK,
    VERSION,
    Planted,
    explanation,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

ARGV = [DOMAINS, NURSERY, CONFIG]
DOMAINS_ADVICE = (
    "  re-derive it from `biome explain` — a repo claims domains through this file"
)
NURSERY_ADVICE = (
    "  re-derive it from `biome explain` — a wrong row is a rule in the wrong repo"
)


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
    store: standins.Store,
) -> Planted:
    """Stand each row in its own tracked tree, its stub biome on PATH.

    Returns:
        The row's Planted.

    """
    as_task(TASK)
    tree = tmp_path / "tree"
    stubs = tmp_path / "stubs"
    here = Planted(tree, stubs, store)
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
    said = f"{TASK}: biome: No such file or directory"
    assert run(capfd) == (support.NOT_FOUND, [], [said])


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
    """A domain row of the wrong shape and an unknown nursery rule: both.

    The unread table holds no nursery row's domain: `noA`'s `react` is
    not said to have no row.
    """
    planted.write(DOMAINS, "react\n")
    del planted.answers["noB"]
    planted.answer()
    refused = f"{TASK}: {DOMAINS}:1: the second column is identity or org: react"
    nursery = nursery_red("noB: biome does not know it")[2]
    assert run(capfd) == (1, [], [refused, *nursery])


UNTABLED = [
    f"{TASK}: the nursery table names domains the domain table has no row for",
    '  noB: domain "convex"',
    "  add each domain to mise/biome-domains.tsv — a domain with no row is no repo's",
    "  to claim, so the generator turns the rule off in every repo",
]


def test_a_nursery_domain_with_no_row_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A named nursery rule's domain the domain table lacks: the row and domain."""
    planted.write(NURSERY, "noA\treact\nnoB\tconvex\n")
    planted.answers["noB"] = explanation("convex")
    planted.answer()
    assert run(capfd) == (1, [], UNTABLED)


def test_a_nursery_domain_with_a_row_passes(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The same row, its domain tabled: both tables agree."""
    planted.write(NURSERY, "noA\treact\nnoB\tconvex\n")
    planted.write(DOMAINS, f"{DOMAIN_TABLE}convex\tidentity\tuseConvex\tconvex\n")
    planted.answers["noB"] = explanation("convex")
    planted.answers["useConvex"] = explanation("convex", ("convex@>=1.0.0",))
    planted.answer()
    said = f"{TASK}: 3 domains and 2 nursery rules agree with biome {VERSION}"
    assert run(capfd) == (0, [said], [])


def test_a_domain_with_no_row_does_not_hide_the_nursery_rows(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A moved nursery rule and a domain with no row: both, red once."""
    planted.write(NURSERY, "noA\treact\nnoB\tconvex\n")
    planted.answers["noA"] = explanation("vue")
    planted.answers["noB"] = explanation("convex")
    planted.answer()
    nursery = nursery_red('noA: biome says domain "vue", the table says "react"')[2]
    assert run(capfd) == (1, [], [*nursery, *UNTABLED])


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


# Each row past the first, and each name (#1872).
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


@pytest.mark.parametrize(
    ("directory", "refusal"),
    [
        pytest.param("empty", (127, "No such file or directory"), id="none"),
        pytest.param("file", (126, "Not a directory"), id="a file on PATH"),
    ],
)
def test_a_biome_that_cannot_start_is_refused(
    directory: str,
    refusal: tuple[int, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each question of it ends in the belt's one answer, by its name."""
    (tmp_path / "file").touch()
    git = support.git_only(tmp_path / "git")
    monkeypatch.setenv("PATH", f"{git}{os.pathsep}{tmp_path / directory}")
    asks: tuple[Callable[[], object], ...] = (
        biome_domains.version,
        lambda: biome_domains.explain("useHook"),
    )
    for ask in asks:
        with pytest.raises(findings.RefusedError) as raised:
            ask()
        got = raised.value
        assert (got.status, str(got), got.subject) == (*refusal, "biome")


def test_output_that_is_not_utf_8_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """A biome that prints other bytes: each question's refusal, no traceback."""
    store.plant(tmp_path / "biome", "#!/bin/sh\nprintf 'Version: \\377\\n'\n")
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as raised:
        biome_domains.version()
    assert str(raised.value) == ("biome --version: not UTF-8: byte 9 cannot be decoded")
    with pytest.raises(findings.RefusedError) as raised:
        biome_domains.explain("useHook")
    assert str(raised.value) == (
        "biome explain useHook: not UTF-8: byte 9 cannot be decoded"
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


@pytest.mark.usefixtures("planted")
def test_the_nursery_s_refusals_are_one_group_named_for_its_table() -> None:
    """Drift, then a row whose domain has no row, in the table's own group."""
    Path(CONFIG).write_text("{}")
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r" name different rules$"),
        pytest.RaisesExc(findings.RefusedError, match=r" has no row for$"),
        match=f"^{re.escape(NURSERY)}$",
    ):
        biome_domains.judge_nursery(Path(NURSERY), Path(CONFIG), frozenset())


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
