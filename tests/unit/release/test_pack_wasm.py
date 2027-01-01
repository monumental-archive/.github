"""Run `belt pack-wasm`, the wasm-npm pack step, on a stub npm (#1384).

WHAT RUNS. The helper's `main`, called in this process, from a workspace
holding the crate's pkg/package.json, with a stub `npm` first on PATH.
GITHUB_OUTPUT is a real file the helper writes and the test reads back.

THE STUB IS NPM PACK'S SHAPE: `npm pack <dir> --silent` writes
<name>-<version>.tgz into its working directory and prints that name
alone. The tarball holds, under `package/`, package.json and what its
`files` names: a file, a directory whole, and nothing an entry opening
with `!` names, as npm 11.6.2 and 11.21.3 were measured to do (#3450).
A row can make it write an empty file, write nothing and print nothing,
name a tarball it never wrote, or fail.

`notices.fill` is a stand-in that writes `LICENCES` and keeps what it was
asked for; its own rows are test_notices.py's. So is `wasm_smoke.run`,
whose rows are test_wasm_smoke.py's. The stub `cargo` prints
the metadata the crate's package name is read from.
"""

import hashlib
import itertools
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import archives, findings, launcher
from belt.release import notices, notices_rust, pack_wasm, wasm_smoke
from tests.unit.release import texts

if TYPE_CHECKING:
    from tests.support import shared as support
    from tests.support import standins

# The status the stub npm's `fail` mode exits with.
NPM_FAILED = 7

COMMAND = "pack-wasm"
REPO = "monumental-archive/edtf"
WANT = f"https://github.com/{REPO}"
VERSION = "1.3.4"
TARBALL = f"edtf-wasm-{VERSION}.tgz"
# What wasm-pack 0.15.2 lists in `files` for a crate named edtf-wasm.
WRITTEN = ("edtf_wasm_bg.wasm", "edtf_wasm.js", "edtf_wasm.d.ts")
# The licence files a package holds, one of them nested.
LICENCES = (
    "LICENSES/MIT.txt",
    "LICENSES/third-party/a/LICENSE",
    "THIRD-PARTY-LICENSES/rust.txt",
)

NPM_STUB = f"""#!{sys.executable} -I
# Stub `npm`, in npm pack's shape; STUB_MODE picks a row's failure.
import gzip, json, os, pathlib, sys, tarfile

mode, tarball = os.environ["STUB_MODE"], os.environ["STUB_TARBALL"]
with open(os.environ["STUB_LOG"], "a") as log:
    print(*sys.argv[1:], file=log)
if mode == "fail":
    print("npm error code E404", file=sys.stderr)
    sys.exit({NPM_FAILED})
if mode == "silent":
    sys.exit()
if mode == "garbled":
    sys.stdout.buffer.write(b"\\xff.tgz\\n")
    sys.exit()
if mode == "empty":
    open(tarball, "w").close()
if mode == "ok":
    pkg = pathlib.Path(sys.argv[2])
    files = json.loads((pkg / "package.json").read_text())["files"]
    left = [pkg / entry[1:] for entry in files if entry.startswith("!")]
    named = [pkg / entry for entry in ["package.json", *files]]
    every = [f for n in named for f in [n, *n.rglob("*")] if f.is_file()]
    def dated(member):
        member.mtime = 0  # npm packs every file under one fixed date
        return member
    with (
        gzip.GzipFile(tarball, "wb", mtime=0) as stream,
        tarfile.open(fileobj=stream, mode="w") as packed,
    ):
        for file in every:
            if file not in left:
                name = pathlib.Path("package") / file.relative_to(pkg)
                packed.add(file, name, filter=dated)
print(tarball)
"""


# The stub `cargo`: the metadata naming the crate directory's package.
CARGO_STUB = """#!/usr/bin/env bash
cat "${STUB_META}"
"""

FILL_FAILED = 101
SMOKE_FAILED = 3


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["pack-wasm"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


@dataclass
class Run:
    """What the helper did."""

    returncode: int
    stdout: str
    stderr: str
    npm: list[str]
    outputs: str
    pkg: str


@dataclass
class Packing:
    """One package laid out: where the helper writes and logs.

    `smokes` holds what each smoke was given, the tarball's digest first.
    """

    npm_log: Path
    outputs: Path
    pkg: Path
    fills: list[tuple[object, notices.Shipment, Path]]
    smokes: list[tuple[str, str, str]]

    def ran(self, status: int, said: tuple[str, str]) -> Run:
        """Read what the helper's run did.

        Returns:
            Its status, output, the npm log and what it wrote.

        """
        out, err = said
        log = self.npm_log
        return Run(
            status,
            out,
            err,
            log.read_text().splitlines() if log.exists() else [],
            self.outputs.read_text(),
            str(self.pkg.resolve()),
        )


class Pack(Protocol):
    """What the `pack` fixture hands a row."""

    def __call__(self, manifest: object, mode: str = ...) -> Packing:
        """Run pack."""
        ...


@pytest.fixture
def pack(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: support.Env,
    store: standins.Store,
) -> Pack:
    """Lay out the step's world: a stub `npm`, one package.

    Returns:
        A function that lays out one package.json and returns it.

    """
    made = itertools.count()

    def lay_out(manifest: object, mode: str = "ok") -> Packing:
        tmp = tmp_path / f"pack{next(made)}"
        stubs, work = tmp / "bin", tmp / "work"
        pkg = work / "crates" / "edtf-wasm" / "pkg"
        pkg.mkdir(parents=True)
        store.toolchain(stubs / "npm", NPM_STUB)
        (pkg / "package.json").write_text(json.dumps(manifest))
        store.toolchain(stubs / "cargo", CARGO_STUB)
        meta = tmp / "meta.json"
        cargo_toml = str(pkg.parent.resolve() / "Cargo.toml")
        crates = [{"name": "edtf-wasm-crate", "manifest_path": cargo_toml}]
        meta.write_text(json.dumps({"packages": crates}))
        licences = texts.unpacked(tmp / "licences", *LICENCES)
        fills: list[tuple[object, notices.Shipment, Path]] = []

        def fill(half: object, shipment: notices.Shipment, stage: Path) -> None:
            fills.append((half, shipment, stage))
            shutil.copytree(licences, stage, dirs_exist_ok=True)

        monkeypatch.setattr(notices, "fill", fill)
        smokes: list[tuple[str, str, str]] = []

        def smoke(packed: Path, package: str, crate_dir: str) -> None:
            digest = hashlib.sha256(packed.read_bytes()).hexdigest()
            smokes.append((digest, package, crate_dir))

        monkeypatch.setattr(wasm_smoke, "run", smoke)
        log, outputs = tmp / "npm.log", tmp / "github_output"
        outputs.touch()
        environ = env(
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            UNTRUSTED_VERSION=VERSION,
            UNTRUSTED_CRATE_DIR="crates/edtf-wasm",
            REPRO="false",
            GITHUB_REPOSITORY=REPO,
            GITHUB_OUTPUT=str(outputs),
            STUB_LOG=str(log),
            STUB_META=str(meta),
            STUB_MODE=mode,
            STUB_TARBALL=TARBALL,
        )
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(work)
        monkeypatch.setattr(sys, "argv", [COMMAND])
        return Packing(log, outputs, pkg, fills, smokes)

    return lay_out


def package(**fields: object) -> dict[str, object]:
    """Build wasm-pack's package.json, with a row's fields over it.

    Returns:
        The manifest; a field set to None is left out.

    """
    base: dict[str, object] = {
        "name": "edtf-wasm",
        "version": VERSION,
        "repository": {"type": "git", "url": WANT},
        "files": list(WRITTEN),
    }
    base.update(fields)
    return {k: v for k, v in base.items() if v is not None}


def refusal(repo_url: str) -> str:
    """Spell the repository refusal exactly as the step printed it.

    Returns:
        The error line, newline included.

    """
    return (
        f"::error::pack-wasm: package.json repository is '{repo_url}', npm"
        f" provenance"
        f" requires '{WANT}' — set repository = \"{WANT}\" in the crate's"
        " Cargo.toml (canon: [workspace.package] repository with"
        " repository.workspace = true)\n"
    )


# The exact bytes are packed, hashed and named.
def test_the_tarball_is_hashed_into_every_output(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """Subjects, package and registry-subjects carry one digest."""
    packing = pack(package())
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    packed = Path("dist") / TARBALL
    line = f"{hashlib.sha256(packed.read_bytes()).hexdigest()}  {TARBALL}"
    assert f"{line}\n" == run.stdout
    assert run.npm == [f"pack {run.pkg} --silent"]
    # Packed into dist/, where the publisher and the signer read it.
    assert sorted(p.name for p in Path.cwd().iterdir()) == [
        "crates",
        "dist",
    ]
    assert (
        f"subjects={line}\n"
        f"package=edtf-wasm@{VERSION}\n"
        f"registry-subjects=package {line}\n"
    ) == run.outputs


def test_a_dist_already_there_is_packed_into(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """A workspace that already holds dist/ packs into it."""
    packing = pack(package())
    Path("dist").mkdir()
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert (Path("dist") / TARBALL).stat().st_size > 0


def test_the_tarball_holds_every_licence_file(
    capfd: pytest.CaptureFixture[str], pack: Pack, tmp_path: Path
) -> None:
    """Both directories ship whole from a package.json as wasm-pack writes it."""
    packing = pack(package())
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    archives.extract(Path("dist") / TARBALL, tmp_path / "unpacked")
    shipped = texts.names(tmp_path / "unpacked" / "package")
    del shipped["package.json"]
    assert shipped == {path: f"{path}\n" for path in LICENCES}


def test_the_package_is_filled_for_the_crate_and_its_target(pack: Pack) -> None:
    """The texts asked for are the crate's by cargo's name, for wasm."""
    packing = pack(package())
    assert launcher.ended(lambda: pack_wasm.main([])) == 0
    shipment = notices.Shipment(["edtf-wasm-crate"], "wasm32-unknown-unknown")
    assert packing.fills == [
        (notices_rust.rust, shipment, Path("crates/edtf-wasm/pkg"))
    ]
    assert pack_wasm.shipments("crates/edtf-wasm") == [shipment]


def test_the_package_that_ships_is_the_one_run(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """The smoke is given the tarball, its package's name and the crate."""
    packing = pack(package(name="@scope/edtf-wasm"))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    digest = run.stdout.split()[0]
    assert packing.smokes == [(digest, "@scope/edtf-wasm", "crates/edtf-wasm")]


def test_a_smoke_file_that_fails_ends_the_step_before_the_outputs(
    capfd: pytest.CaptureFixture[str], pack: Pack, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No output names a tarball whose package failed, so none is signed (#3962)."""
    packing = pack(package())

    def smoke(*_: object) -> None:
        raise subprocess.CalledProcessError(SMOKE_FAILED, ["node"])

    monkeypatch.setattr(wasm_smoke, "run", smoke)
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert (run.returncode, run.stdout, run.outputs) == (SMOKE_FAILED, "", "")


def test_the_rebuild_leg_runs_no_smoke_file(
    capfd: pytest.CaptureFixture[str], pack: Pack, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It proves bytes: the package is packed and hashed, and not run."""
    packing = pack(package())
    monkeypatch.setenv("REPRO", "true")
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert packing.smokes == []
    assert run.outputs.startswith(f"subjects={run.stdout}")


def test_a_tool_that_fails_the_fill_fails_the_step_with_its_status(
    capfd: pytest.CaptureFixture[str], pack: Pack, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is packed from a package whose texts were not written."""
    packing = pack(package())

    def fill(*_: object) -> None:
        raise subprocess.CalledProcessError(FILL_FAILED, ["cargo"])

    monkeypatch.setattr(notices, "fill", fill)
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert (run.returncode, run.npm, run.outputs) == (FILL_FAILED, [], "")


def test_two_fills_of_one_package_give_the_same_bytes(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """The repro gate compares digests: a second pack changes none (#118)."""
    packing = pack(package())
    once, again = (
        packing.ran(launcher.ended(lambda: pack_wasm.main([])), capfd.readouterr())
        for _ in range(2)
    )
    assert (once.returncode, again.returncode) == (0, 0)
    assert once.stdout == again.stdout


def test_a_licence_file_npm_left_out_is_refused_by_its_path(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """A `files` entry can still drop one: the tarball is what is judged."""
    dropped = ["!THIRD-PARTY-LICENSES/rust.txt", "!LICENSES/MIT.txt"]
    packing = pack(package(files=[*WRITTEN, *dropped]))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert (run.returncode, run.stdout, run.outputs) == (1, "", "")
    assert run.stderr == (
        f"::error::pack-wasm: {TARBALL} lacks licence files of the package:\n"
        "  LICENSES/MIT.txt\n"
        "  THIRD-PARTY-LICENSES/rust.txt\n"
    )


def test_the_licence_directories_are_added_to_files(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """Npm packs only what `files` names, and wasm-pack names neither (#3450)."""
    packing = pack(package())
    package_json = packing.pkg / "package.json"
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    # The layout is wasm-pack's own, indented by two.
    declared = package(files=[*WRITTEN, "LICENSES", "THIRD-PARTY-LICENSES"])
    assert package_json.read_text() == json.dumps(declared, indent=2) + "\n"


@pytest.mark.parametrize("files", [None, "edtf_wasm.js"])
def test_files_that_is_not_a_list_is_refused(
    files: object, capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """Listing the directories alone would leave the code out of the package."""
    packing = pack(package(files=files))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(run, "::error::pack-wasm: package.json files is not a list\n")


@pytest.mark.parametrize("url", [f"git+{WANT}.git", f"git+{WANT}", f"{WANT}.git"])
def test_the_git_url_forms_are_the_repository(
    url: str, capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """`git+` and `.git` are the same repository."""
    packing = pack(package(repository={"type": "git", "url": url}))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr


def test_a_string_repository_is_read(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """The shorthand form names the repository too."""
    packing = pack(package(repository=WANT))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr


# One row per refusal; nothing is packed or output after one.
def assert_refused(run: Run, message: str) -> None:
    """Hold a refusal: status 1, the message alone, no pack, no outputs.

    The message is a finding, so it is on stderr (#1934).
    """
    assert run.returncode == 1
    assert message == run.stderr
    assert run.npm == []
    assert not run.outputs


def test_another_repository_is_refused_with_the_remedy(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """The registry would refuse its provenance (the v0.14.1 run)."""
    other = "https://github.com/someone/fork"
    packing = pack(package(repository={"type": "git", "url": other}))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(run, refusal(other))


def test_no_repository_is_refused_with_the_remedy(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """Cargo.toml without `repository` leaves none in package.json (#96)."""
    packing = pack(package(repository=None))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(
        run,
        refusal(""),
    )


def test_a_false_repository_is_none(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """`false` reads as absent, as jq's `//` reads it."""
    packing = pack(package(repository=False))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(run, refusal(""))


def test_a_false_url_falls_back_to_the_repository(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """A url of `false` reads as absent, so the object is the repository."""
    packing = pack(package(repository={"type": "git", "url": False}))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(run, refusal('{"type": "git", "url": false}'))


def test_a_repository_without_a_url_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """An object with no url is not this repository."""
    packing = pack(package(repository={"type": "git"}))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(run, refusal('{"type": "git"}'))


def test_a_version_that_is_not_the_tags_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """The package would publish under a version the tag does not name."""
    packing = pack(package(version="1.3.3"))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(
        run, f"::error::pack-wasm: package.json says 1.3.3, tag says {VERSION}\n"
    )


def test_no_version_is_refused(capfd: pytest.CaptureFixture[str], pack: Pack) -> None:
    """A missing version reads as null, as jq read it."""
    packing = pack(package(version=None))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(
        run, f"::error::pack-wasm: package.json says null, tag says {VERSION}\n"
    )


def test_a_repository_spanning_lines_stays_one_error(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """A newline in the caller's text is escaped (#1556's audit seed).

    A repository of one newline split the `::error::pack-wasm: ` line in two,
    and the second line was the caller's, free to be a workflow
    command.
    """
    injected = "x\n::warning::injected\r%"
    packing = pack(package(repository={"type": "git", "url": injected}))
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(run, refusal("x%0A::warning::injected%0D%25"))


def test_a_package_json_that_is_not_an_object_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """`0` and `[]` refuse by name (#1556's shrunk examples).

    Both died with an AttributeError traceback before.
    """
    manifests: tuple[object, ...] = (0, [])
    for manifest in manifests:
        packing = pack(manifest)
        status = launcher.ended(lambda: pack_wasm.main([]))
        run = packing.ran(status, capfd.readouterr())
        assert_refused(
            run,
            "::error::pack-wasm: crates/edtf-wasm/pkg/package.json is not"
            " a JSON object\n",
        )


def test_a_package_json_that_is_not_json_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """Text that is not JSON refuses with the reader's reason."""
    packing = pack(package())
    (packing.pkg / "package.json").write_text("{")
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert_refused(
        run,
        "::error::pack-wasm: crates/edtf-wasm/pkg/package.json:"
        " Expecting property name enclosed in double quotes: line 1 column 2"
        " (char 1)\n",
    )


def test_a_package_json_that_is_not_an_object_raises_its_refusal(
    tmp_path: Path,
) -> None:
    """The reader raises the refusal naming the file, annotated, status 1."""
    manifest = tmp_path / "package.json"
    manifest.write_text("[]")
    with pytest.raises(findings.RefusedError) as refused:
        pack_wasm.read_document(manifest)
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        f"{manifest} is not a JSON object",
        "",
        1,
        True,
    )


def test_a_version_that_is_not_the_tags_raises_its_refusal() -> None:
    """The check raises the refusal, annotated, status 1."""
    read = pack_wasm.Manifest("edtf-wasm", "1.3.3", WANT)
    with pytest.raises(findings.RefusedError) as refused:
        pack_wasm.check(read, VERSION, REPO)
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        "package.json says 1.3.3, tag says 1.3.4",
        "",
        1,
        True,
    )


@pytest.mark.parametrize(
    "name", ["UNTRUSTED_CRATE_DIR", "UNTRUSTED_VERSION", "REPRO", "GITHUB_REPOSITORY"]
)
def test_an_input_not_set_is_refused(
    pack: Pack, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name the step does not set is refused before npm runs."""
    packing = pack(package())
    monkeypatch.delenv(name)
    with pytest.raises(findings.RefusedError, match=f"^{name} must be set$"):
        pack_wasm.pack()
    assert not packing.npm_log.exists()


def test_no_output_file_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The step's outputs have nowhere to go: refused by name."""
    packing = pack(package())
    monkeypatch.delenv("GITHUB_OUTPUT")
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert (run.returncode, run.stderr) == (
        1,
        "pack-wasm: GITHUB_OUTPUT must be set\n",
    )
    assert not run.outputs


# npm pack must leave bytes behind.
def test_an_empty_tarball_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """A zero-byte file is nothing to publish."""
    packing = pack(package(), mode="empty")
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == "::error::pack-wasm: npm pack produced nothing\n"
    assert not run.outputs


def test_no_tarball_named_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """A pack that names no tarball is nothing to publish."""
    packing = pack(package(), mode="silent")
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == "::error::pack-wasm: npm pack produced nothing\n"
    assert not run.outputs


def test_a_tarball_named_but_not_written_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """A name with no file behind it is nothing to publish."""
    packing = pack(package(), mode="named")
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == "::error::pack-wasm: npm pack produced nothing\n"
    assert not run.outputs


def test_a_failing_npm_fails_the_step_with_its_status(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """The failing npm's status and message, no outputs."""
    packing = pack(package(), mode="fail")
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert run.returncode == NPM_FAILED
    assert run.stderr == "npm error code E404\n"
    assert not run.stdout
    assert not run.outputs


def test_a_name_that_is_not_utf_8_is_refused(
    capfd: pytest.CaptureFixture[str], pack: Pack
) -> None:
    """Npm's answer is the tarball's name, read or refused."""
    packing = pack(package(), "garbled")
    status = launcher.ended(lambda: pack_wasm.main([]))
    run = packing.ran(status, capfd.readouterr())
    assert (run.returncode, run.outputs) == (1, "")
    assert run.stderr == "pack-wasm: not UTF-8: byte 0 cannot be decoded\n"
