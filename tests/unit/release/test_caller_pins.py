"""Table tests for the reader of a caller's build-input pins (#1333).

One row per branch of the reader: each value form a `[tools]` entry
takes, each backend key a tool can be pinned under, and each refusal,
whose message is asserted whole — a refusal that exits 1 with the wrong
words sends a repository to the wrong remedy.
"""

import itertools
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, findings, launcher
from belt.release import caller_pins
from tests.support import shared as support

if TYPE_CHECKING:
    from tests.support.workflow_command import Runner

INPUT_OF = "every class that ships a Rust binary"


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["caller-pins"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise", "runner")


class Repo(Protocol):
    """What the `repo` fixture hands a row."""

    def __call__(self, config: str | None, **environments: str) -> None:
        """Run repo."""
        ...


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track) -> Repo:
    """Lay out a repository tracking a row's mise configs, and work in it.

    Returns:
        A function that writes `config` as mise.toml (None writes none)
        and each named environment's as its mise.<env>.toml, and makes the
        repository the working directory.

    """
    made = itertools.count()

    def lay_out(config: str | None, **environments: str) -> None:
        root = tmp_path / f"repo{next(made)}"
        root.mkdir()
        if config is not None:
            (root / "mise.toml").write_text(config)
        for name, held in environments.items():
            (root / f"mise.{name}.toml").write_text(held)
        track(root)
        monkeypatch.chdir(root)

    return lay_out


def installing(*tools: str) -> list[str]:
    """Spell the install mode's argv for `tools`.

    Returns:
        The argv.

    """
    return ["install", "--input-of", INPUT_OF, *tools]


# Each form a `[tools]` value takes yields the version on PATH.
def test_a_single_version(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """A plain string is the version."""
    repo('[tools]\nrust = "1.97.1"\n')
    status = launcher.ended(lambda: caller_pins.main(installing("rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "install=rust@1.97.1\n",
        "",
    )


def test_a_list_yields_its_first_entry(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """A second toolchain beside the first: the first is on PATH."""
    config = (
        "[tools]\nrust = [\n"
        '  { version = "1.97.1", components = "clippy,rustfmt,llvm-tools" },\n'
        '  { version = "nightly-2026-07-20", components = "rust-src" },\n'
        '  "1.82.0",\n]\n'
    )
    repo(config)
    status = launcher.ended(lambda: caller_pins.main(installing("rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (0, "install=rust@1.97.1\n", "")


def test_a_list_of_strings_yields_its_first_entry(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """The same rule for the plain-string list form."""
    config = '[tools]\nrust = ["1.96.0", "1.82.0"]\n'
    repo(config)
    status = launcher.ended(lambda: caller_pins.main(installing("rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (0, "install=rust@1.96.0\n", "")


def test_an_inline_table(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """An inline table yields its `version`."""
    config = '[tools]\nrust = { version = "1.97.1", components = "llvm-tools" }\n'
    repo(config)
    status = launcher.ended(lambda: caller_pins.main(installing("rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (0, "install=rust@1.97.1\n", "")


def test_the_tools_come_out_in_the_order_named(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """install_args reads in the job's order, not the config's."""
    config = (
        '[tools]\n"github:rust-secure-code/cargo-auditable" = "0.7.7"\n'
        'node = "26.13.0"\nrust = "1.97.1"\n'
    )
    repo(config)
    status = launcher.ended(
        lambda: caller_pins.main(installing("rust", "cargo-auditable"))
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "install=rust@1.97.1 github:rust-secure-code/cargo-auditable@0.7.7\n",
        "",
    )


# A tool is found by its name under whichever key pins it.
def test_a_tool_under_the_cargo_key(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """The compile-from-source form, emitted under its own key."""
    config = '[tools]\nrust = "1.97.1"\n"cargo:cargo-pgrx" = "0.19.3"\n'
    repo(config)
    status = launcher.ended(lambda: caller_pins.main(installing("cargo-pgrx")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "install=cargo:cargo-pgrx@0.19.3\n",
        "",
    )


def test_the_same_tool_under_a_github_key(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """The prebuilt form (#1334), read without being told the key."""
    config = '[tools]\n"github:rust-secure-code/cargo-auditable" = "0.7.7"\n'
    repo(config)
    status = launcher.ended(lambda: caller_pins.main(installing("cargo-auditable")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "install=github:rust-secure-code/cargo-auditable@0.7.7\n",
        "",
    )


def test_a_key_with_options_keeps_them(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """The key is the caller's, brackets and all."""
    config = '[tools]\n"ubi:owner/tool[exe=tool]" = "1.0.0"\n'
    repo(config)
    status = launcher.ended(lambda: caller_pins.main(installing("tool")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "install=ubi:owner/tool[exe=tool]@1.0.0\n",
        "",
    )


def test_the_same_tool_under_two_keys_is_refused(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Both would install and one would win: refused, by name."""
    config = (
        '[tools]\n"cargo:cargo-pgrx" = "0.19.3"\n'
        '"github:pgcentralfoundation/cargo-pgrx" = "0.19.3"\n'
    )
    repo(config)
    status = launcher.ended(lambda: caller_pins.main(installing("cargo-pgrx")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        1,
        "",
        (
            "::error::caller-pins: cargo-pgrx is pinned 2 times"
            " (cargo:cargo-pgrx in mise.toml,"
            " github:pgcentralfoundation/cargo-pgrx in mise.toml); mise would"
            " install each and put one on PATH, so pin it once\n"
        ),
    )


# A needed input the config does not pin is refused by name.
def test_a_missing_pin(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """The assertion wording the builds already used, no fallback."""
    repo('[tools]\nrust = "1.97.1"\n')
    status = launcher.ended(
        lambda: caller_pins.main(installing("rust", "cargo-auditable"))
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        1,
        "",
        (
            "::error::caller-pins: cargo-auditable missing — pin"
            " cargo-auditable in this"
            " repository's mise config; it is a build input of every class"
            " that ships a Rust binary\n"
        ),
    )


def test_every_missing_pin_is_named(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Two missing inputs, two lines: one run names both remedies."""
    repo('[tools]\njq = "1.8.2"\n')
    code = launcher.ended(
        lambda: caller_pins.main(installing("rust", "cargo-auditable"))
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (code, out) == (1, "")
    assert err.splitlines() == [
        (
            "::error::caller-pins: rust missing — pin rust in this"
            " repository's mise"
            " config; it is a build input of every class that ships a Rust"
            " binary"
        ),
        (
            "::error::caller-pins: cargo-auditable missing — pin"
            " cargo-auditable in this"
            " repository's mise config; it is a build input of every class"
            " that ships a Rust binary"
        ),
    ]


def test_an_empty_version_is_missing(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """An empty list or table pins nothing."""
    repo("[tools]\nrust = []\n")
    code = launcher.ended(lambda: caller_pins.main(installing("rust")))
    err = capfd.readouterr().err
    assert code == 1
    assert "::error::caller-pins: rust missing — pin rust" in err


def test_no_config(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """No config at all: refused, naming what it could not read."""
    repo(None)
    status = launcher.ended(
        lambda: caller_pins.main(installing("rust", "cargo-auditable"))
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        1,
        "",
        (
            "::error::caller-pins: no mise config is tracked in this"
            " repository (mise.toml, mise.<env>.toml), so rust,"
            " cargo-auditable cannot be read; pin them there: they are build"
            " inputs of every class that ships a Rust binary\n"
        ),
    )


@pytest.mark.parametrize(
    "config", ["tools = 0\n", "tools = [0]\n", 'tools = ["rust"]\n']
)
def test_tools_that_is_not_a_table(
    config: str, capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """`tools = 0` and `tools = [0]` refuse by name (#1556's shrunk examples).

    Both died with a TypeError before: the reader iterated the value
    as if it were a table.
    """
    repo(config)
    status = launcher.ended(lambda: caller_pins.main(installing("rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        1,
        "",
        (
            "::error::caller-pins: tools in mise.toml is not a"
            " table, so no tool"
            " is pinned there; pin the build inputs of every class"
            " that ships a Rust binary under [tools]\n"
        ),
    )


def test_an_environments_pins_are_read_beside_the_roots(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """A pin sits in the file of the work that starts it (#3460)."""
    repo(
        '[tools]\nnode = "26.13.0"\n',
        rust='[tools]\nrust = "1.97.1"\n',
        pgrx='[tools]\n"cargo:cargo-pgrx" = "0.19.3"\n',
    )
    status = launcher.ended(
        lambda: caller_pins.main(installing("cargo-pgrx", "rust", "node"))
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        (
            "install=cargo:cargo-pgrx@0.19.3 rust@1.97.1 node@26.13.0\n"
            "environments=pgrx,rust\n"
        ),
        "",
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["install", "--input-of", INPUT_OF, "rust"],
        ["env", "--input-of", INPUT_OF, "RUST=rust"],
    ],
    ids=["install", "env"],
)
def test_one_pin_in_two_files_is_refused(
    argv: list[str], capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Which one a task got would hang on its environment: refused, both named."""
    repo('[tools]\nrust = "1.97.1"\n', rust='[tools]\nrust = "1.98.0"\n')
    status = launcher.ended(lambda: caller_pins.main(argv))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        1,
        "",
        (
            "::error::caller-pins: rust is pinned 2 times (rust in mise.toml,"
            " rust in mise.rust.toml); mise would install each and put one on"
            " PATH, so pin it once\n"
        ),
    )


# An input a job needs only where the repository has it.
CONFIG = '[tools]\nrust = "1.97.1"\n"go:golang.org/x/vuln/cmd/govulncheck" = "v1.1.4"\n'


def test_pinned_is_installed(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Pinned: emitted under its own key, after the needed tools."""
    repo(CONFIG)
    status = launcher.ended(
        lambda: caller_pins.main(installing("--if-pinned", "govulncheck", "rust"))
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "install=rust@1.97.1 go:golang.org/x/vuln/cmd/govulncheck@v1.1.4\n",
        "",
    )


def test_unpinned_is_skipped(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Not pinned: nothing emitted and nothing refused."""
    repo(CONFIG)
    status = launcher.ended(
        lambda: caller_pins.main(installing("--if-pinned", "go", "rust"))
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "install=rust@1.97.1\n",
        "",
    )


def test_the_same_input_unmarked_is_refused(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Without --if-pinned, the same absent pin is refused by name."""
    repo(CONFIG)
    status = launcher.ended(lambda: caller_pins.main(installing("go", "rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        1,
        "",
        (
            "::error::caller-pins: go missing — pin go in this"
            " repository's mise"
            " config; it is a build input of every class that ships a"
            " Rust binary\n"
        ),
    )


def test_nothing_pinned_emits_an_empty_list(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """The job's own belt keys still stand beside an empty list."""
    repo(CONFIG)
    status = caller_pins.main(
        installing("--if-pinned", "go", "--if-pinned", "cargo-pgrx")
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "install=\n",
        "",
    )


def test_two_keys_are_refused_even_when_optional(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Optional is about presence, not about ambiguity."""
    config = (
        '[tools]\n"cargo:cargo-pgrx" = "0.19.3"\n'
        '"github:pgcentralfoundation/cargo-pgrx" = "0.19.3"\n'
    )
    repo(config)
    status = launcher.ended(
        lambda: caller_pins.main(installing("--if-pinned", "cargo-pgrx"))
    )
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out, err) == (
        1,
        "",
        (
            "::error::caller-pins: cargo-pgrx is pinned 2 times"
            " (cargo:cargo-pgrx in mise.toml,"
            " github:pgcentralfoundation/cargo-pgrx in mise.toml); mise would"
            " install each and put one on PATH, so pin it once\n"
        ),
    )


# The versions alone, for a build that installs in its own container,
# each read by its exact key (#2710).
ENV_CONFIG = (
    "[tools]\nrust = [\n"
    '  { version = "1.99.1", components = "clippy" },\n'
    '  { version = "nightly-2026-07-20" },\n]\n'
    '"cargo:cargo-pgrx" = "0.19.3"\n'
)
PGRX_ENV = [
    "env",
    "--input-of",
    "the pgrx-extension class",
    "RUST_VERSION=rust",
    "PGRX_VERSION=cargo:cargo-pgrx",
]
PGRX_MISSING = (
    "::error::caller-pins: cargo:cargo-pgrx missing — pin cargo:cargo-pgrx"
    " in this repository's mise config; it is a build input of the"
    " pgrx-extension class\n"
)


def test_each_variable_gets_its_keys_version(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """The pgrx build's two inputs, each its own key's. Red on main."""
    repo(ENV_CONFIG)
    status = launcher.ended(lambda: caller_pins.main(PGRX_ENV))
    out, err = runner.variables(), capfd.readouterr().err
    assert (status, out, err) == (
        0,
        "RUST_VERSION=1.99.1\nPGRX_VERSION=0.19.3\n",
        "",
    )


def test_the_tool_under_another_key_is_refused(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """A `github:` pin is a release tag, never handed off as a crate version."""
    repo(
        '[tools]\nrust = "1.99.1"\n'
        '"github:pgcentralfoundation/cargo-pgrx" = "v0.20.1"\n'
    )
    status = launcher.ended(lambda: caller_pins.main(PGRX_ENV))
    out, err = runner.variables(), capfd.readouterr().err
    assert (status, out, err) == (1, "", PGRX_MISSING)


def test_a_key_pinned_at_no_version_is_refused(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """The key is there and pins nothing: the same refusal."""
    repo('[tools]\nrust = "1.99.1"\n"cargo:cargo-pgrx" = []\n')
    status = launcher.ended(lambda: caller_pins.main(PGRX_ENV))
    out, err = runner.variables(), capfd.readouterr().err
    assert (status, out, err) == (1, "", PGRX_MISSING)


def test_every_missing_key_is_named(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Each key the config lacks, in the order named, under the class."""
    repo('[tools]\n"github:rust-secure-code/cargo-auditable" = "v0.7.8"\n')
    status = launcher.ended(lambda: caller_pins.main(PGRX_ENV))
    out, err = runner.variables(), capfd.readouterr().err
    assert (status, out, err) == (
        1,
        "",
        (
            "::error::caller-pins: rust missing — pin rust in this"
            " repository's mise config; it is a build input of the"
            " pgrx-extension class\n" + PGRX_MISSING
        ),
    )


def test_env_with_no_config_names_its_keys(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """No config: the keys asked for, named in the one refusal."""
    repo(None)
    status = launcher.ended(lambda: caller_pins.main(PGRX_ENV))
    out, err = runner.variables(), capfd.readouterr().err
    assert (status, out) == (1, "")
    assert err == (
        "::error::caller-pins: no mise config is tracked in this repository"
        " (mise.toml, mise.<env>.toml), so rust, cargo:cargo-pgrx cannot be"
        " read; pin them there: they are build inputs of the pgrx-extension"
        " class\n"
    )


# A call that names nothing would install everything: refused, as is
# every argv the reader cannot read a pin from.
@pytest.mark.parametrize(
    ("argv", "said"),
    [
        pytest.param(
            [],
            "belt caller-pins: error: the following arguments are required: mode",
            id="no mode",
        ),
        pytest.param(
            ["install", "rust"],
            "belt caller-pins install: error: the following arguments are"
            " required: --input-of",
            id="install, no class",
        ),
        pytest.param(
            ["env", "RUST_VERSION=rust"],
            "belt caller-pins env: error: the following arguments are"
            " required: --input-of",
            id="env, no class",
        ),
        pytest.param(
            ["install", "--input-of", INPUT_OF],
            "belt caller-pins: error: install names at least one tool",
            id="install, no tool",
        ),
        *(
            pytest.param(
                ["env", "--input-of", INPUT_OF, pair],
                "belt caller-pins: error: env takes VAR=KEY pairs",
                id=f"env {pair}",
            )
            for pair in ("rust", "=rust", "RUST_VERSION=")
        ),
    ],
)
def test_a_usage_error_says_what_is_wrong(
    argv: list[str], said: str, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """The usage error's status and line, naming what is missing."""
    with pytest.raises(SystemExit) as raised:
        caller_pins.main(argv)
    assert raised.value.code == support.USAGE
    out, err = runner.outputs(), capfd.readouterr().err
    assert not out
    assert err.splitlines()[-1] == said


def test_a_variable_is_named_up_to_the_first_equals_sign(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """A variable name holds no `=`, so the rest names the tool."""
    repo('[tools]\nrust = "1.99.1"\n')
    status = launcher.ended(
        lambda: caller_pins.main(["env", "--input-of", INPUT_OF, "A=B=rust"])
    )
    out, err = runner.variables(), capfd.readouterr().err
    assert (status, out) == (1, "")
    assert err.startswith("::error::caller-pins: B=rust missing — pin B=rust in")


@pytest.mark.parametrize(
    ("key", "tool"),
    [
        ("rust", "rust"),
        ("cargo:cargo-pgrx", "cargo-pgrx"),
        ("github:pgcentralfoundation/cargo-pgrx", "cargo-pgrx"),
        ("ubi:org/tool[exe=tool,matching=[x]]", "tool"),
    ],
)
def test_a_key_names_its_tool(key: str, tool: str) -> None:
    """The last segment, before the first `[` of any options."""
    assert caller_pins.tool_name(key) == tool


def test_a_tools_entries_are_read_under_any_key(tmp_path: Path) -> None:
    """Every entry of every key naming the tool, each with its profile."""
    config = tmp_path / "mise.toml"
    config.write_text(
        '[tools]\nrust = [{ version = "1.99.1", profile = "minimal" }, "1.85.0"]\n'
        'node = "26.13.0"\n"core:rust" = { version = "1.98.0", profile = 1 }\n'
    )
    assert caller_pins.entries_of(config, "rust") == [
        caller_pins.Entry(version="1.99.1", profile="minimal"),
        caller_pins.Entry(version="1.85.0", profile=""),
        caller_pins.Entry(version="1.98.0", profile=""),
    ]


@pytest.mark.parametrize("value", ["1", "{ version = 1 }", "[1]"])
def test_a_version_that_is_not_a_string_is_missing(
    value: str, capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """A number pins no version mise could install."""
    repo(f"[tools]\nrust = {value}\n")
    status = launcher.ended(lambda: caller_pins.main(installing("rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out) == (1, "")
    assert err.startswith("::error::caller-pins: rust missing — pin rust in")


def test_a_config_with_no_tools_table_pins_nothing(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """No `[tools]` at all: every needed tool is missing, by name."""
    repo('[env]\nRUST_LOG = "info"\n')
    status = launcher.ended(lambda: caller_pins.main(installing("rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out) == (1, "")
    assert err == (
        "::error::caller-pins: rust missing — pin rust in this repository's"
        f" mise config; it is a build input of {INPUT_OF}\n"
    )


def test_every_refusal_is_named_after_a_tool_under_two_keys(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """A tool refused for its two keys stops nothing after it."""
    repo('[tools]\n"cargo:cargo-pgrx" = "0.19.3"\n"ubi:x/cargo-pgrx" = "0.19.3"\n')
    status = launcher.ended(lambda: caller_pins.main(installing("cargo-pgrx", "rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out) == (1, "")
    assert err == (
        "::error::caller-pins: cargo-pgrx is pinned 2 times"
        " (cargo:cargo-pgrx in mise.toml, ubi:x/cargo-pgrx in mise.toml); mise"
        " would install each and put one on PATH, so pin it once\n"
        "::error::caller-pins: rust missing — pin rust in this repository's"
        f" mise config; it is a build input of {INPUT_OF}\n"
    )


def test_a_tool_pinned_at_no_version_is_missing(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """An empty list pins nothing a job could install."""
    repo("[tools]\nrust = []\n")
    status = launcher.ended(lambda: caller_pins.main(installing("rust")))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (status, out) == (1, "")
    assert err.startswith("::error::caller-pins: rust missing — pin rust in")


def test_each_missing_key_is_its_own_refusal(repo: Repo) -> None:
    """The reader raises one annotated refusal per key, in the order named."""
    repo('[tools]\nrust = "1.97.1"\n')
    with pytest.RaisesGroup(
        findings.RefusedError,
        findings.RefusedError,
        match=r"^keys the caller does not pin$",
    ) as group:
        caller_pins.read_keys(Path.cwd(), ["go", "rust", "node"], INPUT_OF)
    said = [
        (str(each), each.subject, each.status, each.annotate)
        for each in group.value.exceptions
        if isinstance(each, findings.RefusedError)
    ]
    assert said == [
        (
            (
                f"{key} missing — pin {key} in this repository's mise config;"
                f" it is a build input of {INPUT_OF}"
            ),
            "",
            1,
            True,
        )
        for key in ("go", "node")
    ]


def test_each_missing_tool_is_its_own_refusal(repo: Repo) -> None:
    """The reader raises one annotated refusal per tool, in the order named."""
    repo('[tools]\nrust = "1.97.1"\n')
    with pytest.RaisesGroup(
        findings.RefusedError,
        findings.RefusedError,
        match=r"^tools the caller does not pin as needed$",
    ) as group:
        caller_pins.read_pins(Path.cwd(), ["go", "rust", "node"], ["deno"], INPUT_OF)
    assert [
        (str(each), each.subject, each.status, each.annotate)
        for each in group.value.exceptions
        if isinstance(each, findings.RefusedError)
    ] == [(caller_pins.missing(tool, INPUT_OF), "", 1, True) for tool in ("go", "node")]


def test_the_tree_named_is_the_one_read(repo: Repo) -> None:
    """The root's configs, though the caller stands in another repository."""
    repo('[tools]\nrust = "1.97.1"\n', go='[tools]\ngo = "1.27.0"\n')
    named = Path.cwd()
    repo('[tools]\nnode = "26.5.1"\n')
    assert caller_pins.read_keys(named, ["rust", "go"], INPUT_OF) == {
        "rust": "1.97.1",
        "go": "1.27.0",
    }


def test_no_config_is_one_refusal(repo: Repo) -> None:
    """A repository with no config is refused once, annotated, naming the tools."""
    repo(None)
    with pytest.raises(findings.RefusedError) as refused:
        caller_pins.read_keys(Path.cwd(), ["rust"], INPUT_OF)
    assert (
        str(refused.value),
        refused.value.subject,
        refused.value.status,
        refused.value.annotate,
    ) == (
        (
            "no mise config is tracked in this repository (mise.toml,"
            " mise.<env>.toml), so rust cannot be read; pin them there: they"
            f" are build inputs of {INPUT_OF}"
        ),
        "",
        1,
        True,
    )


def test_a_config_that_does_not_decode_carries_its_file(tmp_path: Path) -> None:
    """A mise config that is not TOML, named by its path (#3116)."""
    path = tmp_path / "mise.toml"
    path.write_text("[tools")
    with pytest.raises(decoded.UndecodableError) as caught:
        caller_pins.tools_of(path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expected ']' at the end of a table declaration (at end of document)",
    )


# A job that holds a signing identity installs a plain key alone (#3459).
@pytest.mark.parametrize(
    ("tool", "version"), [("node", "26.15.1"), ("rust", "1.100.1")]
)
def test_a_plain_key_is_read(
    tool: str,
    version: str,
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
    repo: Repo,
) -> None:
    """The publisher's own release, at the caller's version."""
    repo(f'[tools]\n{tool} = "{version}"\n')
    argv = ["install", "--plain", "--input-of", INPUT_OF, tool]
    assert launcher.ended(lambda: caller_pins.main(argv)) == 0
    assert (runner.outputs(), capfd.readouterr().err) == (
        f"install={tool}@{version}\n",
        "",
    )


@pytest.mark.parametrize("key", ["github:someone/node", "npm:node", "node[x=y]"])
def test_another_key_is_refused_by_name_in_a_publish_job(
    key: str, capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A key that names whose release is fetched never runs beside the identity."""
    repo(f'[tools]\n"{key}" = "26.15.1"\n')
    argv = ["install", "--plain", "--input-of", INPUT_OF, "node"]
    assert launcher.ended(lambda: caller_pins.main(argv)) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"::error::caller-pins: node is pinned as {key}; {INPUT_OF} holds a"
            " signing identity, so it installs node under that name alone\n"
        ),
    )


@pytest.mark.parametrize(
    "version",
    [
        "path:./tools/node",
        "ref:main",
        "sub-1:latest",
        "prefix:26.15",
        "latest",
        "system",
        "26",
        "26.15",
        "v26.15.1",
        "26.15.1-rc.1",
        "26.15.1 path:./tools/node",
    ],
)
def test_a_version_that_is_not_exact_is_refused_in_a_publish_job(
    version: str, capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """A `path:` runs from the checkout, and the others name no one release."""
    repo(f'[tools]\nnode = "{version}"\n')
    argv = ["install", "--plain", "--input-of", INPUT_OF, "node"]
    assert launcher.ended(lambda: caller_pins.main(argv)) == 1
    out, err = runner.outputs(), capfd.readouterr().err
    assert out == ""
    assert err.startswith("::error::caller-pins: node is pinned at ")
    assert err.endswith(
        f"; {INPUT_OF} holds a signing identity, so it installs node at an exact"
        " X.Y.Z alone\n"
    )


def test_a_publish_job_names_the_key_and_the_version_it_refuses(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """Each its own finding, the version quoted as the caller wrote it."""
    repo('[tools]\n"npm:node" = "path:./x"\n')
    argv = ["install", "--plain", "--input-of", INPUT_OF, "node"]
    assert launcher.ended(lambda: caller_pins.main(argv)) == 1
    holds = f"{INPUT_OF} holds a signing identity, so it installs node"
    assert capfd.readouterr() == (
        "",
        (
            f"::error::caller-pins: node is pinned as npm:node; {holds} under that"
            " name alone\n"
            f"::error::caller-pins: node is pinned at 'path:./x'; {holds} at an"
            " exact X.Y.Z alone\n"
        ),
    )


def test_a_build_job_takes_any_version(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Without `--plain` the version is the caller's own, as written."""
    repo('[tools]\nnode = "26"\n')
    assert launcher.ended(lambda: caller_pins.main(installing("node"))) == 0
    assert (runner.outputs(), capfd.readouterr().err) == ("install=node@26\n", "")


def test_a_build_job_takes_any_key(
    capfd: pytest.CaptureFixture[str], runner: Runner, repo: Repo
) -> None:
    """Without `--plain` the caller's own key is the key emitted."""
    repo('[tools]\n"github:someone/node" = "26.15.1"\n')
    assert launcher.ended(lambda: caller_pins.main(installing("node"))) == 0
    assert (runner.outputs(), capfd.readouterr().err) == (
        "install=github:someone/node@26.15.1\n",
        "",
    )


# A key or a version that is more than one line, or holds a control character.
@pytest.mark.parametrize(
    "row",
    [
        (
            'rust = "1.90.0\\nextra=1"',
            ["install", "--input-of", INPUT_OF, "rust"],
            "rust is pinned as 'rust' at '1.90.0\\nextra=1' in mise.toml;",
        ),
        (
            'node = "26.15.1\\n"',
            ["install", "--plain", "--input-of", INPUT_OF, "node"],
            "node is pinned as 'node' at '26.15.1\\n' in mise.toml;",
        ),
        (
            '"evil\\nadded=2:x/rust" = "1.90.0"',
            ["install", "--input-of", INPUT_OF, "--if-pinned", "rust"],
            "rust is pinned as 'evil\\nadded=2:x/rust' at '1.90.0' in mise.toml;",
        ),
        (
            '"cargo:cargo-pgrx" = "0.19.3\\nBASH_ENV=/tmp/x"',
            ["env", "--input-of", INPUT_OF, "V=cargo:cargo-pgrx"],
            (
                "cargo:cargo-pgrx is pinned as 'cargo:cargo-pgrx' at"
                " '0.19.3\\nBASH_ENV=/tmp/x' in mise.toml;"
            ),
        ),
        (
            '"a\\nb" = "1"',
            ["env", "--input-of", INPUT_OF, "V=a\nb"],
            "a%0Ab is pinned as 'a\\nb' at '1' in mise.toml;",
        ),
    ],
    ids=[
        "install, a version",
        "with an identity",
        "install, a key",
        "env, a version",
        "env, a key",
    ],
)
def test_a_pin_that_holds_a_line_end_is_refused(
    row: tuple[str, list[str], str],
    runner: Runner,
    repo: Repo,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No key and no version is that, so none is written for the job to read."""
    config, argv, said = row
    repo(f"[tools]\n{config}\n")
    status = launcher.ended(lambda: caller_pins.main(argv))
    assert (status, runner.outputs(), runner.variables()) == (1, "", "")
    assert capfd.readouterr().err == (
        f"::error::caller-pins: {said} a key and a version hold no line end and no"
        " other control character\n"
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["install", "--input-of", INPUT_OF, "--plain", "rust"],
        ["env", "--input-of", INPUT_OF, "V=rust"],
    ],
    ids=["install", "env"],
)
def test_a_config_whose_name_holds_a_line_end_is_refused(
    argv: list[str],
    runner: Runner,
    repo: Repo,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """It is of no environment, whose name would be written for the job."""
    environment = "rust\ninstall=npm:some-package@1.0.0"
    repo("", **{environment: '[tools]\nrust = "1.90.0"\n'})
    status = launcher.ended(lambda: caller_pins.main(argv))
    assert (status, runner.outputs(), runner.variables()) == (1, "", "")
    assert capfd.readouterr().err == (
        "::error::caller-pins: 'mise.rust\\ninstall=npm:some-package@1.0.0.toml'"
        " names no environment: a mise config's name holds no line end and no other"
        " control character\n"
    )
