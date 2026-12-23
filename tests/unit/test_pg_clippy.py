"""lint:pg-clippy's command, one row per branch with its message (#1911).

The task is belt/pg_clippy.py's one command (#2706). Each row calls
its `main` in this process, ended as the launcher ends it where it
refuses, in a planted git tree, with a directory of its own as the
belt's clippy config and the pgrx provisioning test_rust_lint.py
stands in for rust_lint.py, under its ladder of one flag; this helper
shares that plumbing through belt/rust_task.py and belt/clippy_ladder.py.
cargo, rustup and mise are stubs on PATH that log what they were
asked; the workspace's cargo metadata is read by the belt's real
gate_surface.py, and its extension's major derived by the real
belt/pgrx_env.py. Every row asserts the whole log, so a
row cannot pass by stopping early.
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, pg_clippy, pgrx_env, pgrx_postgres
from tests.support import shared as support
from tests.unit import test_rust_lint as planted

if TYPE_CHECKING:
    from pathlib import Path

TASK = "lint:pg-clippy"
# The stub cargo answers the workspace derivation as test_rust_lint.py's
# stubs do (#2004), then logs each call with the marks the prepare and
# the major's subshell exported, and the clippy config directory it saw.
# A manifest under fuzz/ reads STUB_FUZZ_METADATA.
CARGO = (
    planted.LOCATE
    + """\
marks="${STUB_PREPARED:-} ${STUB_MAJOR:-} ${CLIPPY_CONF_DIR:-}"
printf 'cargo %s [%s]\\n' "$*" "${marks}" >> "${STUB_LOG}"
case "$1" in
  fetch) exit "${STUB_FETCH_STATUS:-0}" ;;
  metadata)
    if [[ ${manifest} == fuzz/* ]]; then
      cat "${STUB_FUZZ_METADATA}"
    else
      cat "${STUB_METADATA}"
    fi
    exit "${STUB_METADATA_STATUS:-0}"
    ;;
  clippy) [[ $3 != "${STUB_RED:-none}@"* ]] || exit 101 ;;
  *) exit 99 ;;
esac
"""
)
TWO = planted.workspace(planted.member("a"), planted.member("ext", pgrx=True))
AT = "--manifest-path Cargo.toml"
# The statuses this file's rows plant, each its own; the prepare's is
# test_rust_lint.py's stub's.
FETCH_FAILED = 7
METADATA_FAILED = 4
FETCH = f"cargo fetch --locked {AT} [  ]"
METADATA = f"cargo metadata --no-deps --format-version 1 --locked {AT} [  ]"
REGISTER = ["prepare 17", "mise ls aqua:theseus-rs/postgresql-binaries --json"]
LADDER = "-- -D warnings"
OWN = (
    "--no-deps --all-targets --locked --keep-going --no-default-features"
    " --features pg17"
)


def clippy(spec: str, belt: Path, root: str = "Cargo.toml") -> str:
    """Write the log line of one extension's clippy at pg17.

    Returns:
        What the stub cargo logs.

    """
    at = f"--manifest-path {root}"
    return f"cargo clippy -p {spec} {at} {OWN} {LADDER} [yes pg17 {belt}]"


class Planted:
    """A planted tree, the belt's config directory and the stubs."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, env: support.Env
    ) -> None:
        """Plant the tree, the config directory and the stubs."""
        self.make_env = env
        # pgrx_postgres.py's `resolved`, which the registration calls in process.
        monkeypatch.setattr(pgrx_postgres, "resolved", planted.stub_pin)
        planted.plant_ladder(monkeypatch)
        monkeypatch.setattr(pgrx_env, "check", planted.stub_check)
        monkeypatch.setattr(pgrx_env, "major_env", planted.stub_major)
        tmp = tmp_path
        self.tree = tmp / "repo"
        self.bins = tmp / "bin"
        self.bins.mkdir()
        for name, text in (
            ("cargo", CARGO),
            ("rustup", planted.STUB_RUSTUP),
            ("mise", planted.STUB_MISE),
        ):
            (self.bins / name).write_text(text)
            (self.bins / name).chmod(0o755)
        (self.bins / "bash").symlink_to(planted.BASH)
        self.belt = tmp / "belt"
        self.belt.mkdir()
        self.log = tmp / "log"
        self.metadata = tmp / "metadata.json"
        self.metadata.write_text(TWO)
        self.fuzz_metadata = tmp / "fuzz-metadata.json"
        self.fuzz_metadata.write_text(planted.FUZZ)
        self.env = self.make_env(
            tmp / "home",
            PATH=os.pathsep.join((str(self.bins), "/usr/bin", "/bin")),
            MISE_TASK_NAME=TASK,
            ORG_FINDINGS="",
            STUB_LOG=str(self.log),
            STUB_METADATA=str(self.metadata),
            STUB_FUZZ_METADATA=str(self.fuzz_metadata),
        )
        (self.tree / "src").mkdir(parents=True)
        (self.tree / "Cargo.toml").write_text("[workspace]\n")
        subprocess.run(["git", "init", "-q"], cwd=self.tree, env=self.env, check=True)
        self.track()

    def track(self) -> None:
        """Track every file the tree holds, as the derivation reads them."""
        subprocess.run(["git", "add", "."], cwd=self.tree, env=self.env, check=True)

    def enter(self, monkeypatch: pytest.MonkeyPatch, **stub: str) -> None:
        """Stand in the tree, the row's stubs set and its config directory the belt's.

        The stub on the row's PATH is the cargo the derivation starts.
        """
        monkeypatch.setattr(pg_clippy, "MISE", self.belt)
        for name, value in (self.env | stub).items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def logged(self) -> list[str]:
        """Read what the stubs were asked.

        Returns:
            One line per call.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()

    def assert_logged(self, *lines: str) -> None:
        """Assert the stubs were asked exactly these, in order."""
        want = list(lines)
        assert want == self.logged()


@pytest.fixture
def planted_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, env=env)


def finding(*lines: str) -> str:
    """Say a finding as the task writes it to stderr.

    Returns:
        Its head line, then each detail line indented.

    """
    head, *detail = lines
    return f"{TASK}: {head}\n" + "".join(f"  {line}\n" for line in detail)


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            ["lint"],
            "belt pg-clippy: error: unrecognized arguments: lint",
            id='["lint"]',
        ),
    ],
)
def test_an_argument_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A usage error: argparse's exit 2 and its error.

    The task passes none; anything else is a caller's mistake.
    """
    with pytest.raises(SystemExit) as ended:
        pg_clippy.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt pg-clippy "), err
    assert err.splitlines()[-1] == error


def test_no_cargo_manifest_tracked_skips(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No Cargo.toml tracked: the task's own skip, before cargo is looked for."""
    (planted_state.bins / "cargo").unlink()
    subprocess.run(
        ["git", "rm", "-q", "--cached", "Cargo.toml"],
        cwd=planted_state.tree,
        env=planted_state.env,
        check=True,
    )
    planted_state.enter(monkeypatch)
    status = pg_clippy.main([])
    assert (status, *capfd.readouterr()) == (
        0,
        "lint:pg-clippy: no Cargo.toml tracked, skipped\n",
        "",
    )
    planted_state.assert_logged()


def test_no_cargo_raises_the_refusal(
    planted_state: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cargo.toml tracked and no cargo: the one refusal, its words, status 1."""
    (planted_state.bins / "cargo").unlink()
    planted_state.enter(monkeypatch)
    with pytest.raises(findings.RefusedError) as raised:
        pg_clippy.main([])
    refused = raised.value
    assert (str(refused), refused.subject, refused.status) == (
        "Cargo.toml present but cargo missing — pin rust in mise.toml",
        "",
        1,
    )


def test_cargo_missing_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No cargo on PATH: the toolchain is broken, never a skip."""
    (planted_state.bins / "cargo").unlink()
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: pg_clippy.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        finding("Cargo.toml present but cargo missing — pin rust in mise.toml") in err
    )
    planted_state.assert_logged()


def test_a_workspace_outside_the_tree_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The roots cannot be named: red, in cargo's words, nothing fetched."""
    planted_state.enter(monkeypatch, STUB_LOCATE_FAILS="1")
    status = launcher.ended(lambda: pg_clippy.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert "error: planted: Cargo.toml could not be read" in err
    planted_state.assert_logged()


def test_a_red_fetch_keeps_its_status(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`cargo fetch --locked` fails: nothing is derived after it."""
    planted_state.enter(monkeypatch, STUB_FETCH_STATUS=str(FETCH_FAILED))
    status = pg_clippy.main([])
    out = capfd.readouterr().out
    assert status == FETCH_FAILED
    planted_state.assert_logged(FETCH)
    assert not out


def test_a_red_metadata_is_never_a_workspace_with_no_extension(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing cargo metadata gives its status, not the skip."""
    planted_state.enter(monkeypatch, STUB_METADATA_STATUS=str(METADATA_FAILED))
    status = pg_clippy.main([])
    out = capfd.readouterr().out
    assert status == METADATA_FAILED
    planted_state.assert_logged(FETCH, METADATA)
    assert "skipped" not in out


def test_a_red_surface_is_never_a_workspace_with_no_extension(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The read refuses the metadata: its status, not the skip."""
    planted_state.metadata.write_text("not json")
    planted_state.enter(monkeypatch)
    status = pg_clippy.main([])
    out, err = capfd.readouterr()
    assert status == 1
    assert err.startswith("lint:pg-clippy: cargo metadata did not give JSON\n"), err
    planted_state.assert_logged(FETCH, METADATA)
    assert not out


def test_no_extension_skips_clean(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A workspace of plain crates has nothing for this task."""
    planted_state.metadata.write_text(planted.workspace(planted.member("a")))
    planted_state.enter(monkeypatch)
    status = pg_clippy.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == "lint:pg-clippy: no pgrx extension tracked, skipped\n"
    planted_state.assert_logged(FETCH, METADATA)


def test_clippy_missing_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rustup that lists no clippy: the remedy names the pin."""
    planted_state.enter(monkeypatch, STUB_COMPONENTS="rustfmt-host\\n")
    status = pg_clippy.main([])
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        finding(
            "clippy component missing — declare it with the rust pin in mise.toml:",
            (
                'rust = { version = "1.xx.x", profile = "minimal",'
                ' components = "clippy,rustfmt,llvm-tools" }'
            ),
        )
        in err
    )
    planted_state.assert_logged(FETCH, METADATA)


def test_a_red_prepare_keeps_its_status(
    planted_state: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The SDK or an ICU check fails: nothing is linted (#1774)."""
    planted_state.enter(monkeypatch, STUB_PREPARE_FAILS="1")
    status = pg_clippy.main([])
    assert status == planted.REFUSED
    planted_state.assert_logged(FETCH, METADATA, "prepare 17")


def test_a_missing_postgres_pin_keeps_its_status(
    planted_state: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pgrx_postgres.py reds a declared major with no pin (#1940)."""
    planted_state.enter(monkeypatch, STUB_PIN_MISSING="1")
    status = pg_clippy.main([])
    assert status == 1
    planted_state.assert_logged(FETCH, METADATA, *REGISTER)


def test_a_red_extension_keeps_clippys_status(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refused extension gives cargo's 101, and no summary."""
    planted_state.enter(monkeypatch, STUB_RED="ext")
    status = pg_clippy.main([])
    out = capfd.readouterr().out
    assert status == support.CARGO_FAILED
    planted_state.assert_logged(
        FETCH, METADATA, *REGISTER, clippy("ext@0.1.0", planted_state.belt)
    )
    assert not out


def test_a_clean_extension_says_what_was_linted(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At its highest major, with the canon's clippy.toml, under the ladder.

    `a` is no extension.
    """
    planted_state.enter(monkeypatch)
    status = pg_clippy.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    planted_state.assert_logged(
        FETCH, METADATA, *REGISTER, clippy("ext@0.1.0", planted_state.belt)
    )
    said = [
        "lint:pg-clippy: Cargo.toml: 1 extension(s) linted: ext(pg17)",
        (
            "lint:pg-clippy: clean at every stable group"
            " (restriction minus 0 named contradictions) and 0 named nursery lints"
        ),
    ]
    assert said == out.splitlines()


def test_every_extension_is_linted_and_named(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two extensions in one workspace: each its own clippy, both named."""
    planted_state.metadata.write_text(
        planted.workspace(
            planted.member("ext", pgrx=True), planted.member("other", pgrx=True)
        )
    )
    planted_state.enter(monkeypatch)
    assert pg_clippy.main([]) == 0
    planted_state.assert_logged(
        FETCH,
        METADATA,
        *REGISTER,
        clippy("ext@0.1.0", planted_state.belt),
        clippy("other@0.1.0", planted_state.belt),
    )
    assert capfd.readouterr().out.splitlines()[0] == (
        "lint:pg-clippy: Cargo.toml: 2 extension(s) linted: ext(pg17) other(pg17)"
    )


def test_the_variable_is_not_read(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """ORG_BELT_DIR and ORG_CANON_DIR naming an empty tree: the planted belt.

    clippy is handed the belt the row planted as CLIPPY_CONF_DIR.
    """
    empty = tmp_path / "empty"
    empty.mkdir()
    planted_state.enter(monkeypatch, ORG_BELT_DIR=str(empty), ORG_CANON_DIR=str(empty))
    status = pg_clippy.main([])
    assert status == 0, capfd.readouterr().err
    planted_state.assert_logged(
        FETCH, METADATA, *REGISTER, clippy("ext@0.1.0", planted_state.belt)
    )


def test_the_manifest_path_reaches_every_cargo_command(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fetch, metadata and clippy each name the workspace they read."""
    planted_state.enter(monkeypatch)
    status = pg_clippy.workspace("crates/Cargo.toml").status
    _out, err = capfd.readouterr()
    assert status == 0, err
    tail = "--manifest-path crates/Cargo.toml"
    planted_state.assert_logged(
        f"cargo fetch --locked {tail} [  ]",
        f"cargo metadata --no-deps --format-version 1 --locked {tail} [  ]",
        *REGISTER,
        (
            f"cargo clippy -p ext@0.1.0 {tail} {OWN} {LADDER} [yes pg17 "
            f"{planted_state.belt}]"
        ),
    )


def test_an_extension_in_a_second_root_is_linted_there(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pgrx extension in fuzz/Cargo.toml, its own root: linted at it.

    The root workspace holds a plain crate only; before #2004 the
    task read the root workspace alone and skipped clean.
    """
    planted_state.metadata.write_text(planted.workspace(planted.member("a")))
    planted_state.fuzz_metadata.write_text(
        planted.workspace(planted.member("ext", pgrx=True))
    )
    (planted_state.tree / "fuzz").mkdir()
    (planted_state.tree / "fuzz" / "Cargo.toml").write_text("[workspace]\n")
    planted_state.track()
    planted_state.enter(monkeypatch)
    status = pg_clippy.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    fuzz = "--manifest-path fuzz/Cargo.toml"
    planted_state.assert_logged(
        FETCH,
        METADATA,
        f"cargo fetch --locked {fuzz} [  ]",
        f"cargo metadata --no-deps --format-version 1 --locked {fuzz} [  ]",
        *REGISTER,
        clippy("ext@0.1.0", planted_state.belt, "fuzz/Cargo.toml"),
    )
    said = [
        "lint:pg-clippy: fuzz/Cargo.toml: 1 extension(s) linted: ext(pg17)",
        (
            "lint:pg-clippy: clean at every stable group"
            " (restriction minus 0 named contradictions) and 0 named nursery lints"
        ),
    ]
    assert said == out.splitlines()


def test_the_help_names_the_command_and_its_purpose(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is argparse's, for `belt pg-clippy`."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        pg_clippy.main(["--help"])
    out, _err = capfd.readouterr()
    assert ended.value.code == 0
    assert out == (
        "usage: belt pg-clippy [-h]\n\n"
        "Run the task's body\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )
