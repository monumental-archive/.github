"""lint:rust lints every workspace member, past a red one (#726).

Linted as one workspace, the first crate clippy refused ended the run:
the members after it were never linted, and their findings surfaced
only once the first was fixed, one crate per round trip. lint:rust now
lints each member as its own package and reports every red crate by
name, with cargo's own exit status.

The rows up to `Planted` call belt.rust_lint's `main` in this process,
standing in a planted git tree. The workspace is edtf's, from the `cargo metadata`
captured in testdata/release/edtf-cargo-metadata.json and read by the
belt's real belt.gate_surface. cargo and rustup are stubs: clippy
refuses the first member and passes the rest, and the stub records each
crate it was asked to lint. clippy's verdict on a crate is clippy's to
prove; the row is about which crates are asked.

Each task's whole body is `belt rust-lint` (#1911, #2706), the skip
when no Cargo.toml is tracked included. The rows from `Planted` on call
its `main` in this process too, ended as the launcher ends it, one row
per branch of lint:rust and of fix:rust with its message asserted,
under the belt's own configs, with pgrx provisioning a stub and a
ladder of one flag.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import NamedTuple, Protocol

import pytest

from belt import (
    clippy_ladder,
    findings,
    launcher,
    pgrx_env,
    pgrx_postgres,
    rust_lint,
    tracked,
)
from belt.tree import MISE
from tests.support import shared as support
from tests.support import standins, trees
from tests.support.ended import ended

# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"

# The form every remedy shows a Rust pin in (#2982).
PIN = (
    'rust = { version = "1.xx.x", profile = "minimal",'
    ' components = "clippy,rustfmt,llvm-tools" }'
)

METADATA = (
    Path(__file__).parents[1] / "testdata" / "release" / "edtf-cargo-metadata.json"
)
# What clippy 0.1.100 printed for a crate that writes a lint name it does
# not hold in every place one can stand, and the same run coloured.
LINT_NAMES = Path(__file__).parents[1] / "testdata" / "clippy-1.100.1-lint-names"
BASH = support.tool("bash")
MEMBERS = [
    "edtf-core",
    "edtf-calendars",
    "edtf-normalize",
    "edtf-wasm",
    "edtf-cli",
    "edtf-postgres",
]

# Every cargo stub answers `cargo locate-project` first, as the belt's
# workspace derivation asks it (#2004), and logs nothing for it: a
# manifest under fuzz/ is its own root (or STUB_FUZZ_ROOT's answer), any
# other is the tree's top Cargo.toml, and STUB_LOCATE_FAILS fails each.
# `manifest` is the call's --manifest-path, for the rest of the stub.
LOCATE = """\
#!/usr/bin/env bash
manifest=""
prev=""
for arg in "$@"; do
  [[ ${prev} != --manifest-path ]] || manifest=${arg}
  prev=${arg}
done
if [[ $1 == locate-project ]]; then
  if [[ -n ${STUB_LOCATE_FAILS:-} ]]; then
    echo "error: planted: ${manifest} could not be read" >&2
    exit 101
  fi
  case ${manifest} in
    fuzz/*) echo "${STUB_FUZZ_ROOT:-${PWD}/fuzz/Cargo.toml}" ;;
    *) echo "${PWD}/Cargo.toml" ;;
  esac
  exit 0
fi
"""
CARGO = (
    LOCATE
    + """\
case "$1" in
  fmt | fetch) ;;
  metadata) cat "${STUB_METADATA}" ;;
  clippy)
    echo "$3" >> "${CLIPPY_LOG}"
    if [[ $3 == edtf-core@* ]]; then
      echo "error: planted finding in $3"
      exit 101
    fi
    ;;
  *) exit 1 ;;
esac
"""
)

# The task asks `rustup ... | grep -q "^clippy"` under pipefail. grep -q
# leaves at its first match, and a stub that is still writing the next
# line then dies of SIGPIPE, which pipefail reads as "clippy missing":
# the task stops before clippy and writes no log (measured: 19 misses in
# 8,000 under four parallel loops; #1623's merge queue, run 44617571290).
# So the stub ignores SIGPIPE and exits 0 whether or not it was read.
RUSTUP = """\
#!/usr/bin/env bash
trap '' PIPE
printf 'clippy-x86_64-unknown-linux-gnu\\n' 2> /dev/null
printf 'rustfmt-x86_64-unknown-linux-gnu\\n' 2> /dev/null
exit 0
"""

# A listing longer than a pipe buffer: the row's first line, 200 kB of
# blank lines, then its last. A probe that stops at the first line closes
# the pipe on a rustup still writing (#1637).
RUSTUP_LONG = """\
#!/usr/bin/env bash
printf '%s\\n' "${STUB_FIRST}"
head -c 200000 /dev/zero | tr '\\0' '\\n'
printf '%s\\n' "${STUB_LAST}"
"""


class Linted(NamedTuple):
    """What one in-process run of lint:rust returned and printed."""

    returncode: int
    stdout: str
    stderr: str


class Lint(Protocol):
    """Run lint:rust over the planted workspace."""

    def __call__(
        self, rustup: str = ..., planted: dict[str, str] | None = ..., **stub: str
    ) -> tuple[Linted, list[str]]:
        """Plant the tree and stubs, then lint it in this process."""
        ...


def assert_every_member_linted(done: Linted, asked: list[str]) -> None:
    """Assert clippy reached every member and named the red one."""
    assert done.returncode == support.CARGO_FAILED, done.stdout + done.stderr
    want = [f"{m}@1.3.3" for m in MEMBERS]
    assert want == asked
    linted = f"lint:rust: Cargo.toml: 6 crate(s) linted: {' '.join(MEMBERS)}\n"
    assert linted in done.stdout
    assert "lint:rust: red: edtf-core (Cargo.toml)\n" in done.stderr


# One red crate does not hide the rest (#726).
@pytest.fixture
def lint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    store: standins.Store,
) -> Lint:
    """Give each row lint:rust over a planted workspace, run in this process.

    `planted` maps a tracked path to its text, written over the
    default `Cargo.toml` and `src/lib.rs`.

    Returns:
        The runner: it answers what lint:rust returned and printed, and
        the crates clippy was asked.

    """

    def run(
        rustup: str = RUSTUP, planted: dict[str, str] | None = None, **stub: str
    ) -> tuple[Linted, list[str]]:
        files = {"Cargo.toml": "[workspace]\n", "src/lib.rs": "\n"}
        files |= planted or {}
        tree = tmp_path / "repo"
        for name, text in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        bindir = tmp_path / "bin"
        store.toolchain(bindir / "cargo", CARGO)
        store.toolchain(bindir / "rustup", rustup)
        log = tmp_path / "clippy.log"
        environ = env(tmp_path / "home")
        subprocess.run(["git", "init", "-q"], cwd=tree, env=environ, check=True)
        subprocess.run(["git", "add", "."], cwd=tree, env=environ, check=True)
        environ["PATH"] = f"{bindir}{os.pathsep}{environ['PATH']}"
        environ |= {
            "STUB_METADATA": str(METADATA),
            "CLIPPY_LOG": str(log),
            "MISE_TASK_NAME": "lint:rust",
            "ORG_FINDINGS": "",
        }
        environ |= stub
        monkeypatch.chdir(tree)
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        capfd.readouterr()
        status = launcher.ended(lambda: rust_lint.main(["lint"]))
        out, err = capfd.readouterr()
        asked = log.read_text().split() if log.exists() else []
        return Linted(status, out, err), asked

    return run


def test_a_red_first_member_leaves_the_rest_linted(lint: Lint) -> None:
    """All six members are asked; the red one is named; cargo's 101 is kept."""
    assert_every_member_linted(*lint())


def test_clippy_ahead_of_a_long_listing_is_found(lint: Lint) -> None:
    """`clippy…` first, then 200 kB: the component is there (#1637).

    On main the clippy probe stopped at the first line and
    reported the component missing (exit 1).
    """
    done, asked = lint(
        RUSTUP_LONG,
        STUB_FIRST="clippy-x86_64-unknown-linux-gnu",
        STUB_LAST="rustfmt-x86_64-unknown-linux-gnu",
    )
    assert "component missing" not in done.stderr
    assert_every_member_linted(done, asked)


def test_rustfmt_ahead_of_a_long_listing_is_found(lint: Lint) -> None:
    """`rustfmt…` first, then 200 kB, then clippy: both are there (#1637).

    On main the rustfmt probe stopped at the first line and
    reported the component missing (exit 1).
    """
    done, asked = lint(
        RUSTUP_LONG,
        STUB_FIRST="rustfmt-x86_64-unknown-linux-gnu",
        STUB_LAST="clippy-x86_64-unknown-linux-gnu",
    )
    assert "component missing" not in done.stderr
    assert_every_member_linted(done, asked)


LIB = "src/lib.rs"
MEMBER = "crates/a/Cargo.toml"
PACKAGE = '[package]\nname = "a"\nversion = "0.1.0"\n'
# What every red row of the #1857 check prints, whatever it found.
UNSEEN = "lint:rust: suppression clippy's allow_attributes cannot see:\n"
REMEDY = '    #[expect(the_lint, reason = "why this code is right as written")]\n'
WIDE = "lint:rust: expectation on a module or a crate:\n"
NOT_ASKED: list[str] = []
GROUP = "lint:rust: crate-level suppression of a whole clippy group: src/lib.rs\n"


# The suppressions clippy cannot see are refused by name (#1857).
#
# clippy's allow_attributes refuses an outer `#[allow]` and nothing
# else. Each red row plants one form it cannot see and asserts the
# task names the file and the form, and that clippy still reached
# every member (#2500); on main the task let each of them through to
# clippy. Each green row plants a form that stays legal and asserts
# clippy reached every member, the unchanged verdict of
# `EveryMemberIsLinted`.
def assert_refused(lint: Lint, planted: dict[str, str], finding: str) -> None:
    """Assert the task names `finding`, and clippy still lints every member."""
    done, asked = lint(planted=planted)
    assert_every_member_linted(done, asked)
    assert UNSEEN in done.stderr
    assert f"  {finding}\n" in done.stderr
    assert REMEDY in done.stderr


def assert_passed(lint: Lint, planted: dict[str, str]) -> None:
    """Assert the check lets it through and clippy reaches every member."""
    done, asked = lint(planted=planted)
    assert UNSEEN not in done.stderr
    assert WIDE not in done.stderr
    assert_every_member_linted(done, asked)


def test_an_inner_clippy_allow_is_refused(lint: Lint) -> None:
    """`#![allow(clippy::unwrap_used, reason = "x")]`: red, by line."""
    attr = '#![allow(clippy::unwrap_used, reason = "x")]'
    assert_refused(lint, {LIB: f"//! A crate.\n{attr}\n"}, f"{LIB}:2: {attr}")


def test_an_inner_cfg_attr_allow_is_refused(lint: Lint) -> None:
    """`#![cfg_attr(test, allow(clippy::unwrap_used))]`: red."""
    attr = "#![cfg_attr(test, allow(clippy::unwrap_used))]"
    assert_refused(lint, {LIB: f"{attr}\n"}, f"{LIB}:1: {attr}")


def test_an_inner_rustc_allow_is_refused(lint: Lint) -> None:
    """`#![allow(dead_code)]`, a rustc lint: red."""
    assert_refused(
        lint, {LIB: "#![allow(dead_code)]\n"}, f"{LIB}:1: #![allow(dead_code)]"
    )


def test_a_cfg_attr_rustfmt_broke_across_lines_is_refused(lint: Lint) -> None:
    """The multi-line shape rustfmt writes for a long cfg_attr: red."""
    text = "#![cfg_attr(\n    test,\n    allow(clippy::unwrap_used)\n)]\n"
    assert_refused(
        lint, {LIB: text}, f"{LIB}:1: #![cfg_attr( test, allow(clippy::unwrap_used) )]"
    )


def test_an_expect_on_an_item_passes(lint: Lint) -> None:
    """`#[expect(clippy::unwrap_used, reason = "x")]` on a fn: green."""
    text = '#[expect(clippy::unwrap_used, reason = "x")]\nfn f() {}\n'
    assert_passed(lint, {LIB: text})


def test_a_manifest_rustc_allow_is_refused(lint: Lint) -> None:
    """`[lints.rust] dead_code = "allow"`, the form that works today: red."""
    text = f'{PACKAGE}\n[lints.rust]\ndead_code = "allow"\n'
    assert_refused(lint, {MEMBER: text}, f'{MEMBER}: [lints.rust] dead_code = "allow"')


def test_a_manifest_clippy_allow_is_refused(lint: Lint) -> None:
    """`[lints.clippy] unwrap_used = "allow"`: red."""
    text = f'{PACKAGE}\n[lints.clippy]\nunwrap_used = "allow"\n'
    assert_refused(
        lint, {MEMBER: text}, f'{MEMBER}: [lints.clippy] unwrap_used = "allow"'
    )


def test_a_workspace_table_form_allow_is_refused(lint: Lint) -> None:
    """`[workspace.lints.clippy] x = { level = "allow", priority = 1 }`: red."""
    text = (
        "[workspace]\n\n[workspace.lints.clippy]\n"
        'unwrap_used = { level = "allow", priority = 1 }\n'
    )
    assert_refused(
        lint,
        {"Cargo.toml": text},
        'Cargo.toml: [workspace.lints.clippy] unwrap_used = "allow"',
    )


def test_a_manifest_warn_or_deny_passes(lint: Lint) -> None:
    """`x = "warn"`, `y = { level = "deny" }`, `workspace = true`: green."""
    text = (
        f"{PACKAGE}\n[lints]\nworkspace = true\n\n[lints.clippy]\n"
        'unwrap_used = "warn"\nexpect_used = { level = "deny", priority = 1 }\n'
    )
    assert_passed(lint, {MEMBER: text})


def test_a_group_allow_is_refused_by_the_group_grep(lint: Lint) -> None:
    """`#![allow(clippy::pedantic)]`: red with the group message."""
    done, asked = lint(planted={LIB: "#![allow(clippy::pedantic)]\n"})
    assert_every_member_linted(done, asked)
    assert GROUP in done.stderr


def test_a_group_expect_is_refused_by_the_group_grep(lint: Lint) -> None:
    """`#![expect(clippy::pedantic, reason = "x")]`: red, the same."""
    planted = {LIB: '#![expect(clippy::pedantic, reason = "x")]\n'}
    done, asked = lint(planted=planted)
    assert_every_member_linted(done, asked)
    assert GROUP in done.stderr


def test_a_lint_named_after_a_group_passes_the_group_grep(lint: Lint) -> None:
    """`clippy::cargo_common_metadata` is one lint, not the cargo group."""
    planted = {LIB: '#![expect(clippy::cargo_common_metadata, reason = "x")]\n'}
    done, asked = lint(planted=planted)
    assert_every_member_linted(done, asked)
    assert GROUP not in done.stderr


# The rustup stub answers 0 even when nobody reads it (#1623).
def test_a_reader_that_has_gone_does_not_kill_the_stub(
    env: support.Env, tmp_path: Path
) -> None:
    """Written into a pipe whose reader is closed, the stub still exits 0."""
    stub = tmp_path / "rustup"
    stub.write_text(RUSTUP)
    read, write = os.pipe()
    os.close(read)
    try:
        done = subprocess.run(
            ["bash", str(stub), "component", "list", "--installed"],
            stdout=write,
            env=env(),
        )
    finally:
        os.close(write)
    assert done.returncode == 0


# The rows below call belt/rust_lint.py's `main` in this process (#1911),
# in a planted tree, against a planted belt whose pgrx provisioning
# and Postgres pin check are stubs, under a ladder of one flag. cargo,
# rustup and mise are stubs on a PATH that holds nothing else, and each
# logs what it was asked. The workspace: two plain members, `a` and `b`;
# and `ext`, a pgrx extension at majors 16 and 17.
# The fuzz root's metadata is STUB_FUZZ_METADATA's; STUB_FMT_RED names
# the one root whose format check fails, and STUB_RED the crates clippy
# refuses; STUB_SAYS names the one crate whose clippy prints
# STUB_CLIPPY_OUT, every crate's where unset. Each clippy call logs the
# CLIPPY_CONF_DIR it saw to `.conf`; the *_ERR variables are written to
# stderr, `printf %b` reading their escapes.
STUB_CARGO = (
    LOCATE
    + """\
printf 'cargo %s\\n' "$*" >> "${STUB_LOG}"
[[ $1 != clippy ]] || printf '%s\\n' "${RUSTFLAGS-unset}" >> "${STUB_LOG}.flags"
[[ $1 != clippy ]] || printf '%s\\n' "${CLIPPY_CONF_DIR-unset}" >> "${STUB_LOG}.conf"
if [[ $1 == clippy ]]; then
  says=${STUB_SAYS:-${3%@*}}
  [[ $3 != "${says}@"* ]] || printf '%s' "${STUB_CLIPPY_OUT:-}"
  printf '%b' "${STUB_CLIPPY_ERR:-}" >&2
  [[ $2 != --fix ]] || exit "${STUB_FIX_STATUS:-0}"
  for red in ${STUB_RED:-}; do
    [[ $3 != "${red}@"* ]] || exit 101
  done
  exit 0
fi
case "$1" in
  fmt)
    if [[ ${manifest} == "${STUB_FMT_RED:-none}" ]]; then
      echo "Diff in ${manifest}"
      exit 1
    fi
    printf '%s' "${STUB_FMT_OUT:-}"
    printf '%b' "${STUB_FMT_ERR:-}" >&2
    exit "${STUB_FMT_STATUS:-0}"
    ;;
  fetch) exit "${STUB_FETCH_STATUS:-0}" ;;
  metadata)
    if [[ ${manifest} == fuzz/* ]]; then
      cat "${STUB_FUZZ_METADATA}"
    else
      cat "${STUB_METADATA}"
    fi
    ;;
  *) exit 99 ;;
esac
"""
)
STUB_RUSTUP = """\
#!/usr/bin/env bash
printf '%b' "${STUB_COMPONENTS-clippy-host\\nrustfmt-host\\n}"
exit "${STUB_RUSTUP_STATUS:-0}"
"""
STUB_MISE = (
    standins.NAMING
    + """\
printf 'mise %s\\n' "$*" >> "${STUB_LOG}"
echo '[]'
"""
)
# What the belt's provisioning is replaced with: a check that logs its
# majors (or refuses) and returns a mark the stub cargo logs, a major's
# headers as a second mark, and a pin check that reads its input and
# exits as the row says. The ladder is `plant_ladder`'s.
#
# Each stub that fails fails with a status of its own, so a row reads
# whose status the run kept.
# A refused check or union, the belt's status for a red (#2191).
REFUSED = 1
FETCH_FAILED = 7
FORMAT_FAILED = 4
FIX_PASS_FAILED = 6
PIN_MISSING = 1
EXTENSION_FAILED = 9


def stub_check(majors: str, _env: object) -> dict[str, str]:
    """Stand in for pgrx_env.check: log, refuse when the row says so.

    Returns:
        A mark the stub cargo logs.

    Raises:
        findings.RefusedError: STUB_PREPARE_FAILS is set.

    """
    with Path(os.environ["STUB_LOG"]).open("a") as log:
        log.write(f"prepare {majors}\n")
    if os.environ.get("STUB_PREPARE_FAILS"):
        raise findings.RefusedError(PLANTED)
    return {"STUB_PREPARED": "yes"}


def stub_major(major: str, _env: object) -> dict[str, str]:
    """Stand in for pgrx_env.major_env: the major as a second mark.

    Returns:
        The mark.

    """
    return {"STUB_MAJOR": f"pg{major}"}


def plant_ladder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the org's ladder one flag and no named lint, for a row's log."""
    monkeypatch.setattr(clippy_ladder, "GROUPS", ("-D", "warnings"))
    monkeypatch.setattr(clippy_ladder, "EXCLUSIONS", ())


def stub_pin(_majors: str, _listing: bytes) -> list[Path]:
    """Stand in for pgrx_postgres.resolved: refuse where STUB_PIN_MISSING is set.

    Returns:
        A plan.

    Raises:
        findings.RefusedError: the row names a missing pin.

    """
    if os.environ.get("STUB_PIN_MISSING"):
        raise findings.RefusedError(PLANTED)
    return [Path("planned")]


FIX_CARGO = (
    LOCATE
    + """\
marks="${STUB_PREPARED:-} ${STUB_MAJOR:-}"
printf 'cargo %s [%s]\\n' "$*" "${marks}" >> "${STUB_LOG}"
[[ $1 != clippy ]] || printf '%s\\n' "${RUSTFLAGS-unset}" >> "${STUB_LOG}.flags"
[[ $1 != clippy ]] || printf '%s\\n' "${CLIPPY_CONF_DIR-unset}" >> "${STUB_LOG}.conf"
if [[ $1 == metadata ]]; then
  if [[ ${manifest} == fuzz/* ]]; then
    cat "${STUB_FUZZ_METADATA}"
  else
    cat "${STUB_METADATA}"
  fi
fi
[[ $1 != clippy || $4 != --workspace ]] || exit "${STUB_FIX_STATUS:-0}"
[[ $1 != clippy || $5 != ext ]] || exit "${STUB_EXT_STATUS:-0}"
[[ $1 != clippy || $5 != parse ]] || exit "${STUB_HARNESS_STATUS:-0}"
[[ $1 != fmt ]] || exit "${STUB_FMT_STATUS:-0}"
exit 0
"""
)


def member(name: str, *, pgrx: bool = False) -> dict[str, object]:
    """Write one package of cargo metadata.

    Returns:
        The package, a pgrx extension at pg16 and pg17 when asked.

    """
    return {
        "id": f"{name} 0.1.0",
        "name": name,
        "version": "0.1.0",
        "features": {"pg16": [], "pg17": []} if pgrx else {},
        "dependencies": [{"name": "pgrx"}] if pgrx else [],
        "manifest_path": f"/ws/{name}/Cargo.toml",
    }


def workspace(*packages: dict[str, object]) -> str:
    """Write cargo metadata for a workspace of the given members.

    Returns:
        The JSON cargo prints.

    """
    members: list[object] = [pkg["id"] for pkg in packages]
    document: dict[str, object] = {
        "workspace_root": "/ws",
        "workspace_members": members,
        "packages": list(packages),
    }
    return json.dumps(document)


THREE = workspace(member("a"), member("b"), member("ext", pgrx=True))
PLAIN = workspace(member("a"), member("b"))
# The members of PLAIN clippy is asked to lint, one call each.
LINTED = ("a", "b")
# The second root of a two-root tree: a cargo-fuzz crate, its own
# workspace (#2004).
FUZZ = workspace(member("parse"))
EVERY_CRATE: list[str] = ["a@0.1.0", "b@0.1.0", "parse@0.1.0"]
TWO_ROOTS = {"fuzz/Cargo.toml": "[workspace]\n", "fuzz/fuzz_targets/parse.rs": "\n"}
# The tree's roots with TWO_ROOTS planted: each formatted and linted.
ROOTS = ("Cargo.toml", "fuzz/Cargo.toml")
# The root workspace with a fuzz crate among its members, which carries
# the marker `cargo fuzz init` writes, and cargo-fuzz requires, or does
# not (#2930).
HARNESS = workspace(
    member("a"), member("parse") | {"metadata": {"cargo-fuzz": True}}, member("b")
)
UNMARKED = workspace(member("a"), member("parse"), member("b"))
OUTSIDE = (
    "fuzz/Cargo.toml belongs to a workspace outside this tree: /elsewhere/Cargo.toml"
)
OUTSIDE_REMEDY = (
    "give it its own [workspace] table, or make it a member of a tracked workspace"
)
SKIP_MESSAGE = [
    "#![rustfmt::skip] exempts an entire file — never allowed",
    "#[rustfmt::skip] must carry a '// rustfmt-skip: <why>' marker above it",
    (
        "rustfmt has no #[expect] analogue, so the comment is the only"
        " thing a reviewer sees"
    ),
]


class Planted:
    """A planted tree and the stubs, for rust_lint.py's rows."""

    task = "lint:rust"
    cargo = STUB_CARGO

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant the tree and the stubs; the belt is the package's own."""
        self.make_env = env
        # pgrx_postgres.py's `resolved`, which the registration calls in process.
        monkeypatch.setattr(pgrx_postgres, "resolved", stub_pin)
        plant_ladder(monkeypatch)
        monkeypatch.setattr(pgrx_env, "check", stub_check)
        monkeypatch.setattr(pgrx_env, "major_env", stub_major)
        tmp = tmp_path
        self.tree = tmp / "repo"
        self.bins = tmp / "bin"
        for name, text in (
            ("cargo", self.cargo),
            ("rustup", STUB_RUSTUP),
            ("mise", STUB_MISE),
        ):
            store.toolchain(self.bins / name, text)
        # The stubs' own interpreter; the rest of PATH is the system's,
        # which holds no cargo, rustup or mise.
        (self.bins / "bash").symlink_to(BASH)
        self.belt = MISE
        self.log = tmp / "log"
        self.metadata = tmp / "metadata.json"
        self.metadata.write_text(THREE)
        self.fuzz_metadata = tmp / "fuzz-metadata.json"
        self.fuzz_metadata.write_text(FUZZ)
        self.env = self.make_env(
            tmp / "home",
            PATH=os.pathsep.join((str(self.bins), "/usr/bin", "/bin")),
            MISE_TASK_NAME=self.task,
            ORG_FINDINGS="",
            STUB_LOG=str(self.log),
            STUB_METADATA=str(self.metadata),
            STUB_FUZZ_METADATA=str(self.fuzz_metadata),
        )
        self.plant({"Cargo.toml": "[workspace]\n", "src/lib.rs": "\n"})

    def plant(self, files: dict[str, str]) -> None:
        """Write files into the tree and track them."""
        for name, text in files.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        if not (self.tree / ".git").exists():
            subprocess.run(
                ["git", "init", "-q"], cwd=self.tree, env=self.env, check=True
            )
        subprocess.run(["git", "add", "."], cwd=self.tree, env=self.env, check=True)

    def enter(self, monkeypatch: pytest.MonkeyPatch, **stub: str) -> None:
        """Stand in the tree, the row's stubs set."""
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

    def asked(self, verb: str) -> list[str]:
        """Read the stub log's calls of one cargo subcommand.

        Returns:
            Those lines, in order.

        """
        return [line for line in self.logged() if line.startswith(f"cargo {verb} ")]

    def flags(self) -> list[str]:
        """Read what RUSTFLAGS each clippy call saw.

        Returns:
            One per call, in order, `unset` for none.

        """
        return self.log.with_name(f"{self.log.name}.flags").read_text().splitlines()

    def finding(self, *lines: str) -> str:
        """Say a finding as the task writes it to stderr.

        Returns:
            Its head line, then each detail line indented.

        """
        head, *detail = lines
        return f"{self.task}: {head}\n" + "".join(f"  {line}\n" for line in detail)

    def conf(self) -> list[str]:
        """Read the CLIPPY_CONF_DIR each clippy call saw.

        Returns:
            One directory per call.

        """
        return self.log.with_name(f"{self.log.name}.conf").read_text().splitlines()


@pytest.fixture
def planted_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    store: standins.Store,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, env=env, store=store)


def test_cargo_missing_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No cargo pinned: said once, and no cargo leg is reached to say it again."""
    (planted_state.bins / "cargo").unlink()
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err.count(standins.refused("lint:rust", "cargo")) == 1
    assert planted_state.logged() == NOT_ASKED


def test_clippy_missing_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rustup that lists no clippy: the remedy names the pin."""
    planted_state.enter(monkeypatch, STUB_COMPONENTS="rustfmt-host\\n")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "clippy component missing — declare it with the rust pin in"
            " mise.rust.toml:",
            PIN,
            "(installed with the toolchain, before tasks run — never mid-run)",
        )
        in err
    )


def test_no_rustup_reads_as_no_clippy(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No rustup: no component is installed."""
    (planted_state.bins / "rustup").unlink()
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 1
    assert "lint:rust: clippy component missing" in err


def test_a_failing_rustup_reads_as_no_clippy(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rustup that exits nonzero: what it printed is not believed."""
    planted_state.enter(monkeypatch, STUB_RUSTUP_STATUS="1")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 1
    assert "lint:rust: clippy component missing" in err


def unnamed(planted: Planted, config: str, version: str) -> str:
    """Say the finding for an entry of the pin that names no profile.

    Returns:
        The finding, as the task writes it to stderr.

    """
    return planted.finding(
        f"{config}: rust '{version}' names no profile — write its entry as:",
        f'{{ version = "{version}", profile = "minimal" }}',
        (
            "with every component a task runs named in it: minimal brings no"
            " clippy and no rustfmt"
        ),
        (
            "without a profile the machine decides, and rustup's default adds the"
            " html docs, which no task reads"
        ),
    )


@pytest.mark.parametrize(
    ("pin", "versions"),
    [
        ('rust = { version = "1.99.1", components = "clippy" }', ["1.99.1"]),
        ('rust = { version = "1.99.1", profile = "" }', ["1.99.1"]),
        ('rust = { version = "1.85.0" }', ["1.85.0"]),
        ('rust = "1.85.0"', ["1.85.0"]),
        (
            'rust = [{ version = "1.99.1", profile = "minimal" }, "1.85.0"]',
            ["1.85.0"],
        ),
        (
            (
                'rust = ["1.99.1", { version = "1.98.0", profile = "minimal" },'
                ' { version = "nightly-2026-07-20", components = "rust-src" }]'
            ),
            ["1.99.1", "nightly-2026-07-20"],
        ),
    ],
    ids=[
        "table",
        "empty-profile",
        "version-alone",
        "bare-string",
        "one-bad-entry",
        "two-bad-entries",
    ],
)
def test_a_pin_with_no_profile_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    pin: str,
    versions: list[str],
) -> None:
    """Each entry that names none is said, and only those; clippy still runs."""
    planted_state.plant({"mise.toml": f"[tools]\n{pin}\n"})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    want = "".join(unnamed(planted_state, "mise.toml", each) for each in versions)
    assert (status, err) == (1, want)
    assert len(planted_state.asked("clippy")) == len(LINTED)


@pytest.mark.parametrize(
    "config",
    [
        '[tools]\nrust = { version = "1.99.1", profile = "minimal" }\n',
        '[tools]\nnode = "26.13.0"\n',
        "[tools]\nrust = []\n",
        '[env]\nRUST_LOG = "info"\n',
        "tools = 1\n",
    ],
    ids=["profile", "no-rust-pin", "empty-list", "no-tools", "tools-not-a-table"],
)
def test_a_config_with_no_unnamed_profile_is_clean(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    config: str,
) -> None:
    """A pin that names its profile, or no Rust pin at all: nothing is said."""
    planted_state.plant({"mise.toml": config})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert (status, err) == (0, "")


def test_every_tracked_config_is_held_and_no_other(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The root's and each environment's; an untracked one is not the tree's."""
    planted_state.plant({
        "mise.toml": '[tools]\nrust = "1.85.0"\n',
        "mise.rust.toml": '[tools]\nrust = "1.99.1"\n',
    })
    (planted_state.tree / "mise.fuzz.toml").write_text('[tools]\nrust = "1.98.0"\n')
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    want = unnamed(planted_state, "mise.toml", "1.85.0") + unnamed(
        planted_state, "mise.rust.toml", "1.99.1"
    )
    assert (status, err) == (1, want)


def test_a_local_clippy_toml_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tracked clippy.toml lowers the org's knobs: red, by name."""
    planted_state.plant({"clippy.toml": "\n", "crates/a/rustfmt.toml": "\n"})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "repo-local Rust tool configuration is not the org's:",
            "clippy.toml",
            "crates/a/rustfmt.toml",
            "the knobs live in the canon's mise/clippy.toml and mise/rustfmt.toml,",
            "delivered through CLIPPY_CONF_DIR and rustfmt's --config-path",
            (
                "a setting this repo genuinely needs is argued into the canon,"
                " not kept locally"
            ),
        )
        in err
    )


def test_the_canon_holds_its_delivered_configs(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the identity tracked, mise/clippy.toml is the belt's own (#746)."""
    planted_state.plant({
        "security/identity.toml": "\n",
        "mise/clippy.toml": "\n",
        "mise/rustfmt.toml": "\n",
    })
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 0, err


def test_a_consumer_mise_clippy_toml_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the identity, mise/clippy.toml is a shadow config."""
    planted_state.plant({"mise/clippy.toml": "\n"})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 1
    assert "lint:rust: repo-local Rust tool configuration" in err
    assert "  mise/clippy.toml\n" in err


def test_rustfmt_missing_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rustup that lists no rustfmt: the remedy names the pin."""
    planted_state.enter(monkeypatch, STUB_COMPONENTS="clippy-host\\n")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "rustfmt component missing — declare it with the rust pin in"
            " mise.rust.toml:",
            PIN,
        )
        in err
    )


def test_a_whole_file_skip_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`#![rustfmt::skip]`, indented: never allowed."""
    planted_state.plant({"src/lib.rs": "  #![rustfmt::skip]\n"})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "formatting suppressed without a written decision: src/lib.rs(whole-file)",
            *SKIP_MESSAGE,
        )
        in err
    )


def test_a_narrow_skip_without_a_marker_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`#[rustfmt::skip]` with no `rustfmt-skip:` comment: red."""
    planted_state.plant({"src/a.rs": "#[rustfmt::skip]\nfn f() {}\n", "src/b.rs": "\n"})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "formatting suppressed without a written decision: src/a.rs(no marker)",
            *SKIP_MESSAGE,
        )
        in err
    )


def test_a_narrow_skip_with_a_marker_passes(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`// rustfmt-skip: <why>` above it: green."""
    text = "// rustfmt-skip: a table\n#[rustfmt::skip]\nfn f() {}\n"
    planted_state.plant({"src/a.rs": text})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 0, err


def test_a_vendored_skip_is_not_read(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """vendor/ is not the repository's code; a deleted file is passed over."""
    planted_state.plant({"vendor/x/lib.rs": "#![rustfmt::skip]\n", "src/gone.rs": "\n"})
    (planted_state.tree / "src" / "gone.rs").unlink()
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 0, err


def test_a_rustfmt_warning_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rustfmt warning with exit 0: an ignored option is a weaker format."""
    warning = "Warning: Unknown configuration option `x`\n"
    planted_state.enter(monkeypatch, STUB_FMT_OUT=warning)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "Cargo.toml: rustfmt warned — an ignored option means a weaker format,"
            " silently"
        )
        in err
    )
    assert warning in err


def test_unformatted_code_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing format check: the diff is shown and fix:rust named."""
    diff = "Diff in src/lib.rs at line 1:\n"
    planted_state.enter(monkeypatch, STUB_FMT_OUT=diff, STUB_FMT_STATUS="1")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "Cargo.toml: formatting differs from the org's — run 'mise run fix:rust'"
        )
        in err
    )
    assert diff in err
    assert "formatting clean" not in out


def test_a_suppression_clippy_cannot_see_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """rust_suppressions.py reads every tracked manifest and source."""
    planted_state.plant({"src/lib.rs": "#![allow(dead_code)]\n"})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 1
    assert UNSEEN in err


def test_a_failing_fetch_keeps_its_status(
    planted_state: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing `cargo fetch`: its status, and no metadata read."""
    planted_state.enter(monkeypatch, STUB_FETCH_STATUS=str(FETCH_FAILED))
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    assert status == FETCH_FAILED
    assert planted_state.asked("metadata") == NOT_ASKED


# A finding does not hide the next one the run can make (#2500). Each
# row plants two (or more) findings that the task once split across
# runs, the first ending it, and asserts every message.
NO_CLIPPY = (
    "clippy component missing — declare it with the rust pin in mise.rust.toml:",
    PIN,
    "(installed with the toolchain, before tasks run — never mid-run)",
)
NO_RUSTFMT = (
    "rustfmt component missing — declare it with the rust pin in mise.rust.toml:",
    PIN,
)
UNFORMATTED = "Cargo.toml: formatting differs from the org's — run 'mise run fix:rust'"


def test_no_cargo_and_no_clippy_are_both_said(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No cargo, no component and a whole-file skip: each is said."""
    (planted_state.bins / "cargo").unlink()
    planted_state.plant({"src/lib.rs": "#![rustfmt::skip]\n"})
    planted_state.enter(monkeypatch, STUB_COMPONENTS="")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    for finding in (
        standins.refused("lint:rust", "cargo"),
        planted_state.finding(*NO_CLIPPY),
        planted_state.finding(*NO_RUSTFMT),
        planted_state.finding(
            "formatting suppressed without a written decision: src/lib.rs(whole-file)",
            *SKIP_MESSAGE,
        ),
    ):
        assert finding in err


def test_every_check_before_clippy_is_said_and_clippy_runs(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A local config, no rustfmt, a skip and a suppression; then clippy's red."""
    planted_state.plant({
        "clippy.toml": "\n",
        "src/lib.rs": "#![rustfmt::skip]\n",
        "src/a.rs": "#![allow(dead_code)]\n",
    })
    planted_state.enter(monkeypatch, STUB_COMPONENTS="clippy-host\\n", STUB_RED="a")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == support.CARGO_FAILED, out + err
    assert "lint:rust: repo-local Rust tool configuration is not the org's:" in err
    assert planted_state.finding(*NO_RUSTFMT) in err
    assert (
        "lint:rust: formatting suppressed without a written decision:"
        " src/lib.rs(whole-file)\n"
    ) in err
    assert UNSEEN in err
    assert planted_state.finding("red: a (Cargo.toml)") in err
    assert planted_state.asked("fmt") == NOT_ASKED


def test_a_rustfmt_warning_does_not_hide_its_diff(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A warning and a diff from one format check: both are said."""
    warning = "Warning: Unknown configuration option `x`\n"
    planted_state.enter(monkeypatch, STUB_FMT_OUT=warning, STUB_FMT_STATUS="1")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "Cargo.toml: rustfmt warned — an ignored option means a weaker format,"
            " silently"
        )
        + planted_state.finding(UNFORMATTED)
    ) in err
    assert err.count(warning) == 1


def test_a_red_format_leaves_the_members_linted(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unformatted code and a red member: both are said, clippy's status kept."""
    planted_state.enter(monkeypatch, STUB_FMT_STATUS="1", STUB_RED="a")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == support.CARGO_FAILED, out + err
    assert planted_state.finding(UNFORMATTED) in err
    assert planted_state.finding("red: a (Cargo.toml)") in err
    assert "lint:rust: Cargo.toml: 2 crate(s) linted: a b\n" in out


def test_a_failing_fetch_leaves_the_format_checked(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed fetch: the format check, which reads no graph, still runs."""
    planted_state.enter(
        monkeypatch, STUB_FETCH_STATUS=str(FETCH_FAILED), STUB_FMT_STATUS="1"
    )
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == FETCH_FAILED, out + err
    assert planted_state.finding(UNFORMATTED) in err


def test_no_clippy_leaves_the_format_checked(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No clippy and unformatted code: both are said, and clippy is not run."""
    planted_state.enter(
        monkeypatch, STUB_COMPONENTS="rustfmt-host\\n", STUB_FMT_STATUS="1"
    )
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert planted_state.finding(*NO_CLIPPY) in err
    assert planted_state.finding(UNFORMATTED) in err
    assert planted_state.asked("clippy") == NOT_ASKED
    assert "clean at every group" not in out


def test_a_feature_finding_does_not_hide_an_unknown_lint(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both of verdict's findings from one clippy output, and the population."""
    said = (
        "error: package `a` does not contain this feature: x\n"
        "warning[E0602]: unknown lint: `clippy::x`\n"
    )
    planted_state.enter(monkeypatch, STUB_CLIPPY_OUT=said)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        "lint:rust: Cargo.toml: CLIPPY_FEATURES names a feature some crate in this"
        " workspace lacks\n"
    ) in err
    assert (
        "lint:rust: Cargo.toml: a lint name this toolchain does not hold"
        " — unknown lint: `clippy::x`\n"
    ) in err
    assert "lint:rust: Cargo.toml: 2 crate(s) linted: a b\n" in out


def test_unreadable_metadata_is_red(
    planted_state: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Metadata that is not JSON: the read's status, nothing linted.

    The finding is belt/cargo_workspace.py's, which
    test_cargo_workspace.py asserts.
    """
    planted_state.metadata.write_text("not json")
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    assert status == 1
    assert planted_state.asked("clippy") == NOT_ASKED


def test_a_workspace_of_no_member_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Metadata naming no member: never a pass over nothing."""
    planted_state.metadata.write_text(workspace())
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            "Cargo.toml: a Cargo.toml is tracked but cargo metadata names no"
            " workspace member"
        )
        in err
    )


def test_a_clean_workspace_prints_its_population(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each plain member is linted; the extension is named."""
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    said = [
        "lint:rust: Cargo.toml: formatting clean",
        "lint:rust: Cargo.toml: 2 crate(s) linted: a b",
        "lint:rust: Cargo.toml: pgrx extension(s), linted by lint:pg-clippy: ext",
        (
            "lint:rust: clean at every group, restriction and nursery included,"
            " minus 0 named exclusions"
        ),
    ]
    assert said == out.splitlines()
    clippy = (
        "--no-deps --all-targets --all-features --locked --keep-going"
        " --manifest-path Cargo.toml"
    )
    fmt = "--manifest-path Cargo.toml -- --config-path"
    want = [
        "cargo fetch --locked --manifest-path Cargo.toml",
        f"cargo fmt --all --check {fmt} {planted_state.belt}/rustfmt.toml",
        (
            "cargo metadata --no-deps --format-version 1 --locked"
            " --manifest-path Cargo.toml"
        ),
        f"cargo clippy -p a@0.1.0 {clippy} -- -D warnings",
        f"cargo clippy -p b@0.1.0 {clippy} -- -D warnings",
    ]
    assert want == planted_state.logged()


def test_a_clippy_pass_is_in_the_log_as_it_is_kept(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each line of either stream, its blanks and one with no end among them."""
    script = "printf 'a  \\n'; printf '  bX' >&2; exit 3"
    ended = rust_lint.clippy_pass(["sh", "-c", script], os.environ)
    assert ended == (3, ["a  \n", "  bX"])
    assert capfd.readouterr() == ("a  \n  bX\n", "")


def test_clippy_mode_runs_the_clippy_passes_alone(
    every_workspace: EveryWorkspace,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`lint`'s clippy calls, every workspace, and none of its text checks (#3361).

    The tree holds what `lint` refuses in text: a whole-file skip, a local
    config and a file rustfmt would change.
    """
    every_workspace.plant({"clippy.toml": "\n", "src/lib.rs": "#![rustfmt::skip]\n"})
    every_workspace.enter(
        monkeypatch, STUB_FMT_STATUS="1", MISE_TASK_NAME="lint-platform:rust"
    )
    assert launcher.ended(lambda: rust_lint.main(["lint"])) == 1
    whole = every_workspace.asked("clippy")
    assert len(every_workspace.asked("fmt")) == len(ROOTS)
    every_workspace.log.unlink()
    capfd.readouterr()
    status = launcher.ended(lambda: rust_lint.main(["clippy"]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert every_workspace.asked("clippy") == whole
    assert every_workspace.asked("fmt") == NOT_ASKED
    extension = "pgrx extension(s), linted by lint:pg-clippy: ext"
    ladder = "every group, restriction and nursery included, minus 0 named exclusions"
    assert out.splitlines() == [
        "lint-platform:rust: Cargo.toml: 2 crate(s) linted: a b",
        f"lint-platform:rust: Cargo.toml: {extension}",
        "lint-platform:rust: fuzz/Cargo.toml: 1 crate(s) linted: parse",
        f"lint-platform:rust: clean at {ladder}",
    ]


def test_clippy_mode_keeps_clippys_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A red member: named, and clippy's status the task's (#3361)."""
    planted_state.enter(monkeypatch, STUB_RED="a")
    status = launcher.ended(lambda: rust_lint.main(["clippy"]))
    assert status == support.CARGO_FAILED
    assert planted_state.finding("red: a (Cargo.toml)") in capfd.readouterr().err


@pytest.mark.parametrize("program", ["cargo", "rustup"])
def test_clippy_mode_with_a_tool_missing_is_red(
    program: str,
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No cargo, or no clippy component: said by name, and nothing linted (#3361)."""
    (planted_state.bins / program).unlink()
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["clippy"]))
    err = capfd.readouterr().err
    said = {
        "cargo": standins.refused("lint:rust", "cargo"),
        "rustup": planted_state.finding(*NO_CLIPPY),
    }
    assert (status, err) == (1, said[program])
    assert planted_state.asked("clippy") == NOT_ASKED


def test_the_members_after_an_extension_are_linted(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An extension first among the members: passed over, the rest asked."""
    planted_state.metadata.write_text(
        workspace(member("ext", pgrx=True), member("a"), member("b"))
    )
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    clippy = [line.split()[3] for line in planted_state.asked("clippy")]
    assert clippy == ["a@0.1.0", "b@0.1.0"]
    assert "lint:rust: Cargo.toml: 2 crate(s) linted: a b\n" in out


def test_clippy_features_replace_all_features(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLIPPY_FEATURES is split into words, in place of --all-features."""
    planted_state.enter(
        monkeypatch, CLIPPY_FEATURES="--no-default-features  --features x"
    )
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 0, err
    assert (
        "cargo clippy -p a@0.1.0 --no-deps --all-targets --no-default-features"
        " --features x --locked --keep-going --manifest-path Cargo.toml"
        " -- -D warnings"
    ) in planted_state.logged()


def test_a_red_member_is_named_with_clippys_status(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A red `a`: every member is still asked, and cargo's 101 is kept."""
    planted_state.enter(monkeypatch, STUB_RED="a")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == support.CARGO_FAILED, out + err
    assert planted_state.finding("red: a (Cargo.toml)") in err
    assert "lint:rust: Cargo.toml: 2 crate(s) linted: a b\n" in out
    assert len(planted_state.asked("clippy")) == len(LINTED)


def test_clippy_output_is_shown(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What clippy prints reaches stdout as it comes."""
    planted_state.enter(monkeypatch, STUB_CLIPPY_OUT="warning: a note\n")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.count("warning: a note\n") == len(LINTED)


def test_a_feature_some_crate_lacks_is_red(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo's `does not contain this feature`: the CLIPPY_FEATURES finding."""
    out = "error: package `a` does not contain this feature: x\n"
    planted_state.enter(monkeypatch, STUB_CLIPPY_OUT=out)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        planted_state.finding(
            (
                "Cargo.toml: CLIPPY_FEATURES names a feature some crate in this"
                " workspace lacks"
            ),
            (
                "every crate is linted as its own package (#726), so the value "
                "has to be one"
            ),
            "each member accepts — --all-features, or --no-default-features",
        )
        in err
    )


TABLE = "a [lints] or [workspace.lints] table of this repository's"
LADDER = "the org's ladder, belt/clippy_ladder.py"
# rustc's words for each name of the captured run, in its order, and
# where the crate writes the name.
NAMES = {
    "removed, in a manifest": (
        (
            "lint `clippy::pub_enum_variant_names` has been removed:"
            " `clippy::enum_variant_names` now covers this case via the"
            " `avoid-breaking-exported-api` config"
        ),
        TABLE,
    ),
    "unknown, in a manifest": ("unknown lint: `clippy::no_such_lint`", TABLE),
    "renamed, in a manifest": (
        (
            "lint `clippy::blacklisted_name` has been renamed to"
            " `clippy::disallowed_names`"
        ),
        TABLE,
    ),
    "renamed, in the ladder": (
        (
            "lint `clippy::integer_arithmetic` has been renamed to"
            " `clippy::arithmetic_side_effects`"
        ),
        LADDER,
    ),
    "removed, in the ladder": (
        (
            "lint `clippy::unsafe_vector_initialization` has been removed:"
            " the suggested alternative could be substantially slower"
        ),
        LADDER,
    ),
    "renamed, in an attribute": (
        (
            "lint `clippy::cyclomatic_complexity` has been renamed to"
            " `clippy::cognitive_complexity`"
        ),
        "the attribute at src/lib.rs:2:9",
    ),
    "removed, in an attribute": (
        (
            "lint `clippy::should_assert_eq` has been removed: `assert!(a == b)`"
            " can now print the values the same way `assert_eq!(a, b) can"
        ),
        "the attribute at src/lib.rs:3:9",
    ),
}


def unheld(planted: Planted, case: str) -> str:
    """Say the finding on one of the captured names.

    Returns:
        The finding as the task writes it.

    """
    said, where = NAMES[case]
    return planted.finding(
        f"Cargo.toml: a lint name this toolchain does not hold — {said}",
        f"correct it or delete it in {where}",
    )


@pytest.mark.parametrize("case", NAMES)
def test_a_lint_name_not_held_is_sent_to_where_it_is_written(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """Rustc's report of one name alone, clippy exiting 0: red, its one finding."""
    reports = (LINT_NAMES / "plain.txt").read_text().split("\n\n")
    (report,) = [each for each in reports if NAMES[case][0] in each]
    planted_state.enter(monkeypatch, STUB_CLIPPY_OUT=f"{report}\n\n")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert (status, err) == (1, unheld(planted_state, case))


@pytest.mark.parametrize("run", ["plain.txt", "colour.txt"])
def test_every_lint_name_not_held_is_said_once(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    run: str,
) -> None:
    """The whole run, from both crates: no name hides another (#2500)."""
    output = (LINT_NAMES / run).read_text()
    planted_state.enter(monkeypatch, STUB_CLIPPY_OUT=output)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert (status, err) == (1, "".join(unheld(planted_state, case) for case in NAMES))


@pytest.mark.parametrize(
    "said",
    [
        "error: package `a` does not contain this feature: x\n",
        "error[E0602]: unknown lint: `clippy::x`\n",
    ],
    ids=["lacked-feature", "unknown-lint"],
)
def test_a_finding_on_clippys_output_is_red_over_its_status(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    said: str,
) -> None:
    """Clippy exits 101 as it says so: the finding's 1 is the root's status."""
    planted_state.enter(monkeypatch, STUB_CLIPPY_OUT=said, STUB_RED="a b")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 1, err
    assert planted_state.finding("red: a (Cargo.toml) b (Cargo.toml)") in err


def test_no_extension_prints_no_extension_line(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The extensions' line is printed only when it names one."""
    planted_state.metadata.write_text(workspace(member("a")))
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert "pgrx extension" not in out


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            [],
            "belt rust-lint: error: the following arguments are required: mode",
            id="nothing",
        ),
    ],
)
def test_no_subcommand_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """No task named: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        rust_lint.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt rust-lint "), err
    assert err.splitlines()[-1] == error


class FixBranches(Planted):
    """Each of fix:rust's branches, its message asserted (#1911)."""

    task = "fix:rust"
    cargo = FIX_CARGO


@pytest.fixture
def fix_branches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    store: standins.Store,
) -> FixBranches:
    """Give each row its own FixBranches.

    Returns:
        The row's FixBranches.

    """
    return FixBranches(tmp_path, monkeypatch, env=env, store=store)


def test_fix_branches_cargo_missing_is_red(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No cargo on PATH: red, as the gate leg."""
    (fix_branches.bins / "cargo").unlink()
    fix_branches.enter(monkeypatch)
    with pytest.raises(findings.RefusedError) as raised:
        rust_lint.main(["fix"])
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        standins.unpinned("cargo"),
        "",
        1,
    )
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert standins.refused("fix:rust", "cargo") in err


@pytest.mark.parametrize(
    ("listed", "missing"),
    [
        ("rustfmt-host\\n", "clippy"),
        ("clippy-host\\n", "rustfmt"),
    ],
)
def test_each_missing_component_is_red(
    fix_branches: FixBranches,
    listed: str,
    missing: str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """clippy, then rustfmt, each named."""
    fix_branches.enter(monkeypatch, STUB_COMPONENTS=listed)
    with pytest.raises(findings.RefusedError) as raised:
        rust_lint.main(["fix"])
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        (
            f"{missing} component missing — declare it with the rust pin in"
            " mise.rust.toml:"
        ),
        "",
        1,
    )
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        fix_branches.finding(
            f"{missing} component missing — declare it with the rust pin in"
            " mise.rust.toml:",
            PIN,
        )
        in err
    )


def test_a_failing_format_keeps_its_status(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing `cargo fmt`, the last pass: its status, the fixes made."""
    fix_branches.enter(monkeypatch, STUB_FMT_STATUS=str(FORMAT_FAILED))
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out = capfd.readouterr().out
    assert status == FORMAT_FAILED
    assert "formatted" not in out
    assert "fix:rust: Cargo.toml: a b rewritten where clippy could\n" in out


def test_a_workspace_without_extensions(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One --workspace pass over every member."""
    fix_branches.metadata.write_text(PLAIN)
    fix_branches.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    at = "--manifest-path Cargo.toml"
    want = [
        f"cargo fetch --locked {at} [ ]",
        f"cargo metadata --no-deps --format-version 1 --locked {at} [ ]",
        (
            "cargo clippy --fix --allow-dirty --workspace"
            f" --all-features --locked {at} -- -D warnings [ ]"
        ),
        f"cargo fmt --all {at} -- --config-path {fix_branches.belt}/rustfmt.toml [ ]",
    ]
    assert want == fix_branches.logged()
    said = [
        "fix:rust: Cargo.toml: a b rewritten where clippy could",
        "fix:rust: Cargo.toml: formatted",
        "fix:rust: applied what is machine-applicable — the rest is judgement",
    ]
    assert said == out.splitlines()


def test_nothing_left_to_fix_says_none(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every member an extension: ` none` rewritten by the workspace pass."""
    fix_branches.metadata.write_text(workspace(member("ext", pgrx=True)))
    fix_branches.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert "fix:rust: Cargo.toml: none rewritten where clippy could\n" in out


def test_a_failing_fix_pass_keeps_its_status(
    fix_branches: FixBranches, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workspace pass fails: its status, no extension pass, still formatted."""
    fix_branches.enter(monkeypatch, STUB_FIX_STATUS=str(FIX_PASS_FAILED))
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    assert status == FIX_PASS_FAILED
    logged = fix_branches.logged()
    assert "prepare 17" not in logged
    assert logged[-1].startswith("cargo fmt --all --manifest-path Cargo.toml ")


def test_the_extension_is_fixed_at_its_highest_major(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The extension is held out of the workspace pass and fixed at pg17.

    What the prepare exported reaches the compile, and so does the
    major's own environment.
    """
    fix_branches.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    own = "--no-deps --all-targets --locked --no-default-features"
    want = [
        (
            "cargo clippy --fix --allow-dirty --workspace"
            " --exclude ext --all-features --locked --manifest-path Cargo.toml"
            " -- -D warnings [ ]"
        ),
        "prepare 17",
        "mise ls aqua:theseus-rs/postgresql-binaries --json",
        (
            "cargo clippy --fix --allow-dirty -p ext"
            f" {own} --features pg17 --manifest-path Cargo.toml"
            " -- -D warnings [yes pg17]"
        ),
    ]
    assert want == fix_branches.logged()[2:-1]
    said = [
        "fix:rust: Cargo.toml: a b rewritten where clippy could",
        "fix:rust: Cargo.toml: pgrx extension(s) fixed: ext(pg17)",
        "fix:rust: Cargo.toml: formatted",
        "fix:rust: applied what is machine-applicable — the rest is judgement",
    ]
    assert said == out.splitlines()


def test_every_extension_is_fixed_and_named(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two extensions: a pass each, and the one line names both."""
    fix_branches.metadata.write_text(
        workspace(member("ext", pgrx=True), member("other", pgrx=True))
    )
    fix_branches.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    fixed = [line.split()[5] for line in fix_branches.asked("clippy")[1:]]
    assert fixed == ["ext", "other"]
    assert (
        "fix:rust: Cargo.toml: pgrx extension(s) fixed: ext(pg17) other(pg17)\n" in out
    )


def test_a_failing_prepare_keeps_its_status(
    fix_branches: FixBranches, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check refuses: 1, and the extension never compiled."""
    fix_branches.enter(monkeypatch, STUB_PREPARE_FAILS="1")
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    assert status == REFUSED
    assert fix_branches.logged()[-2] == "prepare 17"


def test_a_failing_pin_check_keeps_its_status(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A major with no Postgres pinned: the check's status."""
    fix_branches.enter(monkeypatch, STUB_PIN_MISSING="1")
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out = capfd.readouterr().out
    assert status == PIN_MISSING
    assert "ext(pg17)" not in out


def test_a_failing_extension_fix_keeps_its_status(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The extension's own pass fails: its status."""
    fix_branches.enter(monkeypatch, STUB_EXT_STATUS=str(EXTENSION_FAILED))
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out = capfd.readouterr().out
    assert status == EXTENSION_FAILED
    assert "ext(pg17)" not in out


class EveryWorkspace(Planted):
    """A tree of two workspaces: each is formatted, linted and fixed (#2004).

    `Cargo.toml` holds `a`, `b` and `ext`; `fuzz/Cargo.toml` is a
    cargo-fuzz crate, `parse`, its own workspace root. Before #2004 the
    task ran cargo in the root workspace alone, and `parse` was never
    formatted or linted.
    """

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant the fuzz crate as the tree's second root."""
        super().__init__(tmp_path, monkeypatch, env=env, store=store)
        self.plant(TWO_ROOTS)


@pytest.fixture
def every_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    store: standins.Store,
) -> EveryWorkspace:
    """Give each row its own EveryWorkspace.

    Returns:
        The row's EveryWorkspace.

    """
    return EveryWorkspace(tmp_path, monkeypatch, env=env, store=store)


def test_each_root_is_formatted_and_linted(
    every_workspace: EveryWorkspace,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An fmt and a clippy call for each root, one population line each."""
    every_workspace.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    fmt = every_workspace.asked("fmt")
    assert len(fmt) == len(ROOTS)
    assert "--manifest-path Cargo.toml --" in fmt[0]
    assert "--manifest-path fuzz/Cargo.toml --" in fmt[1]
    clippy = [line.split()[3] for line in every_workspace.asked("clippy")]
    assert clippy == EVERY_CRATE
    assert "--manifest-path fuzz/Cargo.toml --" in every_workspace.asked("clippy")[2]
    assert "lint:rust: Cargo.toml: 2 crate(s) linted: a b\n" in out
    assert "lint:rust: fuzz/Cargo.toml: 1 crate(s) linted: parse\n" in out


def test_an_unformatted_fuzz_root_is_red(
    every_workspace: EveryWorkspace,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A format check refused for fuzz/Cargo.toml only: red, naming it."""
    every_workspace.enter(monkeypatch, STUB_FMT_RED="fuzz/Cargo.toml")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert (
        every_workspace.finding(
            "fuzz/Cargo.toml: formatting differs from the org's — run 'mise run "
            "fix:rust'"
        )
        in err
    )
    assert "lint:rust: Cargo.toml: 2 crate(s) linted: a b\n" in out


def test_a_red_fuzz_crate_leaves_the_root_linted(
    every_workspace: EveryWorkspace,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clippy refuses `parse` only: red names it, a and b were asked."""
    every_workspace.enter(monkeypatch, STUB_RED="parse")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == support.CARGO_FAILED, out + err
    assert every_workspace.finding("red: parse (fuzz/Cargo.toml)") in err
    clippy = [line.split()[3] for line in every_workspace.asked("clippy")]
    assert clippy == EVERY_CRATE


def test_a_root_outside_the_tree_is_red(
    every_workspace: EveryWorkspace,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """locate-project names a workspace above the checkout: red, exact."""
    every_workspace.enter(monkeypatch, STUB_FUZZ_ROOT="/elsewhere/Cargo.toml")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert every_workspace.finding(OUTSIDE, OUTSIDE_REMEDY) in err
    assert every_workspace.asked("clippy") == NOT_ASKED


def test_a_failing_locate_project_says_cargos_words(
    every_workspace: EveryWorkspace,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """locate-project exits nonzero: cargo's own text is in the output."""
    every_workspace.enter(monkeypatch, STUB_LOCATE_FAILS="1")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 1
    assert "error: planted: Cargo.toml could not be read" in err
    assert every_workspace.asked("clippy") == NOT_ASKED


def test_git_failing_to_name_the_tree_is_red(
    every_workspace: EveryWorkspace,
    store: standins.Store,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The derivation's git cannot name the top: the one error, git's words."""
    store.plant(
        every_workspace.bins / "git",
        "#!/usr/bin/env bash\n"
        '[[ $* != "rev-parse --show-toplevel" ]] || '
        "{ echo 'fatal: planted' >&2; exit 128; }\n"
        f'exec {support.tool("git")} "$@"\n',
    )
    every_workspace.enter(monkeypatch)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not name the tree \(exit 128\): fatal: planted$",
    ):
        rust_lint.main(["lint"])
    assert not capfd.readouterr().err
    assert every_workspace.asked("clippy") == NOT_ASKED


def test_a_harness_is_linted_with_cfg_fuzzing(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The marked member's pass has the cfg; the passes beside it have not."""
    planted_state.metadata.write_text(HARNESS)
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    clippy = [line.split()[3] for line in planted_state.asked("clippy")]
    assert clippy == ["a@0.1.0", "parse@0.1.0", "b@0.1.0"]
    assert planted_state.flags() == ["unset", "--cfg fuzzing", "unset"]
    assert "lint:rust: Cargo.toml: 3 crate(s) linted: a parse b\n" in out
    assert "RUSTFLAGS" not in os.environ


@pytest.mark.parametrize("document", [UNMARKED, PLAIN])
def test_a_workspace_with_no_harness_is_linted_without_the_cfg(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    document: str,
) -> None:
    """A fuzz crate with no marker, or none at all: no pass has the cfg."""
    planted_state.metadata.write_text(document)
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    assert status == 0, capfd.readouterr().err
    assert set(planted_state.flags()) == {"unset"}


def test_a_harness_keeps_the_rustflags_it_had(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RUSTFLAGS=-Dwarnings set: the harness's has the cfg appended."""
    planted_state.metadata.write_text(HARNESS)
    planted_state.enter(monkeypatch, RUSTFLAGS="-Dwarnings")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    assert status == 0, capfd.readouterr().err
    want = ["-Dwarnings", "-Dwarnings --cfg fuzzing", "-Dwarnings"]
    assert want == planted_state.flags()


def test_fix_rust_fixes_a_harness_in_its_own_pass(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The workspace's pass leaves the harness out; its own has the cfg."""
    fix_branches.metadata.write_text(HARNESS)
    fix_branches.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    at = "--all-features --locked --manifest-path Cargo.toml -- -D warnings [ ]"
    assert fix_branches.asked("clippy") == [
        f"cargo clippy --fix --allow-dirty --workspace --exclude parse {at}",
        f"cargo clippy --fix --allow-dirty -p parse --no-deps --all-targets {at}",
    ]
    assert fix_branches.flags() == ["unset", "--cfg fuzzing"]
    assert "fix:rust: Cargo.toml: a parse b rewritten where clippy could\n" in out


@pytest.mark.parametrize("document", [UNMARKED, PLAIN])
def test_fix_rust_with_no_harness_is_one_pass(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    document: str,
) -> None:
    """No marked member: the one workspace pass, nothing left out, no cfg."""
    fix_branches.metadata.write_text(document)
    fix_branches.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    assert status == 0, capfd.readouterr().err
    (fixed,) = fix_branches.asked("clippy")
    assert "--exclude" not in fixed
    assert fix_branches.flags() == ["unset"]


def test_a_failing_harness_fix_keeps_its_status(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The harness's own pass fails: cargo's status, and nothing said fixed."""
    fix_branches.metadata.write_text(HARNESS)
    fix_branches.enter(monkeypatch, STUB_HARNESS_STATUS=str(EXTENSION_FAILED))
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    assert status == EXTENSION_FAILED
    assert "rewritten where clippy could" not in capfd.readouterr().out


def test_fix_rust_formats_and_fixes_each_root(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fix:rust: clippy --fix, then cargo fmt, for both roots."""
    fix_branches.plant(TWO_ROOTS)
    fix_branches.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    fmt = fix_branches.asked("fmt")
    assert len(fmt) == len(ROOTS)
    assert "--manifest-path fuzz/Cargo.toml --" in fmt[1]
    fixed = [
        line for line in fix_branches.asked("clippy") if "--workspace" in line.split()
    ]
    assert len(fixed) == len(ROOTS)
    assert "--manifest-path Cargo.toml --" in fixed[0]
    assert "--manifest-path fuzz/Cargo.toml --" in fixed[1]
    order = [
        f"{line.split()[1]} {line.split('--manifest-path ')[1].split()[0]}"
        for line in fix_branches.logged()
        if "--workspace" in line.split() or line.startswith("cargo fmt ")
    ]
    want = [
        "clippy Cargo.toml",
        "fmt Cargo.toml",
        "clippy fuzz/Cargo.toml",
        "fmt fuzz/Cargo.toml",
    ]
    assert want == order
    assert "fix:rust: fuzz/Cargo.toml: parse rewritten where clippy could\n" in out


@pytest.mark.parametrize(("switch", "told"), [("1", "true"), ("0", "unset")])
def test_cargo_makes_no_request_where_the_run_is_offline(
    planted_state: Planted,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
    switch: str,
    told: str,
) -> None:
    """Every cargo of each mode, its fetch too, is told so; else as it was (#3753)."""
    seen = planted_state.log.with_name("offline")
    _, body = STUB_CARGO.split("\n", 1)
    note = f'echo "$1 ${{CARGO_NET_OFFLINE-unset}}" >> "{seen}"'
    store.plant(planted_state.bins / "cargo", f"#!/usr/bin/env bash\n{note}\n{body}")
    planted_state.enter(monkeypatch, MISE_OFFLINE=switch)
    for mode in ("lint", "clippy", "fix"):
        monkeypatch.delenv("CARGO_NET_OFFLINE", raising=False)
        seen.unlink(missing_ok=True)
        assert rust_lint.main([mode]) == 0
        calls = [line.split() for line in seen.read_text().splitlines()]
        assert {verb for verb, _ in calls} >= {"fetch", "metadata", "clippy"}
        assert {offline for _, offline in calls} == {told}


# What each clippy call is handed, and what it says on either stream.
@pytest.mark.parametrize("mode", ["lint", "clippy", "fix"])
def test_every_clippy_call_reads_the_belts_clippy_toml(
    mode: str,
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLIPPY_CONF_DIR is the belt each call runs from, in every mode."""
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main([mode]))
    assert status == 0, capfd.readouterr().err
    calls = planted_state.conf()
    assert calls
    assert calls == [str(planted_state.belt)] * len(calls)


# The root's own status, which the task's hides: checks_before_clippy's
# finding reds the task as well.
def test_a_root_with_no_rustfmt_is_not_red_for_its_format(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No rustfmt: the format is not checked, and the clean root is 0.

    The missing component is checks_before_clippy's finding, not the
    root's.
    """
    planted_state.enter(monkeypatch)
    rooted = rust_lint.lint_root(
        "Cargo.toml", ["-D", "warnings"], ["clippy-host"], formats=False
    )
    assert rooted == (0, [])
    assert planted_state.asked("fmt") == NOT_ASKED
    assert "formatting clean" not in capfd.readouterr().out


def test_only_rust_sources_are_read_as_rust(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tracked file that is no .rs is neither format- nor allow-checked."""
    planted_state.plant({"README.md": "#![rustfmt::skip]\n#![allow(x)]\n"})
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert (status, err) == (0, "")


def test_every_skip_is_named_past_a_source_gone_from_disk(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A deleted source is passed over, and each skip after it is named."""
    planted_state.plant({
        "src/a.rs": "\n",
        "src/b.rs": "#[rustfmt::skip]\nfn f() {}\n",
        "src/c.rs": "#![rustfmt::skip]\n",
    })
    (planted_state.tree / "src" / "a.rs").unlink()
    planted_state.enter(monkeypatch)
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 1
    assert (
        planted_state.finding(
            "formatting suppressed without a written decision:"
            " src/b.rs(no marker) src/c.rs(whole-file)",
            *SKIP_MESSAGE,
        )
        in err
    )


def test_what_clippy_says_on_stderr_is_read_and_shown(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo writes its errors to stderr: read with stdout, bad bytes shown."""
    lacked = "error: package `b` does not contain this feature: x\\n"
    planted_state.enter(monkeypatch, STUB_CLIPPY_ERR=f"\\377 {lacked}")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, err
    assert "\\xff error: package `b` does not contain this feature: x\n" in out
    assert (
        planted_state.finding(
            "Cargo.toml: CLIPPY_FEATURES names a feature some crate in this"
            " workspace lacks",
            (
                "every crate is linted as its own package (#726), so the value"
                " has to be one"
            ),
            "each member accepts — --all-features, or --no-default-features",
        )
        in err
    )


def test_a_feature_error_on_an_earlier_crate_is_still_read(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each pass's output is kept, not only the last pass's."""
    planted_state.enter(
        monkeypatch,
        STUB_SAYS="a",
        STUB_CLIPPY_OUT="warning[E0602]: unknown lint: `clippy::x`\n",
    )
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == 1
    assert "Cargo.toml: a lint name this toolchain does not hold" in err


def test_a_rustfmt_warning_on_stderr_is_read(
    planted_state: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rustfmt warning on stderr is the check, its bytes shown."""
    planted_state.enter(monkeypatch, STUB_FMT_ERR="Warning: unknown\\roption \\377\\n")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err.startswith(
        "Warning: unknown\\roption \\xff\n"
        + planted_state.finding(
            "Cargo.toml: rustfmt warned — an ignored option means a weaker format,"
            " silently"
        )
    )


def test_every_red_crate_of_every_root_is_named(
    every_workspace: EveryWorkspace,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A red crate in each root: the one red finding names both."""
    every_workspace.enter(monkeypatch, STUB_RED="a parse")
    status = launcher.ended(lambda: rust_lint.main(["lint"]))
    err = capfd.readouterr().err
    assert status == support.CARGO_FAILED
    assert every_workspace.finding("red: a (Cargo.toml) parse (fuzz/Cargo.toml)") in err


def test_fix_with_a_root_cargo_cannot_place_is_red(
    fix_branches: FixBranches,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """locate-project fails: 1, cargo's words, and nothing fixed."""
    fix_branches.enter(monkeypatch, STUB_LOCATE_FAILS="1")
    status = launcher.ended(lambda: rust_lint.main(["fix"]))
    err = capfd.readouterr().err
    assert status == 1
    assert "error: planted: Cargo.toml could not be read" in err
    assert not any(" --fix " in line for line in fix_branches.logged())


@pytest.mark.parametrize("mode", ["lint", "clippy", "fix"])
def test_no_cargo_toml_tracked_is_the_task_s_skip(
    planted_state: Planted,
    mode: str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a vendored Cargo.toml tracked: each task's skip, before any tool."""
    subprocess.run(
        ["git", "rm", "-q", "-r", "-f", "."],
        cwd=planted_state.tree,
        env=planted_state.env,
        check=True,
    )
    planted_state.plant({"vendor/up/Cargo.toml": "[package]\n"})
    planted_state.enter(monkeypatch, MISE_TASK_NAME=f"{mode}:rust")
    status = launcher.ended(lambda: rust_lint.main([mode]))
    assert (status, *capfd.readouterr()) == (
        0,
        f"{mode}:rust: no Cargo.toml tracked, skipped\n",
        "",
    )
    assert planted_state.logged() == []


def test_a_workspace_of_no_member_raises_the_refusal(
    planted_state: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No member named by cargo: the refusal, its root the subject."""
    planted_state.metadata.write_text(workspace())
    planted_state.enter(monkeypatch)
    with pytest.raises(findings.RefusedError) as raised:
        rust_lint.members("Cargo.toml")
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        "a Cargo.toml is tracked but cargo metadata names no workspace member",
        "Cargo.toml",
        1,
    )


def test_a_submodule_named_for_a_source_is_passed_over() -> None:
    """Its directory was read as a source, a traceback (#3704)."""
    with trees.standing({"a.rs": "fn f() {}\n"}, submodules=["clap.rs"]):
        said = ended(
            "lint:rust", lambda: rust_lint.checks_before_clippy(["rustfmt"], [])
        )
    assert said == (0, "", "")
