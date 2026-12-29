"""Table tests for belt/pgrx_env.py, in this process (#1360, #2191).

A compile at one Postgres major runs with that major's own Postgres:
`PGRX_PG_CONFIG_PATH` names a clone of the pinned install, one per cargo
target directory, and `PGRX_HOME` an empty directory, so no pgrx task
writes or reads state another task can see and the belt never runs
`cargo pgrx init` (#1940). A planted install and a stand-in `cargo`
that answers `cargo metadata` hold that.

Every such compile also names pgrx's clang driver by its real path
(#2022): given none, pgrx searches `PATH` for one and watches every
directory it passed, so a runner's newer mise directory rebuilt
`pgrx-pg-sys` on every warm cache. A stand-in clang behind a link
holds that.

And the ICU headers, against stand-in `pg_config`s and a stand-in
`mise ls` (#1774): on a Mac each Postgres major gets the ICU headers
its own build names, for its one compile, so pinned Postgres builds
that name two ICU majors are a supported state. The kernel is the
row's: `kernel` is replaced, so the Mac branch runs anywhere.

The stand-ins are on PATH; the functions are called as the belt's
callers call them.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from collections import ChainMap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from belt import decoded, findings, gate_surface, launcher, pgrx_env, pinned
from tests.support import shared as support
from tests.support import standins

# The task a finding names: here test:pgrx.
TASK = "test:pgrx"

# A stand-in cargo answering `cargo metadata` with the target directory
# a row planted, or the workspace it planted, and logging each call. It
# fails with the status a row names.
CARGO_STUB = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "${PLANT_ROOT}/cargo.log"
[[ -z ${PLANT_CARGO_STATUS:-} ]] || exit "${PLANT_CARGO_STATUS}"
[[ $1 == metadata ]] || exit 1
if [[ -n ${PLANT_METADATA:-} ]]; then
  cat "${PLANT_METADATA}"
else
  printf '{"target_directory": "%s"}\n' "${PLANT_TARGET}"
fi
"""
# `mise ls <package> --json`, answered from the listing a row planted
# for that package, and logged. It fails with the status a row names.
MISE_STUB = (
    standins.NAMING
    + r"""[[ -z ${PLANT_MISE_STATUS:-} ]] || exit "${PLANT_MISE_STATUS}"
[[ $1 == ls && $3 == --json ]] || exit 1
echo "mise ls $2" >> "${PLANT_ROOT}/mise.log"
case "$2" in
  aqua:theseus-rs/postgresql-binaries) cat "${PLANT_ROOT}/pg.json" ;;
  github:unicode-org/icu) cat "${PLANT_ROOT}/icu.json" ;;
  *) exit 1 ;;
esac
"""
)
# `xcrun --find clang`, the Mac's lookup: the planted driver's link, as
# Xcode's is a path that is not the real one. `--show-sdk-path` is the
# Mac's own, never reached on Linux.
CLANG_XCRUN_STUB = r"""#!/usr/bin/env bash
[[ $1 == --find && $2 == clang ]] || exec /usr/bin/xcrun "$@"
echo "${PLANT_ROOT}/bin/clang"
"""
# A cp that says what it was asked and copies as `cp -Rp` does.
CP_STUB = r"""#!/usr/bin/env bash
printf '%s\n' "$@" -- >> "${PLANT_ROOT}/cp.log"
/bin/cp -Rp "${@: -2:1}" "${@: -1}"
"""
# The xcrun of the ICU rows: the SDK is /sdk.
XCRUN_STUB = "#!/usr/bin/env bash\n[[ $* == --show-sdk-path ]] || exit 1\necho /sdk\n"
# A command that fails whatever it is asked: the xcrun of a Mac with no
# clang and no SDK, a cp that copies nothing.
FAILING_STUB = "#!/usr/bin/env bash\nexit 1\n"
# A program a row names and never runs.
SILENT_STUB = "#!/usr/bin/env bash\n"
# A pg_config that prints the flags its build named, from the `cppflags`
# file beside it: two majors of one row differ.
PG_CONFIG_STUB = r"""#!/usr/bin/env bash
[[ $1 == --cppflags ]] && cat "${0%/*}/cppflags"
"""
INSTALL = "postgresql-16.16.0-x86_64-unknown-linux-gnu"
OLD = 946684800  # 2000-01-01 00:00 UTC
# The race row: this many tasks clone one new Postgres at once.
RACERS = 6
KEYS = (
    'version_prefix = "release-", asset_pattern = "icu4c-*-sources.tgz", os = ["macos"]'
)
PIN_HEAD = (
    "  pin them beside the Postgres in mise.pgrx.toml"
    " (macOS only; the Linux runner has libicu-dev):"
)
NO_PIN = (
    "  the prebuilt Postgres ships none, and pgrx binds every Postgres"
    " header from 0.19.3"
)
WRONG_MAJOR = (
    "  the headers must be the major the shipped dylibs are, one pin per ICU major"
)
LINUX_FLAGS = "-D_GNU_SOURCE -I/usr/include/libxml2"
PARENT = {"BINDGEN_EXTRA_CLANG_ARGS": "parent-b", "CFLAGS": "parent-c"}
NOTHING: dict[str, str] = {}


def environ(monkeypatch: pytest.MonkeyPatch, values: dict[str, str]) -> None:
    """Make this process's environment `values` and nothing else."""
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def entry(version: str, where: Path) -> dict[str, object]:
    """Spell one active, installed entry of `mise ls --json`.

    Returns:
        The entry.

    """
    return {
        "version": version,
        "active": True,
        "installed": True,
        "install_path": str(where),
    }


def built(**env: str) -> dict[str, str]:
    """Take what one compile at pg16 runs with, under `env`.

    Returns:
        The variables it adds.

    """
    return pgrx_env.major_env("16", ChainMap(env, os.environ))


def per_major(major: int) -> dict[str, str]:
    """Add one major's headers to the parent's flags.

    Returns:
        What the compile at that major adds.

    """
    return pgrx_env.icu_env(str(major), os.environ)


def icu_check(majors: str) -> None:
    """Run the before-any-compile check over `majors`."""
    pgrx_env.icu_check(majors, os.environ)


def refused(call: object, status: int = 1) -> None:
    """Assert a step refuses with `status`; write its finding as the launcher does."""
    assert callable(call)
    with pytest.raises(findings.RefusedError) as refusal:
        call()
    assert refusal.value.status == status
    refusal.value.write()


class PostgresCase:
    """A stand-in cargo and a planted Postgres install (#1940).

    The install is its `bin/pg_config` and a file beside it. The kernel
    and `cp` are the machine's own, so the clone is the one a task makes.
    """

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant the install, its listing and the stand-ins."""
        self.store = store
        self.root = Path(str(tmp_path)).resolve()
        bindir = self.root / "bin"
        store.toolchain(bindir / "cargo", CARGO_STUB)
        store.plant(bindir / "mise", MISE_STUB)
        store.plant(bindir / "xcrun", CLANG_XCRUN_STUB)
        # One LLVM install, its driver reached through a link on PATH
        # (Linux's /usr/bin/clang is one), its libclang beside it.
        self.llvm = self.root / "llvm"
        driver = store.plant(self.llvm / "bin" / "clang-19", SILENT_STUB)
        (self.llvm / "lib").mkdir()
        (self.llvm / "lib" / "libclang.so.19.1").touch()
        (bindir / "clang").symlink_to(driver)
        self.install(self.root / "pg" / "16.16.0", INSTALL)
        self.cache = self.root / "cache"
        self.target = self.root / "work" / "target"
        self.work = self.root / "work"
        self.work.mkdir()
        monkeypatch.chdir(self.work)
        environ(
            monkeypatch,
            env(MISE_TASK_NAME=TASK, ORG_FINDINGS="")
            | {
                "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
                "PLANT_ROOT": str(self.root),
                "PLANT_TARGET": str(self.target),
                "XDG_CACHE_HOME": str(self.cache),
            },
        )

    def install(self, where: Path, name: str) -> None:
        """Plant one pinned install of pg16, nested as the package extracts."""
        self.store.plant(where / name / "bin" / "pg_config", SILENT_STUB)
        (where / name / "share").mkdir()
        marker = where / name / "share" / "marker"
        marker.write_text("pinned\n")
        # Dated in the past, as an extracted archive is, so a copy that
        # dropped the date would show it.
        os.utime(marker, (OLD - 86400, OLD - 86400))
        listing = [entry("16.16.0", where)]
        (self.root / "pg.json").write_text(json.dumps(listing))

    def cargo(self) -> list[str]:
        """Read the stand-in cargo's log.

        Returns:
            One line of arguments per call.

        """
        log = self.root / "cargo.log"
        return log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def postgres_case(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    store: standins.Store,
) -> PostgresCase:
    """Give each row its own PostgresCase.

    Returns:
        The row's PostgresCase.

    """
    return PostgresCase(tmp_path, monkeypatch, env=env, store=store)


def test_the_build_sees_its_clone_and_an_empty_home(
    postgres_case: PostgresCase,
) -> None:
    """PGRX_PG_CONFIG_PATH is a clone under the target's hash; no init.

    Red at 1c4fbe22: the belt ran `cargo pgrx init` and pgrx read
    the one config.toml every task on the machine rewrote.
    """
    got = built()
    assert "PGRX_PG_CONFIG_PATH" not in os.environ, "the variables outlived the call"
    config, home = got["PGRX_PG_CONFIG_PATH"], got["PGRX_HOME"]
    key = hashlib.sha256(str(postgres_case.target).encode()).hexdigest()[:16]
    clone = postgres_case.cache / "org-belt" / "pgrx-postgres" / key / "pg16" / INSTALL
    assert str(clone / "bin" / "pg_config") == config
    assert (clone / "share" / "marker").read_text() == "pinned\n"
    assert str(postgres_case.cache / "org-belt" / "pgrx-home") == home
    # Real paths with the install's dates, and a home dated 2000:
    # made fresh on a runner, neither reads as newer than a cached
    # build (#1940).
    assert not clone.is_symlink()
    assert str(clone) == str(clone.resolve())
    marker = postgres_case.root / "pg" / "16.16.0" / INSTALL / "share" / "marker"
    assert marker.stat().st_mtime_ns == (clone / "share" / "marker").stat().st_mtime_ns
    assert int(Path(home).stat().st_mtime) == OLD
    entries = [one.name for one in Path(home).iterdir()]
    assert entries == []
    # cargo is asked for its target directory, and never to init.
    asked = ["metadata --no-deps --format-version 1 --locked"]
    assert asked == postgres_case.cargo()
    # The pinned install itself is never written.
    pinned = postgres_case.root / "pg" / "16.16.0" / INSTALL
    untouched = ["marker"]
    written = sorted(p.name for p in (pinned / "share").iterdir())
    assert untouched == written


def test_one_target_one_clone_two_targets_two(postgres_case: PostgresCase) -> None:
    """CARGO_TARGET_DIR picks the clone: the same one twice, another apart."""
    config = "PGRX_PG_CONFIG_PATH"
    first = built(CARGO_TARGET_DIR=str(postgres_case.root / "a"))[config]
    again = built(CARGO_TARGET_DIR=str(postgres_case.root / "a"))[config]
    other = built(CARGO_TARGET_DIR=str(postgres_case.root / "b"))[config]
    assert first == again
    assert first != other
    # Relative, it is the directory cargo would use: under the cwd.
    relative = built(CARGO_TARGET_DIR="a")[config]
    key = hashlib.sha256(str(postgres_case.work / "a").encode()).hexdigest()[:16]
    assert f"/pgrx-postgres/{key}/" in relative
    assert postgres_case.cargo() == []
    # Unset, cargo's own answer.
    unset = built()[config]
    key = hashlib.sha256(str(postgres_case.target).encode()).hexdigest()[:16]
    assert f"/pgrx-postgres/{key}/" in unset


@pytest.mark.usefixtures("postgres_case")
def test_racing_tasks_leave_one_published_clone() -> None:
    """Tasks cloning one new Postgres at once publish one; losers clean up."""
    with ThreadPoolExecutor(RACERS) as pool:
        made = list(pool.map(lambda _: built(), range(RACERS)))
    paths = {got["PGRX_PG_CONFIG_PATH"] for got in made}
    assert len(paths) == 1, paths
    held = Path(paths.pop()).parent.parent
    # The published clone, a directory under its own name, and
    # nothing else: every loser removed its own `<name>.<random>`.
    names = [p.name for p in held.parent.iterdir()]
    want = [INSTALL]
    assert want == names
    assert not held.is_symlink()
    assert (held / "share" / "marker").read_text() == "pinned\n"


def test_a_moved_pin_removes_the_old_clone_and_keeps_other_majors(
    postgres_case: PostgresCase,
) -> None:
    """Another version of this major is removed; another major's is not."""
    old = built()["PGRX_PG_CONFIG_PATH"]
    held = Path(old).parent.parent.parent
    # Another major's clone under the same target, made by its task.
    other = held.parent / "pg17" / "postgresql-17.6.0-x"
    other.mkdir(parents=True)
    # A stray file and a hidden one beside the clones: the file goes,
    # the hidden one is not the publish's to judge.
    (held / "stray").touch()
    (held / ".hidden").touch()
    # The pin moves: a new install name for the same major.
    moved = "postgresql-16.17.0-x86_64-unknown-linux-gnu"
    postgres_case.install(postgres_case.root / "pg" / "16.17.0", moved)
    new = built()["PGRX_PG_CONFIG_PATH"]
    assert str(held / moved / "bin" / "pg_config") == new
    names = sorted(p.name for p in held.iterdir())
    want = [".hidden", moved]
    assert want == names
    assert other.is_dir()


def test_a_clone_in_progress_is_left(postgres_case: PostgresCase) -> None:
    """Another task's `<name>.<random>` beside a new clone stays."""
    built(CARGO_TARGET_DIR="t")
    key = hashlib.sha256(str(postgres_case.work / "t").encode()).hexdigest()[:16]
    held = postgres_case.cache / "org-belt" / "pgrx-postgres" / key / "pg16"
    moved = "postgresql-16.17.0-x86_64-unknown-linux-gnu"
    (held / f"{moved}.racing").mkdir()
    postgres_case.install(postgres_case.root / "pg" / "16.17.0", moved)
    built(CARGO_TARGET_DIR="t")
    names = sorted(p.name for p in held.iterdir())
    want = [moved, f"{moved}.racing"]
    assert want == names


def test_a_clone_with_no_pg_config_is_red_by_name(
    postgres_case: PostgresCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A clone a rename could not publish, and nothing usable: the remedy."""
    built(CARGO_TARGET_DIR="t")
    key = hashlib.sha256(str(postgres_case.work / "t").encode()).hexdigest()[:16]
    dest = postgres_case.cache / "org-belt" / "pgrx-postgres" / key / "pg16" / INSTALL
    (dest / "bin" / "pg_config").unlink()
    capsys.readouterr()
    refused(lambda: built(CARGO_TARGET_DIR="t"))
    want = [
        (
            f"{TASK}: {dest} holds no bin/pg_config"
            " — remove it, and the next task clones it again"
        )
    ]
    assert want == capsys.readouterr().err.splitlines()
    # The copy it made could not take the name, and is gone.
    names = [p.name for p in dest.parent.iterdir()]
    assert names == [INSTALL]


def test_a_copy_that_fails_is_red_and_leaves_nothing(
    postgres_case: PostgresCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A copy cp refused: named, and its half-made copy removed."""
    postgres_case.store.plant(postgres_case.root / "bin" / "cp", FAILING_STUB)
    refused(built)
    source = postgres_case.root / "pg" / "16.16.0" / INSTALL
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1
    assert err[0].startswith(
        f"{TASK}: could not clone the pinned Postgres {source} to "
    )
    key = hashlib.sha256(str(postgres_case.target).encode()).hexdigest()[:16]
    holder = postgres_case.cache / "org-belt" / "pgrx-postgres" / key / "pg16"
    assert list(holder.iterdir()) == []


def test_a_file_system_error_is_red_by_name(
    postgres_case: PostgresCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A cache that cannot be made: the error, named for the major."""
    postgres_case.cache.write_text("")
    refused(built)
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1
    assert err[0].startswith(f"{TASK}: pg16: ")
    assert str(postgres_case.cache) in err[0]


def test_a_home_another_task_holds_is_used(postgres_case: PostgresCase) -> None:
    """Made already: kept as it is, its date untouched."""
    home = postgres_case.cache / "org-belt" / "pgrx-home"
    home.mkdir(parents=True)
    assert built()["PGRX_HOME"] == str(home)
    assert int(home.stat().st_mtime) != OLD


def test_a_home_that_cannot_be_published_is_red(
    postgres_case: PostgresCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file holds the name: the rename fails, nothing is left beside it."""
    home = postgres_case.cache / "org-belt" / "pgrx-home"
    home.parent.mkdir(parents=True)
    home.touch()
    refused(built)
    names = [p.name for p in home.parent.iterdir()]
    assert names == ["pgrx-home"]
    (err,) = capsys.readouterr().err.splitlines()
    assert err.startswith(f"{TASK}: could not publish pgrx-home.")
    assert err.endswith(f" as {home}: no directory holds the name")


def test_no_target_directory_is_red(
    postgres_case: PostgresCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A cargo failing, giving no JSON, or naming no directory: each red."""
    metadata = postgres_case.root / "metadata.json"
    rows = {
        "{}": [f"{TASK}: cargo metadata reported no target_directory"],
        "[]": [f"{TASK}: cargo metadata is not a JSON object"],
        '{"target_directory": ""}': [
            f"{TASK}: cargo metadata reported no target_directory"
        ],
        "not json": [f"{TASK}: cargo metadata did not give JSON"],
    }
    for text, want in rows.items():
        metadata.write_text(text)
        refused(lambda: built(PLANT_METADATA=str(metadata)))
        assert want == capsys.readouterr().err.splitlines()[:1]
    status = support.CARGO_FAILED
    refused(lambda: built(PLANT_CARGO_STATUS=str(status)), status)
    assert capsys.readouterr().err == f"{TASK}: {support.METADATA} exited 101\n"


def test_an_unpinned_major_is_red(
    postgres_case: PostgresCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """No pin for the major: red in pgrx_postgres.py's words, no clone."""
    refused(lambda: pgrx_env.major_env("17", os.environ))
    assert "no Postgres 17.x is pinned" in capsys.readouterr().err
    assert not postgres_case.cache.exists()


def test_a_failed_listing_is_red(postgres_case: PostgresCase) -> None:
    """A mise failing: its own words, and no clone."""
    refused(lambda: built(PLANT_MISE_STATUS="3"))
    assert not postgres_case.cache.exists()


@pytest.mark.parametrize(
    ("kernel", "flags"),
    [("Darwin", ["-cRp"]), ("Linux", ["-Rp", "--reflink=auto"])],
)
def test_the_clone_is_copied_once_beside_its_name(
    kernel: str,
    flags: list[str],
    postgres_case: PostgresCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The kernel's own copy, into `<name>.<random>` beside the name, once."""
    postgres_case.store.plant(postgres_case.root / "bin" / "cp", CP_STUB)
    monkeypatch.setattr(pgrx_env, "kernel", lambda: kernel)
    config = built()["PGRX_PG_CONFIG_PATH"]
    assert built()["PGRX_PG_CONFIG_PATH"] == config
    *asked, made, end = (postgres_case.root / "cp.log").read_text().splitlines()
    source = postgres_case.root / "pg" / "16.16.0" / INSTALL
    assert (asked, end) == ([*flags, f"{source}/."], "--")
    clone = Path(config).parent.parent
    assert Path(made).parent == clone.parent
    assert Path(made).name.startswith(f"{INSTALL}.")


def test_the_cache_is_under_home_when_xdg_names_none(
    postgres_case: PostgresCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No XDG_CACHE_HOME: `~/.cache`, as the XDG rule says."""
    monkeypatch.delenv("XDG_CACHE_HOME")
    monkeypatch.setenv("HOME", str(postgres_case.root / "home"))
    got = built()
    want = postgres_case.root / "home" / ".cache" / "org-belt" / "pgrx-home"
    assert got["PGRX_HOME"] == str(want)


@pytest.mark.usefixtures("postgres_case")
def test_no_home_and_no_xdg_is_the_root_s_cache(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Neither set: `/.cache`, which no task may write, and red by name."""
    monkeypatch.delenv("XDG_CACHE_HOME")
    monkeypatch.delenv("HOME", raising=False)
    refused(built)
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1
    assert err[0].startswith(f"{TASK}: pg16: [Errno ")
    assert err[0].endswith(": '/.cache'")


def test_a_home_whose_parent_is_made_is_made_in_it(
    postgres_case: PostgresCase,
) -> None:
    """The cache directory already there: the home is made inside it."""
    (postgres_case.cache / "org-belt").mkdir(parents=True)
    home = built()["PGRX_HOME"]
    assert home == str(postgres_case.cache / "org-belt" / "pgrx-home")
    assert int(Path(home).stat().st_mtime) == OLD


def test_remove_takes_what_is_there_and_nothing_else(tmp_path: Path) -> None:
    """A file, a tree it cannot wholly empty, and nothing at all: no raise."""
    tree = tmp_path / "tree"
    (tree / "held").mkdir(parents=True)
    (tree / "held" / "file").touch()
    (tree / "held").chmod(0o500)
    try:
        pgrx_env.remove(tree)
    finally:
        (tree / "held").chmod(0o700)
    assert (tree / "held" / "file").exists()
    (tmp_path / "file").touch()
    pgrx_env.remove(tmp_path / "file")
    pgrx_env.remove(tmp_path / "absent")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["tree"]


def test_the_build_sees_the_real_driver_and_its_libclang(
    postgres_case: PostgresCase,
) -> None:
    """CLANG_PATH is the driver's real path, LIBCLANG_PATH its lib.

    Red at d917a760: neither was set, so pgrx searched PATH for
    clang and watched every directory it passed.
    """
    got = built()
    driver = postgres_case.llvm / "bin" / "clang-19"
    want = [str(driver), str(postgres_case.llvm / "lib")]
    assert want == [got["CLANG_PATH"], got["LIBCLANG_PATH"]]
    assert Path(got["CLANG_PATH"]).is_absolute()


def test_each_libclang_name_is_found(postgres_case: PostgresCase) -> None:
    """A versioned .so, a `libclang-N` .so and a .dylib each name the lib."""
    lib = postgres_case.llvm / "lib"
    (lib / "libclang.so.19.1").unlink()
    for name in ("libclang-19.so.1", "libclang.dylib"):
        (lib / name).touch()
        assert pgrx_env.clang(os.environ)["LIBCLANG_PATH"] == str(lib)
        (lib / name).unlink()
    want = {"CLANG_PATH": str(postgres_case.llvm / "bin" / "clang-19")}
    assert want == pgrx_env.clang(os.environ)


def test_a_callers_clang_path_is_passed_through_alone(
    postgres_case: PostgresCase,
) -> None:
    """A caller's CLANG_PATH is kept as it is, no libclang added.

    A caller's LIBCLANG_PATH alone is kept too, and the driver is
    still named: the half the caller did not set is the belt's.
    Red at d917a760 on that second half, which named no driver.
    """
    got = built(CLANG_PATH="/opt/llvm/bin/clang")
    assert "CLANG_PATH" not in got
    assert "LIBCLANG_PATH" not in got
    got = built(LIBCLANG_PATH="/opt/llvm/lib")
    driver = postgres_case.llvm / "bin" / "clang-19"
    assert got["CLANG_PATH"] == str(driver)
    assert "LIBCLANG_PATH" not in got


def test_no_clang_on_path_is_red_and_provisions_nothing(
    postgres_case: PostgresCase,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No driver to name: red with the remedy, before any Postgres."""
    bare = postgres_case.root / "bare"
    postgres_case.store.toolchain(bare / "cargo", CARGO_STUB)
    postgres_case.store.plant(bare / "xcrun", FAILING_STUB)
    monkeypatch.setenv("PATH", str(bare))
    refused(built)
    want = [
        (
            f"{TASK}: no clang on PATH: pgrx needs clang and its libclang;"
            " install them, or set CLANG_PATH and LIBCLANG_PATH"
        )
    ]
    assert want == capsys.readouterr().err.splitlines()
    assert not postgres_case.cache.exists()


def member(
    name: str,
    root: Path,
    default: list[str] | None,
    majors: tuple[str, ...] = ("pg17", "pg18"),
) -> dict[str, object]:
    """Spell one workspace member as `cargo metadata` reports it.

    A `default` makes it a pgrx extension declaring `majors`, with that
    list as its `default` feature.

    Returns:
        The package record.

    """
    features: dict[str, list[str]] = {"default": []}
    deps: list[dict[str, str]] = []
    if default is not None:
        features = {"default": default} | {major: [] for major in majors}
        deps = [{"name": "pgrx"}]
    return {
        "id": f"path+file://{root}/{name}#{name}@1.0.0",
        "name": name,
        "version": "1.0.0",
        "publish": None,
        "dependencies": deps,
        "features": features,
        "targets": [{"kind": ["lib"], "crate_types": ["lib"]}],
        "manifest_path": f"{root}/{name}/Cargo.toml",
    }


class Provision(PostgresCase):
    """`provision` names the workspace's default major (#1940).

    gate_surface.py and pgrx_env.py over planted metadata: what a
    workspace-wide caller runs its command at.
    """

    def plant(self, **members: list[str] | None) -> None:
        """Plant a workspace of `members` and pins of pg17 and pg18."""
        packages = [member(name, self.work, d) for name, d in members.items()]
        metadata = {
            "packages": packages,
            "workspace_members": [p["id"] for p in packages],
            "workspace_root": str(self.work),
        }
        self.metadata(json.dumps(metadata))
        listing = []
        for version in ("17.6.0", "18.1.0"):
            where = self.root / "pg" / version
            self.store.plant(where / "bin" / "pg_config", SILENT_STUB)
            listing.append(entry(version, where))
        (self.root / "pg.json").write_text(json.dumps(listing))

    def metadata(self, text: str) -> None:
        """Make `text` what the stand-in cargo answers `cargo metadata` with."""
        path = self.root / "metadata.json"
        path.write_text(text)
        os.environ["PLANT_METADATA"] = str(path)


@pytest.fixture
def provision_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    store: standins.Store,
) -> Provision:
    """Give each row its own Provision.

    Returns:
        The row's Provision.

    """
    return Provision(tmp_path, monkeypatch, env=env, store=store)


def test_one_extension_names_its_default(provision_state: Provision) -> None:
    """An extension defaulting to pg18 beside a plain crate: 18."""
    provision_state.plant(plain=None, ext=["pg18"])
    assert pgrx_env.provision(os.environ) == "18"
    asked = ["metadata --no-deps --format-version 1 --locked"]
    assert asked == provision_state.cargo()


def test_no_default_major_names_none(provision_state: Provision) -> None:
    """An extension whose default names no major: checked, and empty."""
    provision_state.plant(ext=[])
    assert pgrx_env.provision(os.environ) is None


def test_no_extension_leaves_it_empty(provision_state: Provision) -> None:
    """No extension: nothing provisioned, the command runs as it is."""
    provision_state.plant(plain=None)
    assert pgrx_env.provision(os.environ) is None
    assert not (provision_state.root / "mise.log").exists()


def test_two_defaults_are_red_by_name(
    provision_state: Provision, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two extensions at different defaults: one build cannot hold both."""
    provision_state.plant(first=["pg17"], second=["pg18"], third=["pg17"])
    refused(lambda: pgrx_env.provision(os.environ))
    want = [
        f"{TASK}: the workspace's extensions default to different majors: 17, 18",
        "  a workspace-wide build unifies their features, and pgrx compiles one major",
    ]
    done = capsys.readouterr()
    assert (done.out, want) == ("", done.err.splitlines())


def test_an_unpinned_declared_major_is_red(
    provision_state: Provision, capsys: pytest.CaptureFixture[str]
) -> None:
    """A declared major with no pin: pgrx_postgres.py's red, no major."""
    provision_state.plant(ext=["pg18"])
    (provision_state.root / "pg.json").write_text("[]")
    refused(lambda: pgrx_env.provision(os.environ))
    assert "no Postgres 17.x is pinned" in capsys.readouterr().err


def test_unreadable_metadata_is_red(
    provision_state: Provision, capsys: pytest.CaptureFixture[str]
) -> None:
    """A cargo failing is its own words; metadata of no shape is named."""
    provision_state.metadata('{"packages": 3}')
    refused(lambda: pgrx_env.provision(os.environ))
    err = capsys.readouterr().err.splitlines()
    assert err == [f"{TASK}: cargo metadata: packages is not a list"]
    provision_state.metadata("[]")
    refused(lambda: pgrx_env.provision(os.environ))
    err = capsys.readouterr().err.splitlines()
    assert err == [f"{TASK}: cargo metadata is not a JSON object"]
    status = support.CARGO_FAILED
    env = os.environ | {"PLANT_CARGO_STATUS": str(status)}
    refused(lambda: pgrx_env.provision(env), status)
    want = f"{TASK}: {support.METADATA} exited 101\n"
    assert capsys.readouterr().err == want


def test_every_extensions_majors_are_checked_for_pins(
    provision_state: Provision, capsys: pytest.CaptureFixture[str]
) -> None:
    """An extension declaring an unpinned major reds, whichever comes first."""
    work = provision_state.work
    provision_state.plant()
    packages = [member("old", work, [], ("pg16",)), member("ext", work, ["pg18"])]
    metadata: dict[str, object] = {
        "packages": packages,
        "workspace_members": [p["id"] for p in packages],
        "workspace_root": str(work),
    }
    provision_state.metadata(json.dumps(metadata))
    refused(lambda: pgrx_env.provision(os.environ))
    assert "no Postgres 16.x is pinned" in capsys.readouterr().err


def test_a_mac_with_no_sdk_provisions_nothing(
    provision_state: Provision,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """On a Mac the SDK is checked under the caller's environment first."""
    provision_state.plant(ext=["pg18"])
    monkeypatch.setattr(pgrx_env, "kernel", lambda: "Darwin")
    provision_state.store.plant(provision_state.root / "bin" / "xcrun", FAILING_STUB)
    refused(lambda: pgrx_env.provision(os.environ))
    want = [f"{TASK}: xcrun could not name an SDK — install the Command Line Tools"]
    assert want == capsys.readouterr().err.splitlines()
    assert not (provision_state.root / "mise.log").exists()


def test_metadata_with_no_packages_has_none() -> None:
    """A document naming no `packages` reads as a workspace of none."""
    assert pgrx_env.read_metadata({}) == ()


def crate(spec: str, majors: tuple[int, ...] = ()) -> gate_surface.Crate:
    """Build one crate of gate_surface.py's surface.

    Returns:
        The crate, in a directory of its name.

    """
    name = spec.partition("@")[0]
    return gate_surface.Crate(name, spec, majors, name)


# Two extensions with one plain crate between them (#1795).
TWO_EXTENSIONS = [
    crate("first@0.1.0", (15, 16, 17)),
    crate("plain@0.1.0"),
    crate("second@0.1.0", (14, 15, 16)),
]


def test_two_extensions_each_at_its_own_highest() -> None:
    """Two extensions: each at its highest, and the union of both.

    The plain crate gives nothing.
    """
    pairs = pgrx_env.highest(TWO_EXTENSIONS)
    want = [(TWO_EXTENSIONS[0], 17), (TWO_EXTENSIONS[2], 16)]
    assert want == pairs
    assert pgrx_env.union(pairs) == [16, 17]


def test_a_shared_highest_is_registered_once() -> None:
    """Two extensions at the same highest major name it once."""
    a, b = crate("a@1.0.0", (15, 16, 17)), crate("b@1.0.0", (17,))
    assert pgrx_env.highest([a, b]) == [(a, 17), (b, 17)]
    assert pgrx_env.union([(a, 17), (b, 17)]) == [17]


def test_majors_are_ordered_as_numbers() -> None:
    """9 before 10, as the majors themselves are ordered."""
    a, b = crate("a@1", (10,)), crate("b@1", (9,))
    assert pgrx_env.union([(a, 10), (b, 9)]) == [9, 10]


def test_no_extension_yields_nothing() -> None:
    """Plain crates only: nothing."""
    surface = [crate("plain@0.1.0"), crate("core@0.1.0")]
    assert pgrx_env.highest(surface) == []
    assert not pgrx_env.union([])


def homebrew(icu: int) -> str:
    """Spell the cppflags a prebuilt macOS Postgres records for its ICU.

    Returns:
        The flags, as the build machine left them.

    """
    sdk = "/Applications/Xcode.app/MacOSX15.5.sdk"
    return f"-isysroot {sdk} -I/opt/homebrew/opt/icu4c@{icu}/include"


def none_pinned(pg: int, icu: int) -> str:
    """Spell the first line of remedy one: no ICU headers pinned at all.

    Returns:
        The line.

    """
    return (
        f"  pg{pg} was built against ICU {icu}, and mise.pgrx.toml pins no ICU"
        " headers —"
    )


def other_pinned(pg: int, icu: int, pinned: str) -> str:
    """Spell the first line of remedy two: a pin of another ICU major only.

    Returns:
        The line.

    """
    return (
        f"  pg{pg} was built against ICU {icu};"
        f" mise.pgrx.toml pins ICU {pinned} and no {icu}.x —"
    )


class IcuCase:
    """A Mac with planted Postgres and ICU pins, and nothing else."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Lay out the stand-ins; each row plants its own pins."""
        self.store = store
        self.monkeypatch = monkeypatch
        self.root = Path(str(tmp_path)).resolve()
        bindir = self.root / "bin"
        store.plant(bindir / "mise", MISE_STUB)
        store.plant(bindir / "xcrun", XCRUN_STUB)
        environ(
            monkeypatch,
            env(MISE_TASK_NAME=TASK, ORG_FINDINGS="")
            | PARENT
            | {
                "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
                "PLANT_ROOT": str(self.root),
            },
        )
        self.kernel("Darwin")
        self.postgres({})
        self.icu({})

    def kernel(self, name: str) -> None:
        """Make `name` the kernel the module reads."""
        self.monkeypatch.setattr(pgrx_env, "kernel", lambda: name)

    def postgres(self, flags: dict[str, str]) -> None:
        """Pin one Postgres per version, its pg_config printing `flags`.

        The first is laid out flat, the rest nested the way the package
        extracts on the runner, so both lookups are exercised.
        """
        listing = []
        for n, (version, cppflags) in enumerate(flags.items()):
            where = self.root / "pg" / version
            bindir = (
                where / "bin"
                if n == 0
                else where / f"postgresql-{version}-darwin" / "bin"
            )
            self.store.plant(bindir / "pg_config", PG_CONFIG_STUB)
            (bindir / "cppflags").write_text(f"{cppflags}\n")
            listing.append(entry(version, where))
        # A copy installed by hand is not a pin, so it must change nothing.
        stray = entry("17.0.0", Path("/nowhere")) | {"active": False}
        listing.append(stray)
        (self.root / "pg.json").write_text(json.dumps(listing))

    def icu(self, pins: dict[str, bool], *, by_hand: str = "") -> None:
        """Pin one ICU release per version, with its headers or without.

        A row may plant twice; the second planting replaces the first.
        `by_hand` is a release installed, headers and all, that no pin
        names.
        """
        shutil.rmtree(self.root / "icu", ignore_errors=True)
        listing: list[dict[str, object]] = []
        if by_hand:
            listing.append(self.icu_release(by_hand, headers=True) | {"active": False})
        listing += [
            self.icu_release(version, headers=headers)
            for version, headers in pins.items()
        ]
        (self.root / "icu.json").write_text(json.dumps(listing))

    def icu_release(self, version: str, *, headers: bool) -> dict[str, object]:
        """Lay out one ICU release, with its headers or without.

        Returns:
            Its entry, active and installed.

        """
        where = self.root / "icu" / version
        where.mkdir(parents=True)
        if headers:
            for part, name in (("common", "utypes.h"), ("i18n", "ucol.h")):
                (where / "source" / part / "unicode").mkdir(parents=True)
                (where / "source" / part / "unicode" / name).touch()
        return entry(version, where)

    def include(self, version: str) -> str:
        """Spell the include path one pinned ICU release adds.

        Returns:
            The two -I flags, in the order the module writes them.

        """
        where = self.root / "icu" / version
        return f"-I{where}/source/common -I{where}/source/i18n"

    def exported(self, version: str) -> dict[str, str]:
        """Spell what one compile adds with one ICU release's headers.

        Returns:
            The two variables.

        """
        flags = self.include(version)
        return {
            "BINDGEN_EXTRA_CLANG_ARGS": f"{flags} parent-b",
            "CFLAGS": f"{flags} parent-c",
        }


@pytest.fixture
def icu_case(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    store: standins.Store,
) -> IcuCase:
    """Give each row its own IcuCase.

    Returns:
        The row's IcuCase.

    """
    return IcuCase(tmp_path, monkeypatch, env=env, store=store)


@pytest.fixture
def mixed_icu_set(icu_case: IcuCase) -> IcuCase:
    """Two Postgres majors built against two ICU majors (#1774).

    Returns:
        The row's IcuCase, pg17 built against ICU 78 and pg18 against 79.

    """
    icu_case.postgres({"17.6.0": homebrew(78), "18.1.0": homebrew(79)})
    return icu_case


def test_both_pinned_each_major_adds_its_own_include_path(
    mixed_icu_set: IcuCase,
) -> None:
    """Each compile carries its own major's headers and nothing else.

    Before #1774 this was a refusal: one include path for the whole
    task, so two ICU majors could not both be served.
    """
    mixed_icu_set.icu({"78.3": True, "79.1": True})
    assert mixed_icu_set.exported("78.3") == per_major(17)
    assert mixed_icu_set.exported("79.1") == per_major(18)
    assert os.environ["CFLAGS"] == "parent-c"
    icu_check("17,18")


def test_only_78_pinned_reds_naming_79_and_the_pin_line(
    mixed_icu_set: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A held-back major's ICU is pinned; the new one is named, with the array."""
    mixed_icu_set.icu({"78.3": True})
    expected = [
        f"{TASK}: no ICU headers for ICU 79",
        other_pinned(18, 79, "78.3"),
        WRONG_MAJOR,
        PIN_HEAD,
        '  "github:unicode-org/icu" = [',
        f'    {{ version = "78.3", {KEYS} }},',
        f'    {{ version = "79.<minor>", {KEYS} }},',
        "  ]",
    ]
    refused(lambda: icu_check("17,18"))
    assert expected == capsys.readouterr().err.splitlines()
    # The per-compile refusal says the same, so it is never the weaker guard.
    refused(lambda: per_major(18))
    assert expected == capsys.readouterr().err.splitlines()
    # And the held-back major still builds.
    assert mixed_icu_set.exported("78.3") == per_major(17)


@pytest.mark.usefixtures("mixed_icu_set")
def test_neither_pinned_names_both_at_once(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One red before any compile, naming every ICU major to add."""
    refused(lambda: icu_check("17,18"))
    want = [
        f"{TASK}: no ICU headers for ICU 78, 79",
        none_pinned(17, 78),
        NO_PIN,
        none_pinned(18, 79),
        NO_PIN,
        PIN_HEAD,
        '  "github:unicode-org/icu" = [',
        f'    {{ version = "78.<minor>", {KEYS} }},',
        f'    {{ version = "79.<minor>", {KEYS} }},',
        "  ]",
    ]
    assert want == capsys.readouterr().err.splitlines()


def test_a_shared_icu_major_is_named_once(
    icu_case: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two Postgres majors built against one ICU: one finding, one pin."""
    icu_case.postgres({"17.6.0": homebrew(78), "18.1.0": homebrew(78)})
    refused(lambda: icu_check("17, 18"))
    want = [
        f"{TASK}: no ICU headers for ICU 78",
        none_pinned(17, 78),
        NO_PIN,
        PIN_HEAD,
        f'  "github:unicode-org/icu" = {{ version = "78.<minor>", {KEYS} }}',
    ]
    assert want == capsys.readouterr().err.splitlines()


@pytest.fixture
def one_icu_major(icu_case: IcuCase) -> IcuCase:
    """One Postgres major, one ICU pin: the case before #1774, unchanged.

    Returns:
        The row's IcuCase, pg18 built against ICU 78.

    """
    icu_case.postgres({"18.1.0": homebrew(78)})
    return icu_case


def test_one_major_one_pin(one_icu_major: IcuCase) -> None:
    """The headers are added, and the check passes."""
    one_icu_major.icu({"78.3": True})
    assert one_icu_major.exported("78.3") == per_major(18)
    icu_check("18")


def test_the_last_pin_of_a_major_is_used(one_icu_major: IcuCase) -> None:
    """Two releases of ICU 78 pinned: the later entry's headers."""
    one_icu_major.icu({"78.2": True, "78.3": True})
    assert one_icu_major.exported("78.3") == per_major(18)


@pytest.mark.usefixtures("one_icu_major")
def test_no_pin_names_the_single_table(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Remedy one: nothing pinned, so the one-table form to add."""
    refused(lambda: icu_check("18"))
    want = [
        f"{TASK}: no ICU headers for ICU 78",
        none_pinned(18, 78),
        NO_PIN,
        PIN_HEAD,
        f'  "github:unicode-org/icu" = {{ version = "78.<minor>", {KEYS} }}',
    ]
    assert want == capsys.readouterr().err.splitlines()


def test_another_major_only_names_the_array(
    one_icu_major: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """Remedy two: a pin of another ICU major only, kept beside the new one."""
    one_icu_major.icu({"79.1": True})
    refused(lambda: icu_check("18"))
    want = [
        f"{TASK}: no ICU headers for ICU 78",
        other_pinned(18, 78, "79.1"),
        WRONG_MAJOR,
        PIN_HEAD,
        '  "github:unicode-org/icu" = [',
        f'    {{ version = "79.1", {KEYS} }},',
        f'    {{ version = "78.<minor>", {KEYS} }},',
        "  ]",
    ]
    assert want == capsys.readouterr().err.splitlines()


def test_an_icu_installed_by_hand_is_not_a_pin(
    one_icu_major: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """The right major installed, headers and all, but pinned by nothing."""
    one_icu_major.icu({"79.1": True}, by_hand="78.3")
    refused(lambda: icu_check("18"))
    assert other_pinned(18, 78, "79.1") == capsys.readouterr().err.splitlines()[1]


def test_every_pin_of_another_major_is_named(
    one_icu_major: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two pins, neither the major: both named, a space apart."""
    one_icu_major.icu({"79.1": True, "80.1": True})
    refused(lambda: icu_check("18"))
    assert other_pinned(18, 78, "79.1 80.1") == capsys.readouterr().err.splitlines()[1]


def test_a_major_with_no_icu_does_not_end_the_check(
    icu_case: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """pg17 names no ICU; pg18's missing headers are still found."""
    icu_case.postgres({"17.6.0": LINUX_FLAGS, "18.1.0": homebrew(78)})
    refused(lambda: icu_check("17,18"))
    assert none_pinned(18, 78) == capsys.readouterr().err.splitlines()[1]


def test_a_refused_major_does_not_end_the_check(
    mixed_icu_set: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """pg17's pin holds no headers; pg18's missing pin is named after it."""
    mixed_icu_set.icu({"78.3": False})
    refused(lambda: icu_check("17,18"))
    err = capsys.readouterr().err.splitlines()
    where = mixed_icu_set.root / "icu" / "78.3"
    assert err[:2] == [
        f"{TASK}: no ICU headers for ICU 78, 79",
        (
            f"  ICU 78.3 at {where} carries no headers"
            " under source/common and source/i18n"
        ),
    ]
    assert other_pinned(18, 79, "78.3") in err


def test_unset_parent_flags_are_read_as_empty(
    one_icu_major: IcuCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No flags of the caller's: the include path and the SDK, and nothing more."""
    one_icu_major.icu({"78.3": True})
    for name in PARENT:
        monkeypatch.delenv(name)
    flags = one_icu_major.include("78.3")
    assert per_major(18) == dict.fromkeys(PARENT, f"{flags} ")
    assert pgrx_env.sdk(os.environ) == dict.fromkeys(PARENT, "-isysroot /sdk ")


def test_not_the_source_archive(
    one_icu_major: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """Remedy three: the right major, and no headers in it."""
    where = one_icu_major.root / "icu" / "78.3"
    unusable = (
        f"ICU 78.3 at {where} carries no headers under source/common and source/i18n"
    )
    archive = (
        "  the pin must be ICU's SOURCE archive"
        ' (asset_pattern = "icu4c-*-sources.tgz")'
    )
    reason = [f"{TASK}: {unusable}", archive]
    for half in ("common", "i18n"):
        one_icu_major.icu({"78.3": True})
        shutil.rmtree(where / "source" / half)
        refused(lambda: icu_check("18"))
        checked = [f"{TASK}: no ICU headers for ICU 78", f"  {unusable}", archive]
        assert checked == capsys.readouterr().err.splitlines()
        refused(lambda: per_major(18))
        assert reason == capsys.readouterr().err.splitlines()


def test_an_unusable_pin_after_a_missing_one_names_both(
    mixed_icu_set: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """pg17's pin is missing and pg18's holds no headers: one pin to add."""
    mixed_icu_set.icu({"79.1": False})
    refused(lambda: icu_check("17,18"))
    where = mixed_icu_set.root / "icu" / "79.1"
    want = [
        f"{TASK}: no ICU headers for ICU 78, 79",
        other_pinned(17, 78, "79.1"),
        WRONG_MAJOR,
        (
            f"  ICU 79.1 at {where} carries no headers"
            " under source/common and source/i18n"
        ),
        (
            "  the pin must be ICU's SOURCE archive"
            ' (asset_pattern = "icu4c-*-sources.tgz")'
        ),
        PIN_HEAD,
        '  "github:unicode-org/icu" = [',
        f'    {{ version = "79.1", {KEYS} }},',
        f'    {{ version = "78.<minor>", {KEYS} }},',
        "  ]",
    ]
    assert want == capsys.readouterr().err.splitlines()


def test_not_macos_adds_nothing_and_reads_nothing(one_icu_major: IcuCase) -> None:
    """Any kernel but Darwin: no SDK, no headers, no listing read, no red."""
    one_icu_major.kernel("Linux")
    assert per_major(18) == NOTHING
    icu_check("18")
    assert pgrx_env.check("18", os.environ) == NOTHING
    assert not (one_icu_major.root / "mise.log").exists()


def test_sdk_correction_adds_no_icu(one_icu_major: IcuCase) -> None:
    """The SDK correction is the SDK and nothing else."""
    one_icu_major.icu({"78.3": True})
    want = {
        "BINDGEN_EXTRA_CLANG_ARGS": "-isysroot /sdk parent-b",
        "CFLAGS": "-isysroot /sdk parent-c",
    }
    assert want == pgrx_env.sdk(os.environ)


def test_no_sdk_is_red_with_the_remedy(
    one_icu_major: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """An xcrun naming no SDK: the Command Line Tools to install."""
    one_icu_major.store.plant(one_icu_major.root / "bin" / "xcrun", FAILING_STUB)
    refused(lambda: pgrx_env.sdk(os.environ))
    want = [f"{TASK}: xcrun could not name an SDK — install the Command Line Tools"]
    assert want == capsys.readouterr().err.splitlines()


def test_exports_nothing_and_checks_clean(icu_case: IcuCase) -> None:
    """Nothing was built against an ICU, so there is nothing to add."""
    icu_case.postgres({"18.1.0": LINUX_FLAGS})
    assert per_major(18) == NOTHING
    icu_check("18")


@pytest.mark.usefixtures("icu_case")
def test_no_pinned_postgres_names_no_icu() -> None:
    """No Postgres of the major: nothing here; pgrx_postgres.py reds it."""
    assert per_major(18) == NOTHING
    icu_check("18")


def test_a_broken_listing_or_pg_config_is_red(
    one_icu_major: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """Unreadable JSON from mise is named; a failing pg_config is its own."""
    listing = one_icu_major.root / "pg.json"
    pinned = listing.read_text()
    listing.write_text("{")
    refused(lambda: icu_check("18"))
    want = [
        f"{TASK}: `mise ls aqua:theseus-rs/postgresql-binaries` did not give JSON",
        "  Expecting property name enclosed in double quotes: line 1 column 2 (char 1)",
    ]
    assert want == capsys.readouterr().err.splitlines()
    listing.write_text(pinned)
    (one_icu_major.root / "pg" / "18.1.0" / "bin" / "cppflags").unlink()
    refused(lambda: per_major(18))
    env = os.environ | {"PLANT_MISE_STATUS": "1"}
    refused(lambda: pgrx_env.icu_check("18", env))


def test_a_failed_icu_listing_is_red(
    one_icu_major: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ICU listing failing: red, and no finding of this module's."""
    (one_icu_major.root / "icu.json").unlink()
    refused(lambda: icu_check("18"))
    refused(lambda: per_major(18))
    assert "pin them" not in capsys.readouterr().err


def handed_in(monkeypatch: pytest.MonkeyPatch, empty: Path) -> dict[str, str]:
    """Take the row's environment, and leave this process no command on PATH.

    Returns:
        The environment to hand in, the only one the stand-ins are on.

    """
    env = dict(os.environ)
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    return env


def test_the_icu_reads_run_under_the_given_environment(
    one_icu_major: IcuCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """xcrun, mise and pg_config are all the given environment's."""
    one_icu_major.icu({"78.3": True})
    env = handed_in(monkeypatch, one_icu_major.root / "empty")
    assert pgrx_env.check("18", env) == {
        "BINDGEN_EXTRA_CLANG_ARGS": "-isysroot /sdk parent-b",
        "CFLAGS": "-isysroot /sdk parent-c",
    }
    assert pgrx_env.icu_env("18", env) == one_icu_major.exported("78.3")


def test_the_pin_to_add_is_read_under_the_given_environment(
    one_icu_major: IcuCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal lists the pins again, in the given environment too."""
    env = handed_in(monkeypatch, one_icu_major.root / "empty")
    for call in (pgrx_env.icu_check, pgrx_env.icu_env):
        with pytest.raises(findings.RefusedError) as refusal:
            call("18", env)
        assert str(refusal.value) == "no ICU headers for ICU 78"


def test_the_clone_is_found_under_the_given_environment(
    postgres_case: PostgresCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Postgres pins are the given environment's; the clone is there."""
    made = pgrx_env.postgres("16", os.environ)
    env = handed_in(monkeypatch, postgres_case.root / "empty")
    assert pgrx_env.postgres("16", env) == made


def test_provision_runs_under_the_given_environment(
    provision_state: Provision, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Xcrun and mise are the given environment's; cargo is the one pinned."""
    provision_state.plant(ext=["pg18"])
    pinned.toolchain("cargo")
    monkeypatch.setattr(pgrx_env, "kernel", lambda: "Darwin")
    provision_state.store.plant(provision_state.root / "bin" / "xcrun", XCRUN_STUB)
    env = handed_in(monkeypatch, provision_state.root / "empty")
    assert pgrx_env.provision(env) == "18"


def no_postgres(_major: str, _env: object) -> dict[str, str]:
    """Stand in for pgrx_env.postgres: PostgresCase holds it.

    Returns:
        Nothing.

    """
    return {}


@pytest.fixture
def with_icu(icu_case: IcuCase, monkeypatch: pytest.MonkeyPatch) -> IcuCase:
    """Pin pg17 and pg18 against ICU 78 and 79, both pinned.

    The Postgres half is a no-op (PostgresCase holds it) and the caller
    names its clang, so a compile's variables are the headers alone.

    Returns:
        The row's IcuCase.

    """
    icu_case.postgres({"17.6.0": homebrew(78), "18.1.0": homebrew(79)})
    icu_case.icu({"78.3": True, "79.1": True})
    monkeypatch.setattr(pgrx_env, "postgres", no_postgres)
    monkeypatch.setenv("CLANG_PATH", "/opt/clang")
    return icu_case


def test_each_compile_sees_its_own_and_the_parent_keeps_its_flags(
    with_icu: IcuCase,
) -> None:
    """Sequential compiles: no major's include path reaches the next."""
    assert with_icu.exported("78.3") == pgrx_env.major_env("17", os.environ)
    assert with_icu.exported("79.1") == pgrx_env.major_env("18", os.environ)
    assert {name: os.environ[name] for name in PARENT} == PARENT


def test_a_compile_with_no_icu_keeps_the_sdk(
    with_icu: IcuCase,
) -> None:
    """A Postgres that names no ICU: the SDK correction is all it adds."""
    with_icu.postgres({"18.1.0": LINUX_FLAGS})
    assert pgrx_env.compile_env("18", os.environ) == {
        "BINDGEN_EXTRA_CLANG_ARGS": "-isysroot /sdk parent-b",
        "CFLAGS": "-isysroot /sdk parent-c",
    }


def test_missing_headers_refuse_the_compile(
    with_icu: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """A major whose headers are not pinned reds before its compile."""
    with_icu.icu({"78.3": True})
    refused(lambda: pgrx_env.major_env("18", os.environ))
    assert other_pinned(18, 79, "78.3") == capsys.readouterr().err.splitlines()[1]


def test_check_is_the_sdk_and_the_icu_check(
    with_icu: IcuCase, capsys: pytest.CaptureFixture[str]
) -> None:
    """The SDK for every major, and one red naming each missing ICU."""
    want = {
        "BINDGEN_EXTRA_CLANG_ARGS": "-isysroot /sdk parent-b",
        "CFLAGS": "-isysroot /sdk parent-c",
    }
    assert want == pgrx_env.check("17,18", os.environ)
    with_icu.icu({"79.1": True})
    refused(lambda: pgrx_env.check("17,18", os.environ))
    assert other_pinned(17, 78, "79.1") == capsys.readouterr().err.splitlines()[1]


def test_one_compile_runs_with_the_sdk_then_its_headers(with_icu: IcuCase) -> None:
    """The SDK, then the major's headers; nothing at all for no major."""
    include = with_icu.include("78.3")
    assert pgrx_env.compile_env("17", os.environ) == {
        "BINDGEN_EXTRA_CLANG_ARGS": f"{include} -isysroot /sdk parent-b",
        "CFLAGS": f"{include} -isysroot /sdk parent-c",
    }
    assert pgrx_env.compile_env(None, os.environ) == NOTHING
    with_icu.icu({})
    refused(lambda: pgrx_env.compile_env("17", os.environ))


# The default major a workspace-wide build compiles an extension at,
# from `cargo metadata` (#1486).
def test_default_major_is_the_one_pg_feature() -> None:
    """One pgNN in `default` is the major; none or two is no answer."""
    meta = {
        "packages": [
            {"name": "one", "features": {"default": ["pg17", "serde"]}},
            {"name": "two", "features": {"default": ["pg17", "pg18"]}},
            {"name": "none", "features": {"default": []}},
            {"name": "bare", "features": {}},
        ]
    }
    packages = pgrx_env.read_metadata(meta)
    assert pgrx_env.default_major(packages, "one") == "pg17"
    assert not pgrx_env.default_major(packages, "two")
    assert not pgrx_env.default_major(packages, "none")
    assert not pgrx_env.default_major(packages, "bare")
    assert not pgrx_env.default_major(packages, "absent")


def test_metadata_of_the_wrong_shape_is_refused_by_name() -> None:
    """Each field the default major reads, where it is."""
    rows: tuple[tuple[dict[str, object], str], ...] = (
        ({"packages": {}}, "packages is not a list"),
        ({"packages": [3]}, "packages[0] is not an object"),
        ({"packages": [{"name": 3}]}, "packages[0].name is not a string"),
        (
            {"packages": [{"name": "a", "features": ["default"]}]},
            "packages[0].features is not an object",
        ),
        (
            {"packages": [{"name": "a", "features": {"default": "pg17"}}]},
            "packages[0].features.default is not a list",
        ),
        (
            {"packages": [{"name": "a", "features": {"default": [17]}}]},
            "packages[0].features.default[0] is not a string",
        ),
    )
    for value, why in rows:
        with pytest.raises(decoded.UndecodableError) as caught:
            pgrx_env.read_metadata(value)
        assert str(caught.value) == why


def test_a_missing_cargo_is_a_finding_naming_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing names a cargo: the launcher writes one finding saying so."""
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setattr(sys, "argv", sys.argv)
    monkeypatch.setenv("MISE_TASK_NAME", "t")
    monkeypatch.setattr(findings, "_count", [0])
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_env.account(os.environ)
    assert str(refused.value) == standins.unasked("cargo")

    class Command:
        """A command whose main reads cargo's account."""

        @staticmethod
        def main(argv: list[str]) -> int:
            """Read it.

            Returns:
                0, never reached: the read refuses.

            """
            assert not argv
            pgrx_env.account(os.environ)
            return 0

    def found(command: str) -> Command:
        assert command == "account"
        return Command()

    monkeypatch.setattr(launcher, "found", found)
    assert launcher.launch(["account"]) == 1
    assert capsys.readouterr() == ("", f"t: {standins.unasked('cargo')}\n")
    assert findings.written() == 1


def test_a_command_not_on_path_is_refused_naming_it(tmp_path: Path) -> None:
    """captured: a command the given PATH does not hold, named."""
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_env.captured(["org-no-such-tool", "x"], {"PATH": str(tmp_path)})
    said = refused.value
    assert (said.subject, str(said), said.status) == (
        "org-no-such-tool",
        "No such file or directory",
        127,
    )


def test_a_command_this_machine_cannot_start_is_refused_naming_it(
    tmp_path: Path,
) -> None:
    """A PATH that ends in a file, or a program that may not run (#3666)."""
    (tmp_path / "file").touch()
    for argv, path, why in (
        (["org-no-such-tool"], tmp_path / "file", "Not a directory"),
        ([str(tmp_path / "file")], tmp_path, "Permission denied"),
    ):
        with pytest.raises(findings.RefusedError) as refused:
            pgrx_env.captured(argv, {"PATH": str(path)})
        said = refused.value
        assert (said.subject, str(said), said.status) == (argv[0], why, 126)


def test_a_command_that_prints_no_text_is_refused_naming_it(
    tmp_path: Path, store: standins.Store
) -> None:
    """told: named with its reason, never a UnicodeDecodeError (#3666)."""
    text = "#!/usr/bin/env bash\nprintf '%b' \"${PLANT_SAID}\"\n"
    script = store.plant(tmp_path / "said", text)
    env = {"PATH": os.environ["PATH"], "PLANT_SAID": r"-I/a\xff"}
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_env.told([str(script), "--cppflags"], env)
    assert (str(refused.value), refused.value.detail) == (
        f"{script} --cppflags did not print text",
        ("not UTF-8: byte 4 cannot be decoded",),
    )
    assert pgrx_env.told([str(script)], env | {"PLANT_SAID": "-I/a"}) == "-I/a"


def test_a_command_that_fails_silently_is_refused_naming_it(
    tmp_path: Path, store: standins.Store
) -> None:
    """captured: a non-zero exit with nothing on stderr still names the command."""
    text = '#!/usr/bin/env bash\nexit "${PLANT_STATUS}"\n'
    script = store.plant(tmp_path / "quiet", text)
    env = {"PATH": os.environ["PATH"], "PLANT_STATUS": "3"}
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_env.captured([str(script), "a"], env)
    assert str(refused.value) == f"{script} a exited 3"


def test_a_command_runs_under_the_given_environment(
    tmp_path: Path, store: standins.Store
) -> None:
    """The child sees the environment handed in, not this process's."""
    text = '#!/usr/bin/env bash\nprintf %s "${PLANT_SAID}"\n'
    script = store.plant(tmp_path / "said", text)
    env = {"PATH": os.environ["PATH"], "PLANT_SAID": "handed in"}
    assert pgrx_env.captured([str(script)], env) == b"handed in"


def test_the_home_is_made_beside_its_name_under_a_dotted_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Made as `<home>.<random>` in the home's own directory, then renamed."""
    made: list[Path] = []
    real = pgrx_env.publish

    def recorded(source: Path, name: Path) -> bool:
        made.append(source)
        return real(source, name)

    monkeypatch.setattr(pgrx_env, "publish", recorded)
    home = tmp_path / "cache" / "pgrx-home"
    pgrx_env.make_home(home)
    (source,) = made
    assert source.parent == home.parent
    assert source.name.startswith("pgrx-home.")
    assert home.is_dir()
