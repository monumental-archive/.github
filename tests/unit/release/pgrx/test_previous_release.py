"""previous_release.py's answers, each function called in this process.

The I/O rows (the guard's and fetch's every branch, as the workflow
meets them) are test_pgrx_build.py's. These rows hold what those leave
open: each pure function's exact answer on the inputs that tell one
form from another (1.10.0 beside 1.9.0, a version equal to a graph
target, a trailing slash), the forge calls by their exact arguments,
and the command line's refusals. `gh` is a stub first on PATH that logs
its arguments and answers from the row's files.
"""

import datetime as dt
import os
import sys
from typing import TYPE_CHECKING, override

import pytest

from belt import decoded, findings, launcher
from belt.release.pgrx import previous_release as previous
from tests.support import archives
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

# A gh that logs each call and answers the listing, or a download.
GH_STUB = """#!/bin/sh
printf '%s\\n' "$*" >> "${GH_LOG}"
if [ "$1" = api ]; then
  cat "${STUB_LISTING}"
  exit "${STUB_STATUS:-0}"
fi
while [ $# -gt 0 ]; do
  [ "$1" = --output ] && out="$2"
  shift
done
[ -n "${STUB_TARBALL}" ] || exit 1
cp "${STUB_TARBALL}" "${out}"
"""
REPO = "acme/demo"
TARBALL = archives.packed({"pkgroot/demo_ext.control": b"x=1"})
CRATE = "crates/demo-ext"
CELL = "demo_ext-1.1.0-pg18-linux-amd64.tar.gz"
LISTING = f"v1.1.0\t{CELL}\nv1.1.0\tchecksums.txt\n"
API_CALL = f"api repos/{REPO}/releases --paginate --jq {previous.LISTING_JQ}"
# 23:30 UTC on New Year's Day is already 2 January at UTC+14.
LATE = dt.datetime(2026, 1, 1, 23, 30, tzinfo=dt.UTC)
KIRITIMATI = dt.timezone(dt.timedelta(hours=14))


class LateClock(dt.datetime):
    """A clock at LATE, whose local zone is UTC+14."""

    @override
    @classmethod
    def now(cls, tz: dt.tzinfo | None = None) -> LateClock:
        """Read the clock in `tz`, the local zone without one.

        Returns:
            LATE, in that zone.

        """
        return cls.fromtimestamp(LATE.timestamp(), tz or KIRITIMATI)


class Forge:
    """A row's directory: the gh stub, its log, a crate and its answers."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
    ) -> None:
        """Put the stub first on PATH and stand in the row's directory."""
        self.root = tmp_path
        bindir = tmp_path / "bin"
        store.plant(bindir / "gh", GH_STUB)
        self.log = tmp_path / "gh.log"
        self.listing = tmp_path / "listing.txt"
        self.listing.write_text(LISTING)
        self.sql = tmp_path / CRATE / "sql"
        self.sql.mkdir(parents=True)
        self.monkeypatch = monkeypatch
        monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("GH_LOG", str(self.log))
        monkeypatch.setenv("STUB_LISTING", str(self.listing))
        monkeypatch.setenv("STUB_TARBALL", "")
        monkeypatch.setattr(sys, "argv", ["previous-release"])
        monkeypatch.delenv("MISE_TASK_NAME", raising=False)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.chdir(tmp_path)

    def graph(self, *names: str) -> None:
        """Put these files, empty, in the crate's `sql/` directory."""
        for name in names:
            (self.sql / name).write_text("")

    def tarball(self, data: bytes) -> None:
        """Serve these bytes as every download."""
        served = self.root / "served.tar.gz"
        served.write_bytes(data)
        self.monkeypatch.setenv("STUB_TARBALL", str(served))

    def calls(self) -> list[str]:
        """Each gh call, its arguments joined by spaces.

        Returns:
            The calls in order.

        """
        return self.log.read_text().splitlines()


@pytest.fixture
def forge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Forge:
    """Give each row its own Forge.

    Returns:
        The row's Forge.

    """
    return Forge(tmp_path, monkeypatch, store)


@pytest.mark.parametrize(
    ("version", "key"),
    [
        ("1.10.0", (1, 10, 0)),
        ("1.3.0-rc.1", (1, 3, 0)),
        ("1.3.0+build.7", (1, 3, 0)),
        ("1.3.0-rc+build-7", (1, 3, 0)),
    ],
)
def test_a_version_keys_by_its_core(version: str, key: tuple[int, ...]) -> None:
    """Numerically, the pre-release and build suffixes cut off."""
    assert previous.version_key(version) == key


@pytest.mark.parametrize("version", ["", "abc", "v1.2.3", "1..2", "-1.2.3"])
def test_what_is_no_version_is_refused_by_name(version: str) -> None:
    """The argument is quoted back, annotated, never a bare ValueError (#3656)."""
    with pytest.raises(findings.RefusedError) as refused:
        previous.version_key(version)
    assert str(refused.value) == f"{version!r} is not a version, X.Y.Z"
    assert refused.value.annotate


def test_the_graph_is_ordered_numerically() -> None:
    """1.10.0 is newer than 1.9.0, though it sorts first as text."""
    scripts = [
        "demo--1.2.0--1.9.0.sql",
        "demo--1.9.0--1.10.0.sql",
        "README.md",
        "other--1.0.0--2.0.0.sql",
    ]
    assert previous.graph_of(scripts, "demo") == previous.Graph(
        ["1.10.0", "1.9.0"], ["1.10.0", "1.9.0", "1.2.0"]
    )


def test_an_absent_sql_directory_names_no_script(tmp_path: Path) -> None:
    """A crate with no `sql/` has no graph, and nothing is read."""
    assert previous.scripts_in(tmp_path / "sql") == []


def test_only_files_are_scripts(tmp_path: Path) -> None:
    """A directory beside the scripts is not one."""
    (tmp_path / "demo--1.0.0--1.1.0.sql").write_text("")
    (tmp_path / "nested").mkdir()
    assert previous.scripts_in(tmp_path) == ["demo--1.0.0--1.1.0.sql"]


def test_the_targets_below_a_version_exclude_it(tmp_path: Path) -> None:
    """`below` is strict, and the union is ordered numerically."""
    sql = tmp_path / "sql"
    sql.mkdir()
    for name in ("demo--1.2.0--1.9.0.sql", "demo--1.9.0--1.10.0.sql"):
        (sql / name).write_text("")
    controls = [str(tmp_path / "demo.control")]
    assert previous.graph_targets(controls) == ["1.10.0", "1.9.0"]
    assert previous.graph_targets(controls, below="1.10.0") == ["1.9.0"]


def test_the_version_released_is_never_its_own_predecessor() -> None:
    """A graph target equal to the version is passed over, carried or not."""
    rows = [("v1.2.0", "demo-1.2.0-pg18.tar.gz"), ("v1.1.0", "demo-1.1.0-pg18.tar.gz")]
    graph = previous.Graph(["1.2.0", "1.1.0"], ["1.2.0", "1.1.0", "1.0.0"])
    assert previous.predecessor(rows, graph, "demo", "1.2.0") == (
        previous.Predecessor("1.1.0", "v1.1.0")
    )


@pytest.mark.parametrize(
    ("crate_dir", "name"),
    [("crates/demo-ext/", "demo_ext"), ("a/b/demo-ext", "demo_ext"), ("ext", "ext")],
)
def test_the_name_is_the_last_segment(crate_dir: str, name: str) -> None:
    """`basename DIR | tr - _`, a trailing slash or none."""
    assert previous.extension_name(crate_dir) == name


def test_a_listing_line_splits_at_its_first_tab() -> None:
    """A line with no tab is not an asset; an asset keeps what follows."""
    text = "v1\ta\tb\nnoise\nv2\tc\n"
    assert previous.parse_listing(text) == [("v1", "a\tb"), ("v2", "c")]


@pytest.mark.parametrize(
    ("rows", "scripts", "verdict"),
    [
        (
            [("v1.2.0", "demo_ext-1.2.0-pg18.tar.gz")],
            [],
            previous.Verdict(
                refused=False,
                message="re-run of 1.2.0; upgrade path not applicable",
            ),
        ),
        (
            [],
            ["demo_ext--1.0.0--1.1.0.sql"],
            previous.Verdict(
                refused=False,
                message="no previous release; first publish needs no upgrade path",
            ),
        ),
        (
            [("v1.1.0", "demo_ext-1.1.0-pg18.tar.gz")],
            ["demo_ext--1.0.0--1.1.0.sql", "demo_ext--1.1.0--1.2.0.sql"],
            previous.Verdict(
                refused=False, message="upgrade path 1.1.0 -> 1.2.0 present"
            ),
        ),
        (
            [("v1.1.0", "demo_ext-1.1.0-pg18.tar.gz")],
            ["demo_ext--1.0.0--1.1.0.sql"],
            previous.Verdict(
                refused=True,
                message=(
                    "no upgrade path crates/demo-ext/sql/demo_ext--1.1.0--1.2.0.sql"
                    " from published 1.1.0 (v1.1.0) — existing installations"
                    " would be stranded"
                ),
            ),
        ),
    ],
    ids=["re-run", "first publish", "present", "stranded"],
)
def test_each_verdict_is_exact(
    rows: list[tuple[str, str]], scripts: list[str], verdict: previous.Verdict
) -> None:
    """Whether the guard refuses, and its words, on each of its paths."""
    assert previous.judge(rows, scripts, CRATE, "1.2.0") == verdict


def test_a_rerun_wants_no_tarball_though_a_predecessor_exists() -> None:
    """A version already carried is a re-run, whatever came before."""
    rows = [
        ("v1.2.0", "demo_ext-1.2.0-pg18.tar.gz"),
        ("v1.1.0", "demo_ext-1.1.0-pg18.tar.gz"),
    ]
    scripts = ["demo_ext--1.0.0--1.1.0.sql"]
    assert previous.wanted(rows, scripts, CRATE, "1.2.0", ("18", "amd64")) is None


def test_the_record_lists_each_extension_on_its_own_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sorted by name, one line each, dated by the UTC day.

    beta's one target, 1.1.0, is on no release, so it has no
    predecessor; the 1.0.0 it upgrades from is still recorded.
    """
    monkeypatch.setattr(dt, "datetime", LateClock)
    for name in ("beta", "alpha"):
        sql = tmp_path / name / "sql"
        sql.mkdir(parents=True)
        (sql / f"{name}--1.0.0--1.1.0.sql").write_text("")
    controls = [str(tmp_path / n / f"{n}.control") for n in ("beta", "alpha")]
    rows = [("v1.1.0", "alpha-1.1.0-pg18.tar.gz"), ("v1.0.0", "beta-1.0.0-pg18.tar.gz")]
    out = tmp_path / "record"
    answers = previous.write_record(rows, controls, "1.2.0", str(out))
    assert answers == [None, previous.Predecessor("1.1.0", "v1.1.0")]
    header = previous.RECORD_HEADER.format(observed="2026-01-01", provenance="v1.2.0")
    assert out.read_text() == header + "alpha 1.1.0\nbeta 1.0.0\n"


def test_the_listing_is_one_paginated_call(forge: Forge) -> None:
    """Every release of the repository asked, through the one filter."""
    assert previous.listing(REPO) == (
        0,
        [("v1.1.0", CELL), ("v1.1.0", "checksums.txt")],
    )
    assert forge.calls() == [API_CALL]


def test_a_listing_that_is_not_utf_8_is_refused(forge: Forge) -> None:
    """In the reader's words, never a UnicodeDecodeError (#3656)."""
    forge.listing.write_bytes(b"v1\t\xff\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        previous.listing(REPO)
    assert str(refused.value) == "not UTF-8: byte 3 cannot be decoded"


@pytest.mark.usefixtures("forge")
def test_a_failed_read_is_gh_s_own_status(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Never a first publish: the guard ends with what gh ended with."""
    monkeypatch.setenv("STUB_STATUS", "4")
    status = previous.main([
        "guard",
        "--repo",
        REPO,
        "--version",
        "1.2.0",
        "--crate-dir",
        CRATE,
    ])
    assert (status, capfd.readouterr().out) == (4, "")


def fetch_args(forge: Forge) -> list[str]:
    """Ask fetch for the pg18/amd64 cell of 1.2.0.

    Returns:
        The command's arguments.

    """
    return [
        "fetch",
        "--repo",
        REPO,
        "--version",
        "1.2.0",
        "--crate-dir",
        CRATE,
        "--pg",
        "18",
        "--arch",
        "amd64",
        "--tarball",
        str(forge.root / "prev.tar.gz"),
        "--dest",
        str(forge.root / "prevroot"),
    ]


def test_fetch_unpacks_the_predecessor_s_cell(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """The cell's tarball of the predecessor's release, unpacked under DEST."""
    forge.graph("demo_ext--1.0.0--1.1.0.sql")
    forge.tarball(TARBALL)
    status = previous.main(fetch_args(forge))
    assert (status, capfd.readouterr()) == (0, ("1.1.0\n", ""))
    unpacked = forge.root / "prevroot" / "pkgroot" / "demo_ext.control"
    assert unpacked.read_text() == "x=1"
    assert forge.calls() == [
        API_CALL,
        (
            f"release download v1.1.0 --repo {REPO} --pattern {CELL}"
            f" --output {forge.root / 'prev.tar.gz'}"
        ),
    ]


def test_an_unreadable_tarball_ends_fetch_with_its_reason(
    forge: Forge, capfd: pytest.CaptureFixture[str]
) -> None:
    """Bytes that are no archive are a failure, named by the file."""
    forge.graph("demo_ext--1.0.0--1.1.0.sql")
    forge.tarball(b"not an archive")
    status = launcher.ended(lambda: previous.main(fetch_args(forge)))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    tarball = forge.root / "prev.tar.gz"
    assert err == f"previous-release: {tarball}: Not a gzipped file (b'no')\n"


REQUIRED = {
    "guard": ["--repo", REPO, "--version", "1.2.0", "--crate-dir", CRATE],
    "fetch": [
        *("--repo", REPO, "--version", "1.2.0", "--crate-dir", CRATE),
        *("--pg", "18", "--arch", "amd64", "--tarball", "t", "--dest", "d"),
    ],
}


@pytest.mark.parametrize(
    ("mode", "flag"),
    [
        (mode, flags[i])
        for mode, flags in REQUIRED.items()
        for i in range(0, len(flags), 2)
    ],
)
def test_every_flag_of_a_mode_is_required(
    mode: str, flag: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A mode run without one of its flags is a usage error, by name."""
    flags = REQUIRED[mode]
    at = flags.index(flag)
    with pytest.raises(SystemExit) as ended:
        previous.main([mode, *flags[:at], *flags[at + 2 :]])
    assert ended.value.code == support.USAGE
    last = capfd.readouterr().err.splitlines()[-1]
    assert last == (
        f"belt previous-release {mode}: error:"
        f" the following arguments are required: {flag}"
    )


def test_a_mode_is_required(capfd: pytest.CaptureFixture[str]) -> None:
    """No mode is a usage error, by the command's name."""
    with pytest.raises(SystemExit) as ended:
        previous.main([])
    assert ended.value.code == support.USAGE
    last = capfd.readouterr().err.splitlines()[-1]
    assert last == (
        "belt previous-release: error: the following arguments are required: mode"
    )
