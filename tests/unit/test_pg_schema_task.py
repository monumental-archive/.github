"""lint:pg-schema's and fix:pg-schema's body, one row per branch (#2191).

The task is belt/pg_schema.py's one command (#2706), once
`mise/pg-schema.sh`. Each row calls `main` in this process, ended as the
launcher ends it, in a planted
git tree whose extensions the real belt/pg_snapshots.py derives from a
planted `cargo metadata`. cargo, cargo-pgrx and mise are stubs on PATH:
cargo logs each call with the marks the registration and the major's
provisioning exported, and `cargo pgrx schema` writes a one-function
surface named after its package. The provisioning is test_rust_lint.py's
stand-ins for belt/pgrx_env.py and pgrx_postgres.py's `resolved`. Every row
asserts the whole log, so a row cannot pass by stopping early.

The snapshot judging and writing have their own rows in
test_pg_schema.py; these hold what the command adds around them: the
skip for a tree with no Cargo.toml, the derivation, the cargo-pgrx
check, the registration, one compile per extension at its own major,
and the message each ending prints.
"""

import json
import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, pg_schema, pg_snapshots, pgrx_env, pgrx_postgres
from tests.support import standins
from tests.unit import test_rust_lint as planted

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"

LINT, FIX = pg_schema.LINT, pg_schema.FIX
# The stub cargo: metadata from the row's document, `pgrx schema` writes
# a surface named after its --package (or STUB_SIGNATURE's) to its --out,
# and the package STUB_RED names fails its compile.
CARGO = """\
#!/usr/bin/env bash
marks="${STUB_PREPARED:-} ${STUB_MAJOR:-}"
printf 'cargo %s [%s]\\n' "$*" "${marks}" >> "${STUB_LOG}"
case "$1" in
  metadata) cat "${STUB_METADATA}" ;;
  pgrx)
    [[ $5 != "${STUB_RED:-none}" ]] || exit 101
    printf '/* generated */\\nCREATE FUNCTION "%s"(%s) RETURNS INT;\\n' \\
      "$5" "${STUB_SIGNATURE:-}" > "${12}"
    ;;
  *) exit 99 ;;
esac
"""
METADATA = "cargo metadata --no-deps --format-version 1 --locked [ ]"
PREPARE = "prepare 18,18"
LISTING = "mise ls aqua:theseus-rs/postgresql-binaries --json"
COMPILE_FAILED = 101


def schema(name: str, target: str = "target") -> str:
    """Write the log line of one extension's `cargo pgrx schema` at pg18.

    Returns:
        What the stub cargo logs.

    """
    return (
        f"cargo pgrx schema pg18 --package {name}"
        f" --manifest-path crates/{name}/Cargo.toml"
        " --no-default-features --features pg18"
        f" --out {target}/pg-schema/{name}.raw.sql [yes pg18]"
    )


def surface(name: str) -> str:
    """Write the snapshot the stub's generation of `name` normalises to.

    Returns:
        The normalised surface.

    """
    return pg_schema.normalise(f'CREATE FUNCTION "{name}"() RETURNS INT;')


class Planted:
    """A planted tree of extensions, its metadata, and the stubs."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant the stubs and an empty repository, and stand in it."""
        monkeypatch.setattr(pgrx_postgres, "resolved", planted.stub_pin)
        monkeypatch.setattr(pgrx_env, "check", planted.stub_check)
        monkeypatch.setattr(pgrx_env, "major_env", planted.stub_major)
        self.monkeypatch = monkeypatch
        self.root = tmp_path / "repo"
        self.root.mkdir()
        self.bins = tmp_path / "bin"
        for name, text in (
            ("cargo", CARGO),
            ("cargo-pgrx", "#!/usr/bin/env bash\nexit 0\n"),
            ("mise", planted.STUB_MISE),
        ):
            store.plant(self.bins / name, text)
        self.log = tmp_path / "log"
        self.metadata = tmp_path / "metadata.json"
        self.packages: list[dict[str, object]] = []
        self.env = env(
            tmp_path / "home",
            PATH=os.pathsep.join((str(self.bins), "/usr/bin", "/bin")),
            ORG_FINDINGS="",
            STUB_LOG=str(self.log),
            STUB_METADATA=str(self.metadata),
        )
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        self.git("init", "-q")
        monkeypatch.chdir(self.root)

    def git(self, *args: str) -> None:
        """Run git in the planted repository."""
        subprocess.run(
            ["git", *args], cwd=self.root, env=self.env, capture_output=True, check=True
        )

    def member(self, name: str, *, pgrx: bool = True) -> None:
        """Plant a tracked crate under crates/, an extension when `pgrx`."""
        crate = self.root / "crates" / name
        crate.mkdir(parents=True)
        (crate / "Cargo.toml").write_text("[package]\n")
        self.git("add", f"crates/{name}/Cargo.toml")
        self.packages.append({
            "id": f"path+file://{crate}#0.1.0",
            "name": name,
            "version": "0.1.0",
            "features": {"pg17": [], "pg18": []} if pgrx else {},
            "dependencies": [{"name": "pgrx" if pgrx else "serde"}],
            "manifest_path": str(crate / "Cargo.toml"),
        })

    def track(self, name: str, text: str) -> None:
        """Track a snapshot beside the crate `name`."""
        path = self.root / "crates" / name / pg_snapshots.SNAPSHOT
        path.write_text(text)
        self.git("add", str(path.relative_to(self.root)))

    def snapshot(self, name: str) -> str:
        """Read the snapshot beside the crate `name`.

        Returns:
            Its text.

        """
        path = self.root / "crates" / name / pg_snapshots.SNAPSHOT
        return path.read_text()

    def run(self, task: str, **stub: str) -> int:
        """Run the task's command as `task` runs it, the row's stubs set.

        Returns:
            Its status.

        """
        document = {
            "workspace_root": str(self.root),
            "workspace_members": [pkg["id"] for pkg in self.packages],
            "packages": self.packages,
        }
        self.metadata.write_text(json.dumps(document))
        self.monkeypatch.setenv("MISE_TASK_NAME", task)
        for name, value in stub.items():
            self.monkeypatch.setenv(name, value)
        mode = "check" if task == LINT else "write"
        return launcher.ended(lambda: pg_schema.main([mode]))

    def logged(self) -> list[str]:
        """Read what the stubs were asked.

        Returns:
            One line per call.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()


@pytest.fixture
def tree(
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


@pytest.mark.parametrize("task", [LINT, FIX])
def test_no_cargo_manifest_tracked_skips(
    tree: Planted, capfd: pytest.CaptureFixture[str], task: str
) -> None:
    """No Cargo.toml tracked: the task's own skip, and nothing asked of cargo."""
    status = tree.run(task)
    assert (status, *capfd.readouterr()) == (
        0,
        f"{task}: no Cargo.toml tracked, skipped\n",
        "",
    )
    assert tree.logged() == []


def test_a_red_derivation_keeps_its_status(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No cargo: the derivation's finding, and nothing generated."""
    tree.member("ext")
    (tree.bins / "cargo").unlink()
    status = tree.run(LINT)
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == standins.refused(LINT, "cargo")
    assert tree.logged() == []


@pytest.mark.parametrize("task", [LINT, FIX])
def test_no_extension_skips(
    tree: Planted, capfd: pytest.CaptureFixture[str], task: str
) -> None:
    """A workspace of plain crates skips, saying so under its own task."""
    tree.member("plain", pgrx=False)
    status = tree.run(task)
    assert (status, *capfd.readouterr()) == (
        0,
        f"{task}: no pgrx extension tracked, skipped\n",
        "",
    )
    assert tree.logged() == [METADATA]


def stray(*files: str) -> list[str]:
    """Write lint:pg-schema's finding on snapshots that are no extension's.

    Returns:
        Its lines.

    """
    return [
        (
            f"{LINT}: a tracked schema.snapshot.sql is beside no pgrx extension's"
            " Cargo.toml:"
        ),
        *(f"  {file}" for file in files),
        "  the name is the belt's record of an extension's SQL surface, which",
        "  lint:sql does not read: rename the file",
    ]


@pytest.mark.parametrize("crate", [True, False], ids=["a plain crate", "no Cargo.toml"])
def test_a_snapshot_of_no_extension_is_red(
    tree: Planted, capfd: pytest.CaptureFixture[str], *, crate: bool
) -> None:
    """Every one named, with or without a crate; one in vendor/ is not ours."""
    if crate:
        tree.member("plain", pgrx=False)
    files = ["db/schema.snapshot.sql", "schema.snapshot.sql"]
    for file in (*files, "vendor/dep/schema.snapshot.sql"):
        (tree.root / file).parent.mkdir(parents=True, exist_ok=True)
        (tree.root / file).write_text("SELECT 1;\n")
        tree.git("add", file)
    status = tree.run(LINT)
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == stray(*files)
    # The fixer writes an extension's and judges none.
    assert tree.run(FIX) == 0


def test_a_snapshot_of_no_extension_hides_no_extensions_own(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Beside an extension that matches, the run is red and both are said."""
    tree.member("ext")
    tree.member("plain", pgrx=False)
    assert tree.run(FIX) == 0
    tree.git("add", "crates/ext/schema.snapshot.sql")
    tree.track("plain", "SELECT 1;\n")
    capfd.readouterr()
    status = tree.run(LINT)
    out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines()[:4] == stray("crates/plain/schema.snapshot.sql")
    assert out == f"{LINT}: SQL surface matches the snapshot: ext(pg18)\n"


def test_cargo_pgrx_missing_is_red(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An extension and no cargo-pgrx: the pin is the remedy."""
    tree.member("ext")
    (tree.bins / "cargo-pgrx").unlink()
    status = tree.run(LINT)
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{LINT}: cargo-pgrx missing — a pgrx crate pins it as a build input\n",
    )
    assert tree.logged() == [METADATA]


def test_a_refused_check_compiles_nothing(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The SDK or a major's ICU headers refused: red before any compile."""
    tree.member("ext")
    status = tree.run(LINT, STUB_PREPARE_FAILS="1")
    assert (status, capfd.readouterr().out) == (1, "")
    assert tree.logged() == [METADATA, "prepare 18"]


def test_a_missing_pin_compiles_nothing(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A declared major with no Postgres pinned: its status, no compile."""
    tree.member("ext")
    status = tree.run(LINT, STUB_PIN_MISSING="1")
    assert (status, capfd.readouterr().out) == (1, "")
    assert tree.logged() == [METADATA, "prepare 18", LISTING]


def test_every_extension_matching_passes(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each extension compiled at its own major, each snapshot held."""
    for name in ("a", "b"):
        tree.member(name)
        tree.track(name, surface(name))
    status = tree.run(LINT)
    assert (status, *capfd.readouterr()) == (
        0,
        f"{LINT}: SQL surface matches the snapshot: a(pg18) b(pg18)\n",
        "",
    )
    assert tree.logged() == [METADATA, PREPARE, LISTING, schema("a"), schema("b")]
    assert (tree.root / "target" / "pg-schema" / "a.raw.sql").is_file()


def test_the_target_directory_holds_the_raw_output(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """CARGO_TARGET_DIR is where the raw output lands, as cargo's own."""
    tree.member("a")
    tree.track("a", surface("a"))
    status = tree.run(LINT, CARGO_TARGET_DIR="elsewhere")
    assert (status, capfd.readouterr().err) == (0, "")
    assert tree.logged() == [METADATA, "prepare 18", LISTING, schema("a", "elsewhere")]
    assert (tree.root / "elsewhere" / "pg-schema" / "a.raw.sql").is_file()


def test_a_red_compile_keeps_its_status_and_the_next_is_judged(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A failed `cargo pgrx schema`: its status, and b still red (#2500)."""
    for name in ("a", "b"):
        tree.member(name)
    tree.track("a", surface("a"))
    tree.track("b", surface("other"))
    status = tree.run(LINT, STUB_RED="a")
    out, err = capfd.readouterr()
    assert status == COMPILE_FAILED
    assert '+CREATE FUNCTION "b"() RETURNS INT;' in out
    assert f"{LINT}: the SQL surface differs from crates/b/" in err
    assert tree.logged() == [METADATA, PREPARE, LISTING, schema("a"), schema("b")]


def test_an_unprovisioned_major_is_red(
    tree: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A major whose headers or Postgres cannot be given: 1, no compile."""

    def refused(_major: str, _env: object) -> dict[str, str]:
        raise findings.RefusedError(PLANTED)

    tree.member("a")
    monkeypatch.setattr(pgrx_env, "major_env", refused)
    status = tree.run(LINT)
    assert (status, capfd.readouterr().out) == (1, "")
    assert tree.logged() == [METADATA, "prepare 18", LISTING]


def test_one_differing_surface_is_red_and_every_one_is_judged(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A changed surface reds; the next extension is still compiled."""
    for name in ("a", "b"):
        tree.member(name)
        tree.track(name, surface(name))
    status = tree.run(LINT, STUB_SIGNATURE="TEXT")
    out, err = capfd.readouterr()
    assert status == 1
    assert "+++ generated" in out
    assert "SQL surface matches" not in out
    assert err.count(f"{LINT}: the SQL surface differs from crates/") == 2
    assert tree.logged() == [METADATA, PREPARE, LISTING, schema("a"), schema("b")]


def test_an_untracked_snapshot_is_red_naming_the_fixer(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No snapshot tracked: red after generating, naming the fixer."""
    tree.member("a")
    status = tree.run(LINT)
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        (
            f"{LINT}: no snapshot tracked at crates/a/schema.snapshot.sql\n"
            f"  run `mise run {FIX}` to write it, read it, and commit it\n"
        ),
    )
    assert tree.logged() == [METADATA, "prepare 18", LISTING, schema("a")]


def test_write_writes_every_snapshot(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The fixer writes each normalised surface, then says to read it."""
    for name in ("a", "b"):
        tree.member(name)
    status = tree.run(FIX)
    assert (status, *capfd.readouterr()) == (
        0,
        (
            f"{FIX}: wrote crates/a/schema.snapshot.sql\n"
            f"{FIX}: wrote crates/b/schema.snapshot.sql\n"
            f"{FIX}: snapshot written — read the diff before committing it:"
            " a(pg18) b(pg18)\n"
        ),
        "",
    )
    assert [tree.snapshot("a"), tree.snapshot("b")] == [surface("a"), surface("b")]
    assert tree.logged() == [METADATA, PREPARE, LISTING, schema("a"), schema("b")]


@pytest.mark.parametrize(("switch", "told"), [("1", "true"), ("0", "unset")])
@pytest.mark.parametrize("task", [LINT, FIX])
def test_cargo_makes_no_request_where_the_run_is_offline(
    tree: Planted, store: standins.Store, task: str, *, switch: str, told: str
) -> None:
    """Both cargo calls are told so; else each is as it was (#3753)."""
    seen = tree.root.with_name("offline")
    _, body = CARGO.split("\n", 1)
    note = f'echo "$1 ${{CARGO_NET_OFFLINE-unset}}" >> "{seen}"'
    store.plant(tree.bins / "cargo", f"#!/usr/bin/env bash\n{note}\n{body}")
    tree.member("a")
    tree.track("a", surface("a"))
    assert tree.run(task, MISE_OFFLINE=switch) == 0
    assert seen.read_text().splitlines() == [f"metadata {told}", f"pgrx {told}"]


def test_an_unwritable_snapshot_is_red(
    tree: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A snapshot path the fixer cannot write: red, no summary."""
    tree.member("a")
    (tree.root / "crates" / "a" / pg_snapshots.SNAPSHOT).mkdir()
    status = tree.run(FIX)
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.startswith(f"{FIX}: cannot write crates/a/schema.snapshot.sql: ")
