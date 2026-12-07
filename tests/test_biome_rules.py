"""Table tests for audit:biome-rules (#2191).

Each row plants an org config, a domain table, a stub `biome` that
prints the row's version line and exits with its status, and a schema
served from 127.0.0.1 standing in for biomejs.dev, then asserts the
exit status and every line printed: the skip with no config, no biome,
a failing or unreadable `--version` (red, #2448), an unreachable
schema, a schema this does not read, a malformed table row, an unnamed
nursery rule, a rule biome cannot explain, an unnamed domain a rule
carries, everything named, and pairs of findings one run says
before its one red (#2500). The stub answers `biome explain` with
each rule's domains, as the row plants them. One row
runs the task's own file; the rest call the command's `main` in this
process.
"""

import functools
import json
import subprocess
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, NoReturn, override

import pytest

from belt import biome_rules, typed_std
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    import urllib.request
    from collections.abc import Callable
    from pathlib import Path

TASK = "audit:biome-rules"
VERSION = "2.6.9"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")

TABLE = """\
# a comment naming nothing
react\tidentity\tuseHookAtTopLevel\treact

project\torg\tnoImportCycles
"""
ADVICE = (
    "  add them to mise/biome-org.json — an unnamed nursery rule is simply not enforced"
)


def group(name: str, rules: list[str]) -> dict[str, object]:
    """Write one rule group as biome's schema does: a wrapper, then the group.

    Returns:
        The group's definitions, keyed by name.

    """
    switches = ["recommended", "preset", "all"]
    return {
        f"SeverityOr{name}": {
            "anyOf": [
                {"$ref": "#/$defs/GroupPlainConfiguration"},
                {"$ref": f"#/$defs/{name}"},
            ]
        },
        name: {"properties": {rule: {} for rule in [*switches, *rules]}},
    }


def schema(rules: list[str], stable: list[str] | None = None) -> object:
    """Build a schema as biome publishes it, as far as this reads it.

    `rules` are nursery's; `stable`, when given, are one stable group's.

    Returns:
        The document.

    """
    groups = {"nursery": "Nursery", "style": "Style"}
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
        }
    }


class Quiet(SimpleHTTPRequestHandler):
    """Serve the planted schemas, logging nothing a row's stderr would read."""

    @override
    def log_message(self, *_: object) -> None:
        """Log nothing."""


class Planted:
    """A config, a table, a stub biome and a schema root, in one tree."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        request: pytest.FixtureRequest,
    ) -> None:
        """Plant a config naming `useA`, no table, and a biome alone on PATH."""
        self.root = tmp_path
        self.config = tmp_path / "biome-org.json"
        self.table = tmp_path / "biome-domains.tsv"
        self.schemas = tmp_path / "schemas"
        self.biome = tmp_path / "bin" / "biome"
        self.biome.parent.mkdir()
        self.carries: dict[str, list[str]] = {}
        self.version = (f"Version: {VERSION}\n", 0)
        self.name(["useA"])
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

    def name(self, rules: list[str]) -> None:
        """Write the config, naming these nursery rules."""
        nursery = dict.fromkeys(rules, "error")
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

    def argv(self) -> list[str]:
        """Name the config and the table.

        Returns:
            The command's arguments.

        """
        return [str(self.config), str(self.table)]


@fixture
def planted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, request)


def run(planted: Planted, capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command on the planted files.

    Returns:
        Its status, stdout and stderr.

    """
    status = biome_rules.main(planted.argv())
    out, err = capfd.readouterr()
    return status, out, err


def test_the_task_skips_with_no_config(
    tmp_path: Path, env: support.Env, task_run: support.TaskRunner
) -> None:
    """A belt with no biome config: the task's file says it skipped."""
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        env=env(
            ORG_BELT_DIR=str(tmp_path),
            ORG_CANON_DIR=str(support.CANON),
            ORG_PYTHON=sys.executable,
        )
        | as_mise.env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{TASK}: no belt biome config, skipped"]


def test_no_config_skips(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """No config at CONFIG: a skip, biome never asked."""
    planted.config.unlink()
    planted.biome.unlink()
    assert run(planted, capfd) == (0, f"{TASK}: no belt biome config, skipped\n", "")


def test_no_biome_is_red(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """No biome to ask: red by name."""
    planted.biome.unlink()
    said = f"{TASK}: biome --version cannot start: No such file or directory\n"
    assert run(planted, capfd) == (1, "", said)


def test_a_failing_version_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`biome --version` exits non-zero: red, its status named."""
    planted.says(f"Version: {VERSION}\n", 3)
    assert run(planted, capfd) == (1, "", f"{TASK}: biome --version exited 3\n")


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
    assert run(planted, capfd) == (1, "", said)


@pytest.mark.parametrize("refused", [False, True], ids=["404", "no server"])
def test_an_unreachable_schema_skips(
    *,
    refused: bool,
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The version's schema cannot be fetched: a skip, by name."""
    if refused:
        monkeypatch.setattr(biome_rules, "SCHEMAS", "http://127.0.0.1:1/{version}")
    said = f"{TASK}: schema for {VERSION} unreachable, skipped\n"
    assert run(planted, capfd) == (0, said, "")


@pytest.mark.parametrize(
    ("doc", "error"),
    [
        pytest.param(
            "not json", "Expecting value: line 1 column 1 (char 0)", id="text"
        ),
        pytest.param({}, "$defs is not an object", id="no defs"),
        pytest.param(
            {"definitions": {"Nursery": {"properties": {}}}},
            "$defs is not an object",
            id="definitions",
        ),
        pytest.param({"$defs": {}}, "Nursery is not an object", id="no Nursery"),
        pytest.param(
            {"$defs": {"Nursery": {}}},
            "Nursery.properties is not an object",
            id="no properties",
        ),
    ],
)
def test_a_schema_this_does_not_read_is_red(
    doc: object, error: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A schema that is not JSON or not biome's shape: red, why named."""
    planted.publish(doc if isinstance(doc, str) else json.dumps(doc))
    assert run(planted, capfd) == (1, "", f"{TASK}: biome {VERSION}: {error}\n")


def test_an_unnamed_domain_table_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A schema with no rule groups to read domains from: red, why named."""
    planted.publish({"$defs": {"Nursery": {"properties": {"useA": {}}}}})
    planted.table.write_text(TABLE)
    said = f"{TASK}: biome {VERSION}: Rules is not an object\n"
    assert run(planted, capfd) == (1, "", said)


def test_an_unnamed_rule_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nursery rules the config does not name: red, each listed, sorted."""
    planted.publish(schema(["useC", "useA", "useB"]))
    for rule in ("useA", "useB", "useC"):
        planted.carry(rule, [])
    planted.table.write_text(TABLE)
    expected = [
        f"{TASK}: biome {VERSION} has nursery rules the org config does not name:",
        "  useB",
        "  useC",
        ADVICE,
    ]
    status, out, err = run(planted, capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == expected


def test_an_unnamed_domain_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Domains a rule carries and the table does not name: red, sorted.

    A rule may carry two, and a stable rule's count as nursery's do.
    """
    planted.publish(schema(["useA"], ["useS"]))
    planted.carry("useA", ["vue", "react"])
    planted.carry("useS", ["project", "next"])
    planted.table.write_text(TABLE)
    expected = [
        f"{TASK}: biome {VERSION} has rule domains the org table does not name:",
        "  next",
        "  vue",
        (
            "  add each to mise/biome-domains.tsv as identity or org — an unnamed"
            " domain runs"
        ),
        "  its rules in every repo regardless of what the repo is",
    ]
    status, out, err = run(planted, capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == expected


def test_a_rule_biome_cannot_explain_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The schema and the binary disagree on a rule: red, each listed, sorted."""
    planted.publish(schema(["useA"], ["useT", "useS"]))
    planted.carry("useA", ["react"])
    planted.table.write_text(TABLE)
    expected = [
        f"{TASK}: biome {VERSION} cannot explain rules its own schema names:",
        "  useS",
        "  useT",
    ]
    status, out, err = run(planted, capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == expected


UNNAMED_VUE = [
    f"{TASK}: biome {VERSION} has rule domains the org table does not name:",
    "  vue",
    "  add each to mise/biome-domains.tsv as identity or org — an unnamed domain runs",
    "  its rules in every repo regardless of what the repo is",
]


def test_an_unnamed_rule_does_not_hide_an_unnamed_domain(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An unnamed nursery rule and an unnamed domain: both said (#2500)."""
    planted.publish(schema(["useA", "useB"]))
    planted.carry("useA", ["vue"])
    planted.carry("useB", [])
    planted.table.write_text(TABLE)
    expected = [
        f"{TASK}: biome {VERSION} has nursery rules the org config does not name:",
        "  useB",
        ADVICE,
        *UNNAMED_VUE,
    ]
    status, out, err = run(planted, capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == expected


def test_an_unexplained_rule_does_not_hide_an_unnamed_domain(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A rule biome cannot explain and an unnamed domain: both said (#2500)."""
    planted.publish(schema(["useA"], ["useS"]))
    planted.carry("useA", ["vue"])
    planted.table.write_text(TABLE)
    expected = [
        f"{TASK}: biome {VERSION} cannot explain rules its own schema names:",
        "  useS",
        *UNNAMED_VUE,
    ]
    status, out, err = run(planted, capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == expected


def test_an_unread_config_does_not_hide_an_unnamed_domain(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A config this does not read and an unnamed domain: both said (#2500)."""
    planted.config.write_text("[]")
    planted.publish(schema(["useA"]))
    planted.carry("useA", ["vue"])
    planted.table.write_text(TABLE)
    expected = [f"{TASK}: biome {VERSION}: the config is not an object", *UNNAMED_VUE]
    status, out, err = run(planted, capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == expected


@pytest.mark.parametrize("table", [True, False], ids=["table", "no table"])
def test_everything_named_passes(
    *, table: bool, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every rule named, and every domain a rule carries: the count.

    A rule with no domain carries none, so it asks nothing of the table.
    """
    planted.name(["useA", "useB", "useExtra"])
    planted.publish(schema(["useB", "useA"], ["useS"]))
    planted.carry("useA", ["react", "vue"])
    planted.carry("useB", [])
    planted.carry("useS", ["project"])
    if table:
        planted.table.write_text(f"{TABLE}vue\tidentity\tx\tvue\n")
    said = f"{TASK}: all 2 nursery rules of {VERSION} are named\n"
    assert run(planted, capfd) == (0, said, "")


def test_no_table_reads_no_domains(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No table: the domain half is not judged, a domain-less schema passes."""
    planted.publish({"$defs": {"Nursery": {"properties": {"useA": {}}}}})
    said = f"{TASK}: all 1 nursery rules of {VERSION} are named\n"
    assert run(planted, capfd) == (0, said, "")


def test_a_config_with_no_nursery_names_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A config with no nursery block: every shipped rule is unnamed."""
    planted.config.write_text("{}")
    planted.publish(schema(["useA"]))
    status, out, err = run(planted, capfd)
    assert (status, out) == (1, "")
    assert err.splitlines()[1:] == ["  useA", ADVICE]


def test_no_table_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """One argument: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        biome_rules.main(["biome-org.json"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert (
        err.splitlines()[-1]
        == "belt biome-rules: error: the following arguments are required: TABLE"
    )


# Each name a refusal carries, the bound on the fetch, the help (#1872).
@pytest.mark.parametrize(
    ("doc", "error"),
    [
        pytest.param([], "the schema is not an object", id="schema"),
        pytest.param(
            {"$defs": {"Nursery": {"properties": {}}, "Rules": {}}},
            "Rules.properties is not an object",
            id="Rules.properties",
        ),
        pytest.param(
            {
                "$defs": {
                    "Nursery": {"properties": {}},
                    "Rules": {"properties": {"nursery": {"anyOf": {}}}},
                }
            },
            "Rules.nursery.anyOf is not a list",
            id="anyOf",
        ),
        pytest.param(
            {
                "$defs": {
                    "Nursery": {"properties": {}},
                    "Rules": {"properties": {"nursery": {"anyOf": [{"$ref": 1}]}}},
                }
            },
            "Rules.nursery.anyOf.$ref is not a string",
            id="$ref",
        ),
        pytest.param(
            {
                "$defs": {
                    "Nursery": {"properties": {}},
                    "Rules": {
                        "properties": {
                            "nursery": {"anyOf": [{"$ref": "#/$defs/Wrapper"}]}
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
                    "Nursery": {"properties": {}},
                    "Rules": {
                        "properties": {
                            "nursery": {"anyOf": [{"$ref": "#/$defs/Wrapper"}]}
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
                    "Nursery": {"properties": {}},
                    "Rules": {
                        "properties": {
                            "nursery": {"anyOf": [{"$ref": "#/$defs/Wrapper"}]}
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
    planted.table.write_text(TABLE)
    assert run(planted, capfd) == (1, "", f"{TASK}: biome {VERSION}: {error}\n")


@pytest.mark.parametrize(
    ("config", "error"),
    [
        pytest.param("[]", "the config is not an object", id="config"),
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
def test_each_part_of_the_config_is_named(
    config: str, error: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The part of the org config that is not an object is named."""
    planted.config.write_text(config)
    planted.publish(schema(["useA"], []))
    assert run(planted, capfd) == (1, "", f"{TASK}: biome {VERSION}: {error}\n")


def test_a_malformed_table_row_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A row the domain reader refuses: red, its file, line and text (#2448)."""
    planted.publish(schema(["useA"], ["react"]))
    planted.carry("useA", [])
    planted.carry("react", [])
    planted.table.write_text("# a note\n\nreact\tidentity\n")
    said = (
        f"{TASK}: {planted.table}:3: an identity row has four columns:"
        " react\tidentity\n"
    )
    assert run(planted, capfd) == (1, "", said)


def test_the_fetch_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The schema is asked for with a sixty-second timeout."""
    asked: list[float] = []

    def refuse(_request: urllib.request.Request, *, timeout: float) -> NoReturn:
        asked.append(timeout)
        raise OSError

    monkeypatch.setattr(typed_std, "urlopen", refuse)
    assert biome_rules.fetch("http://127.0.0.1:1/schema.json") is None
    assert asked == [60.0]


def test_the_help_names_the_two_files(capfd: pytest.CaptureFixture[str]) -> None:
    """The usage line and the description, as argparse prints them."""
    with pytest.raises(SystemExit) as ended:
        biome_rules.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    lines = out.splitlines()
    assert lines[0] == "usage: belt biome-rules [-h] CONFIG TABLE"
    assert lines[2] == "Hold the org's biome config against biome's published schema"


def flushed_line(planted: Planted, out: support.Flushed) -> str:
    """Run the command, expecting a pass whose one line is flushed.

    Returns:
        The line.

    """
    assert biome_rules.main(planted.argv()) == 0
    assert out.at[-1] == out.getvalue()
    return out.getvalue()


def test_a_skip_with_no_config_is_flushed(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """The skip line is out before the task goes on."""
    planted.config.unlink()
    out = flushed()
    assert flushed_line(planted, out) == f"{TASK}: no belt biome config, skipped\n"


def test_a_skip_on_an_unreachable_schema_is_flushed(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """The skip line is out before the task goes on."""
    out = flushed()
    said = f"{TASK}: schema for {VERSION} unreachable, skipped\n"
    assert flushed_line(planted, out) == said


def test_the_count_is_flushed(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """The pass line is out before the task goes on."""
    planted.publish(schema(["useA"], []))
    out = flushed()
    said = f"{TASK}: all 1 nursery rules of {VERSION} are named\n"
    assert flushed_line(planted, out) == said
