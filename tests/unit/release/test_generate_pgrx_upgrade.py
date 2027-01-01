"""Table tests for the pgrx upgrade derivation's predecessor selection.

#816: after edtf v1.3.0 was tagged and failed to publish, the next
release asked only whether the graph HEAD (1.3.0) had published tarballs,
found none, and announced "first publish of this extension" for an
extension with eleven published versions. It derived nothing and exited
0. Only edtf's repo-local upgrade-path lint noticed.

The three cases below are distinct and were being conflated:

  burned predecessor   the graph head is not installable, but an older
                       version is - derive from the older one
  mid-life adoption    a repo with real releases and no extension
                       tarballs at all - genuinely no predecessor
  true first publish   no upgrade graph - decided before any release
                       call is made

FIXTURES ARE REAL. tests/testdata/release's `edtf-releases.json` and
`stele-releases.json` are `gh api repos/<r>/releases` output,
captured 2026-08-21, reduced to the fields the script reads
(tag_name, draft, assets[].name) and pretty-printed by the belt's own
formatter. No value is edited. A hand-written
listing would only prove the script agrees with my idea of one - the
edtf fixture carries the exact shape that caused the bug, a DRAFT v1.3.0
with zero assets beside a non-draft `edtf-postgres-v1.2.3` carrying
twenty. See [[fixture-is-not-evidence]]: canon v1.24.0 was burned by a
hand-written fixture that no real artifact matched.

WHAT IS ASSERTED. The command runs in this process (#2191), with a
stub `gh` that answers the release listing from a fixture, and serves
the predecessor's archive only where a row plants one, and a stub
`docker` where a row goes past the download. Selection happens before
the first download, so the rows that stop there assert the command's
own output up to that point, its status and the calls it made; a row
that wants the containers gets a `docker` that plays them.

WHAT IT MAY NOT TOUCH. The fixture's own git runs take
`hermetic_env()`, because this harness shells out to `git`, and the
command lists the tracked control files of the tree it stands in by the
environment it runs in (belt/tracked.py), which the suite clears of
every `GIT_*` variable. #857 records what inheriting the caller's git
environment cost.

Run through the gate as `mise run test`, which `ci` collects.
"""

import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import (
    decoded,
    findings,
    gate_cache_key,
    launcher,
    pg_upgrade_path,
)
from belt.release.pgrx import generate_pgrx_upgrade as generate
from belt.release.pgrx import previous_release
from belt.tree import MISE, RELEASE
from tests.support import archives, machine
from tests.support import shared as support
from tests.unit.release import stubs

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from tests.support import standins

# The stub psql's status on an SQL error under ON_ERROR_STOP, psql's
# own.
PSQL_STOPPED = 3
# The status a row's played chown fails with.
CHOWN_FAILED = 5

TESTDATA = Path(__file__).resolve().parents[2] / "testdata" / "release"
# The real git, which the stub git of the failed-listing row hands every
# other call to.
GIT = support.tool("git")

DOCKER_STUB = """#!/usr/bin/env bash
echo "docker stub: refusing '$*' (the test stops here by design)" >&2
exit 1
"""

# Plays both containers for the rows that go past the build: logs each
# call, and for the build records the pins it was handed in
# STUB_LOG.pins and places STUB_NEW_SCHEMA, where one is named, in the
# package root the build would have written. The proof reads the
# derived script where upgrade-proof.sh does, /work/upgrade.sql, and
# exits 9 without it, else STUB_PROOF; the chown exits STUB_CHOWN.
DOCKER_PLAYS = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}"
out=""
work=""
for arg in "$@"; do
  case ${arg} in
    *:/out) out=${arg%:/out} ;;
    *:/work:ro) work=${arg%:/work:ro} ;;
  esac
done
case ${*: -1} in
  /pgrx/upgrade-derive.sh)
    printf '%s %s\\n' "${RUST_VERSION:-}" "${PGRX_VERSION:-}" > "${STUB_LOG}.pins"
    if [[ -n ${STUB_NEW_SCHEMA:-} ]]; then
      mkdir -p "${out}/pkgroot/extension"
      cp "${STUB_NEW_SCHEMA}" "${out}/pkgroot/extension/"
    fi
    ;;
  /pgrx/upgrade-proof.sh)
    [[ -f ${work}/upgrade.sql ]] || exit 9
    exit "${STUB_PROOF:-0}"
    ;;
  /work) exit "${STUB_CHOWN:-0}" ;;
esac
exit 0
"""

# The one place every subprocess in this file gets its environment (#857).
#
# git EXPORTS `GIT_DIR` to the hooks it runs in a LINKED worktree - it is
# absent in the main working tree, which is why instrumenting a hook in an
# ordinary clone looks exculpatory - and `pre-commit` exports
# `GIT_INDEX_FILE` there too. So a `git push` from a session worktree ran
# this harness pointed at the real repository: `git init` + `git add -A`
# staged the demo fixture into the shared index and marked every real file
# deleted, while the suite reported OK. Three lanes of the 2026-08-24
# batch were hit before anyone read a `git status`.
#
# `cwd=` is no defence: `GIT_DIR` is an absolute override git obeys
# wherever it is standing. Only an explicit `env=` is, and it belongs
# HERE rather than at the call sites. The command's own `git ls-files
# '*.control'` is belt/tracked.py's, by the environment the command runs
# in, which the suite has cleared of every `GIT_*` variable.
#
# HOME is redirected with it so no global git config reaches a fixture,
# and an identity is set because a redirected HOME leaves git without one
# the moment a row commits - which the planted row below does.
IDENTITY_NAME = "pgrx upgrade harness"
IDENTITY_EMAIL = "harness@example.invalid"


def hermetic_env(home: Path, *, env: support.Env, **overrides: str) -> dict[str, str]:
    """Build a fixture's environment through tests/support/shared.py (#1508, #1514).

    Returns:
        support.env for `home`, with this harness's git identity, and
        any overrides applied last.

    """
    stated = {
        "GIT_AUTHOR_NAME": IDENTITY_NAME,
        "GIT_AUTHOR_EMAIL": IDENTITY_EMAIL,
        "GIT_COMMITTER_NAME": IDENTITY_NAME,
        "GIT_COMMITTER_EMAIL": IDENTITY_EMAIL,
    }
    return env(home, **(stated | overrides))


def git(args: list[str], cwd: Path, home: Path, *, env: support.Env) -> str:
    """Run one `git`, blind to the caller's git environment.

    Returns:
        Its stdout. A wrapper rather than an `env=` argument repeated per
        call site, so that a call site added later cannot omit the scrub
        by not knowing it exists.

    """
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=hermetic_env(home, env=env),
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@dataclass(frozen=True)
class Rig:
    """What a row's run needs: its environment, pytest's, and its directory."""

    env: support.Env
    monkeypatch: pytest.MonkeyPatch
    capfd: pytest.CaptureFixture[str]
    store: standins.Store
    root: Path


@pytest.fixture
def rig(
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
    tmp_path: Path,
) -> Rig:
    """Name the command as a run outside mise does (#1934), and rig the row.

    Returns:
        The row's Rig.

    """
    monkeypatch.setattr(sys, "argv", ["generate-pgrx-upgrade"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    return Rig(env, monkeypatch, capfd, store, tmp_path)


@dataclass(frozen=True)
class Forge:
    """A row's stand-ins for the step's world, past the listing.

    `prev_tarball` is the archive the stub forge serves for the
    predecessor's download; `docker` the stub of that name,
    refusing by name unless a row plays the containers; `output` the
    step's GITHUB_OUTPUT, unset without one; `stubs` the stubs' own
    variables.
    """

    prev_tarball: Path | None = None
    docker: str = DOCKER_STUB
    output: Path | None = None
    stubs: dict[str, str] = dataclasses.field(default_factory=dict[str, str])


class Derived(NamedTuple):
    """What one in-process derivation answered, and each call of its gh."""

    returncode: int
    stdout: str
    stderr: str
    gh: list[str]


class Extension(NamedTuple):
    """A pgrx extension's name and the crate that builds it."""

    name: str
    crate: str


EDTF = Extension("edtf_postgres", "edtf-postgres")
DEMO = Extension("demo_pg", "demo-pg")
LAB = Extension("lab_pg", "lab-pg")


class Repo:
    """A throwaway pgrx repository with a chosen upgrade graph."""

    def __init__(
        self,
        extension: Extension,
        version: str,
        edges: list[tuple[str, str]],
        *,
        rig: Rig,
    ) -> None:
        """Lay out a control file, an upgrade graph and the tool pins."""
        name, crate = extension
        self.rig = rig
        self.make_env = rig.env
        # The repository and the HOME its git runs under are siblings in
        # the row's directory, never nested: anything git writes
        # for this fixture would otherwise land inside the very tree it is
        # about to stage.
        self.home = rig.root / "home"
        self.home.mkdir()
        self.root = rig.root / "repo"
        self.root.mkdir()
        # First on the run's PATH: the row's stand-ins, and the jq the stub
        # gh answers with.
        self.stubs = rig.root / "stubbin"
        self.stubs.mkdir()
        (self.stubs / "jq").symlink_to(support.tool("jq"))
        self.name = name
        crate_dir = self.root / "crates" / crate
        (crate_dir / "sql").mkdir(parents=True)
        (crate_dir / f"{name}.control").write_text(
            "default_version = '@CARGO_VERSION@'\n"
        )
        (crate_dir / "Cargo.toml").write_text(
            textwrap.dedent(f"""\
                [package]
                name = "{crate}"
                version = "{version}"
                edition = "2021"
                """)
        )
        for frm, to in edges:
            (crate_dir / "sql" / f"{name}--{frm}--{to}.sql").write_text("")
        (self.root / "mise.toml").write_text(
            textwrap.dedent("""\
                [tools]
                rust = "1.97.1"
                "cargo:cargo-pgrx" = "0.19.2"
                """)
        )
        git(["init", "-q", "."], self.root, self.home, env=self.make_env)
        git(["add", "-A"], self.root, self.home, env=self.make_env)

    def derive(
        self,
        version: str,
        prev_manifest: str,
        fixture: str,
        forge: Forge | None = None,
    ) -> Derived:
        """Run the derivation in this process, with a stub forge.

        `fixture` is the listing the stub forge answers; `forge` the
        row's stand-ins, the default's where it gives none.

        Returns:
            The status and what the run printed.

        """
        forge = forge or Forge()
        for stub, body in (("gh", stubs.GH_LISTING), ("docker", forge.docker)):
            self.rig.store.plant(self.stubs / stub, body)
        mp = self.rig.monkeypatch
        gh_log = self.root.parent / "gh.log"
        environ = hermetic_env(
            self.home,
            PATH=f"{self.stubs}:{os.environ['PATH']}",
            GH_LOG=str(gh_log),
            STUB_LISTING=str(TESTDATA / fixture),
            STUB_TARBALL=str(forge.prev_tarball or ""),
            ORG_FINDINGS="",
            env=self.rig.env,
            **forge.stubs,
        )
        for name, value in environ.items():
            mp.setenv(name, value)
        if forge.output is None:
            mp.delenv("GITHUB_OUTPUT", raising=False)
        else:
            mp.setenv("GITHUB_OUTPUT", str(forge.output))
        mp.chdir(self.root)
        args = ["--repo", "monumental-archive/under-test", "--version", version]
        argv = [*args, "--prev-manifest", prev_manifest]
        status = launcher.ended(lambda: generate.main(argv))
        out, err = self.rig.capfd.readouterr()
        calls = gh_log.read_text().splitlines() if gh_log.exists() else []
        return Derived(status, out, err, calls)


class Release(NamedTuple):
    """One release of a captured listing, as the script reads it."""

    tag: str
    draft: bool
    assets: list[str]


def releases(name: str) -> list[Release]:
    """Read a captured `gh api repos/<r>/releases` listing.

    Returns:
        Each release's tag, draft flag and asset names, in listing order.

    Raises:
        UndecodableError: a release whose draft flag is not a boolean.

    """
    listed = decoded.load_json((TESTDATA / name).read_bytes())
    out: list[Release] = []
    for item in decoded.as_array(listed, name):
        release = decoded.as_object(item, f"a release in {name}")
        draft = release["draft"]
        if not isinstance(draft, bool):
            raise decoded.UndecodableError(f"a draft flag in {name} is not a boolean")
        assets = [
            decoded.as_str(decoded.as_object(a, "an asset")["name"], "an asset name")
            for a in decoded.as_array(release["assets"], "assets")
        ]
        out.append(Release(decoded.as_str(release["tag_name"], "a tag"), draft, assets))
    return out


# A list that holds nothing: assets, args.
NOTHING: list[str] = []
# The eleven published edtf versions, plus the burned 1.3.0 the failed
# release left behind. Endpoints only; the bodies are irrelevant here.
EDTF_EDGES = [
    ("0.2.0", "1.0.2"),
    ("1.0.0", "1.0.2"),
    ("1.0.1", "1.0.2"),
    ("1.0.2", "1.1.0"),
    ("1.1.0", "1.1.1"),
    ("1.1.1", "1.1.2"),
    ("1.1.2", "1.2.0"),
    ("1.2.0", "1.2.1"),
    ("1.2.1", "1.2.2"),
    ("1.2.2", "1.2.3"),
    ("1.2.3", "1.3.0"),
]


# The three cases the old code collapsed into one.
def test_burned_head_falls_back_to_the_newest_installable(rig: Rig) -> None:
    """Select 1.2.3: #816 itself, where only the graph head is burned."""
    repo = Repo(EDTF, "1.3.1", EDTF_EDGES, rig=rig)
    out = repo.derive("1.3.1", "1.3.0", "edtf-releases.json").stdout
    said = recorded(repo.root)
    assert out == said + (
        "NOTE: edtf_postgres 1.3.0 is in the upgrade graph but no non-draft release\n"
        "      carries its tarballs; not installable, trying the next older version\n"
        "NOTE: deriving edtf_postgres from 1.2.3, the newest installable published\n"
        "      version; graph head 1.3.0 is not installable\n"
        "deriving edtf_postgres: 1.2.3 -> 1.3.1 (pg18)\n"
    )


def test_the_fixture_really_carries_the_shape_that_caused_it() -> None:
    """Guard the guard: the capture still says what the bug needed.

    A refreshed listing that lost the draft v1.3.0, or the tarballs on
    edtf-postgres-v1.2.3, would turn every test above into a tautology
    without failing. So assert the fixture's shape, not just its use.
    """
    by_tag = {r.tag: r for r in releases("edtf-releases.json")}
    burned = by_tag["v1.3.0"]
    assert burned.draft, "v1.3.0 must still be the burn draft"
    assert burned.assets == NOTHING, "v1.3.0 must carry nothing"
    carried = by_tag["edtf-postgres-v1.2.3"].assets
    assert any(a.startswith("edtf_postgres-1.2.3-pg") for a in carried), (
        "the real predecessor must still carry its tarballs"
    )


def test_mid_life_adoption_has_no_predecessor(rig: Rig) -> None:
    """Real releases, no extension tarballs: first publish is correct."""
    repo = Repo(DEMO, "1.1.0", [("1.0.0", "1.0.1")], rig=rig)
    result = repo.derive("1.1.0", "1.0.1", "stele-releases.json")
    said = recorded(repo.root)
    assert result.returncode == 0, result.stderr
    assert result.stdout == said + (
        "NOTE: demo_pg 1.0.1 is in the upgrade graph but no non-draft release\n"
        "      carries its tarballs; not installable, trying the next older version\n"
        "no non-draft release carries any demo_pg tarball; first publish of this"
        " extension, no upgrade path needed\n"
    )


def test_true_first_publish_never_asks_the_forge(rig: Rig) -> None:
    """An empty graph is decided before any release call is made."""
    repo = Repo(DEMO, "1.0.0", [], rig=rig)
    output = rig.root / "gh-output"
    forge = Forge(output=output)
    result = repo.derive("1.0.0", "", "stele-releases.json", forge)
    emitted = output.read_text()
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "no upgrade graph; first publish of this extension needs no upgrade path\n"
    )
    assert emitted == "files=\n"
    assert not result.gh


def test_a_graph_that_already_reaches_the_version_derives_nothing(
    rig: Rig,
) -> None:
    """A re-run over an unchanged graph is a no-op, not a re-derivation."""
    repo = Repo(DEMO, "1.0.1", [("1.0.0", "1.0.1")], rig=rig)
    result = repo.derive("1.0.1", "1.0.0", "stele-releases.json")
    assert "already reaches 1.0.1" in result.stdout
    assert result.returncode == 0, result.stderr


# The pins come from `belt caller-pins`, as the build leg's do (#1333),
# each by its exact key (#2710).
def test_an_unpinned_cargo_pgrx_is_refused_with_its_remedy(rig: Rig) -> None:
    """The reader names the key, the command keeps its own finding."""
    repo = Repo(EDTF, "1.3.1", EDTF_EDGES, rig=rig)
    (repo.root / "mise.toml").write_text('[tools]\nrust = "1.97.1"\n')
    result = repo.derive("1.3.1", "1.3.0", "edtf-releases.json")
    assert result.returncode == 1
    assert result.stderr == (
        "::error::generate-pgrx-upgrade: cargo:cargo-pgrx missing — pin"
        " cargo:cargo-pgrx in this repository's mise config; it is a build"
        " input of the pgrx-extension class\n"
        "generate-pgrx-upgrade: rust and cargo:cargo-pgrx must be pinned"
        " in this"
        " repository's mise config\n"
    )


def test_an_unpinned_input_raises_the_readers_refusal_and_the_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """One group: what the reader refused, then what this build needs."""
    (tmp_path / "mise.toml").write_text('[tools]\nrust = "1.97.1"\n')
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    with pytest.RaisesGroup(
        pytest.RaisesGroup(findings.RefusedError),
        pytest.RaisesExc(
            findings.RefusedError,
            match=r"^rust and cargo:cargo-pgrx must be pinned in this repository's",
        ),
    ) as raised:
        generate.pins()
    assert raised.value.message == "the build's pins"


# Stub `git` that fails `ls-files` as git does outside a repository and
# hands every other call to the real binary, ${REAL_GIT}.
GIT_LS_FILES_FAILS = """#!/usr/bin/env bash
if [[ " $* " == *" ls-files "* ]]; then
  echo "fatal: not a git repository (or any of the parent directories): .git" >&2
  exit 128
fi
exec "${REAL_GIT}" "$@"
"""


# A `git ls-files` that failed is not "no control files" (#2001).
def test_a_failed_listing_is_not_read_as_not_applicable(rig: Rig) -> None:
    """A failed git read as no rows would be "not applicable", exit 0.

    It raises the one error instead, ended as one finding in git's
    status and words.
    """
    repo = Repo(EDTF, "1.3.1", EDTF_EDGES, rig=rig)
    rig.store.plant(rig.root / "git", GIT_LS_FILES_FAILS)
    rig.monkeypatch.setenv("REAL_GIT", GIT)
    rig.monkeypatch.setenv("PATH", f"{rig.root}{os.pathsep}{os.environ['PATH']}")
    derived = repo.derive("1.3.1", "1.3.0", "edtf-releases.json")
    assert (derived.returncode, derived.stdout) == (1, "")
    assert derived.stderr.startswith(
        "generate-pgrx-upgrade: git could not list the tracked files"
        f" (exit {support.GIT_FATAL}): fatal: not a git repository"
    )


RECORD = ".pgrx-installable"
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def written_record(root: Path) -> str:
    """Read the record the derivation wrote into a fixture repository.

    Returns:
        The whole file, comments and all.

    """
    return (root / RECORD).read_text()


def recorded(root: Path) -> str:
    """Spell the lines a run says as it records the installable set.

    Returns:
        The heading, then each line of the record, indented.

    """
    lines = written_record(root).splitlines()
    return f"installable set recorded in {RECORD}:\n" + "".join(
        f"  {line}\n" for line in lines
    )


def entries(written: str) -> list[str]:
    """Take the record's data lines, dropping its comment header.

    Returns:
        One line per extension the forge was asked about.

    """
    return [line for line in written.splitlines() if not line.startswith("#")]


# #825: the forge walk is recorded, because the gate cannot repeat it.
#
# Selection asks which versions a non-draft release CARRIES. That is
# the same question `lint:pg-upgrade-path` needs to tell a burned dead
# end from a stranded installation and cannot ask, being deterministic
# and offline. So the answer for EVERY version in the graph is written
# down here, as derived state, and rides the release commit.
def test_it_names_the_versions_the_forge_carries_newest_first(rig: Rig) -> None:
    """The real edtf listing carries three of its eleven graph versions."""
    repo = Repo(EDTF, "1.3.1", EDTF_EDGES, rig=rig)
    repo.derive("1.3.1", "1.3.0", "edtf-releases.json")
    written = written_record(repo.root)
    assert entries(written) == ["edtf_postgres 1.2.3 1.1.2 1.1.0"]


def test_the_burned_head_is_absent_and_that_is_the_whole_point(
    rig: Rig,
) -> None:
    """1.3.0 is in the graph, carried by nothing, and must not appear.

    This is the fact the lint could not otherwise have. Assert it
    directly rather than trusting the line above to imply it.
    """
    repo = Repo(EDTF, "1.3.1", EDTF_EDGES, rig=rig)
    repo.derive("1.3.1", "1.3.0", "edtf-releases.json")
    written = written_record(repo.root)
    assert "1.3.0" not in written


def test_it_carries_its_own_derivation(rig: Rig) -> None:
    """Derived state states how it was derived, like `.coverage-floor`."""
    repo = Repo(EDTF, "1.3.1", EDTF_EDGES, rig=rig)
    repo.derive("1.3.1", "1.3.0", "edtf-releases.json")
    written = written_record(repo.root)
    assert "# derived: v1.3.1" in written
    observed = next(
        ln.split(":", 1)[1].strip()
        for ln in written.splitlines()
        if ln.startswith("# observed:")
    )
    assert re.search(ISO_DATE, observed)


def test_an_extension_the_forge_carries_nothing_for_is_recorded_empty(
    rig: Rig,
) -> None:
    """Mid-life adoption: asked, and the answer was none. Not silence."""
    repo = Repo(DEMO, "1.1.0", [("1.0.0", "1.0.1")], rig=rig)
    repo.derive("1.1.0", "1.0.1", "stele-releases.json")
    written = written_record(repo.root)
    assert entries(written) == ["demo_pg"]


def test_it_rides_the_release_commit(rig: Rig) -> None:
    """A record the Release PR does not carry never reaches the gate.

    `files=` feeds EXTRA_FILES in release.yml, so this is the whole
    delivery path; the `already reaches` branch settles the record and
    exits without wanting a container.
    """
    repo = Repo(DEMO, "1.0.1", [("1.0.0", "1.0.1")], rig=rig)
    out = rig.root / "gh-output"
    result = repo.derive("1.0.1", "1.0.0", "stele-releases.json", Forge(output=out))
    emitted = out.read_text()
    assert result.returncode == 0, result.stderr
    assert f"files={RECORD}\n" == emitted


@pytest.mark.usefixtures("machine_pins")
def test_the_lint_reads_exactly_what_this_wrote(rig: Rig) -> None:
    """End to end, across the two commands that must agree on the name.

    The record's filename is written by `belt generate-pgrx-upgrade`
    and read by `belt pg-upgrade-path`. Nothing but this row would
    notice a rename on one side: the lint would simply find no
    record and take its interim path, in green, forever.
    """
    edges = [("1.1.0", "1.1.2"), ("1.1.2", "1.2.3")]
    # Read before the run, which redirects HOME in this process.
    homes = {
        "CARGO_HOME": os.environ.get("CARGO_HOME", str(Path.home() / ".cargo")),
        "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup")),
        "MISE_DATA_DIR": str(gate_cache_key.reported().data),
    }
    repo = Repo(EDTF, "1.2.3", edges, rig=rig)
    written = repo.derive("1.2.3", "1.1.2", "edtf-releases.json")
    assert "already reaches 1.2.3" in written.stdout

    crate = repo.root / "crates" / "edtf-postgres"
    (crate / "src").mkdir()
    (crate / "src" / "lib.rs").write_text("pub fn f() {}\n")
    # Rust's two homes, threaded explicitly. `hermetic_env`
    # redirects HOME to keep the caller's git config out of a
    # fixture, and that hides `~/.cargo` and `~/.rustup` with
    # it — on a rustup-managed machine the `cargo` on PATH is a
    # shim, and it exits 1 with "could not choose a version of
    # cargo to run" rather than anything about HOME.
    #
    # mise's data directory is under HOME too, and on a machine
    # where the `cargo` on PATH is a mise shim it is threaded the
    # same way. Without it, a caller whose mise config pins a Rust
    # sends the shim looking for that pin in an empty data
    # directory: it starts an install and exits 1 (#1201).
    environ = hermetic_env(repo.home, env=rig.env, **homes)
    subprocess.run(
        [
            "cargo",
            "generate-lockfile",
            "--offline",
            "--manifest-path",
            str(crate / "Cargo.toml"),
        ],
        cwd=repo.root,
        env=environ,
        check=True,
        capture_output=True,
    )
    # The lint runs in process, with the derivation's redirected
    # HOME still in force: cargo is given Rust's homes the same way.
    for name, value in homes.items():
        rig.monkeypatch.setenv(name, value)
    rig.capfd.readouterr()
    rig.monkeypatch.chdir(repo.root)
    status = pg_upgrade_path.main([])
    linted = rig.capfd.readouterr().out
    assert status == 0, linted
    assert "every installable edtf_postgres version reaches 1.2.3" in linted
    assert "installable set recorded v1.2.3" in linted


# The three tag histories the predecessor search must tell apart (#762).
#
# Selection succeeds silently — the script prints no tag on the happy
# path — so the assertion is the FETCH it goes on to attempt, which the
# stub refuses by name on stderr. That is the decision itself rather
# than a proxy for it: a wrong tag would be a wrong download.
def test_always_released_as_v_star(rig: Rig) -> None:
    """release-lab: predecessor tarballs live on a plain `v*` tag."""
    repo = Repo(LAB, "0.29.0", [("0.27.0", "0.28.1")], rig=rig)
    result = repo.derive("0.29.0", "0.28.1", "release-lab-releases.json")
    assert result.gh[-1].startswith("release download v0.28.1 ")
    assert "deriving lab_pg: 0.28.1 -> 0.29.0" in result.stdout
    assert "first publish" not in result.stdout


def test_imported_previous_release_under_another_scheme(rig: Rig) -> None:
    """edtf: the same bytes sit on `edtf-postgres-v1.2.3` (#762).

    `v1.2.3` exists in edtf as a tag with no release object, so the
    tag test this replaced saw "not a v* release" and derived nothing
    for an extension with eleven published versions.
    """
    repo = Repo(EDTF, "1.3.1", EDTF_EDGES, rig=rig)
    result = repo.derive("1.3.1", "1.3.0", "edtf-releases.json")
    assert result.gh[-1].startswith("release download edtf-postgres-v1.2.3 ")
    assert "deriving edtf_postgres: 1.2.3 -> 1.3.1" in result.stdout
    assert "first publish" not in result.stdout


def test_no_releases_at_all(rig: Rig) -> None:
    """signer: the listing is empty, so nothing is installable.

    A non-empty graph with an empty listing is NOT the same input as
    an empty graph, and this is the row that says so: the script must
    reach the forge, be told there is nothing, and only then conclude
    first publish. It must not attempt a download.
    """
    repo = Repo(DEMO, "1.1.0", [("1.0.0", "1.0.1")], rig=rig)
    result = repo.derive("1.1.0", "1.0.1", "signer-releases.json")
    assert "no non-draft release carries any demo_pg tarball" in result.stdout
    assert "first publish" in result.stdout
    assert [call.split()[0] for call in result.gh] == ["api"]
    assert result.returncode == 0, result.stderr


def test_the_new_fixtures_carry_the_shapes_they_are_named_for() -> None:
    """Guard the guards: a refreshed capture must not go tautological.

    Same reasoning as the edtf fixture's own shape check — a listing
    that lost its `v*` tarballs, or a `signer` that acquired a
    release, would leave the rows above asserting nothing while
    staying green.
    """
    carriers = [
        r.tag
        for r in releases("release-lab-releases.json")
        if not r.draft and any(a.startswith("lab_pg-0.28.1-pg") for a in r.assets)
    ]
    assert carriers == ["v0.28.1"], "the v*-scheme predecessor must still be v0.28.1"
    assert releases("signer-releases.json") == []
    tags = [r.tag for r in releases("edtf-releases.json")]
    assert "v1.2.3" not in tags, (
        "edtf's imported scheme is the point: no v1.2.3 release object"
    )


def captured_edges(tag: str) -> list[tuple[str, str]]:
    """Read edtf's upgrade graph at `tag` from its captured `sql/` names.

    Returns:
        The `(from, to)` of every `edtf_postgres--<from>--<to>.sql`.

    """
    edge = re.compile(r"^edtf_postgres--(\d+\.\d+\.\d+)--(\d+\.\d+\.\d+)\.sql$")
    names = (TESTDATA / f"edtf-sql-{tag}.txt").read_text().split()
    pairs: list[tuple[str, str]] = []
    for m in map(edge.match, names):
        if m:
            # Both groups always take part, so the default is never used.
            frm, to = m.groups("")
            pairs.append((frm, to))
    return pairs


# The derivation acts on previous_release.py's answer (#1592).
#
# edtf on 2026-11-19: v1.3.5 published and carries its tarballs, the
# drafts v1.3.0 to v1.3.3 burned, and the graph at v1.3.5 reaches it.
# The derivation already answered from the graph, so this row is the
# same on main by construction; what it holds is that the derivation,
# its record and the guards' rows in test_pgrx_build.py now read one
# function over the same captures.
def test_the_next_release_derives_from_the_newest_installable(rig: Rig) -> None:
    """Release 1.3.6 derives from 1.3.5 on `v1.3.5`, and records it."""
    edges = captured_edges("v1.3.5")
    repo = Repo(EDTF, "1.3.6", edges, rig=rig)
    result = repo.derive("1.3.6", "1.3.5", "edtf-releases-v1.3.5.json")
    written = written_record(repo.root)
    assert "deriving edtf_postgres: 1.3.5 -> 1.3.6" in result.stdout
    assert result.gh[-1].startswith("release download v1.3.5 ")
    assert "NOTE:" not in result.stdout
    assert entries(written) == ["edtf_postgres 1.3.5 1.3.4 1.2.3 1.1.2 1.1.0"]


def test_the_captures_carry_the_shapes_they_are_named_for() -> None:
    """Guard the guard: v1.3.5 carries tarballs, its burned drafts none."""
    by_tag = {r.tag: r for r in releases("edtf-releases-v1.3.5.json")}
    for burned in ("v1.3.0", "v1.3.1", "v1.3.2", "v1.3.3"):
        assert by_tag[burned].draft, burned
        assert by_tag[burned].assets == NOTHING, burned
    names = by_tag["v1.3.5"].assets
    assert "edtf_postgres-1.3.5-pg18-linux-amd64.tar.gz" in names
    assert ("1.2.3", "1.3.0") in captured_edges("v1.3.1")
    assert ("1.2.3", "1.3.0") not in captured_edges("v1.2.3")


# Releasing 1.2.5 beside a published 1.3.0 derives from 1.2.4 (#1592).
#
# The listing is authored, in the REST shape the captures have: no
# real repository has released on an older line yet, and the row is
# about the rule, not a history.
def test_the_derivation_starts_below_the_version(rig: Rig) -> None:
    """1.2.4 on v1.2.4, and no NOTE calls 1.3.0 uninstallable."""
    tarball = "lab_pg-{}-pg18-linux-amd64.tar.gz"
    listing: list[dict[str, object]] = [
        {"assets": [{"name": tarball.format(v)}], "draft": False, "tag_name": t}
        for v, t in (("1.3.0", "v1.3.0"), ("1.2.4", "v1.2.4"))
    ]
    fixture = rig.root / "listing.json"
    fixture.write_text(json.dumps(listing))
    edges = [("1.2.3", "1.2.4"), ("1.2.4", "1.3.0")]
    repo = Repo(LAB, "1.2.5", edges, rig=rig)
    result = repo.derive("1.2.5", "1.2.4", str(fixture))
    assert "deriving lab_pg: 1.2.4 -> 1.2.5" in result.stdout
    assert result.gh[-1].startswith("release download v1.2.4 ")
    assert "NOTE:" not in result.stdout


def previous_archive(
    dest: Path, top: str, files: list[str], texts: dict[str, str] | None = None
) -> Path:
    """Pack a predecessor tarball with these files under `top`.

    `texts` gives a file its content; every other file is empty.

    Returns:
        The archive's path.

    """
    archive = dest / "prev.tar.gz"
    members = {f"{top}/{rel}": (texts or {}).get(rel, "").encode() for rel in files}
    archive.write_bytes(archives.packed(members))
    return archive


PREV_FILES = [
    "usr/lib/postgresql/18/lib/lab_pg.so",
    "usr/share/postgresql/18/extension/lab_pg.control",
    "usr/share/postgresql/18/extension/lab_pg--0.28.1.sql",
]
NO_ROOT = (
    "generate-pgrx-upgrade: v0.28.1 tarball has no usr/lib/postgresql/18/lib"
    " under its package root"
)


# Every top level the predecessor's archive may have (#780, #1274).
#
# #1274 packs the tarball from `pkgroot/` alone: the CloudNativePG
# mirror beside it is gone. The derivation must still find the
# package root and the previous schema, and reach the candidate
# build, which the stub `docker` refuses by name. A layout it cannot
# read stops before that with its own message.
def run_with(top: str, files: list[str], *, rig: Rig) -> Derived:
    """Derive lab_pg 0.29.0 from a 0.28.1 archive of this shape.

    Returns:
        What the run answered.

    """
    archive = previous_archive(rig.root, top, files)
    repo = Repo(LAB, "0.29.0", [("0.27.0", "0.28.1")], rig=rig)
    fixture = "release-lab-releases.json"
    return repo.derive("0.29.0", "0.28.1", fixture, Forge(prev_tarball=archive))


def test_pkgroot_and_nothing_else(rig: Rig) -> None:
    """The #1274 tarball: `pkgroot/` is the archive's only top level."""
    result = run_with("pkgroot", PREV_FILES, rig=rig)
    assert "deriving lab_pg: 0.28.1 -> 0.29.0 (pg18)" in result.stdout
    assert "docker stub: refusing 'run --rm" in result.stderr
    assert "--env BUILD_IMAGE=postgres:18-bookworm@sha256:" in result.stderr
    assert "generate-pgrx-upgrade: " not in result.stderr


def test_an_imported_archive_packed_from_root(rig: Rig) -> None:
    """An imported repository's tarball carries `./usr/...` directly."""
    result = run_with(".", PREV_FILES, rig=rig)
    assert "docker stub: refusing 'run --rm" in result.stderr
    assert "generate-pgrx-upgrade: " not in result.stderr


def test_neither_layout_is_refused_by_name(rig: Rig) -> None:
    """A root holding neither shape stops before any container."""
    result = run_with("cnpgroot", ["lib/lab_pg.so"], rig=rig)
    assert result.stderr == (
        f"{NO_ROOT}\n"
        "  looked in prevroot (of prev.tar.gz)\n"
        "  the archive is neither pkgroot/usr/... nor ./usr/..., which is the shape a\n"
        "  pgrx package tarball has; nothing downstream can read it\n"
    )
    assert result.returncode == 1


def test_no_previous_schema_is_refused_by_name(rig: Rig) -> None:
    """A package root without the previous schema stops before a build."""
    result = run_with("pkgroot", PREV_FILES[:2], rig=rig)
    assert (
        "generate-pgrx-upgrade: v0.28.1 tarball carries no generated schema"
        " lab_pg--0.28.1.sql"
    ) in result.stderr
    assert "docker stub" not in result.stderr
    assert result.returncode == 1


def test_an_unreadable_archive_is_refused_by_name(rig: Rig) -> None:
    """Bytes that are no archive stop the run before any container."""
    archive = rig.root / "prev.tar.gz"
    archive.write_bytes(b"not a tarball")
    repo = Repo(LAB, "0.29.0", [("0.27.0", "0.28.1")], rig=rig)
    fixture = "release-lab-releases.json"
    forge = Forge(prev_tarball=archive)
    result = repo.derive("0.29.0", "0.28.1", fixture, forge)
    assert "prev.tar.gz: Not a gzipped file (b'no')\n" in result.stderr
    assert "docker stub" not in result.stderr
    assert result.returncode == 1


# Every branch past selection, with a `docker` that plays both
# containers (#2191): the build places the candidate schema, the proof
# exits as the row says. The schemas are the real lab_pg captures
# test_upgrade_script.py reads.
REAL_SCHEMA = TESTDATA / "lab_pg--0.28.1.sql"
SCHEMA_IN_ARCHIVE = PREV_FILES[2]
CRATE_SQL = Path("crates") / "lab-pg" / "sql"
DERIVED = CRATE_SQL / "lab_pg--0.28.1--0.29.0.sql"


class Played(NamedTuple):
    """A played run: what it answered, its files and its docker calls.

    `root` is the repository the run stood in, as the run named it;
    `pins` the RUST_VERSION and PGRX_VERSION the build was handed.
    """

    result: Derived
    output: str
    placed: str | None
    fragment_left: bool
    calls: list[str]
    root: Path
    pins: str


def played(
    rig: Rig,
    *,
    new_schema: str | Path | None = REAL_SCHEMA,
    fragment: str | None = None,
    proof: str = "0",
    chown: str = "0",
) -> Played:
    """Derive lab_pg 0.29.0 from a real 0.28.1 with the containers played.

    `new_schema` is what the build places, text or a file to copy, None
    for nothing; `fragment`
    a sql/next-data.sql to plant; `proof` and `chown` the statuses of
    the proof and of the chown that hands the work tree back.

    Returns:
        The run, the step output, the derived script where it was
        placed, whether the fragment is still there, each docker call,
        the repository and the build's pins.

    """
    tmp = rig.root
    archive = previous_archive(
        tmp, "pkgroot", PREV_FILES, {SCHEMA_IN_ARCHIVE: REAL_SCHEMA.read_text()}
    )
    repo = Repo(LAB, "0.29.0", [("0.27.0", "0.28.1")], rig=rig)
    log = tmp / "docker.log"
    stubs = {"STUB_LOG": str(log), "STUB_PROOF": proof, "STUB_CHOWN": chown}
    if new_schema is not None:
        candidate = tmp / "lab_pg--0.29.0.sql"
        candidate.write_text(
            new_schema.read_text() if isinstance(new_schema, Path) else new_schema
        )
        stubs["STUB_NEW_SCHEMA"] = str(candidate)
    if fragment is not None:
        (repo.root / CRATE_SQL / "next-data.sql").write_text(fragment)
    output = tmp / "gh-output"
    forge = Forge(archive, docker=DOCKER_PLAYS, output=output, stubs=stubs)
    result = repo.derive("0.29.0", "0.28.1", "release-lab-releases.json", forge)
    derived = repo.root / DERIVED
    pins = Path(f"{log}.pins")
    return Played(
        result,
        output.read_text() if output.exists() else "",
        derived.read_text() if derived.exists() else None,
        (repo.root / CRATE_SQL / "next-data.sql").exists(),
        log.read_text().splitlines() if log.exists() else [],
        repo.root.resolve(),
        pins.read_text() if pins.exists() else "",
    )


def test_a_proven_script_is_placed_and_rides_the_commit(rig: Rig) -> None:
    """Derived, proven, copied into sql/, and named in `files`."""
    run = played(rig)
    assert run.result.returncode == 0, run.result.stderr
    assert f"upgrade path derived and proven: {DERIVED}\n" in run.result.stdout, (
        run.result.stdout
    )
    assert run.placed is not None
    assert run.placed.startswith("\\echo Use ALTER EXTENSION lab_pg UPDATE")
    assert (
        run.placed.splitlines()[2]
        == "-- Derived by release/generate-pgrx-upgrade.sh: 0.28.1 -> 0.29.0."
    )
    assert f"files={RECORD} {DERIVED}\n" == run.output


def test_each_container_gets_its_cell_and_ownership_comes_back(rig: Rig) -> None:
    """Build, proof, then the chown that hands the work tree back."""
    run = played(rig)
    assert run.result.returncode == 0, run.result.stderr
    image = decoded.as_str(
        decoded.as_object(
            decoded.load_toml(generate.BASE_IMAGES.read_bytes())["build"], "[build]"
        )["18"],
        "pg18",
    )
    build, proof, chown = run.calls
    # The work tree is a fresh temporary directory, named where it is
    # handed back.
    handed = re.fullmatch(
        rf"run --rm --volume (\S+):/work {re.escape(image)}"
        rf" chown -R {os.getuid()}:{os.getgid()} /work",
        chown,
    )
    assert handed is not None, chown
    work = handed[1]
    # The halves, their writers and this command's name, in both (#1934).
    halves = " ".join([
        f"--volume {RELEASE / 'pgrx'}:/pgrx:ro",
        *(
            f"--volume {MISE / w}:/opt/org/{w}:ro"
            for w in (
                "findings.sh",
                "workflow-command.sh",
            )
        ),
        "--env ORG_FINDINGS_WRITER=/opt/org/findings.sh",
        "--env MISE_TASK_NAME=generate-pgrx-upgrade",
    ])
    assert build == (
        f"run --rm --env PG=18 --env CRATE_DIR=crates/lab-pg"
        f" --env BUILD_IMAGE={image} --env RUST_VERSION --env PGRX_VERSION"
        f" --volume {run.root}:/src:ro --volume {work}/out:/out {halves}"
        f" {image} bash /pgrx/build-root.sh /pgrx/upgrade-derive.sh"
    )
    assert proof == (
        "run --rm --env PG=18 --env NAME=lab_pg --env PREV=0.28.1 --env NEW=0.29.0"
        f" --volume {work}/prevroot/pkgroot:/prev:ro"
        f" --volume {work}/out/pkgroot:/new:ro --volume {work}:/work:ro {halves}"
        f" {image} bash /pgrx/upgrade-proof.sh"
    )
    # The caller's pins, which the build's `--env` names hand on.
    assert run.pins == "1.97.1 0.19.2\n"
    # The listing, then the predecessor's tarball of this cell.
    listing = "api repos/monumental-archive/under-test/releases --paginate --jq"
    assert run.result.gh == [
        f"{listing} {previous_release.LISTING_JQ}",
        (
            "release download v0.28.1 --repo monumental-archive/under-test"
            f" --pattern lab_pg-0.28.1-pg18-linux-amd64.tar.gz"
            f" --output {work}/prev.tar.gz"
        ),
    ]


def test_a_chown_that_fails_ends_the_run_with_its_status(rig: Rig) -> None:
    """The work tree not handed back is the run's failure, by its status."""
    run = played(rig, chown=str(CHOWN_FAILED))
    assert run.result.returncode == CHOWN_FAILED
    assert not run.output


def test_the_data_fragment_is_folded_in_and_leaves_the_tree(rig: Rig) -> None:
    """sql/next-data.sql rides inside the script and leaves with the commit."""
    run = played(rig, fragment="UPDATE t SET x = 1;\n")
    assert run.result.returncode == 0, run.result.stderr
    assert run.placed is not None
    assert "UPDATE t SET x = 1;" in run.placed
    assert not run.fragment_left
    fragment = CRATE_SQL / "next-data.sql"
    assert f"files={RECORD} {DERIVED} {fragment}\n" == run.output


def test_a_failed_proof_places_nothing(rig: Rig) -> None:
    """The proof's own status ends the run before anything is copied."""
    run = played(rig, proof="3")
    assert run.result.returncode == PSQL_STOPPED
    assert run.placed is None
    assert not run.output


def test_no_candidate_schema_is_refused_by_name(rig: Rig) -> None:
    """A build that wrote no schema stops before the generator."""
    run = played(rig, new_schema=None)
    assert run.result.returncode == 1
    assert run.result.stderr == (
        "generate-pgrx-upgrade: candidate build produced no generated schema"
        " lab_pg--0.29.0.sql\n"
    )
    assert len(run.calls) == 1


def test_a_refused_derivation_stops_before_the_proof(rig: Rig) -> None:
    """The generator's refusal is the run's, naming the upgrade; no proof runs."""
    run = played(
        rig,
        new_schema=REAL_SCHEMA.read_text() + "SELECT $pgrx_floor$ x $pgrx_floor$;\n",
    )
    assert run.result.returncode == 1
    assert run.result.stderr.endswith(
        "generate-pgrx-upgrade: candidate schema lab_pg--0.29.0.sql carries the"
        " reserved $pgrx_floor$ tag; the floor block is packaging, never schema\n"
        "  no upgrade script derived for lab_pg 0.28.1 -> 0.29.0\n"
    )
    assert len(run.calls) == 1
    assert run.placed is None


def test_no_control_file_is_not_applicable(rig: Rig, tmp_path: Path) -> None:
    """A tree tracking no control file skips clean and adds nothing."""
    home = tmp_path / "home"
    root = tmp_path / "repo"
    for d in (home, root):
        d.mkdir()
    git(["init", "-q", "."], root, home, env=rig.env)
    out = tmp_path / "gh-output"
    rig.monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    rig.monkeypatch.chdir(root)
    status = generate.main(["--repo", "a/b", "--version", "1.0.0"])
    stdout, _ = rig.capfd.readouterr()
    assert status == 0
    assert stdout == (
        "no extension control files tracked; pgrx upgrade derivation not applicable\n"
    )
    assert out.read_text() == "files=\n"


# A `gh` that cannot list the releases: its status is the run's.
GH_STATUS = 4


def test_a_failed_release_listing_ends_with_its_status(rig: Rig) -> None:
    """A forge that did not answer is never a first publish."""
    repo = Repo(DEMO, "1.1.0", [("1.0.0", "1.0.1")], rig=rig)
    refused = Forge(stubs={"STUB_STATUS": str(GH_STATUS)})
    result = repo.derive("1.1.0", "1.0.1", "stele-releases.json", refused)
    recorded = (repo.root / RECORD).exists()
    assert result.returncode == GH_STATUS
    assert (result.stdout, result.stderr) == ("", "HTTP 502\n")
    assert not recorded


def test_a_manifest_the_graph_disagrees_with_is_noted(rig: Rig) -> None:
    """The pre-bump manifest is cross-checked, and only noted."""
    repo = Repo(DEMO, "1.1.0", [("1.0.0", "1.0.1")], rig=rig)
    result = repo.derive("1.1.0", "1.0.0", "stele-releases.json")
    assert (
        "NOTE: manifest carried 1.0.0 but the upgrade graph reaches 1.0.1\n"
    ) in result.stdout
    assert result.returncode == 0, result.stderr


def test_a_manifest_with_no_graph_version_below_is_noted(rig: Rig) -> None:
    """A graph with nothing below the version reaches no head to compare."""
    repo = Repo(DEMO, "1.0.0", [("1.0.0", "1.0.1")], rig=rig)
    result = repo.derive("1.0.0", "0.9.0", "stele-releases.json")
    said = recorded(repo.root)
    assert result.returncode == 0, result.stderr
    assert result.stdout == said + (
        "NOTE: manifest carried 0.9.0 but the upgrade graph reaches \n"
        "no non-draft release carries any demo_pg tarball; first publish of this"
        " extension, no upgrade path needed\n"
    )


def test_an_extension_with_no_predecessor_leaves_the_next_to_derive(
    rig: Rig,
) -> None:
    """The first extension's first publish does not end the walk.

    Each extension's passed-over NOTEs name its own graph's versions
    alone. The second, edtf_postgres, reaches its download, which the
    stub forge refuses.
    """
    repo = Repo(EDTF, "1.3.1", EDTF_EDGES, rig=rig)
    first = repo.root / "crates" / "aaa-pg"
    (first / "sql").mkdir(parents=True)
    (first / "aaa_pg.control").write_text("default_version = '1.3.1'\n")
    (first / "sql" / "aaa_pg--1.0.0--1.1.0.sql").write_text("")
    git(["add", "-A"], repo.root, repo.home, env=rig.env)
    result = repo.derive("1.3.1", "1.3.0", "edtf-releases.json")
    said = recorded(repo.root)
    assert result.returncode == 1
    assert result.stdout == said + (
        "NOTE: aaa_pg 1.1.0 is in the upgrade graph but no non-draft release\n"
        "      carries its tarballs; not installable, trying the next older version\n"
        "no non-draft release carries any aaa_pg tarball; first publish of this"
        " extension, no upgrade path needed\n"
        "NOTE: edtf_postgres 1.3.0 is in the upgrade graph but no non-draft release\n"
        "      carries its tarballs; not installable, trying the next older version\n"
        "NOTE: deriving edtf_postgres from 1.2.3, the newest installable published\n"
        "      version; graph head 1.3.0 is not installable\n"
        "deriving edtf_postgres: 1.2.3 -> 1.3.1 (pg18)\n"
    )


def test_a_release_with_no_mapped_major_is_refused_by_name(rig: Rig) -> None:
    """Tarballs only for a major the mapping does not carry: refused."""
    listing: list[dict[str, object]] = [
        {
            "assets": [{"name": "lab_pg-1.2.4-pg13-linux-amd64.tar.gz"}],
            "draft": False,
            "tag_name": "v1.2.4",
        }
    ]
    fixture = rig.root / "listing.json"
    fixture.write_text(json.dumps(listing))
    repo = Repo(LAB, "1.2.5", [("1.2.3", "1.2.4")], rig=rig)
    result = repo.derive("1.2.5", "1.2.4", str(fixture))
    assert result.returncode == 1
    assert result.stderr == (
        "generate-pgrx-upgrade: v1.2.4 shipped lab_pg tarballs, but none for a"
        " PG major the base-image mapping carries\n"
    )


# The build's root half and its floor template, out of the workflow
# since #1380: the tracked scripts the container runs.
BUILD_ROOT = RELEASE / "pgrx" / "build-root.sh"
# The derivation's proof (#2191).
PROOF = RELEASE / "pgrx" / "upgrade-proof.sh"
FLOOR_SQL = RELEASE / "pgrx" / "floor.sql.in"
HEADER_PIN = '"postgresql-server-dev-${PG}=${server}"'
SERVER_UNCHANGED = '[[ ${after} == "${server}" ]] || {'
DPKG_STUB = """#!/usr/bin/env bash
# dpkg-query -W -f=<fmt> <pkg>: answer the server version on record.
cat "${STUB_STATE}"
"""
APT_CACHE_STUB = """#!/usr/bin/env bash
# apt-cache show <pkg>=<version>: served iff it is in the served list.
grep -qxF -- "$2" "${STUB_SERVED}"
"""
APT_GET_STUB = """#!/usr/bin/env bash
# apt-get install ...: record the arguments; an unpinned dependency
# drags the server to STUB_MOVE_TO when that is set.
printf '%s\\n' "$@" >> "${STUB_ARGS}"
if [[ -n ${STUB_MOVE_TO:-} ]]; then
  printf '%s' "${STUB_MOVE_TO}" > "${STUB_STATE}"
fi
"""


def header_install(text: str) -> list[str]:
    """Cut the header install out of a site, indentation and comments off.

    Returns:
        The lines from the server read to the close of the
        server-unchanged check. Extracted from the shipped bytes, so a
        site that drifts from the other, or loses the check, fails here
        rather than in a release.

    """
    lines = [line.strip() for line in text.splitlines()]
    start = next(
        i for i, line in enumerate(lines) if line.startswith("server=$(dpkg-query")
    )
    end = next(i for i in range(start, len(lines)) if lines[i] == "}")
    return [line for line in lines[start : end + 1] if not line.startswith("#")]


def run_header_install(
    served: list[str], move_to: str = "", *, rig: Rig
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the shipped block against stub dpkg-query, apt-cache, apt-get.

    Returns:
        The completed process and the arguments apt-get received.

    """
    # Both sites source the canon's writer of findings (#1934), which
    # brings its writer of workflow commands (#1660), before this block;
    # the cut-out block is given it the same way.
    writer = MISE / "findings.sh"
    block = f'. "{writer}"\n' + "\n".join(header_install(BUILD_ROOT.read_text()))
    tmp = rig.root
    bin_dir = tmp / "bin"
    for name, body in (
        ("dpkg-query", DPKG_STUB),
        ("apt-cache", APT_CACHE_STUB),
        ("apt-get", APT_GET_STUB),
    ):
        rig.store.plant(bin_dir / name, body)
    (tmp / "state").write_text("18.6-1.pgdg120+1")
    (tmp / "served").write_text("".join(f"{s}\n" for s in served))
    (tmp / "args").write_text("")
    environ = rig.env(
        PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        PG="18",
        BUILD_IMAGE="postgres:18-bookworm@sha256:planted",
        STUB_STATE=str(tmp / "state"),
        STUB_SERVED=str(tmp / "served"),
        STUB_ARGS=str(tmp / "args"),
        STUB_MOVE_TO=move_to,
        # The name the derivation's build container gives its findings.
        MISE_TASK_NAME="generate-pgrx-upgrade",
    )
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", block],
        env=environ,
        capture_output=True,
        text=True,
    )
    return result, (tmp / "args").read_text().splitlines()


# Headers at exactly the server the pinned image carries (#1157).
#
# November's minors: apt served 18.7 headers into an 18.6 image, and
# the library linked against `heap_datum_check`, which the image's
# server does not export. The build leg and the derivation's candidate
# build share the one block, release/pgrx/build-root.sh's (#2191).
def test_the_root_half_pins_the_headers_and_checks_the_server() -> None:
    """The root half names the pinned headers and the unchanged check."""
    text = BUILD_ROOT.read_text()
    block = "\n".join(header_install(text))
    assert HEADER_PIN in block
    assert SERVER_UNCHANGED in block
    assert '"postgresql-server-dev-${PG}" ' not in text
    # The image the remedy names reaches each container: the build
    # leg's docker run is release/pgrx/build-in-container.sh (#1660),
    # the derivation's is asserted by test_pkgroot_and_nothing_else.
    container = RELEASE / "pgrx" / "build-in-container.sh"
    assert "--env BUILD_IMAGE" in container.read_text()


def test_install_line_carries_the_clang_driver_and_llvm() -> None:
    """A pgrx 0.20 build needs a clang driver and llvm-ar (#1847).

    Its bindgen step needs the `clang` and the `llvm-ar` of the
    `libclang` release it binds through. The packages are
    unversioned, so all three follow the image's default LLVM.
    """
    block = header_install(BUILD_ROOT.read_text())
    start = next(
        i for i, line in enumerate(block) if line.startswith("apt-get install")
    )
    end = next(i for i in range(start, len(block)) if not block[i].endswith("\\"))
    words = " ".join(line.removesuffix("\\") for line in block[start : end + 1]).split()
    for package in ("clang", "llvm", "libclang-dev"):
        assert package in words


def test_installs_the_headers_at_the_server_version(rig: Rig) -> None:
    """Every minor served, the image's own is the one installed."""
    result, args = run_header_install(
        [
            "postgresql-server-dev-18=18.4-1.pgdg120+1",
            "postgresql-server-dev-18=18.6-1.pgdg120+1",
            "postgresql-server-dev-18=18.7-1.pgdg120+1",
        ],
        rig=rig,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "postgresql-server-dev-18=18.6-1.pgdg120+1" in args
    assert "postgresql-server-dev-18" not in args


def test_refuses_with_the_remedy_when_apt_dropped_the_headers(rig: Rig) -> None:
    """The skew is a red with its cause and its fix in it."""
    result, args = run_header_install(
        ["postgresql-server-dev-18=18.7-1.pgdg120+1"], rig=rig
    )
    assert result.returncode == 1
    assert result.stderr == (
        "::error::generate-pgrx-upgrade: image"
        " postgres:18-bookworm@sha256:planted carries server"
        " 18.6-1.pgdg120+1; the apt repository no longer serves its"
        " headers — move the image pin in docker/pgrx-base-images.toml\n"
    )
    assert args == NOTHING


def test_refuses_a_build_that_moved_the_server(rig: Rig) -> None:
    """An install that upgrades the server is caught after the fact."""
    result, _ = run_header_install(
        ["postgresql-server-dev-18=18.6-1.pgdg120+1"],
        move_to="18.7-1.pgdg120+1",
        rig=rig,
    )
    assert result.returncode == 1
    assert result.stderr == (
        "::error::generate-pgrx-upgrade: the build moved the server"
        " from 18.6-1.pgdg120+1 to 18.7-1.pgdg120+1\n"
    )


def floor_template() -> str:
    """Read the floor block's template the build fills (#1274, #1380).

    Returns:
        release/pgrx/floor.sql.in as floor.sh reads it, `$(cat ...)`,
        trailing newline off: the shipped bytes, never a copy of them.

    """
    return FLOOR_SQL.read_text().rstrip("\n")


def fill(template: str, num: int, xy: str) -> str:
    """Fill the template the way the build does, field by field.

    Returns:
        The DO block a build at server `xy` (`num`) would prepend.

    """
    for field, value in (
        ("@NUM@", str(num)),
        ("@XY@", xy),
        ("@EXT@", FLOOR_EXT),
        ("@VERSION@", FLOOR_VERSION),
    ):
        template = template.replace(field, value)
    return template


# Where Debian's packages, and so the runner's image, install PostgreSQL,
# the service disabled: these rows start a server of their own on a
# private socket.
DEBIAN = Path("/usr/lib/postgresql")
LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="Debian's layout of Postgres is Linux's"
)


def postgres_bindir(installed: Path) -> Path:
    """Find the newest Postgres under Debian's `<major>/bin` layout.

    Returns:
        The newest major's bin directory.

    Raises:
        MissingToolError: no major under `installed` has a server.

    """

    def major(initdb: Path) -> int:
        return int(initdb.parent.parent.name)

    newest = max(installed.glob("*/bin/initdb"), key=major, default=None)
    if newest is None:
        raise support.MissingToolError(f"no Postgres: no {installed}/*/bin/initdb")
    return newest.parent


def test_the_newest_major_is_the_one_started(tmp_path: Path) -> None:
    """By number, so 18 is newer than 9; a major with no server is not one."""
    for major in ("9", "18", "17"):
        (tmp_path / major / "bin").mkdir(parents=True)
        (tmp_path / major / "bin" / "initdb").touch()
    (tmp_path / "19" / "bin").mkdir(parents=True)
    assert postgres_bindir(tmp_path) == tmp_path / "18" / "bin"


def test_a_machine_with_no_postgres_is_red_by_name(tmp_path: Path) -> None:
    """The refusal says what was looked for, and where (#3633)."""
    with pytest.raises(support.MissingToolError) as raised:
        postgres_bindir(tmp_path)
    assert str(raised.value) == f"no Postgres: no {tmp_path}/*/bin/initdb"


FLOOR_EXT = "demo_ext"
FLOOR_VERSION = "9.8.7"


# The template carries every field the build fills, and its tag.
def test_every_field_and_the_tag() -> None:
    """Each placeholder is there, and none survives the fill."""
    template = floor_template()
    for field in ("@NUM@", "@XY@", "@EXT@", "@VERSION@"):
        assert field in template
    assert template.startswith("DO $pgrx_floor$\n")
    assert template.endswith("\n$pgrx_floor$;")
    assert "@" not in fill(template, 180007, "18.7")


@dataclass(frozen=True)
class PgServer:
    """A throwaway server from the gate's own Postgres, shared by the rows."""

    bindir: Path
    sock: Path
    num: int
    version: str

    def needs(self, major: int, what: str) -> None:
        """Refuse a row that asks the server for what a later major brought.

        Raises:
            LackingError: the machine's Postgres is older than `major`.

        """
        if self.num < major * 10000:
            raise machine.LackingError(
                f"{what} came with Postgres {major}, and this row needs it: this"
                f" machine has {self.version}"
            )

    def psql(
        self, sql: str, database: str = "postgres"
    ) -> subprocess.CompletedProcess[str]:
        """Run one command string in a database of the throwaway server.

        Returns:
            The completed process; stderr carries any WARNING or ERROR.

        """
        return psql(self.bindir, self.sock, "-d", database, "-c", sql)


def psql(bindir: Path, sock: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run psql against the server on `sock`, as `postgres`.

    Returns:
        The completed process.

    """
    return subprocess.run(
        [
            str(bindir / "psql"),
            *("-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1"),
            *("-h", str(sock), "-U", "postgres"),
            *args,
        ],
        capture_output=True,
        text=True,
    )


# The user Debian's packages make, which a server runs as where the row is
# root's: initdb and the server refuse root.
OWNER = "postgres"


def server_command(program: Path, home: Path, *args: str) -> list[str]:
    """Spell a command on the server whose files are in `home`.

    Returns:
        initdb or pg_ctl, as a user it does not refuse.

    """
    as_owner = ["runuser", "-u", OWNER, "--"] if machine.is_root() else []
    return [*as_owner, str(program), "-D", str(home / "data"), *args]


@pytest.mark.parametrize("program", ["initdb", "pg_ctl"])
@pytest.mark.parametrize(
    ("root", "owner"), [(True, ["runuser", "-u", "postgres", "--"]), (False, [])]
)
def test_a_server_is_never_started_as_root(
    program: str, owner: list[str], monkeypatch: pytest.MonkeyPatch, *, root: bool
) -> None:
    """Root hands both programs to the user Debian made; any other runs them."""
    monkeypatch.setattr(machine, "is_root", lambda: root)
    command = server_command(Path("/pg/bin") / program, Path("/pg/home"), "-w")
    assert command == [*owner, f"/pg/bin/{program}", "-D", "/pg/home/data", "-w"]


@pytest.fixture(scope="module")
def live_server() -> Iterator[PgServer]:
    """Start a throwaway server on a private socket, no TCP; stop it after.

    One per module, as its rows share it. Its databases are UTF8 and of
    the C locale, which every encoding goes with, whatever the machine's.
    Its directory is no `tmp_path`: pytest keeps those in one that only the
    user who runs the rows may enter.

    Yields:
        The running server.

    """
    bindir = postgres_bindir(DEBIAN)
    with tempfile.TemporaryDirectory(prefix="pg-") as made:
        tmp = Path(made)
        if machine.is_root():
            shutil.chown(tmp, OWNER)
        yield from served(bindir, tmp)


def served(bindir: Path, tmp: Path) -> Iterator[PgServer]:
    """Run a server whose files and socket are in `tmp`.

    Yields:
        The running server.

    """
    initdb, pg_ctl = bindir / "initdb", bindir / "pg_ctl"
    how = ("-A", "trust", "-U", "postgres", "-N", "--encoding", "UTF8", "--no-locale")
    opts = f"-c listen_addresses= -k {tmp}"
    start = ("-o", opts, "-w", "-l", str(tmp / "log"), "start")
    for command in (
        server_command(initdb, tmp, *how),
        server_command(pg_ctl, tmp, *start),
    ):
        subprocess.run(command, cwd=tmp, check=True, capture_output=True)
    try:
        shown = psql(
            *(bindir, tmp, "-d", "postgres"),
            *("-c", "SHOW server_version_num", "-c", "SHOW server_version"),
        )
        num, version = shown.stdout.splitlines()
        yield PgServer(bindir, tmp, int(num), version)
    finally:
        subprocess.run(
            server_command(pg_ctl, tmp, "-m", "immediate", "stop"),
            cwd=tmp,
            capture_output=True,
        )


# The floor block alone, against a live server (#1274, #3959).
#
# The gate's own server stands in for the one a person installs on:
# a floor set above its version is the older-server case and must
# warn with the exact sentence; a floor at its version is the build's
# own server and must say nothing. A database of any encoding but UTF8
# is refused, whatever the server's version.


def block(num: int) -> str:
    """Fill the shipped template with a floor of `num`.

    Returns:
        The DO block, its X.Y derived from `num` as the build does.

    """
    xy = f"{num // 10000}.{num % 10000}"
    return fill(floor_template(), num, xy)


@LINUX
def test_below_the_floor_warns_with_the_sentence(live_server: PgServer) -> None:
    """A server one minor older than the build's warns, exactly."""
    floor = live_server.num + 1
    xy = f"{floor // 10000}.{floor % 10000}"
    result = live_server.psql(block(floor))
    assert result.returncode == 0, result.stderr
    assert (
        f"WARNING:  {FLOOR_EXT} {FLOOR_VERSION} was built against PostgreSQL"
        f" {xy}; this server is {live_server.version}. If loading fails below,"
        f" update PostgreSQL to {xy} or newer.\n"
    ) == result.stderr


@LINUX
def test_at_the_floor_is_silent(live_server: PgServer) -> None:
    """The build's own server prints nothing."""
    result = live_server.psql(block(live_server.num))
    assert (result.returncode, result.stderr) == (0, "")


@LINUX
def test_above_the_floor_is_silent(live_server: PgServer) -> None:
    """A newer server than the build's prints nothing."""
    result = live_server.psql(block(live_server.num - 1))
    assert (result.returncode, result.stderr) == (0, "")


@LINUX
@pytest.mark.parametrize("encoding", ["LATIN1", "SQL_ASCII"])
def test_a_database_of_another_encoding_is_refused(
    live_server: PgServer, encoding: str
) -> None:
    """The script ends there, in words that name both encodings (#3959)."""
    created = live_server.psql(
        f"CREATE DATABASE {encoding} ENCODING '{encoding}' TEMPLATE template0"
    )
    assert created.returncode == 0, created.stderr
    result = live_server.psql(block(live_server.num + 1), encoding.lower())
    assert result.returncode == 1
    assert result.stderr == (
        f"ERROR:  {FLOOR_EXT} {FLOOR_VERSION} needs a database whose encoding is"
        f" UTF8; the encoding of this one is {encoding}.\n"
        "CONTEXT:  PL/pgSQL function inline_code_block line 4 at RAISE\n"
    )


PSQL_ERROR = "ERROR:  permission denied for table pg_depend\n"

# Answers the proof's psql calls the way the real one does: a read of
# the members lists the row's file for the database, one a line,
# detaching them answers how many there are, and `error` prints psql's
# own message and exits 3 only under ON_ERROR_STOP (0 without it, as the
# real psql does).
PSQL_STUB = """#!/usr/bin/env bash
printf '%s\\n' "${*//$'\\n'/ }" >> "${STUB_LOG}"
db='' cmd='' stop=0
while (($#)); do
  case $1 in
    -d) db=$2; shift ;;
    -c) cmd=$2; shift ;;
    -v) [[ $2 == ON_ERROR_STOP=1 ]] && stop=1; shift ;;
  esac
  shift
done
if [[ ${cmd} == *pg_depend* ]]; then
  if [[ $(< "${STUB_ROWS}/${db}") == error ]]; then
    printf '%s' "${STUB_ERROR}" >&2
    ((stop)) && exit 3
    exit 0
  fi
  if [[ ${cmd} == *DELETE* ]]; then
    grep -c '' "${STUB_ROWS}/${db}"
  else
    cat "${STUB_ROWS}/${db}"
  fi
elif [[ ${cmd} == *extversion* ]]; then
  echo "${NEW}"
fi
exit 0
"""

# Writes the row's members as a dump. With the option in its help, a
# dump opens with the key it is handed, or a random one; without it, the
# option is refused, as an older minor's pg_dump refuses it.
PG_DUMP_STUB = """#!/usr/bin/env bash
if [[ $1 == --help ]]; then
  printf '%s' "${STUB_HELP}"
  exit 0
fi
key=${RANDOM}${RANDOM}
for arg in "$@"; do
  if [[ ${arg} == --restrict-key=* ]]; then
    [[ -n ${STUB_HELP} ]] || exit 1
    key=${arg#*=}
  fi
done
[[ -z ${STUB_HELP} ]] || echo "\\\\restrict ${key}"
cat "${STUB_ROWS}/${*: -1}"
"""
RESTRICT_HELP = "  --restrict-key=RESTRICT_KEY  use provided string as key\n"

# Runs the phase the proof hands it, as the postgres user would: what
# follows `-s SHELL` is the script and its phase.
SU_STUB = """#!/usr/bin/env bash
while (($#)) && [[ $1 != -s ]]; do shift; done
shift 2
exec bash "$@"
"""

TRUE_STUB = "#!/usr/bin/env bash\nexit 0\n"

ROW_A = "CREATE FUNCTION public.a() RETURNS void;\n"
ROW_B = "CREATE TYPE public.b;\n"


def rooted_proof(root: Path) -> Path:
    """Write the shipped proof with its container paths moved under `root`.

    One pass, never a replace() per prefix: on Linux the scratch root is
    itself under /tmp/, so a later replace() rewrote the paths an
    earlier one produced (/tmp/x/tmp/x/usr/...) and no stand-in was
    found. The Mac's /var/folders root hid it. The prefixes are
    Postgres's own, the proof's scratch and the work directory.

    Returns:
        The script to run.

    """
    (root / "tmp").mkdir()
    container = re.compile(r"/(?:usr/lib/postgresql|usr/share/postgresql|tmp|work)/")

    def rooted(m: re.Match[str]) -> str:
        return f"{root}{m.group(0)}"

    proof = root / "upgrade-proof.sh"
    proof.write_text(container.sub(rooted, PROOF.read_text()))
    return proof


# upgrade-proof.sh with a stand-in psql, one row per outcome (#1324).
#
# The shipped script runs as written but for its container paths, since
# the rows run on the host. `su` runs the phase it is handed; `cp`,
# `createdb` and the server binaries stand in as no-ops; psql and
# pg_dump answer from the row's files.
def run_proof(
    upgraded: str, fresh: str, *phase: str, rig: Rig, usage: str = RESTRICT_HELP
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the shipped upgrade-proof.sh against the given members.

    `phase` is the script's argument, none for the root sequence, and
    `usage` what pg_dump's help says.

    Returns:
        The completed run, and the argument line of every psql call.

    """
    root = rig.root
    bin_dir = root / "stubs"
    server = root / "usr" / "lib" / "postgresql" / "18" / "bin"
    rows = root / "rows"
    rows.mkdir()
    for path, body in (
        (bin_dir / "psql", PSQL_STUB),
        (bin_dir / "pg_dump", PG_DUMP_STUB),
        (bin_dir / "su", SU_STUB),
        (bin_dir / "cp", TRUE_STUB),
        (bin_dir / "createdb", TRUE_STUB),
        (server / "initdb", TRUE_STUB),
        (server / "pg_ctl", TRUE_STUB),
    ):
        rig.store.plant(path, body)
    (rows / "upgraded").write_text(upgraded)
    (rows / "fresh").write_text(fresh)
    proof = rooted_proof(root)
    log = root / "psql.log"
    environ = hermetic_env(
        root,
        PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        PG="18",
        NAME="demo_ext",
        PREV="1.0.0",
        NEW="1.1.0",
        STUB_LOG=str(log),
        STUB_ROWS=str(rows),
        STUB_ERROR=PSQL_ERROR,
        STUB_HELP=usage,
        # The writer the real run mounts and names (#1660, #1934),
        # and the name the derivation gives its findings.
        ORG_FINDINGS_WRITER=str(MISE / "findings.sh"),
        MISE_TASK_NAME="generate-pgrx-upgrade",
        env=rig.env,
    )
    result = subprocess.run(
        ["bash", str(proof), *phase],
        env=environ,
        capture_output=True,
        text=True,
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return result, calls


def unsound(name: str, version: str) -> str:
    """Name the proof's finding on a catalog that differs.

    Returns:
        The one line it writes to stderr.

    """
    return (
        f"::error::generate-pgrx-upgrade: upgraded {name} catalog differs from a"
        f" fresh {version} install — the derived script is unsound; see the diff"
        " above\n"
    )


def test_an_sql_error_stops_the_step_with_psqls_message(rig: Rig) -> None:
    """The step stops with psql's own status and message."""
    result, _ = run_proof("error", ROW_A + ROW_B, rig=rig)
    assert result.returncode == PSQL_STOPPED
    assert result.stderr == PSQL_ERROR
    assert "proof:" not in result.stdout
    assert "::error::" not in result.stdout


@pytest.mark.parametrize(
    ("empty", "upgraded", "fresh"),
    [
        ("upgraded", "", ROW_A + ROW_B),
        ("fresh", ROW_A + ROW_B, ""),
    ],
)
def test_a_database_with_no_member_is_refused_by_name(
    empty: str, upgraded: str, fresh: str, rig: Rig
) -> None:
    """Either database's empty read fails with the exact message."""
    result, _ = run_proof(upgraded, fresh, rig=rig)
    assert result.returncode == 1
    assert result.stderr == (
        f"::error::generate-pgrx-upgrade: the {empty} database has no member"
        " of demo_ext — the proof read nothing\n"
    )


@pytest.mark.parametrize("usage", [RESTRICT_HELP, ""], ids=["key", "no-key"])
def test_equal_dumps_pass_with_the_member_count(usage: str, rig: Rig) -> None:
    """The success line says how many members it compared.

    A pg_dump that writes a random key is handed a fixed one, and one
    that has no such option is not handed it.
    """
    result, _ = run_proof(ROW_A + ROW_B, ROW_A + ROW_B, rig=rig, usage=usage)
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == (
        "proof: demo_ext 1.0.0 -> 1.1.0 upgraded catalog identical"
        " to fresh install (2 members)\n"
    )


def test_different_dumps_fail_with_the_diff(rig: Rig) -> None:
    """A differing catalog is refused, its diff above the finding."""
    result, _ = run_proof(ROW_A, ROW_A + ROW_B, rig=rig)
    assert result.returncode == 1
    assert "+" + ROW_B in result.stdout
    assert result.stderr == unsound("demo_ext", "1.1.0")


def test_every_psql_call_stops_on_error(rig: Rig) -> None:
    """No psql in the proof can fail and exit 0."""
    _, calls = run_proof(ROW_A + ROW_B, ROW_A + ROW_B, rig=rig)
    assert len(calls) == 8, calls
    for call in calls:
        assert call.startswith("-v ON_ERROR_STOP=1 "), call


def test_an_unknown_phase_is_refused_by_name(rig: Rig) -> None:
    """A phase the proof does not have is a usage error, named."""
    result, calls = run_proof(ROW_A, ROW_A, "migrate", rig=rig)
    assert result.returncode == support.USAGE
    assert result.stderr == (
        "::error::generate-pgrx-upgrade: unknown phase 'migrate' (create or compare)\n"
    )
    assert calls == []


# The proof's compare phase on the gate's own Postgres (#3809): a
# hand-written extension is installed at version 1 and upgraded, and
# compared with a fresh install of version 2.
@pytest.fixture
def proof_server(live_server: PgServer) -> Iterator[PgServer]:
    """Give a row the two databases' names, and drop the databases after.

    Yields:
        The module's server.

    """
    yield live_server
    for name in ("upgraded", "fresh"):
        dropped = live_server.psql(f"DROP DATABASE IF EXISTS {name}")
        assert dropped.returncode == 0, dropped.stderr


# An extension of two members, and what a script sets on each.
OPEN = """CREATE TABLE t (a text);
CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'SELECT 1';
"""
GRANTS = """GRANT SELECT ON t TO PUBLIC;
REVOKE EXECUTE ON FUNCTION f() FROM PUBLIC;
"""


def compare(
    server: PgServer, rig: Rig, old: str, new: str, upgrade: str
) -> subprocess.CompletedProcess[str]:
    """Run the shipped compare phase on `probe`, a hand-written extension.

    `old` and `new` are the install scripts of versions 1 and 2, and
    `upgrade` the script between them.

    Returns:
        The completed phase.

    """
    server.needs(18, "extension_control_path")
    # The server reads these, so they are where its own user may.
    control = server.sock / rig.root.name
    extension = control / "extension"
    extension.mkdir(parents=True)
    for name, text in (
        ("probe.control", "relocatable = true\n"),
        ("probe--1.sql", old),
        ("probe--2.sql", new),
        ("probe--1--2.sql", upgrade),
    ):
        (extension / name).write_text(text)
    environ = rig.env(
        PATH=f"{server.bindir}{os.pathsep}{os.environ['PATH']}",
        PGHOST=str(server.sock),
        PGUSER="postgres",
        PGOPTIONS=f"-c extension_control_path=$system:{control}",
        PG=server.version.split(".")[0],
        NAME="probe",
        PREV="1",
        NEW="2",
        ORG_FINDINGS_WRITER=str(MISE / "findings.sh"),
        MISE_TASK_NAME="generate-pgrx-upgrade",
    )
    create = ["psql", "-d", "upgraded", "-c", "CREATE EXTENSION probe VERSION '1'"]
    for command in (["createdb", "upgraded"], create):
        subprocess.run(command, env=environ, check=True, capture_output=True)
    return subprocess.run(
        ["bash", str(rooted_proof(rig.root)), "compare"],
        env=environ,
        capture_output=True,
        text=True,
    )


def differing(printed: str) -> list[str]:
    """List the lines a unified diff takes out and puts in.

    Returns:
        Those lines, the two file headers and the blank ones left out.

    """
    return [
        line
        for line in printed.splitlines()
        if line[:1] in {"-", "+"} and line[:3] not in {"---", "+++"} and line[1:]
    ]


def test_a_server_too_old_for_the_proof_is_red_by_name(rig: Rig) -> None:
    """The major it needs and the machine's, before anything is asked of it."""
    sixteen = PgServer(Path("/pg/bin"), rig.root, 160015, "16.15 (Ubuntu)")
    with pytest.raises(machine.LackingError) as raised:
        compare(sixteen, rig, OPEN, OPEN, "")
    assert str(raised.value) == (
        "extension_control_path came with Postgres 18, and this row needs it:"
        " this machine has 16.15 (Ubuntu)"
    )


@LINUX
def test_the_proof_is_red_on_a_table_default_a_view_and_a_comment_that_differ(
    proof_server: PgServer, rig: Rig
) -> None:
    """An empty upgrade between versions that differ in all three is refused."""
    old = """CREATE TABLE t (a text DEFAULT 'x  y');
CREATE VIEW v AS SELECT 'p  q'::text AS c;
COMMENT ON TABLE t IS 'one  two';
"""
    result = compare(proof_server, rig, old, old.replace("  ", " "), "")
    assert (result.returncode, result.stderr) == (1, unsound("probe", "2"))
    assert differing(result.stdout) == [
        "-    a text DEFAULT 'x  y'::text",
        "+    a text DEFAULT 'x y'::text",
        "-COMMENT ON TABLE public.t IS 'one  two';",
        "+COMMENT ON TABLE public.t IS 'one two';",
        "- SELECT 'p  q'::text AS c;",
        "+ SELECT 'p q'::text AS c;",
    ]


@LINUX
def test_the_proof_is_red_on_a_privilege_the_script_set(
    proof_server: PgServer, rig: Rig
) -> None:
    """What an extension's script grants is compared, a table and a function."""
    result = compare(proof_server, rig, OPEN, OPEN + GRANTS, "")
    assert (result.returncode, result.stderr) == (1, unsound("probe", "2"))
    statements = [line for line in differing(result.stdout) if line[1:3] != "--"]
    assert statements == [
        "+REVOKE ALL ON FUNCTION public.f() FROM PUBLIC;",
        "+GRANT SELECT ON TABLE public.t TO PUBLIC;",
    ]


@LINUX
def test_the_proof_is_red_on_a_privilege_set_on_no_member(
    proof_server: PgServer, rig: Rig
) -> None:
    """A script can set one on an object its extension does not own."""
    revoke = "REVOKE EXECUTE ON FUNCTION pg_catalog.pg_sleep(float8) FROM PUBLIC;"
    result = compare(proof_server, rig, OPEN, OPEN + revoke, "")
    assert (result.returncode, result.stderr) == (1, unsound("probe", "2"))
    statements = [line for line in differing(result.stdout) if line[1:3] != "--"]
    assert statements == [
        "+REVOKE ALL ON FUNCTION pg_catalog.pg_sleep(double precision) FROM PUBLIC;"
    ]


@LINUX
def test_the_proof_holds_an_upgrade_that_makes_the_same_grants(
    proof_server: PgServer, rig: Rig
) -> None:
    """A privilege both installs hold is no difference."""
    result = compare(proof_server, rig, OPEN, OPEN + GRANTS, GRANTS)
    assert (result.returncode, result.stderr) == (0, ""), result.stdout


@LINUX
def test_the_proof_is_red_on_a_member_the_upgrade_dropped_from_the_extension(
    proof_server: PgServer, rig: Rig
) -> None:
    """The function is still in the database, and no longer the extension's."""
    result = compare(
        proof_server, rig, OPEN, OPEN, "ALTER EXTENSION probe DROP FUNCTION f();"
    )
    assert (result.returncode, result.stderr) == (1, unsound("probe", "2"))
    assert differing(result.stdout) == ['+(function,public,,"public.f()")']


@LINUX
def test_the_proof_is_red_on_a_configuration_table_one_install_marks(
    proof_server: PgServer, rig: Rig
) -> None:
    """The table and the condition its rows are dumped by are both compared."""
    mark = "SELECT pg_catalog.pg_extension_config_dump('t', 'WHERE a IS NULL');"
    result = compare(proof_server, rig, OPEN, OPEN + mark, "")
    assert (result.returncode, result.stderr) == (1, unsound("probe", "2"))
    assert differing(result.stdout) == [
        '-    "extconfig": null,',
        '+    "extconfig": {',
        '+        "t": "WHERE a IS NULL"',
        "+    },",
    ]


@LINUX
def test_the_proof_holds_an_upgrade_that_creates_in_another_order(
    proof_server: PgServer, rig: Rig
) -> None:
    """The order members were created in is no difference."""
    table = "CREATE TABLE t (a int);\n"
    pair = "CREATE TYPE pair AS (x int, y int);\n"
    less = """CREATE FUNCTION less(pair, pair) RETURNS bool
    LANGUAGE sql IMMUTABLE AS 'SELECT $1.x < $2.x';
"""
    total = """CREATE FUNCTION total(int, int) RETURNS int
    LANGUAGE sql IMMUTABLE AS 'SELECT $1 + $2';
"""
    view = "CREATE VIEW v AS SELECT a FROM t;\n"
    operator = (
        "CREATE OPERATOR <<< (LEFTARG = pair, RIGHTARG = pair, FUNCTION = less);\n"
    )
    aggregate = "CREATE AGGREGATE totals(int) (SFUNC = total, STYPE = int);\n"
    index = "CREATE INDEX t_a ON t (a);\n"
    comment = "COMMENT ON VIEW v IS 'every a';\n"
    grant = "GRANT SELECT ON v TO PUBLIC;\n"
    made = [pair, less, total, view, operator, aggregate, index, comment, grant]
    another = [index, total, aggregate, view, grant, comment, pair, less, operator]
    result = compare(proof_server, rig, table, table + "".join(made), "".join(another))
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    assert result.stdout == (
        "proof: probe 1 -> 2 upgraded catalog identical to fresh install (12 members)\n"
    )


@LINUX
def test_the_proof_refuses_an_extension_with_no_member(
    proof_server: PgServer, rig: Rig
) -> None:
    """Two installs that made nothing are not a proof."""
    result = compare(proof_server, rig, "", "", "")
    assert result.returncode == 1
    assert result.stderr == (
        "::error::generate-pgrx-upgrade: the upgraded database has no member of"
        " probe — the proof read nothing\n"
    )


# What the derivation reads and makes of its own, in process.
def test_a_line_said_reaches_the_log_before_a_child_writes(
    flushed: Callable[[], support.Flushed],
) -> None:
    """Each line is flushed as it is said, ahead of a child's own output."""
    out = flushed()
    generate.say("deriving lab_pg")
    assert out.at == ["deriving lab_pg\n"]


def test_the_work_tree_holds_the_builds_output_directory() -> None:
    """The build's /out mount is made before the build, by this step."""
    work = generate.work_dir()
    made = [p.name for p in work.iterdir()]
    shutil.rmtree(work)
    assert made == ["out"]


def table(tmp_path: Path, text: str) -> Path:
    """Write a base-image mapping.

    Returns:
        Its path.

    """
    path = tmp_path / "pgrx-base-images.toml"
    path.write_text(text)
    return path


def test_build_images_are_newest_major_first(tmp_path: Path) -> None:
    """Majors order as numbers: 18 before 9."""
    mapping = table(tmp_path, '[build]\n9 = "pg:9"\n18 = "pg:18"\n')
    assert generate.build_images(mapping) == [("18", "pg:18"), ("9", "pg:9")]


def test_a_mapping_with_no_build_table_maps_no_major(tmp_path: Path) -> None:
    """No [build] carries no image, so no cell can derive."""
    mapping = table(tmp_path, '[test]\n18 = "pg:18"\n')
    assert not generate.build_images(mapping)


def test_a_build_table_that_is_not_a_table_is_refused_by_name(
    tmp_path: Path,
) -> None:
    """The reader names the table and the file."""
    mapping = table(tmp_path, 'build = "pg:18"\n')
    with pytest.raises(decoded.UndecodableError) as refused:
        generate.build_images(mapping)
    assert str(refused.value) == f"[build] in {mapping} is not an object"


def test_an_image_that_is_not_a_string_is_refused_by_name(tmp_path: Path) -> None:
    """The reader names the major and the file."""
    mapping = table(tmp_path, "[build]\n18 = 1\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        generate.build_images(mapping)
    assert str(refused.value) == f"pg18 in {mapping} is not a string"


@pytest.mark.parametrize("key", ["latest", "17.2", "018"])
def test_a_row_that_names_no_major_is_refused_by_name(tmp_path: Path, key: str) -> None:
    """The refusal quotes the key, on the mapping's file (#3656)."""
    mapping = table(tmp_path, f'[build]\n"{key}" = "pg:18"\n')
    with pytest.raises(findings.RefusedError) as refused:
        generate.build_images(mapping)
    assert str(refused.value) == f"{key!r} is not a Postgres major"
    assert refused.value.subject == str(mapping)


@pytest.mark.parametrize(
    ("argv", "missing"),
    [(["--version", "1.0.0"], "--repo"), (["--repo", "a/b"], "--version")],
)
def test_the_repo_and_the_version_are_required(
    argv: list[str], missing: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Either left out is a usage error naming it, before anything runs."""
    with pytest.raises(SystemExit) as exited:
        generate.main(argv)
    assert exited.value.code == support.USAGE
    err = capfd.readouterr().err
    assert err.endswith(f"error: the following arguments are required: {missing}\n")
