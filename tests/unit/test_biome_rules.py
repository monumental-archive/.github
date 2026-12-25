"""Table tests for audit:biome-rules (#2191).

Each row plants an org config, a domain table, a stub `biome` that
prints the row's version line and exits with its status, and a schema
served from 127.0.0.1 standing in for biomejs.dev, then asserts the
exit status and every line printed: no biome, a failing or unreadable
`--version` (red, #2448), an unreachable schema, a schema or an org
config this does not read, a nursery rule the config does not name
(#3228), a malformed table row, a stable rule biome cannot explain, an
unnamed domain a stable rule carries, a domain only nursery rules
carry (no finding here), everything named, and findings one run says
together before its one red (#2500). The stub answers `biome explain`
with each rule's domains, as the row plants them. The config and the
table are planted as the module's MISE, and every row calls the
command's `main` in this process, ended as the launcher ends it.
"""

import functools
import json
import re
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, NoReturn, override

import pytest

from belt import biome_rules, findings, launcher, typed_std
from tests.support import dropping_host

if TYPE_CHECKING:
    import urllib.request
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TASK = "audit:biome-rules"
VERSION = "2.6.9"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")

TABLE = """\
# a comment naming nothing
react\tidentity\tuseHookAtTopLevel\treact

project\torg\tnoImportCycles
"""


def group(name: str, rules: list[str]) -> dict[str, object]:
    """Write one rule group as biome's schema does: a wrapper, then the group.

    Returns:
        The group's definitions, keyed by name.

    """
    switches = ["recommended", "preset"]
    return {
        f"SeverityOr{name}": {
            "anyOf": [
                {"$ref": "#/$defs/GroupPlainConfiguration"},
                {"$ref": f"#/$defs/{name}"},
            ]
        },
        name: {"properties": {rule: {} for rule in [*switches, *rules]}},
    }


def schema(
    rules: list[str], stable: list[str] | None = None, last: list[str] | None = None
) -> object:
    """Build a schema as biome publishes it, as far as this reads it.

    `rules` are nursery's; `stable` and `last`, when given, are the first
    and the last stable group's.

    Returns:
        The document.

    """
    groups = {"nursery": "Nursery", "style": "Style", "suspicious": "Suspicious"}
    named: dict[str, object] = {"preset": {"type": "string"}}
    for key, name in groups.items():
        named[key] = {
            "anyOf": [{"$ref": f"#/$defs/SeverityOr{name}"}, {"type": "null"}]
        }
    return {
        "$defs": {
            "GroupPlainConfiguration": {"type": "string"},
            "Rules": {"properties": named},
            **group("Nursery", rules),
            **group("Style", stable or []),
            **group("Suspicious", last or []),
        }
    }


class Quiet(SimpleHTTPRequestHandler):
    """Serve the planted schemas, logging nothing a row's stderr would read."""

    @override
    def log_message(self, *_: object) -> None:
        """Log nothing."""


class Planted:
    """An org config, a table, a stub biome and a schema root, in one tree."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        request: pytest.FixtureRequest,
    ) -> None:
        """Plant TABLE, a config that names no rule, and a biome alone on PATH."""
        self.root = tmp_path
        self.config = tmp_path / "biome-org.json"
        self.name({})
        self.table = tmp_path / "biome-domains.tsv"
        self.table.write_text(TABLE)
        monkeypatch.setattr(biome_rules, "MISE", tmp_path)
        self.schemas = tmp_path / "schemas"
        self.biome = tmp_path / "bin" / "biome"
        self.biome.parent.mkdir()
        self.carries: dict[str, list[str]] = {}
        self.version = (f"Version: {VERSION}\n", 0)
        self.write()
        monkeypatch.setenv("PATH", str(self.biome.parent))
        self.schemas.mkdir()
        handler = functools.partial(Quiet, directory=str(self.schemas))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(
            target=lambda: server.serve_forever(poll_interval=0.01), daemon=True
        ).start()
        request.addfinalizer(server.server_close)
        request.addfinalizer(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(biome_rules, "SCHEMAS", f"{origin}/{{version}}/schema.json")

    def name(self, nursery: dict[str, object]) -> None:
        """Write the org config, its nursery block these rules."""
        doc = {"linter": {"rules": {"nursery": nursery}}}
        self.config.write_text(json.dumps(doc))

    def says(self, output: str, status: int) -> None:
        """Make the stub's `--version` print this and exit with this."""
        self.version = (output, status)
        self.write()

    def carry(self, rule: str, domains: list[str]) -> None:
        """Make the stub's `explain <rule>` name these domains."""
        self.carries[rule] = domains
        self.write()

    def write(self) -> None:
        """Write the stub: `--version`, and `explain` of a planted rule.

        A rule nothing planted is one biome does not know: exit 1.
        """
        output, status = self.version
        explained = {
            rule: "".join(f"- Name: {domain}\n" for domain in domains)
            for rule, domains in self.carries.items()
        }
        body = (
            "import sys\n"
            f"explained = {explained!r}\n"
            'if sys.argv[1:] == ["--version"]:\n'
            f"    sys.stdout.write({output!r})\n"
            f"    sys.exit({status})\n"
            'if sys.argv[1:2] == ["explain"] and sys.argv[2] in explained:\n'
            '    sys.stdout.write("Summary\\n\\n- Name: " + sys.argv[2] + "\\n\\n")\n'
            '    sys.stdout.write("Domains\\n\\n" + explained[sys.argv[2]])\n'
            '    sys.stdout.write("\\nDescription\\n\\n- Name: prose\\n")\n'
            "    sys.exit(0)\n"
            "sys.exit(1)\n"
        )
        self.biome.write_text(f"#!{sys.executable}\n{body}")
        self.biome.chmod(0o755)

    def publish(self, doc: object | str) -> None:
        """Publish VERSION's schema: a document, or text as it is."""
        path = self.schemas / VERSION / "schema.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        text = doc if isinstance(doc, str) else json.dumps(doc)
        path.write_text(text)


@pytest.fixture
def planted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, request)


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command on the planted files.

    Returns:
        Its status, stdout and stderr.

    """
    status = launcher.ended(lambda: biome_rules.main([]))
    out, err = capfd.readouterr()
    return status, out, err


def passed(nursery: int, stable: int) -> str:
    """Say the pass line for these counts of rules.

    Returns:
        The line.

    """
    return (
        f"{TASK}: biome {VERSION}: all {nursery} nursery rules are named,"
        f" and every domain the {stable} stable rules carry\n"
    )


def unnamed_rules(*rules: str) -> list[str]:
    """Say the finding for nursery rules the config does not name.

    Returns:
        Its lines, the rules in the order given.

    """
    return [
        f"{TASK}: biome {VERSION} has nursery rules the org config does not name:",
        *(f"  {rule}" for rule in rules),
        '  name each "on" in mise/biome-org.json, with its row in',
        (
            "  mise/biome-nursery-domains.tsv — an unnamed nursery rule is off,"
            " and unread"
        ),
    ]


def unnamed_domains(*domains: str) -> list[str]:
    """Say the finding for domains the table does not name.

    Returns:
        Its lines, the domains in the order given.

    """
    return [
        f"{TASK}: biome {VERSION} has rule domains the org table does not name:",
        *(f"  {domain}" for domain in domains),
        (
            "  add each to mise/biome-domains.tsv as identity or org — an unnamed"
            " domain runs"
        ),
        "  its rules in every repo regardless of what the repo is",
    ]


def test_no_biome_is_red(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """No biome to ask: red by name."""
    planted.biome.unlink()
    said = f"{TASK}: biome --version cannot start: No such file or directory\n"
    assert run(capfd) == (1, "", said)


def test_a_failing_version_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`biome --version` exits non-zero: red, its status named."""
    planted.says(f"Version: {VERSION}\n", 3)
    assert run(capfd) == (1, "", f"{TASK}: biome --version exited 3\n")


@pytest.mark.parametrize(
    "output",
    ["", f"{VERSION}\n", "Version: 2.5\n", "Version: nightly\n", "Version: 2.5.7 x\n"],
    ids=["nothing", "bare", "two parts", "not numbers", "three words"],
)
def test_an_unreadable_version_is_red(
    output: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No `Version: X.Y.Z` printed: red, what it printed named (#2448)."""
    planted.says(output, 0)
    printed = output.strip()
    said = f'{TASK}: biome --version printed "{printed}", not "Version: X.Y.Z"\n'
    assert run(capfd) == (1, "", said)


@pytest.mark.parametrize("refused", [False, True], ids=["404", "no server"])
@pytest.mark.usefixtures("planted")
def test_an_unreachable_schema_skips(
    *,
    refused: bool,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The version's schema cannot be fetched: a skip, by name."""
    if refused:
        monkeypatch.setattr(biome_rules, "SCHEMAS", "http://127.0.0.1:1/{version}")
    said = f"{TASK}: schema for {VERSION} unreachable, skipped\n"
    assert run(capfd) == (0, said, "")


@pytest.mark.parametrize(
    ("doc", "error"),
    [
        pytest.param(
            "not json", "Expecting value: line 1 column 1 (char 0)", id="text"
        ),
        pytest.param({}, "$defs is not an object", id="no defs"),
        pytest.param(
            {"definitions": {"Rules": {"properties": {}}}},
            "$defs is not an object",
            id="definitions",
        ),
    ],
)
def test_a_schema_this_does_not_read_is_red(
    doc: object, error: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A schema that is not JSON or not biome's shape: red, why named."""
    planted.publish(doc if isinstance(doc, str) else json.dumps(doc))
    assert run(capfd) == (1, "", f"{TASK}: biome {VERSION}: {error}\n")


def test_a_schema_with_no_rule_groups_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A schema with a nursery and no `Rules` to read groups from: red, why named."""
    planted.publish({"$defs": {"Nursery": {"properties": {"useA": {}}}}})
    said = f"{TASK}: biome {VERSION}: Rules is not an object\n"
    assert run(capfd) == (1, "", said)


@pytest.mark.parametrize(
    "nursery",
    [
        pytest.param({}, id="absent"),
        pytest.param({"nursery": {"type": "object"}}, id="no wrapper"),
        pytest.param(
            {"nursery": {"anyOf": [{"$ref": "#/$defs/SeverityOrNone"}]}},
            id="no rules in the wrapper",
        ),
    ],
)
def test_a_schema_with_no_nursery_group_is_red(
    nursery: dict[str, object],
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Stable groups and no nursery to read: red, never every rule named."""
    planted.publish({
        "$defs": {
            "Rules": {
                "properties": {
                    "style": {"anyOf": [{"$ref": "#/$defs/SeverityOrStyle"}]},
                    **nursery,
                }
            },
            "SeverityOrNone": {"anyOf": [{"$ref": "#/$defs/GroupPlainConfiguration"}]},
            "GroupPlainConfiguration": {"type": "string"},
            **group("Style", ["useS"]),
        }
    })
    planted.carry("useS", ["project"])
    said = f"{TASK}: biome {VERSION}: Rules.nursery is not a group of rules\n"
    assert run(capfd) == (1, "", said)


def test_an_unnamed_nursery_rule_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nursery rules the config does not name: red, each listed, sorted (#3228)."""
    planted.publish(schema(["useNew", "useA", "noNew"]))
    planted.name({"useA": "on"})
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == unnamed_rules("noNew", "useNew")


def test_a_config_that_names_every_nursery_rule_passes(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A rule on, off or on with options is named: the counts (#3228)."""
    planted.publish(schema(["useA", "useB", "noC"]))
    planted.name({"useA": "on", "useB": {"level": "on", "options": {}}, "noC": "off"})
    assert run(capfd) == (0, passed(3, 0), "")


def test_a_config_with_no_nursery_names_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No nursery block: every nursery rule is unnamed."""
    planted.publish(schema(["useA"]))
    planted.config.write_text("{}")
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == unnamed_rules("useA")


@pytest.mark.parametrize(
    ("text", "error"),
    [
        pytest.param(
            "not json", "Expecting value: line 1 column 1 (char 0)", id="text"
        ),
        pytest.param("[]", "the config is not an object", id="config"),
        pytest.param('{"linter": 1}', "linter is not an object", id="linter"),
    ],
)
def test_a_config_this_does_not_read_is_red(
    text: str, error: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A config that is not JSON or not biome's shape: red, the file named."""
    planted.publish(schema(["useA"]))
    planted.config.write_text(text)
    assert run(capfd) == (1, "", f"{TASK}: {planted.config}: {error}\n")


def test_an_unnamed_rule_does_not_hide_an_unnamed_domain(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The config's finding, then the table's: both said (#2500)."""
    planted.publish(schema(["useNew"], ["useV"]))
    planted.carry("useV", ["vue"])
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == [*unnamed_rules("useNew"), *unnamed_domains("vue")]


def test_an_unnamed_domain_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Domains stable rules carry and the table does not name: red, sorted.

    A rule may carry two.
    """
    planted.publish(schema([], ["useS", "useT"]))
    planted.carry("useS", ["vue", "react"])
    planted.carry("useT", ["project", "next"])
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == unnamed_domains("next", "vue")


def test_a_rule_biome_cannot_explain_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The schema and the binary disagree on a stable rule: red, each listed.

    The nursery rule biome cannot explain either is not asked about.
    """
    planted.publish(schema(["useN"], ["useT", "useS"]))
    planted.name({"useN": "on"})
    expected = [
        f"{TASK}: biome {VERSION} cannot explain rules its own schema names:",
        "  useS",
        "  useT",
    ]
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == expected


def test_an_unexplained_rule_does_not_hide_an_unnamed_domain(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A rule biome cannot explain and an unnamed domain: both said (#2500)."""
    planted.publish(schema([], ["useS", "useV"]))
    planted.carry("useV", ["vue"])
    expected = [
        f"{TASK}: biome {VERSION} cannot explain rules its own schema names:",
        "  useS",
        *unnamed_domains("vue"),
    ]
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == expected


def test_everything_named_passes(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every nursery rule and every stable rule's domain is named: both counts.

    A rule with no domain carries none, so it asks nothing of the table.
    """
    planted.publish(schema(["useN"], ["useS", "useA", "useB"]))
    planted.name({"useN": "on"})
    planted.carry("useA", ["react", "vue"])
    planted.carry("useB", [])
    planted.carry("useS", ["project"])
    planted.table.write_text(f"{TABLE}vue\tidentity\tx\tvue\n")
    assert run(capfd) == (0, passed(1, 3), "")


def test_every_stable_group_s_rules_are_held(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two stable groups: the rules of both are counted, and both asked about."""
    planted.publish(schema([], ["useS"], ["noT"]))
    planted.carry("useS", ["project"])
    planted.carry("noT", ["react"])
    assert run(capfd) == (0, passed(0, 2), "")


def test_the_refusals_are_one_group_named_for_the_table(planted: Planted) -> None:
    """The unexplained rules, then the unnamed domain, in the table's group."""
    planted.carry("useV", ["vue"])
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r" its own schema names:$"),
        pytest.RaisesExc(findings.RefusedError, match=r" does not name:$"),
        match=f"^{re.escape(str(planted.table))}$",
    ):
        biome_rules.domains_named(VERSION, ["useS", "useV"], planted.table)


def test_a_domain_only_nursery_rules_carry_passes(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A domain the table lacks, carried by a nursery rule alone: no finding.

    No stable rule carries it, so it switches nothing on, and a named
    nursery rule's domain is `lint:biome-domains`'s (#2813).
    """
    planted.publish(schema(["useA"], ["useS"]))
    planted.name({"useA": "on"})
    planted.carry("useA", ["convex"])
    planted.carry("useS", ["project"])
    assert run(capfd) == (0, passed(1, 1), "")


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """Two files handed it: argparse's exit 2, usage and error (#2681)."""
    with pytest.raises(SystemExit) as ended:
        biome_rules.main(["x", "y"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt biome-rules [-h]",
        "belt biome-rules: error: unrecognized arguments: x y",
    ]


# Each name a refusal carries, and the bound on the fetch (#1872).
@pytest.mark.parametrize(
    ("doc", "error"),
    [
        pytest.param([], "the schema is not an object", id="schema"),
        pytest.param(
            {"$defs": {"Rules": {}}},
            "Rules.properties is not an object",
            id="Rules.properties",
        ),
        pytest.param(
            {
                "$defs": {
                    "Rules": {"properties": {"style": {"anyOf": {}}}},
                }
            },
            "Rules.style.anyOf is not a list",
            id="anyOf",
        ),
        pytest.param(
            {
                "$defs": {
                    "Rules": {"properties": {"style": {"anyOf": [{"$ref": 1}]}}},
                }
            },
            "Rules.style.anyOf.$ref is not a string",
            id="$ref",
        ),
        pytest.param(
            {
                "$defs": {
                    "Rules": {
                        "properties": {
                            "style": {"anyOf": [{"$ref": "#/$defs/Wrapper"}]}
                        }
                    },
                    "Wrapper": {"anyOf": [{"$ref": "#/$defs/Missing"}]},
                }
            },
            "Missing is not an object",
            id="group",
        ),
        pytest.param(
            {
                "$defs": {
                    "Rules": {
                        "properties": {
                            "style": {"anyOf": [{"$ref": "#/$defs/Wrapper"}]}
                        }
                    },
                    "Wrapper": {"anyOf": {}},
                }
            },
            "Wrapper.anyOf is not a list",
            id="wrapper",
        ),
        pytest.param(
            {
                "$defs": {
                    "Rules": {
                        "properties": {
                            "style": {"anyOf": [{"$ref": "#/$defs/Wrapper"}]}
                        }
                    },
                    "Wrapper": {"anyOf": [{"$ref": "#/$defs/Group"}]},
                    "Group": {"properties": []},
                }
            },
            "Group.properties is not an object",
            id="properties",
        ),
    ],
)
def test_each_part_of_the_schema_is_named(
    doc: object, error: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The part of the schema that is not biome's shape is named."""
    planted.publish(doc)
    assert run(capfd) == (1, "", f"{TASK}: biome {VERSION}: {error}\n")


def test_a_malformed_table_row_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A row the domain reader refuses: red, its file, line and text (#2448)."""
    planted.publish(schema([], ["useS"]))
    planted.carry("useS", [])
    planted.table.write_text("# a note\n\nreact\tidentity\n")
    said = (
        f"{TASK}: {planted.table}:3: an identity row has four columns:"
        " react\tidentity\n"
    )
    assert run(capfd) == (1, "", said)


def test_the_fetch_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The schema is asked for with a sixty-second timeout."""
    asked: list[float] = []

    def refuse(request: urllib.request.Request, *, timeout: float) -> NoReturn:
        asked.append(timeout)
        raise typed_std.NoAnswerError(request.full_url, "down")

    monkeypatch.setattr(typed_std, "answered", refuse)
    assert biome_rules.fetch("http://127.0.0.1:1/schema.json") is None
    assert asked == [60.0]


@pytest.mark.parametrize("path", ["hangup", "cut", "refused/cut"])
def test_a_connection_that_drops_is_no_schema(path: str) -> None:
    """Closed unanswered, or partway through the schema: not fetched (#2803)."""
    with dropping_host.serving() as origin:
        assert biome_rules.fetch(f"{origin}/{path}") is None


def flushed_line(out: support.Flushed) -> str:
    """Run the command, expecting a pass whose one line is flushed.

    Returns:
        The line.

    """
    assert biome_rules.main([]) == 0
    assert out.at[-1] == out.getvalue()
    return out.getvalue()


@pytest.mark.usefixtures("planted")
def test_a_skip_on_an_unreachable_schema_is_flushed(
    flushed: Callable[[], support.Flushed],
) -> None:
    """The skip line is out before the task goes on."""
    out = flushed()
    said = f"{TASK}: schema for {VERSION} unreachable, skipped\n"
    assert flushed_line(out) == said


def test_the_count_is_flushed(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """The pass line is out before the task goes on."""
    planted.publish(schema([], ["useS"]))
    planted.carry("useS", [])
    out = flushed()
    assert flushed_line(out) == passed(0, 1)
