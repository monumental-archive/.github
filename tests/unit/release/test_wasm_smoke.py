"""Run `belt wasm-smoke` and the smoke of a packed package (#3962).

WHAT RUNS. The command's `main` in a repository that tracks the smoke
file or does not, and `run`, pack_wasm.py's call, on a tarball each row
packs, with a stub `npm` and a stub `node` first on PATH.

THE STUBS ARE THE SHAPE of npm 11.6.2 and node 24.12.0, measured. `npm
install --prefix <dir> <tarball>` unpacks the tarball's `package/` as
`<dir>/node_modules/<name>`. `node --eval` prints the file the named
package's `main` is, from the directory it is started in. `node <file>
<entry>` is the smoke file: it logs what it was given and what the entry
holds. STUB_FAILS names the one of the three that ends with FAILED.
"""

import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher
from belt.release import wasm_smoke
from tests.support import trees

if TYPE_CHECKING:
    from tests.support import standins

FAILED = 9
CRATE = "crates/edtf-wasm"
SMOKE = f"{CRATE}/tests/smoke.mjs"
NAME = "@scope/edtf-wasm"

NPM = f"""#!{sys.executable} -I
# Stub `npm install`: the tarball unpacked as npm lays a package out.
import json, os, pathlib, sys, tarfile

with open(os.environ["STUB_LOG"], "a") as log:
    print("npm", *sys.argv[1:], file=log)
if os.environ["STUB_FAILS"] == "npm":
    sys.exit({FAILED})
prefix = pathlib.Path(sys.argv[sys.argv.index("--prefix") + 1])
assert not any(prefix.iterdir())
with tarfile.open(sys.argv[-1]) as tar:
    tar.extractall(prefix / "unpacked", filter="data")
package = prefix / "unpacked" / "package"
name = json.loads((package / "package.json").read_text())["name"]
home = prefix / "node_modules" / name
home.parent.mkdir(parents=True)
package.rename(home)
"""

NODE = f"""#!{sys.executable} -I
# Stub `node`: the entry of an installed package, or a smoke file's run.
import json, os, pathlib, sys

fails = os.environ["STUB_FAILS"]
if "--eval" in sys.argv:
    if fails == "entry":
        sys.exit({FAILED})
    home = pathlib.Path.cwd() / "node_modules" / sys.argv[-1]
    main = json.loads((home / "package.json").read_text())["main"]
    print(home / main, end="")
    sys.exit()
smoke, entry = sys.argv[1:]
held = pathlib.Path(entry)
with open(os.environ["STUB_LOG"], "a") as log:
    print("smoke", smoke, pathlib.Path.cwd(), file=log)
    print("entry", held.is_absolute(), *held.parts[-4:], file=log)
    print("holds", held.read_text() if held.exists() else "nothing", file=log)
if fails == "smoke":
    sys.exit({FAILED})
"""


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the command by itself, as a run outside mise does (#1934)."""
    monkeypatch.setattr(sys, "argv", ["wasm-smoke"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


@pytest.fixture
def log(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, store: standins.Store) -> Path:
    """Stand in a workspace whose build directory holds another entry.

    Returns:
        The file the two stubs log to.

    """
    stubs, work = tmp_path / "bin", tmp_path / "work"
    store.toolchain(stubs / "npm", NPM)
    store.toolchain(stubs / "node", NODE)
    trees.write(work, {f"{CRATE}/pkg/edtf_wasm.js": "built", "dist/kept": ""})
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("STUB_FAILS", "")
    monkeypatch.chdir(work)
    return tmp_path / "log"


def packed(**files: str) -> Path:
    """Pack a tarball as npm does: package.json, and the files given.

    Returns:
        Its path, relative as pack_wasm.py hands it over.

    """
    manifest = json.dumps({"name": NAME, "main": "edtf_wasm.js"})
    tarball = Path("dist/scope-edtf-wasm-1.3.4.tgz")
    with tarfile.open(tarball, "w:gz") as tar:
        for name, text in {"package.json": manifest, **files}.items():
            member = tarfile.TarInfo(f"package/{name}")
            member.size = len(text)
            tar.addfile(member, io.BytesIO(text.encode()))
    return tarball


def test_the_file_is_given_the_entry_installed_from_the_tarball(log: Path) -> None:
    """The entry is the tarball's own, not the build directory's (#3962)."""
    tarball = packed(**{"edtf_wasm.js": "shipped"})
    wasm_smoke.run(tarball, NAME, CRATE)
    install, *smoked = log.read_text().splitlines()
    _, verb, flag, prefix, *rest = install.split()
    offline = ["--offline", "--ignore-scripts", str(tarball.resolve())]
    assert ([verb, flag], rest) == (["install", "--prefix"], offline)
    assert smoked == [
        f"smoke {SMOKE} {Path.cwd()}",
        "entry True node_modules @scope edtf-wasm edtf_wasm.js",
        "holds shipped",
    ]
    assert not Path(prefix).exists()


def test_a_file_the_tarball_lacks_is_missing_to_the_smoke(log: Path) -> None:
    """One that only the build directory holds does not stand in for it."""
    wasm_smoke.run(packed(), NAME, CRATE)
    assert log.read_text().splitlines()[-1] == "holds nothing"


@pytest.mark.parametrize(
    ("fails", "reached"),
    [
        ("npm", ["npm"]),
        ("entry", ["npm"]),
        ("smoke", ["npm", "smoke", "entry", "holds"]),
    ],
)
def test_the_first_to_fail_ends_the_smoke_with_its_status(
    fails: str, reached: list[str], log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An install, an entry or a smoke file that ends non-zero raises."""
    monkeypatch.setenv("STUB_FAILS", fails)
    tarball = packed(**{"edtf_wasm.js": "shipped"})
    with pytest.raises(subprocess.CalledProcessError) as failed:
        wasm_smoke.run(tarball, NAME, CRATE)
    assert failed.value.returncode == FAILED
    assert [line.split()[0] for line in log.read_text().splitlines()] == reached


@pytest.mark.parametrize("crate_dir", [CRATE, f"{CRATE}/", f"./{CRATE}"])
def test_a_crate_that_tracks_the_file_passes(
    crate_dir: str, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """However its directory is spelled, and with nothing said."""
    monkeypatch.setenv("UNTRUSTED_CRATE_DIR", crate_dir)
    with trees.standing({SMOKE: ""}):
        assert launcher.ended(lambda: wasm_smoke.main([])) == 0
    assert capfd.readouterr() == ("", "")


def test_a_crate_at_the_root_is_asked_for_the_file_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`.` is the class's default crate directory."""
    monkeypatch.setenv("UNTRUSTED_CRATE_DIR", ".")
    with trees.standing({"tests/smoke.mjs": ""}):
        assert launcher.ended(lambda: wasm_smoke.main([])) == 0


def test_a_crate_with_no_smoke_file_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One on disk that no commit would hold is no smoke file (#3962)."""
    monkeypatch.setenv("UNTRUSTED_CRATE_DIR", CRATE)
    with trees.standing({"tests/smoke.mjs": ""}, untracked={SMOKE: ""}):
        assert launcher.ended(lambda: wasm_smoke.main([])) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err == (
        f"::error::wasm-smoke: {SMOKE}: not tracked: the wasm-npm class runs"
        " this file on the packed package before it publishes\n"
    )


def test_no_crate_directory_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """The step states it."""
    monkeypatch.delenv("UNTRUSTED_CRATE_DIR", raising=False)
    with pytest.raises(
        findings.RefusedError, match=r"^UNTRUSTED_CRATE_DIR must be set$"
    ):
        wasm_smoke.main([])
