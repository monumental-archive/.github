r"""Name the gate's caches: the tool cache, and what the others are made from.

The gate's tool cache used to be restored and saved by mise-action itself
(`cache: true`). That action restores by EXACT key only — its
`restoreMiseCache` calls `cache.restoreCache([cachePath], primaryKey)` with
no restore keys — so a pull request could not fall back to the default
branch's last cache, and a canon or tool bump installed everything from
nothing on every ref. #1406 moves the restore and the save out of the
action into `actions/cache/restore` and a default-branch-only
`actions/cache/save`, around an install with `cache: false`.

THE KEY IS THE ACTION'S TEMPLATE, DIGESTED HERE (#3158). It has the
parts of the action's default template as v5.2.7 renders it with the
inputs the gate gives it (no `plugins`, no `bootstrap`, no `cache_key`
override), and then what the action's own key never reached:

    {prefix}-{target}-{image}-{version}[-{MISE_ENV}]-p{period}-{config}

`target` is `getTarget()` (`linux-x64`), `image` the runner's `ImageOS`
(`self-hosted` when unset), `version` that of the mise on the machine,
`period` whole 30-day periods since the epoch (`cache_max_age_days`
at its default), and `config` the sha256 over every tracked mise config
of the repository (mise_config.MISE_CONFIGS), each as
`<path>\0<sha256>\n`, paths sorted. No workflow hands the key a digest:
every job that names a cache runs this one command.

The version and the path are mise's own words, `.version` and
`.dirs.data` of one `mise doctor -J` (#3303, #3487): the canon action has
put mise on PATH before any cache is named, and mise answers alike on
every platform. That mise is the one every install step pins, which
`lint:installer-pinned` holds to one version. It is asked under
MISE_OFFLINE, since `doctor` otherwise asks mise.jdx.dev for a newer
release, and the gate is deterministic. GitHub
includes the path list in a cache's version, so it is the absolute path
and never `~/.local/share/mise`.

THE BELT'S TOOLS ARE IN THE CONFIGS' DIGEST (#1414, #3459). mise locks an
included tool in the including repository's `mise.lock`, so the lock the
digest covers changes when a belt tool, its version, its checksums or
its install options do. The canon commit a `mise.toml` includes the belt
at is left out of the digest: it moves with every canon release, most of
which move no tool, and would make each one a cold install of an
unchanged toolset. In the canon the included file is the tree's own and
is digested as a config. The one tool option a lock does not record,
`bin_path`, is resolved by mise at run time and changes nothing
installed.

A ROW NAMES ITS OWN CACHE (#3460). A row installs by running its task, and
`name` carries the row: no two rows of a run save one key, and none restores
another's tools as its own. A mutation tool the belt pins `lazy` is in the
cache of the row that first starts it.

IT KEEPS WHAT A COMPILER BUILDS, AND NO DOWNLOAD (#3460). `paths` names the
directories of mise's `cargo:` and `go:` tools (BUILT) and nothing else. A
tool mise fetches as an archive installs in the time its restore takes, and
the Rust toolchains, downloads too, were most of an entry of 1.5 GB. The
patterns are the children of mise's `installs`, since actions/cache hands a
directory it is given to tar whole. mise reads a restored tool by the
`.mise.backend.toml` in its own directory. `belt gate-cache-key built` says
whether a job built one: with none, nothing is saved.

MISE'S COPY OF THE CANON IS NAMED ELSEWHERE, AND CHECKED HERE (#3594). A
repository's mise configs include the belt from the canon, and what mise
fetched of it is an entry of its own, restored before any mise starts and so
before this command can run: `.github/actions/mise-includes` names it, and has
its account. `belt gate-cache-key includes` holds the directories named there
once the gate has run, on every run and not only on one that saves the entry
(#3820, #3859). It reads them from DIRECTORIES, one a line. One that is not in
the directory `mise cache path` prints is red. Where a tracked mise config
takes anything from the canon by address, one that is not there is red too:
an entry saved without it is matched exactly from then on, and every job
would go on fetching. The canon includes itself by path, so mise fetches
none of it, no directory is looked for, and nothing is saved.

The fallback prefix stops before the mise version: a mise bump restores
the previous tools and the action installs the one binary that changed.
`name` is the hand-moved part of the key (#1165) and stays the
invalidation lever: a different name shares no prefix.

THE CARGO CACHES NAME THEIR COMPILER (#1864). The gate's cargo caches
hold `target`, whose meaning depends on the compiler that built it, and
were keyed on Cargo.lock alone. A toolchain bump that left Cargo.lock
unchanged restored the old compiler's objects, cargo built the new ones
beside them, and llvm-cov read both: edtf's Rust 1.100 bump measured
70.1% over a target 1.97.1 had filled, 99.3% over a clean one. So
`cargo` prints the sha256 of the full `rustc -vV` output of the `rustc`
the job's PATH resolves after its install step (mise-action exports the
mise environment, so that is the toolchain the tasks build with). The
release, commit hash, LLVM version and host are all in it. The workflow
places the digest in the key (before `inputs`, below) and in the
fallback prefix alike: a toolchain change misses, and a fallback only
ever restores an entry the same compiler filled. No `rustc` is red,
never an empty digest: the step runs only where a cargo cache does.

EVERY COVERAGE DIRECTORY NAMES ITS COMPILER (#1877). `directory_digest`
is the first 16 hex characters of the same digest, and every coverage
CARGO_TARGET_DIR ends in it. It is no longer the correctness guard:
`cargo llvm-cov report` reads every workspace executable in the
directory, and each measurement cleans the workspace's own first
(`cargo llvm-cov clean --workspace`, #2061), whatever left them, a
compiler or a version bump. The digest keeps the nightly
`rust-branches` leg, whose one-shot command cleans its own directory,
away from the stable leg's executables, and keeps each compiler's
dependencies warm.

THE CARGO KEY NAMES EVERY DECLARED INPUT, ONCE (#2045). An entry is
saved only by a default-branch run that missed its key, so an input the
key does not name leaves a stale entry hitting for ever: edtf added pg19,
its lint tasks built `--features pg19`, and the lint leg compiled
pgrx-pg-sys cold on every run under an exact hit, because Cargo.lock and
the compiler had not moved. #1414 and #1864 each added one input by hand;
this names them all. So `cargo` writes
`inputs` beside `digest`: the sha256 over, in order, the runner image
and the toolchain the build takes from it (below), and the content of
every tracked file the cargo manifests, lockfiles, toolchain files and
mise configs (mise_config.MISE_CONFIGS) match, each as
`<path>\0<sha256>\n`, paths sorted. A `mise.toml` is digested whole
here: the canon commit it includes the belt at names the flags and
variables that reach cargo. Tracked only (`tracked()`, #1986): an
untracked Cargo.toml builds nothing in CI. The workflow puts `inputs`
after `digest` in the key and leaves the fallback prefix at `digest`, so
a pull request still falls back to any entry the same compiler filled.

AN ENTRY THAT HOLDS THE OWN CRATES' BUILD NAMES THEIR SOURCES (#3934). A test
row keeps the workspace's own crates with cargo's incremental data (#3477),
and no input moves when only their code does, so its entry went on hitting
while every run built the difference again. So `cargo` writes `content` too,
and a key ends in it. Without `--own-crates` it is `inputs`, for an entry that
gains nothing from the sources. With it, it is `<inputs>_<sources>`: `sources`
is the sha256 over every tracked file under the directory of each member cargo
names, spelled as the inputs' files are. A push to the default branch that
moves the sources alone starts from the last entry of the same inputs, by the
prefix that ends at the `_`, and saves its own. One that moves the inputs finds
none there and builds from nothing, so no entry carries a dependency another
lock chose.

THE GO CACHES ARE NAMED THE SAME WAY (#3934). `go` writes `inputs`, the sha256
over the tracked `go.sum` files, and `content`, `<inputs>_<sources>`, which
every Go key ends in. `sources` is over the files Go itself names: each tracked
module's `go.mod`, and every file `go list` puts in a list of a package of it,
a test's, an embedded one and one another platform builds among them. Go is
asked with its proxy off, and needs no module downloaded to say it.

THE KEY NAMES THE TOOLCHAIN, NOT THE IMAGE'S BUILD NUMBER (#2066). The
image is in the key because a build reads from it: cargo does not
fingerprint `cc`, and pgrx watches the `clang` binary and the system
headers by modification time only. But GitHub serves `ubuntu-26.04` from
two fleets whose `ImageVersion` differs while that toolchain is the same,
so naming the build number stored every entry twice and built it cold
once per fleet. So the first line is `ImageOS` (`self-hosted` when unset)
and the toolchain the build takes from the image (`cc`, `c++`, `clang`,
the C library), each `<name>\0<identity>\n`: a compiler's real path and
the whole of its `--version` (`$CC`, `$CXX` and `$CLANG_PATH` when set;
`clang` by the rule belt/pgrx_env.py names it by, `xcrun --find clang`
on Darwin, so the key names the driver pgrx runs, whose own LLVM
install holds the `libclang` it loads), and the first line of `ldd --version`, which
carries the distribution's package revision. A compiler or `ldd` not
found, or an `ldd` that fails (Darwin, musl), is `absent`: a runner
without it builds nothing that needs it. A compiler found that cannot
report its version is red, as `rustc` is (#1864). `ImageVersion` is read
nowhere.

THE KEPT `mutants/` NAMES ITS MUTMUT BY THE LOCK (#3310). The directory the
Python mutation jobs start from is trusted by mutmut where its own version
made it, and two commits of mutmut call themselves one version. So `mutmut`
prints the sha256 of the belt's `mise/pytest/uv.lock`, which holds mutmut
by its commit and pytest and its plugins by their hashes. The workflow puts
it in the key and in the fallback prefix alike, and the commit after it.

A KEY'S LAST PART IS WHAT MOVES WHEN ITS CONTENTS ARE REPLACED (#3908). It is
the digest of the entry's inputs, with that of the sources after a `_` where
it holds their build (#3934), or the commit, and everything before the
last `-` names the thing kept: the row, the platform, the compiler, the mise
version. On each push to the default branch belt/gate_cache_prune.py takes two
entries whose keys differ in the last part alone for one thing at two
contents, and keeps one: the one just saved, right after each save (#3951), and
at the push's end the one read last. So a new key, in any
workflow, ends in that part, whole and with no `-` in it. One that ended in a
row or a platform would have its rows delete each other's entries, and one
that named its commit or its run before its end would never be pruned. The
keys of another party that do are named in that module, family by family.
"""

import argparse
import hashlib
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    decoded,
    findings,
    identity,
    inputs,
    mise_config,
    offline,
    pinned,
    pytest_env,
    selections,
    tracked,
    workflow_command,
)
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

NAME = "gate-cache-key"
# The backends whose tools a compiler builds at install (#3460). mise names
# a tool's directory for its backend; the Go toolchain's own is `go`.
BUILT = ("cargo", "go")

# mise-action's `cachePeriod`: whole periods of `cache_max_age_days`
# (default 30) since the Unix epoch.
PERIOD_SECONDS = 30 * 24 * 60 * 60

# Node's `process.arch` for the machines a runner reports.
ARCH = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}


def target(system: str, machine: str) -> str:
    """Render mise-action's `getTarget()` for a runner.

    Returns:
        `<os>-<arch>`, as the action names it.

    Raises:
        findings.RefusedError: a platform the gate does not run on.

    """
    oses = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}
    arch = ARCH.get(machine.lower())
    if system not in oses or arch is None:
        raise findings.RefusedError(
            f"no mise-action target for {system}/{machine}",
        )
    return f"{oses[system]}-{arch}"


# The question whose answer names mise's version and its directories, and
# mise's own switch for making no request.
DOCTOR = ("mise", "doctor", "-J")
OFFLINE = {"MISE_OFFLINE": "1"}

# The release that opens mise's word for its version, before its platform
# and its date: `2026.12.16 linux-x64 (2026-12-23)`.
RELEASED = re.compile(r"\d{4}\.\d+\.\d+(?= )")


class Mise(NamedTuple):
    """The mise on the machine, as it reports itself."""

    version: str
    # Its data directory, the one the cache holds (#3303).
    data: Path


def answered(source: bytes) -> Mise:
    """Read what `mise doctor -J` answered.

    Returns:
        The version and the data directory, as mise spells them.

    Raises:
        decoded.UndecodableError: the answer does not hold both.

    """
    answer = decoded.as_object(decoded.load_json(source), "the answer")
    dirs = decoded.as_object(answer.get("dirs"), "dirs")
    data = decoded.as_path(dirs.get("data"), "dirs.data")
    named = decoded.as_str(answer.get("version"), "version")
    released = RELEASED.match(named)
    if released is None:
        raise decoded.UndecodableError(f"version names no release: {named!r}")
    return Mise(released.group(), data)


def reported() -> Mise:
    """Ask mise for its version and its data directory, offline (#3487).

    The answer is judged and never the exit status: `mise doctor` exits 1
    where a pinned tool is not installed, as on every cold run.

    Returns:
        What it answered.

    Raises:
        findings.RefusedError: mise cannot be started, or did not say.

    """
    asked = f"`{' '.join(DOCTOR)}`"
    try:
        done = subprocess.run(
            DOCTOR, capture_output=True, env={**os.environ, **OFFLINE}
        )
    except OSError as err:
        raise findings.RefusedError(f"{asked} could not run: {err}") from err
    try:
        return answered(done.stdout)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"{asked} did not name mise's version and data directory: {err}",
            decoded.lines(decoded.shown_text(done.stderr)),
        ) from err


# The question whose answer is mise's cache directory.
CACHE_PATH = ("mise", "cache", "path")


def cache_directory() -> Path:
    """Ask mise where it keeps its cache (#3594).

    Returns:
        The directory, whether or not it is there yet.

    Raises:
        findings.RefusedError: mise cannot be started, or did not say.

    """
    command = " ".join(CACHE_PATH)
    try:
        done = subprocess.run(CACHE_PATH, capture_output=True)
    except OSError as err:
        raise findings.RefusedError(f"`{command}` could not run: {err}") from err
    if done.returncode != 0:
        raise findings.RefusedError(
            f"`{command}` exited {done.returncode}",
            decoded.lines(decoded.shown_text(done.stderr)),
        )
    said = printed(command, done.stdout).strip()
    if not said:
        raise findings.RefusedError(f"`{command}` printed no directory")
    return decoded.as_path(said, f"what `{command}` printed")


def image(env: Mapping[str, str]) -> str:
    """Name the runner's image as the action does.

    Returns:
        ImageOS, else `self-hosted`.

    """
    return env.get("ImageOS") or "self-hosted"


class Facts(NamedTuple):
    """What the key is built from, besides the runner's environment."""

    version: str
    plat: str
    now: float
    # The digest of the repository's mise configs and locks.
    config: str
    # mise's data directory, which the cache is of.
    data: Path


def names(name: str, env: Mapping[str, str], facts: Facts) -> dict[str, str]:
    """Compose the cache's key, fallback prefix and paths.

    Returns:
        `key`, `prefix` and `paths`, as the workflow reads them.

    """
    prefix = f"{name}-{facts.plat}-{image(env)}-"
    mise_env = env.get("MISE_ENV", "").replace(",", "-")
    period = int(facts.now) // PERIOD_SECONDS
    menv = f"-{mise_env}" if mise_env else ""
    versioned = f"{prefix}{facts.version}{menv}-p{period}"
    return {
        "key": f"{versioned}-{facts.config}",
        "prefix": prefix,
        "paths": "\n".join(built_paths(facts.data)),
    }


def built_paths(data: Path) -> list[str]:
    """Spell where mise keeps the tools a compiler built (#3460).

    Returns:
        One pattern for each backend, as actions/cache reads a path.

    """
    return [f"{data}/installs/{backend}-*" for backend in BUILT]


def built(data: Path) -> bool:
    """Say whether an entry would hold a tool.

    Returns:
        True where the data directory has one that was built.

    """
    installs = data / "installs"
    return any(any(installs.glob(f"{backend}-*")) for backend in BUILT)


def printed(command: str, output: bytes) -> str:
    """Read what a command printed, as text.

    Returns:
        The text.

    Raises:
        findings.RefusedError: it is not UTF-8, naming the command.

    """
    try:
        return decoded.load_text(output)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"`{command}` printed text that is {err}") from err


RELEASE = re.compile(r"^release: \S+$", re.MULTILINE)


def rustc_digest(verbose: str) -> str:
    """Digest a compiler's `rustc -vV` output, whole (#1864).

    Returns:
        Its sha256, in hex.

    Raises:
        findings.RefusedError: the text has no `release:` line, so it does not name
            a compiler and a key built from it would name nothing.

    """
    if not RELEASE.search(verbose):
        raise findings.RefusedError(
            f"`rustc -vV` printed no release line: {verbose.strip()!r}",
        )
    return hashlib.sha256(verbose.encode()).hexdigest()


# How much of the digest a directory name carries (#1877): 64 bits, so
# two compilers colliding is not a case anyone meets.
DIGEST_HEX = 16


def directory_digest(verbose: str) -> str:
    """Shorten a compiler's digest for a directory name (#1877).

    Returns:
        The first DIGEST_HEX hex characters of `rustc_digest(verbose)`.

    """
    return rustc_digest(verbose)[:DIGEST_HEX]


def rustc_verbose(env: Mapping[str, str] | None = None) -> str:
    """Ask the repository's own `rustc` for its full version.

    `env` is the one rustc runs under (a RUSTUP_TOOLCHAIN naming the
    toolchain asked of a rustup proxy); None, this process's.

    Returns:
        What `rustc -vV` printed.

    Raises:
        findings.RefusedError: one that cannot be started, or one that
            fails — a rustup proxy whose toolchain is not installed, say.
            One the repository does not pin is belt/pinned.py's.

    """
    asked = [pinned.toolchain("rustc"), "-vV"]
    try:
        done = subprocess.run(asked, capture_output=True, env=env)
    except OSError as err:
        raise findings.RefusedError(str(err)) from err
    if done.returncode != 0:
        raise findings.RefusedError(
            f"rustc -vV exited {done.returncode}:"
            f" {decoded.shown_text(done.stderr).strip()}",
        )
    return printed("rustc -vV", done.stdout)


# The cargo inputs a tracked file can carry (#2045): the manifests and
# lockfiles at the root and below it (belt/selections.py's patterns,
# #2295, vendored ones kept: a vendored crate is a cargo input), cargo's
# own config, the toolchain files. git's pathspec `*` crosses `/`, so a
# nested member is named.
CARGO_FILES = (
    *selections.SELECTIONS["cargo-locks"],
    *selections.SELECTIONS["cargo-manifests"],
    ".cargo/config.toml",
    "rust-toolchain",
    "rust-toolchain.toml",
)


# The canon commit a config takes the belt at, which names no tool.
BELT_REF = re.compile(rb"(\.git//mise/[^?\"]*\?ref=)[0-9a-f]{40}")


def contents(
    root: Path, *pathspecs: str, without: re.Pattern[bytes] | None = None
) -> bytes:
    r"""Spell the tracked files the pathspecs match, for a digest.

    `without` is what is left out of each: every match but its first group.

    Returns:
        Each file as `<path>\0<sha256>\n`, paths sorted.

    """
    return spelt(root, tracked.tracked(*pathspecs, root=root), without)


def spelt(
    root: Path, paths: Iterable[str], without: re.Pattern[bytes] | None = None
) -> bytes:
    r"""Spell files of the tree for a digest, as `contents` does.

    Returns:
        Each file as `<path>\0<sha256>\n`, paths sorted, each once.

    """
    lines = b""
    for path in sorted(set(paths)):
        text = (root / path).read_bytes()
        if without is not None:
            text = without.sub(rb"\1", text)
        digest = hashlib.sha256(text).hexdigest().encode()
        lines += os.fsencode(path) + b"\0" + digest + b"\n"
    return lines


def config_digest(root: Path) -> str:
    """Digest the repository's tracked mise configs (#3158).

    The canon commit one takes the belt at is left out (#1414).

    Returns:
        The sha256, in hex, over each one's path and content.

    """
    return hashlib.sha256(
        contents(root, *mise_config.MISE_CONFIGS, without=BELT_REF)
    ).hexdigest()


# What a toolchain entry is when the runner has none (#2066).
ABSENT = "absent"


def compiler_identity(command: str) -> str:
    r"""Name a compiler by its real path and its whole `--version` (#2066).

    Returns:
        `<real path>\n<--version stdout>`, or ABSENT when `command` is
        not found.

    Raises:
        findings.RefusedError: the compiler is found but cannot report its version:
            the key never names a compiler it could not identify.

    """
    found = shutil.which(command)
    if found is None:
        return ABSENT
    real = os.path.realpath(found)
    asked = f"{command} --version"
    done = subprocess.run([real, "--version"], capture_output=True)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{asked} exited {done.returncode}:"
            f" {decoded.shown_text(done.stderr).strip()}",
        )
    return f"{real}\n{printed(asked, done.stdout)}"


def clang_driver(env: Mapping[str, str]) -> str | None:
    """Find the clang driver pgrx runs: the rule belt/pgrx_env.py uses.

    Returns:
        `$CLANG_PATH` when set; else `xcrun --find clang` on Darwin and
        `clang` on PATH elsewhere; None when there is none.

    """
    if named := env.get("CLANG_PATH"):
        return named
    if platform.system() != "Darwin":
        return shutil.which("clang")
    if shutil.which("xcrun") is None:
        return None
    done = subprocess.run(["xcrun", "--find", "clang"], capture_output=True)
    if done.returncode != 0:
        return None
    return printed("xcrun --find clang", done.stdout).strip() or None


def libc_identity() -> str:
    """Name the C library by the first line of `ldd --version` (#2066).

    Returns:
        That line, or ABSENT when there is no `ldd` or it fails (Darwin,
        musl).

    """
    if shutil.which("ldd") is None:
        return ABSENT
    done = subprocess.run(["ldd", "--version"], capture_output=True)
    if done.returncode != 0:
        return ABSENT
    said = printed("ldd --version", done.stdout)
    return decoded.lines(said)[0] if said.strip() else ABSENT


def toolchain(env: Mapping[str, str]) -> str:
    r"""Name the toolchain a build takes from the image (#2066).

    Returns:
        `cc`, `c++`, `clang` and `libc`, each `<name>\0<identity>\n`.

    """
    clang = clang_driver(env)
    entries = (
        ("cc", compiler_identity(env.get("CC") or "cc")),
        ("c++", compiler_identity(env.get("CXX") or "c++")),
        ("clang", compiler_identity(clang) if clang else ABSENT),
        ("libc", libc_identity()),
    )
    return "".join(f"{name}\0{identity}\n" for name, identity in entries)


def cargo_inputs(root: Path, env: Mapping[str, str]) -> str:
    r"""Digest what decides a cargo cache's contents, besides the compiler.

    Returns:
        The sha256, in hex, over the runner image and its toolchain, and
        each tracked input file as `<path>\0<sha256>\n`, paths sorted. A
        compiler that cannot report its version is refused.

    """
    taken = f"{image(env)}\0{toolchain(env)}".encode()
    held = contents(root, *CARGO_FILES, *mise_config.MISE_CONFIGS)
    return hashlib.sha256(taken + held).hexdigest()


def member_directories(document: Mapping[str, object]) -> list[str]:
    """Name each workspace member's directory, from cargo's account of it.

    Returns:
        Each one relative to the workspace's root, in cargo's order. An
        account that does not say where one is, is `decoded`'s refusal.

    """
    root = decoded.as_path(document.get("workspace_root"), "workspace_root")
    packages = decoded.as_array(document.get("packages"), "packages")
    manifests = [
        decoded.as_path(
            decoded.as_object(package, "a package").get("manifest_path"),
            "a package's manifest_path",
        )
        for package in packages
    ]
    return [manifest.parent.relative_to(root).as_posix() for manifest in manifests]


def crate_sources(root: Path) -> str:
    r"""Digest the code of the workspace's own crates (#3934).

    Returns:
        The sha256, in hex, over each tracked file under a member's directory
        as `<path>\0<sha256>\n`, paths sorted. A cargo that cannot name the
        members is refused.

    """
    members = member_directories(cargo_workspace.workspace(cwd=root))
    return hashlib.sha256(contents(root, *members)).hexdigest()


# The question whose answer is every package of a module and its files, read
# from the module alone: `-find` looks up no import, and `-e` lists a package
# that would not build.
GO_LIST = ("list", "-find", "-e", "-json", "./...")


def go_packages(module: Path) -> list[object]:
    """Ask Go for the packages of the module in a directory, off the network.

    Returns:
        Each package, as Go's JSON has it.

    Raises:
        findings.RefusedError: Go could not list them, in its own words.

    """
    done = subprocess.run(
        [pinned.toolchain("go"), *GO_LIST],
        cwd=module,
        capture_output=True,
        env={**os.environ, **offline.GO},
    )
    asked = f"go {' '.join(GO_LIST)}"
    if done.returncode != 0:
        raise findings.RefusedError(
            f"`{asked}` exited {done.returncode} in {module}",
            decoded.lines(decoded.shown_text(done.stderr)),
        )
    # One object after another, each closed by a brace alone on its line,
    # which no text inside one can hold: JSON escapes a line break.
    listed = b"[" + done.stdout.replace(b"\n}\n{\n", b"\n},\n{\n") + b"]"
    return decoded.as_array(
        decoded.load_json(listed),
        "the packages",  # pragma: no mutate -- a text in brackets decodes to a list or is refused as no JSON, so the words are never said
    )


def package_files(package: object) -> list[Path]:
    """Name a package's files: those of every list Go keeps of them.

    Returns:
        Each one's path, as Go gives the package's directory. A package Go
        describes otherwise is `decoded`'s refusal.

    """
    fields = decoded.as_object(package, "a package")
    directory = decoded.as_path(fields.get("Dir"), "a package's Dir")
    return [
        directory / decoded.as_str(name, f"a name in {field}")
        for field, names in fields.items()
        if field.endswith("Files")
        for name in decoded.as_array(names, field)
    ]


def go_sources(root: Path) -> str:
    r"""Digest the code of the repository's Go packages (#3934).

    Returns:
        The sha256, in hex, over each tracked module's `go.mod` and each file
        of its packages as `<path>\0<sha256>\n`, paths sorted. A Go that
        cannot list the packages is refused.

    """
    modules = selections.selected("go-modules", root)
    # Go names a directory by its real path.
    top = root.resolve()
    named = [
        path.relative_to(top).as_posix()
        for module in modules
        for package in go_packages((top / module).parent)
        for path in package_files(package)
    ]
    return hashlib.sha256(spelt(root, [*modules, *named])).hexdigest()


class Args(argparse.Namespace):
    """The command line, typed where argparse writes it."""

    cache: str
    name: str
    own_crates: bool


def parse(argv: list[str] | None) -> Args:
    """Read the command line.

    Returns:
        The parsed arguments.

    """
    parser = argparse.ArgumentParser(
        prog="belt gate-cache-key", description=__doc__.splitlines()[0]
    )
    caches = parser.add_subparsers(dest="cache", required=True)
    tool = caches.add_parser("tool", help="name the tool cache (#1406)")
    tool.add_argument("name", help="the cache's hand-moved name (#1165)")
    caches.add_parser("built", help="say whether the job built a tool (#3460)")
    caches.add_parser(
        "includes", help="hold where mise keeps its copy of the canon (#3594)"
    )
    crates = caches.add_parser(
        "cargo", help="digest the compiler and the inputs the cargo caches hold"
    )
    crates.add_argument(
        "--own-crates",
        action="store_true",
        help="name the code of the workspace's own crates in `content` (#3934)",
    )
    caches.add_parser("go", help="digest the modules and the code the Go caches hold")
    caches.add_parser("mutmut", help="digest the lock mutmut is built from (#3310)")
    return parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )


def cargo(env: Mapping[str, str], *, own_crates: bool) -> int:
    """Write the cargo caches' compiler digest, inputs and content.

    `own_crates` is whether the entry holds a build of them (#3934).

    Returns:
        0.

    Raises:
        findings.RefusedError: an input cannot be read.

    """
    verbose = rustc_verbose()
    digest = rustc_digest(verbose)
    root = Path.cwd()
    try:
        named = cargo_inputs(root, env)
        content = f"{named}_{crate_sources(root)}" if own_crates else named
    except OSError as err:
        raise findings.RefusedError(str(err)) from err
    workflow_command.assign(
        Path(inputs.required("GITHUB_OUTPUT")),
        {"digest": digest, "inputs": named, "content": content},
    )
    workflow_command.say(
        f"{NAME}: {digest} for {decoded.lines(verbose)[0]}, content {content}"
    )
    return 0


def go() -> int:
    """Write the Go caches' inputs and content (#3934).

    Returns:
        0.

    Raises:
        findings.RefusedError: a file the key names cannot be read.

    """
    root = Path.cwd()
    try:
        named = hashlib.sha256(contents(root, "go.sum", "*/go.sum")).hexdigest()
        content = f"{named}_{go_sources(root)}"
    except OSError as err:
        raise findings.RefusedError(str(err)) from err
    workflow_command.assign(
        Path(inputs.required("GITHUB_OUTPUT")), {"inputs": named, "content": content}
    )
    workflow_command.say(f"{NAME}: content {content} for the Go caches")
    return 0


def mutmut() -> int:
    """Write the digest of the lock mutmut is built from (#3310).

    Returns:
        0.

    """
    lock = MISE / pytest_env.PROJECT / "uv.lock"
    digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    workflow_command.assign(Path(inputs.required("GITHUB_OUTPUT")), {"digest": digest})
    workflow_command.say(f"{NAME}: {digest} for the lock of mutmut")
    return 0


def takes_the_canon() -> bool:
    """Say whether a tracked mise config takes anything from the canon by address.

    Returns:
        True where mise fetches the canon for this repository.

    """
    canon = identity.repository()
    return any(
        entry.path
        for name in tracked.tracked(*mise_config.MISE_TOML)
        for entry in mise_config.remote_entries(Path(name), canon)
    )


# What names the directories `includes` reads.
COPY_ACTION = ".github/actions/mise-includes"


def includes() -> int:
    """Hold an entry's directories to mise's cache, and say if it has a copy.

    Each is compared as the system resolves it: a runner's TEMP on Windows is
    a short name of the directory mise spells out, or the other way round.

    Returns:
        0.

    Raises:
        findings.RefusedError: none is stated, or one is not in mise's cache
            directory, or is not there though mise fetched the canon.

    """
    named = [Path(line) for line in decoded.lines(inputs.required("DIRECTORIES"))]
    said = cache_directory()
    for path in named:
        if path.parent.resolve() != said.resolve():
            raise findings.RefusedError(
                f"mise caches in {said}, and the gate keeps {path}",
                [f"{COPY_ACTION} names the directory for each system"],
            )
    kept = takes_the_canon()
    if kept and (gone := [str(path) for path in named if not path.is_dir()]):
        raise findings.RefusedError(
            f"a mise config includes the canon, and there is no {', no '.join(gone)}",
            [f"{COPY_ACTION} names each directory mise keeps its copy in"],
        )
    workflow_command.assign(
        Path(inputs.required("GITHUB_OUTPUT")),
        {"kept": "true" if kept else "false"},
    )
    workflow_command.say(
        f"{NAME}: {'a copy to keep' if kept else 'nothing fetched, no entry'}"
    )
    return 0


def main(argv: list[str], now: float | None = None) -> int:
    """Write a cache's names to GITHUB_OUTPUT.

    Returns:
        0.

    Raises:
        findings.RefusedError: a name cannot be composed, said by name.

    """
    args = parse(argv)
    # Itself and never a copy: Windows upper-cases every name, and
    # os.environ alone finds `ImageOS` there (#3303).
    env = os.environ
    if args.cache == "cargo":
        return cargo(env, own_crates=args.own_crates)
    if args.cache == "go":
        return go()
    if args.cache == "mutmut":
        return mutmut()
    if args.cache == "includes":
        return includes()
    if args.cache == "built":
        kept = built(reported().data)
        workflow_command.assign(
            Path(inputs.required("GITHUB_OUTPUT")),
            {"built": "true" if kept else "false"},
        )
        workflow_command.say(
            f"{NAME}: {'a tool to keep' if kept else 'nothing built, no entry'}"
        )
        return 0
    try:
        plat = target(platform.system(), platform.machine())
        config = config_digest(Path.cwd())
    except OSError as err:
        raise findings.RefusedError(str(err)) from err
    clock = time.time() if now is None else now
    mise = reported()
    facts = Facts(mise.version, plat, clock, config, mise.data)
    out = names(args.name, env, facts)
    workflow_command.assign(Path(inputs.required("GITHUB_OUTPUT")), out)
    workflow_command.say(
        f"{NAME}: {out['key']} (fallback {out['prefix']}, of {facts.data})"
    )
    return 0
