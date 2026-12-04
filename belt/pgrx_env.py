"""Provision a pgrx build, once, for every belt task that needs one (#813).

The tasks that compile a pgrx extension — `lint:pg-clippy`,
`test:pgrx`, `fix:rust`'s extension pass, `lint:msrv`, `lint:pg-schema`
and the workspace-wide mutation and semver audits — each need the same
three things first: a Postgres of each major they build, theirs alone
(#1940), a clang driver named by its real path, so pgrx watches no PATH
directory (#2022), and, on macOS, a correction to flags the prebuilt
Postgres recorded on somebody else's machine. Written in each they
would drift; written here they cannot. It was `mise/pgrx-env.sh`, a
library the tasks sourced, until #2191 moved it here.

Python callers (belt/rust_task.py, belt/semver_audit.py,
belt/mutants_rust.py) call the functions in process. A
shell caller runs one of three commands:

    belt pgrx-env check <majors>   the SDK, and every major's ICU headers,
                                   checked before anything compiles
    belt pgrx-env provision        the default major a workspace-wide
                                   build compiles the extensions at
    belt pgrx-env env <major>      `export` lines for one compile at one
                                   major, evaluated in the subshell that
                                   runs it; nothing for an empty major

`env` prints rather than runs, so the command it serves may be several
commands (test:pgrx's measured run), and its subshell ends the variables
with it, so the next major starts from the caller's environment. A
Python caller takes the same variables from `compile_env`.

The coverage measurement is no longer among the callers (#1656). It
compiled the extension under `cargo llvm-cov --workspace` (#917), but
the extension's functions run in the Postgres backend, which that run
never collected from, so every line read as zero (#1652). The rust leg
now leaves the extension out, and `test:pgrx` measures it, each major's
run built instrumented where the repository holds a floor.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, gate_cache_key, gate_surface, pgrx_postgres
from belt import findings as writer

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

POSTGRES = pgrx_postgres.PACKAGE
ICU = "github:unicode-org/icu"
BINDGEN = "BINDGEN_EXTRA_CLANG_ARGS"
CFLAGS = "CFLAGS"
# 2000-01-01 00:00 UTC: older than any build, so a watched path dated
# with it never reads as changed (#1940).
OLD = 946684800
MAJOR = re.compile(r"[1-9][0-9]*", re.ASCII)
# A feature that selects a Postgres major: `pg17`.
FEATURE = re.compile(r"^pg[0-9]+$")
ICU_FLAG = re.compile(r"icu4c@([0-9]+)", re.ASCII)
KEYS = (
    'version_prefix = "release-", asset_pattern = "icu4c-*-sources.tgz", os = ["macos"]'
)
NO_CLANG = (
    "no clang on PATH: pgrx needs clang and its libclang;"
    " install them, or set CLANG_PATH and LIBCLANG_PATH"
)
UNIFIED = "a workspace-wide build unifies their features, and pgrx compiles one major"
NO_SDK = "xcrun could not name an SDK — install the Command Line Tools"
SOURCE_ARCHIVE = (
    'the pin must be ICU\'s SOURCE archive (asset_pattern = "icu4c-*-sources.tgz")'
)
PIN_HEAD = (
    "pin them beside the Postgres in mise.toml"
    " (macOS only; the Linux runner has libicu-dev):"
)
LIBCLANG = ("libclang.so*", "libclang-*.so*", "libclang.dylib")


class RefusedError(Exception):
    """A step that cannot go on; what it found is already written."""


@dataclass(frozen=True)
class Missing:
    """An ICU major the pinned Postgres names and nothing pins (#1934).

    Its remedy is a pin to add, written once for every missing major
    as the last finding's detail.
    """

    message: str
    detail: str


def kernel() -> str:
    """Name this machine's kernel, as `uname -s` does.

    Returns:
        `Darwin`, `Linux`, ….

    """
    return platform.system()


def captured(argv: list[str], env: Mapping[str, str]) -> tuple[int, str]:
    """Run a command under `env`, reading what it prints; stderr is ours.

    Returns:
        Its status and its standard output; 127 and nothing when the
        command is not on `env`'s PATH, as a shell says.

    """
    found = shutil.which(argv[0], path=env.get("PATH"))
    if found is None:
        return 127, ""
    done = subprocess.run(
        [found, *argv[1:]],
        env=dict(env),
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout


def highest(records: str) -> list[tuple[str, str]]:
    """Take the major each extension is built at, derived once (#1795).

    The tasks that compile one extension per major they name
    (lint:pg-clippy, fix:rust's extension pass, lint:msrv) build each at
    its HIGHEST declared major: that is where a newly deprecated API
    surfaces first, and test:pgrx compiles every major anyway. Written
    in each task it was three copies, and two of them kept only the last
    extension's major, so a workspace with two extensions built both at
    one.

    Returns:
        `(spec, highest major)` per extension in gate_surface.py's
        records, the major the last of the record's comma-separated
        majors (gate_surface.py writes them ascending). A record that is
        excluded, or a crate that is not an extension, gives nothing.

    """
    pairs: list[tuple[str, str]] = []
    for line in records.splitlines():
        record, spec, kind, majors = [*line.split("\t"), "", "", ""][:4]
        if record == "crate" and kind == "pgrx":
            pairs.append((spec, majors.rsplit(",", 1)[-1]))
    return pairs


def union(pairs: Iterable[tuple[str, str]]) -> str:
    """Take the majors those builds need, each once, ascending.

    A major that is not a number reds by name rather than reaching pgrx
    as a feature it has never heard of.

    Returns:
        The majors, comma-separated; empty for no extension.

    Raises:
        RefusedError: a major is not a number, named.

    """
    wanted: set[int] = set()
    for spec, major in pairs:
        if not MAJOR.fullmatch(major):
            writer.finding("", f"{spec} names no Postgres major: '{major}'")
            raise RefusedError
        wanted.add(int(major))
    return ",".join(str(major) for major in sorted(wanted))


def sdk(env: Mapping[str, str]) -> dict[str, str]:
    """Correct the SDK the prebuilt pg_config names, on macOS.

    MEASURED, and the one real cost of the aqua-backed mechanism. The
    prebuilt macOS `pg_config` reports its BUILD machine's flags:

        -isysroot /Applications/Xcode_16.4.app/.../MacOSX15.5.sdk
        -I/opt/homebrew/opt/icu4c/include

    Neither path exists on a machine that is not that runner, and pgrx
    hands those flags to clang, so bindgen dies with "'inttypes.h' file
    not found". BOTH variables are needed and neither is redundant:
    BINDGEN_EXTRA_CLANG_ARGS fixes the bindings, and the cshim is
    compiled by cc-rs, which never reads a bindgen variable and takes the
    same stale `--cppflags`. A later -isysroot wins in clang, so
    prepending the real SDK is the whole fix.

    Nothing to correct on Linux: the linux pg_config records
    `-D_GNU_SOURCE -I/usr/include/libxml2` and no sysroot at all, and
    /usr/include/libxml2 is present on the runner (measured — libxml2-dev
    is installed transitively, though the toolset list does not name
    it). ICU's headers are not added here (#1774): they are per Postgres
    major, so each compile adds them for the one major it builds
    (`icu_env`).

    Returns:
        The two variables with the real SDK prepended; nothing on any
        other kernel.

    Raises:
        RefusedError: xcrun names no SDK, with the remedy.

    """
    if kernel() != "Darwin":
        return {}
    status, path = captured(["xcrun", "--show-sdk-path"], env)
    if status != 0:
        writer.finding("", NO_SDK)
        raise RefusedError
    path = path.rstrip("\n")
    return {name: f"-isysroot {path} {env.get(name, '')}" for name in (BINDGEN, CFLAGS)}


def listing(package: str, env: Mapping[str, str]) -> list[pgrx_postgres.Entry]:
    """Read `mise ls <package> --json`, the pins of one package.

    Returns:
        Its ACTIVE, installed entries, the rule pgrx_postgres.py states:
        `mise ls` reports everything installed on the machine, and a copy
        somebody installed by hand is not a pin.

    Raises:
        RefusedError: mise failed (its own words are above), or gave no
            JSON of entries, named.

    """
    status, text = captured(["mise", "ls", package, "--json"], env)
    if status != 0:
        raise RefusedError
    try:
        entries = pgrx_postgres.entries(decoded.load_json(text))
    except decoded.UndecodableError as bad:
        writer.finding("", f"`mise ls {package}` did not give JSON", [str(bad)])
        raise RefusedError from bad
    return [entry for entry in entries if entry.active and entry.installed]


def major_of(version: str) -> str:
    """Take a version's major, the text before its first dot.

    Returns:
        The major, as text.

    """
    return version.split(".", 1)[0]


def icu_of(major: str, env: Mapping[str, str]) -> str:
    """Name the ICU major the pinned Postgres of `major` was built against.

    Read out of that Postgres's own `pg_config --cppflags`, so the pin is
    checked against what the server was actually built with.

    Returns:
        The ICU major; nothing when that Postgres names no ICU, or when
        no Postgres of that major is pinned, which pgrx_postgres.py reds
        in its own words.

    Raises:
        RefusedError: the listing or the pg_config failed.

    """
    for entry in listing(POSTGRES, env):
        if major_of(entry.version) != major or not entry.install_path:
            continue
        root = Path(entry.install_path)
        for config in [
            root / "bin" / "pg_config",
            *sorted(root.glob("*/bin/pg_config")),
        ]:
            if not os.access(config, os.X_OK):
                continue
            status, flags = captured([str(config), "--cppflags"], env)
            if status != 0:
                raise RefusedError
            found = ICU_FLAG.search(flags)
            return found.group(1) if found else ""
    return ""


def icu_headers(icu: str, pg: str, env: Mapping[str, str]) -> Path | Missing:
    """Find the pinned ICU of one major, its headers checked.

    Returns:
        Its install path; or, when the remedy is a pin to add, the
        finding to write, its pin appended by `icu_findings`.

    Raises:
        RefusedError: the pin is not ICU's source archive, written.

    """
    entries = listing(ICU, env)
    pinned = " ".join(entry.version for entry in entries)
    matching = [entry for entry in entries if major_of(entry.version) == icu]
    if not matching or not matching[-1].install_path:
        if not pinned:
            return Missing(
                f"pg{pg} was built against ICU {icu},"
                " and mise.toml pins no ICU headers —",
                "the prebuilt Postgres ships none, and pgrx binds every Postgres"
                " header from 0.19.3",
            )
        return Missing(
            f"pg{pg} was built against ICU {icu};"
            f" mise.toml pins ICU {pinned} and no {icu}.x —",
            "the headers must be the major the shipped dylibs are,"
            " one pin per ICU major",
        )
    last = matching[-1]
    where = Path(last.install_path)
    common = where / "source" / "common" / "unicode" / "utypes.h"
    i18n = where / "source" / "i18n" / "unicode" / "ucol.h"
    if not common.is_file() or not i18n.is_file():
        writer.finding(
            "",
            f"ICU {last.version} at {where} carries no headers under"
            " source/common and source/i18n",
            [SOURCE_ARCHIVE],
        )
        raise RefusedError
    return where


def icu_pin(majors: Iterable[str], env: Mapping[str, str]) -> list[str]:
    """Write the pin, whole: what mise.toml pins already and the majors to add.

    One ICU major is the single-table form; more is the array form, one
    table per ICU major, which mise installs side by side.

    Returns:
        The detail lines.

    """
    entries = [entry.version for entry in listing(ICU, env) if entry.version]
    entries += [f"{major}.<minor>" for major in majors]
    lines = [PIN_HEAD]
    if len(entries) == 1:
        return [*lines, f'"{ICU}" = {{ version = "{entries[0]}", {KEYS} }}']
    tables = [f'  {{ version = "{version}", {KEYS} }},' for version in entries]
    return [*lines, f'"{ICU}" = [', *tables, "]"]


def icu_findings(
    missing: list[Missing], icus: list[str], env: Mapping[str, str]
) -> None:
    """Write the headers' findings, the pin as the last one's detail (#1934).

    The remedy belongs to the finding, so it is that call's detail, not
    a line of its own.
    """
    pin = icu_pin(icus, env)
    for one in missing[:-1]:
        writer.finding("", one.message, [one.detail])
    writer.finding("", missing[-1].message, [missing[-1].detail, *pin])


def icu_env(major: str, env: Mapping[str, str]) -> dict[str, str]:
    """Add one Postgres major's ICU headers, on macOS (#1774).

    THE SECOND THING THE BUILD MACHINE LEFT BEHIND, and it only started
    to matter at pgrx 0.19.3. The prebuilt macOS Postgres is configured
    --with-icu and records `-I/opt/homebrew/opt/icu4c@78/include`. It
    ships ICU's dylibs and none of its headers. Through 0.19.2 that was
    invisible: pgrx bound a chosen subset of Postgres's headers and none
    of them reached ICU. 0.19.3 binds ALL of them, `pg_locale.h` includes
    `unicode/ucol.h`, and a Mac without Homebrew's icu4c dies in bindgen
    with "'unicode/ucol.h' file not found" — measured on release-lab, at
    pg14 and pg18 alike. The Linux runner is unaffected: libicu-dev is in
    the image.

    So a pgrx repository pins the headers beside its Postgres, macOS
    only, and this adds them to the same two variables the SDK
    correction uses and for the same reason (bindgen reads one, cc-rs
    the other). Repository-side like the Postgres pin and by the same
    rule: the belt carries what the belt needs to run, repos carry what
    they build with — in the belt this would cost every repository 121M
    for headers one class of crate reads.

    WHICH ICU IS DERIVED, never declared (`icu_of`). ONE POSTGRES MAJOR
    AT A TIME: ICU renames its symbols per major, so no one header set
    serves Postgres builds that name two — and a repository that holds
    one Postgres major back across a release where upstream's ICU moved
    has exactly that. So each compile adds its own major's, and one pin
    per ICU major is a supported state.

    Returns:
        The two variables with the include path prepended; nothing for a
        Postgres that names no ICU, or on any kernel but Darwin.

    Raises:
        RefusedError: the headers are not pinned, with the pin to add.

    """
    if kernel() != "Darwin":
        return {}
    icu = icu_of(major, env)
    if not icu:
        return {}
    where = icu_headers(icu, major, env)
    if isinstance(where, Missing):
        icu_findings([where], [icu], env)
        raise RefusedError
    include = f"-I{where}/source/common -I{where}/source/i18n"
    return {name: f"{include} {env.get(name, '')}" for name in (BINDGEN, CFLAGS)}


def icu_check(majors: str, env: Mapping[str, str]) -> None:
    """Check every major's ICU headers before anything compiles.

    One red, naming each ICU major that has no headers pinned and the
    pin to add, rather than a red per major found one compile at a time.
    `icu_env` still refuses on its own, so this is a shortcut, never the
    only guard.

    Raises:
        RefusedError: a major's headers are missing, all of them named.

    """
    if kernel() != "Darwin":
        return
    seen: list[str] = []
    missing: list[Missing] = []
    icus: list[str] = []
    failed = False
    for major in majors.replace(",", " ").split():
        icu = icu_of(major, env)
        if not icu or icu in seen:
            continue
        seen.append(icu)
        try:
            where = icu_headers(icu, major, env)
        except RefusedError:
            failed = True
            continue
        if isinstance(where, Missing):
            missing.append(where)
            icus.append(icu)
            failed = True
    if missing:
        icu_findings(missing, icus, env)
    if failed:
        raise RefusedError


def check(majors: str, env: Mapping[str, str]) -> dict[str, str]:
    """Do what a task does on a Mac before it compiles anything.

    The SDK correction, which holds for every major, and the ICU check
    over every major the task will build. Neither does anything on any
    other kernel.

    Returns:
        The SDK correction, for the compiles after it.

    """
    corrected = sdk(env)
    icu_check(majors, env)
    return corrected


def clang(env: Mapping[str, str]) -> dict[str, str]:
    """Name the clang driver; pgrx searches nothing (#2022).

    Given no absolute driver, pgrx 0.20's build script searches PATH for
    `clang-<major>`, and every PATH directory it passes before the hit is
    handed to cargo as `rerun-if-changed`. Cargo judges a directory by
    the newest mtime under it, and on a runner ~/.local/share/mise/bin is
    ahead of /usr/bin and rewritten in every job, so a build restored
    from the cache was always stale: measured on edtf, `pgrx-pg-sys`
    compiled twice per pgrx leg on an exact cache hit, about 4m30s. An
    absolute CLANG_PATH returns before any PATH lookup, so no PATH
    directory is watched.

    The driver is gate_cache_key.py's, the one rule (the cache key names
    the driver pgrx runs), named by its real path. Its libclang, when
    `<driver's directory>/../lib` holds one, is LIBCLANG_PATH: the
    library pgrx loads and the driver it runs are then one LLVM install,
    so their majors cannot differ. Both values are the same on every run
    of one machine, so after the first build they never change a
    fingerprint.

    Returns:
        CLANG_PATH, and LIBCLANG_PATH where found; nothing when the
        caller set CLANG_PATH, and a caller's LIBCLANG_PATH is kept.

    Raises:
        RefusedError: no driver, with the remedy.

    """
    if env.get("CLANG_PATH"):
        return {}
    driver = gate_cache_key.clang_driver(dict(env))
    if not driver:
        writer.finding("", NO_CLANG)
        raise RefusedError
    real = os.path.realpath(driver)
    named = {"CLANG_PATH": real}
    if env.get("LIBCLANG_PATH"):
        return named
    lib = Path(real).parent.parent / "lib"
    if any(any(lib.glob(pattern)) for pattern in LIBCLANG):
        named["LIBCLANG_PATH"] = str(lib)
    return named


def cargo_target(env: Mapping[str, str]) -> str:
    """Name the absolute cargo target directory of the command about to run.

    Returns:
        CARGO_TARGET_DIR when set, as cargo reads it, relative to here;
        else cargo's own answer, which also follows build.target-dir.

    Raises:
        RefusedError: cargo failed, or named no target directory.

    """
    target = env.get("CARGO_TARGET_DIR", "")
    if not target:
        status, text = captured(
            ["cargo", "metadata", "--no-deps", "--format-version", "1"], env
        )
        if status != 0:
            raise RefusedError
        try:
            document = decoded.load_json(text)
        except decoded.UndecodableError as bad:
            writer.finding("", "cargo metadata did not give JSON", [str(bad)])
            raise RefusedError from bad
        value = (
            document.get("target_directory") if decoded.is_object(document) else None
        )
        if not isinstance(value, str) or not value:
            writer.finding("", "cargo metadata reported no target_directory")
            raise RefusedError
        target = value
    return target if target.startswith("/") else f"{Path.cwd()}/{target}"


def publish(made: Path, name: Path) -> bool:
    """Rename a made directory onto its name.

    rename(2) of a directory creates the name or fails when a non-empty
    directory holds it, atomically, so the loser of a race for a clone
    removes its own and uses the winner's. Not a symbolic link:
    pg_config resolves links, so behind one pgrx saw the random
    `<name>.<random>` path, a new one on every runner, and rebuilt
    (#1940).

    Returns:
        True when it took the name.

    """
    try:
        made.rename(name)
    except OSError:
        return False
    return True


def remove(path: Path) -> None:
    """Remove a file or a directory tree, as `rm -rf` does."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def make_home(home: Path) -> None:
    """Make PGRX_HOME once, empty, with a fixed old mtime.

    Made as `<home>.<random>`, dated, and published, so no task ever sees
    it with a new mtime. Two tasks racing both publish (rename(2)
    replaces an EMPTY directory), and either one is the same empty, dated
    directory.

    Raises:
        RefusedError: no directory holds the name after.

    """
    if home.is_dir():
        return
    home.parent.mkdir(parents=True, exist_ok=True)
    made = Path(tempfile.mkdtemp(prefix=f"{home.name}.", dir=home.parent))
    os.utime(made, (OLD, OLD))
    if not publish(made, home):
        remove(made)
    if not home.is_dir():
        raise RefusedError


def make_clone(source: str, holder: Path) -> Path:
    """Clone the pinned install under `holder`, MADE ONCE, THEN REUSED.

    Cloned beside its final name as `<name>.<random>` and published by
    renaming it onto the name, so its real path is the same on every
    machine and every run. `cp -c` is an APFS clone on Darwin (0.67 s
    for pg16's 261 MB, measured on #1940); Linux has no clone on ext4,
    and `--reflink=auto` copies there, about a second. `-p` keeps the
    install's mtimes: pgrx watches the include directories, and a clone
    made fresh on a runner must not read as newer than the cached build.

    The install directory's name carries the full version and target
    triple, so a Postgres pin that moves makes a new clone, and the
    publish removes the clones of other versions of this major: what
    else is under `holder`. A `<name>.<random>` that is not published
    yet is another task's clone in progress, and is left.

    Returns:
        The clone.

    Raises:
        RefusedError: the copy failed, or the clone holds no pg_config.

    """
    dest = holder / source.rsplit("/", 1)[-1]
    if not os.access(dest / "bin" / "pg_config", os.X_OK):
        holder.mkdir(parents=True, exist_ok=True)
        made = Path(tempfile.mkdtemp(prefix=f"{dest.name}.", dir=holder))
        if kernel() == "Darwin":
            argv = ["cp", "-cRp", f"{source}/.", str(made)]
        else:
            argv = ["cp", "-Rp", "--reflink=auto", f"{source}/.", str(made)]
        if subprocess.run(argv, check=False).returncode != 0:
            remove(made)
            writer.finding(
                "", f"could not clone the pinned Postgres {source} to {made}"
            )
            raise RefusedError
        if publish(made, dest):
            for entry in sorted(holder.iterdir()):
                kept = entry == dest or entry.name.startswith(f"{dest.name}.")
                if not kept and not entry.name.startswith("."):
                    remove(entry)
        else:
            remove(made)
    if not os.access(dest / "bin" / "pg_config", os.X_OK):
        writer.finding(
            "",
            f"{dest} holds no bin/pg_config"
            " — remove it, and the next task clones it again",
        )
        raise RefusedError
    return dest


def postgres(major: str, env: Mapping[str, str]) -> dict[str, str]:
    """Give one compile its own Postgres of `major` (#1940).

    NO PGRX TASK WRITES OR READS STATE ANOTHER TASK CAN SEE. pgrx finds
    its Postgres in ${PGRX_HOME}/config.toml, which `cargo pgrx init`
    writes, and installs the extension it tests into that Postgres. Both
    were one per machine: every init rewrote the file while other tasks'
    builds digested it ("config.toml changed after inspection", pgrx
    0.20), and two worktrees testing one extension overwrote each
    other's library in the one install. The belt never runs `cargo pgrx
    init`. Instead:

    - PGRX_PG_CONFIG_PATH names this major's pg_config. pgrx-pg-config
      takes it in place of the file, and `cargo pgrx test`, `cargo pgrx
      schema`, the build script and pgrx-tests all read it.
    - PGRX_HOME is an empty directory nothing writes: bindgen tracks
      config.toml only when it is a file, and none ever exists there.
      The value is the same on every call, so it never changes a build's
      fingerprint, and pgrx 0.20 watches the directory itself, so it is
      made once with a fixed, old mtime (`make_home`): made fresh on a
      runner whose `target` came from the cache, a new mtime rebuilt
      pgrx-pg-sys and everything above it on every run (measured on
      #1940: 1m36s against 3.1s).
    - The pg_config is a CLONE of the pinned install, one per cargo
      target directory (`make_clone`). Tasks that share a target
      directory share a clone, so they give pgrx one PGRX_PG_CONFIG_PATH
      and never rebuild each other; tasks that install (test:pgrx,
      coverage, mutants) build in target directories of their own, so
      each installs into its own clone.

    The pinned install is pgrx_postgres.py's answer for the major, the
    same check that reds a declared major with no pin.

    Returns:
        PGRX_PG_CONFIG_PATH and PGRX_HOME.

    Raises:
        RefusedError: no pin, no clone, or a file system error, named.

    """
    status, text = captured(["mise", "ls", POSTGRES, "--json"], env)
    if status != 0:
        raise RefusedError
    records = pgrx_postgres.resolved(major, text)
    if records is None:
        raise RefusedError
    source = records[0].split("\t", 2)[2].removesuffix("/bin/pg_config")
    target = cargo_target(env)
    key = hashlib.sha256(target.encode()).hexdigest()[:16]
    base = env.get("XDG_CACHE_HOME") or f"{env.get('HOME', '')}/.cache"
    cache = Path(base) / "org-belt"
    try:
        make_home(cache / "pgrx-home")
        clone = make_clone(source, cache / "pgrx-postgres" / key / f"pg{major}")
    except OSError as err:
        writer.finding("", f"pg{major}: {err}")
        raise RefusedError from err
    return {
        "PGRX_PG_CONFIG_PATH": f"{clone}/bin/pg_config",
        "PGRX_HOME": str(cache / "pgrx-home"),
    }


def major_env(major: str, env: Mapping[str, str]) -> dict[str, str]:
    """Take what one compile at one Postgres major runs with.

    The clang driver (#2022), that major's ICU headers (#1774), then its
    Postgres (#1940), the last after the target directory its clone is
    chosen by.

    Returns:
        Each variable that differs from `env`.

    """
    out: dict[str, str] = {}
    out |= clang({**env, **out})
    out |= icu_env(major, {**env, **out})
    out |= postgres(major, {**env, **out})
    return out


def compile_env(major: str, env: Mapping[str, str]) -> dict[str, str]:
    """Take what one compile at `major` runs with, the SDK correction first.

    What `env <major>` exports, for a caller that runs the compile
    itself.

    Returns:
        Each variable that differs from `env`; nothing for no major.

    """
    if not major:
        return {}
    out = sdk(env)
    out |= major_env(major, {**env, **out})
    return out


@dataclass(frozen=True)
class Package:
    """A package of `cargo metadata`, as far as its default major goes."""

    name: str
    # The features its `default` feature names.
    default: tuple[str, ...]


def read_package(item: object, where: str) -> Package:
    """Decode one entry of `cargo metadata`'s `packages`.

    Returns:
        The package; no `features`, or no `default` in them, is none.

    """
    package = decoded.as_object(item, where)
    features = package.get("features")
    table = decoded.as_object(features, f"{where}.features") if features else {}
    default = table.get("default")
    named = decoded.as_array(default, f"{where}.features.default") if default else []
    return Package(
        name=decoded.as_str(package.get("name"), f"{where}.name"),
        default=tuple(
            decoded.as_str(feature, f"{where}.features.default[{index}]")
            for index, feature in enumerate(named)
        ),
    )


def read_metadata(value: object) -> tuple[Package, ...]:
    """Decode `cargo metadata --format-version 1` for the packages' defaults.

    A field of another shape is refused by name, through `decoded`'s
    readers.

    Returns:
        Every package, in cargo's order; none when `packages` is absent.

    """
    packages = decoded.as_object(value, "the metadata").get("packages", [])
    return tuple(
        read_package(item, f"packages[{index}]")
        for index, item in enumerate(decoded.as_array(packages, "packages"))
    )


def default_major(packages: Sequence[Package], name: str) -> str:
    """Name the one Postgres major a crate's `default` feature selects.

    Returns:
        The `pgNN` feature, or "" when the default names none or several.

    """
    for package in packages:
        if package.name != name:
            continue
        majors = [f for f in package.default if FEATURE.match(f)]
        return majors[0] if len(majors) == 1 else ""
    return ""


def provision(env: Mapping[str, str]) -> str:
    """Name the major a workspace-wide build compiles the extensions at.

    For a caller that compiles the WHOLE workspace rather than naming
    the extension (#917): the mutation and semver audits. A
    workspace-wide cargo run reaches a pgrx crate exactly as `cargo pgrx
    test` does, and `cargo llvm-cov --workspace` was the first such path,
    with no Postgres: measured on release-lab, it died in pgrx-bindgen
    on "'inttypes.h' file not found" on macOS, and on a cold runner
    nothing had a pg_config for it at all.

    Such a run builds each extension at its DEFAULT major, the one `pgNN`
    its `default` feature names, derived as `default_major` does. So this
    checks the SDK and every declared major's pin, and names that major for
    the caller to run its workspace command at (`env`). Two extensions
    defaulting to different majors are red: cargo unifies their features in
    one build, and pgrx compiles one major. The extension is DERIVED here as
    everywhere else, so a repository declares nothing.

    Returns:
        The default major's digits; nothing for a workspace with no
        extension, whose workspace command runs as it is.

    Raises:
        RefusedError: cargo, the metadata, the defaults, the SDK or a
            pin, named.

    """
    status, text = captured(
        ["cargo", "metadata", "--no-deps", "--format-version", "1", "--locked"], env
    )
    if status != 0:
        raise RefusedError
    try:
        document = decoded.load_json(text)
        packages = read_metadata(document)
    except decoded.UndecodableError as bad:
        writer.finding("", f"cargo metadata: {bad}")
        raise RefusedError from bad
    meta = gate_surface.metadata(decoded.as_object(document, "the metadata"))
    majors: list[int] = []
    defaults: list[str] = []
    for package in gate_surface.members(meta):
        declared = gate_surface.majors(package)
        if not declared:
            continue
        majors += declared
        default = default_major(packages, package.name).removeprefix("pg")
        if default and default not in defaults:
            defaults.append(default)
    if not majors:
        return ""
    if len(defaults) > 1:
        writer.finding(
            "",
            "the workspace's extensions default to different majors:"
            f" {', '.join(defaults)}",
            [UNIFIED],
        )
        raise RefusedError
    sdk(env)
    status, text = captured(["mise", "ls", POSTGRES, "--json"], env)
    if status != 0 or pgrx_postgres.resolved(",".join(map(str, majors)), text) is None:
        raise RefusedError
    return defaults[0] if defaults else ""


class Args(argparse.Namespace):
    """The parsed command line, typed."""

    command: str
    majors: str
    major: str


def main(argv: list[str]) -> int:
    """Run one of the shell callers' three steps.

    Returns:
        0, or 1 when the step refused (its findings are written).

    """
    parser = argparse.ArgumentParser(
        prog="belt pgrx-env", description="the pgrx build's provisioning"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check").add_argument("majors")
    sub.add_parser("provision")
    sub.add_parser("env").add_argument("major")
    args = parser.parse_args(argv, namespace=Args())
    try:
        step(args, dict(os.environ))
    except RefusedError:
        return 1
    return 0


def step(args: Args, env: Mapping[str, str]) -> None:
    """Run the step `args` names, printing what its caller reads."""
    if args.command == "check":
        check(args.majors, env)
    elif args.command == "provision":
        print(provision(env))
    else:
        for name, value in compile_env(args.major, env).items():
            print(f"export {name}={shlex.quote(value)}")
