"""audit:std-replacements' command, belt/std_replacements.py (#3279).

Run in this process in a planted git tree, ended as the launcher ends
it, over a stub `cargo` and a stub `cargo-deny`. cargo answers that each
manifest is its own workspace; cargo-deny logs its arguments, writes to
stderr what the row planted for the root it was handed, and exits 0,
as the real one does for a list it never read, so no row can pass by
its status. What it writes is recorded from the pinned cargo-deny
(testdata/SOURCE.md), whole or with its last line cut.
"""

from pathlib import Path

import pytest

from belt import deny_config, findings, launcher, std_replacements
from tests.support import shared as support
from tests.support import standins

TASK = "audit:std-replacements"
RECORDED = Path(__file__).parents[1] / "testdata" / "cargo-deny-0.22.3-std-replacements"
LAZY = "crate 'lazy_static = 1.5.1' is partially or fully replaced in std and/or core"
ONCE = "crate 'once_cell = 1.21.4' is partially or fully replaced in std and/or core"

CARGO_STUB = """#!{bash}
if [[ $1 == locate-project ]]; then
  echo "${PWD}/$4"
  exit 0
fi
printf 'cargo %s\\n' "$*" >> "${STUB_LOG}"
[[ $* != *"--manifest-path ${STUB_UNFETCHED:-none}" ]]
"""
DENY_STUB = """#!{bash}
printf 'cargo-deny %s\\n' "$*" >> "${STUB_LOG}"
printf '%s\\n' "$(<"$5")" > "${STUB_SCANS}/config"
while IFS= read -r line; do
  printf '%s\\n' "${line}" >&2
done < "${STUB_SCANS}/${3//\\//-}"
"""


class Planted:
    """A git tree of Rust workspaces, and what cargo-deny writes for each."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        track: support.Track,
        monkeypatch: pytest.MonkeyPatch,
        store: standins.Store,
    ) -> None:
        """Plant the stubs on a PATH of their own, and an empty tree."""
        self.track = track
        self.root = tmp_path / "tree"
        self.scans = tmp_path / "scans"
        self.bin = tmp_path / "bin"
        self.log = tmp_path / "calls.log"
        for directory in (self.root, self.scans):
            directory.mkdir()
        for name, body in {"cargo": CARGO_STUB, "cargo-deny": DENY_STUB}.items():
            text = body.replace("{bash}", support.tool("bash"))
            store.toolchain(self.bin / name, text)
        (self.bin / "git").symlink_to(support.tool("git"))
        for name, value in {
            "PATH": str(self.bin),
            "MISE_TASK_NAME": TASK,
            "ORG_FINDINGS": "",
            "STUB_LOG": str(self.log),
            "STUB_SCANS": str(self.scans),
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.root)

    def workspace(self, directory: str, scan: str, lists: str = "") -> None:
        """Track a workspace in `directory`, for which cargo-deny writes `scan`."""
        manifest = Path(directory) / "Cargo.toml"
        planted = self.root / manifest
        planted.parent.mkdir(exist_ok=True)
        planted.write_text("[workspace]\n")
        planted.with_name("Cargo.lock").write_text("")
        planted.with_name("deny.toml").write_text(lists)
        (self.scans / str(manifest).replace("/", "-")).write_text(scan)
        self.track(self.root)

    def calls(self) -> list[str]:
        """Read what the stubs were called with.

        Returns:
            Each logged call, in order.

        """
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, track=track, monkeypatch=monkeypatch, store=store)


def recorded(name: str) -> str:
    """Read one recorded scan.

    Returns:
        Its lines, as cargo-deny wrote them.

    """
    return (RECORDED / f"{name}.jsonl").read_text()


def audited(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command as the launcher ends it.

    Returns:
        Its status and both streams.

    """
    status = launcher.ended(lambda: std_replacements.main([]))
    out, err = capfd.readouterr()
    return status, out, err


def test_a_list_that_could_not_be_fetched_is_red_never_green(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two ERROR lines and a clean summary, exit 0: refused, both quoted."""
    planted.workspace("", recorded("unreachable"))
    said = (
        f"{TASK}: Cargo.lock: cargo-deny logged an error, so nothing was judged\n"
        "  failed to fetch std-replacement-data - failed to clone: "
        '["clone", "--depth=1", "--branch", "collated",'
        ' "https://github.com/embarkstudios/std-replacement-data",'
        ' "../t-u/cargo-deny/std-replacement-data"]\n'
        "  Cloning into '../t-u/cargo-deny/std-replacement-data'...\n"
        "  fatal: unable to access"
        " 'https://github.com/embarkstudios/std-replacement-data/':"
        " Failed to connect to 127.0.0.1 port 1 after 0 ms:"
        " Couldn't connect to server\n"
        "  failed to load std-replacement-data - failed to open"
        " '../t-u/cargo-deny/std-replacement-data/all.bin':"
        " No such file or directory (os error 2)\n"
    )
    assert audited(capfd) == (1, "", said)


def test_a_crate_the_standard_library_replaces_is_a_finding_on_its_lock(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each error diagnostic, in cargo-deny's words, on the root's lock."""
    planted.workspace("tools", recorded("replaced"))
    assert audited(capfd) == (
        1,
        f"{TASK}: tools/Cargo.lock: 2 replaced crate(s)\n",
        f"{TASK}: tools/Cargo.lock: {LAZY}\n{TASK}: tools/Cargo.lock: {ONCE}\n",
    )


def test_a_scan_with_no_summary_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The clean scan cut before its last line, and one that wrote nothing."""
    unfinished = "".join(recorded("clean").splitlines(keepends=True)[:-1])
    planted.workspace("", unfinished)
    planted.workspace("silent", "")
    said = "cargo-deny wrote no summary: the scan did not finish"
    assert audited(capfd) == (
        1,
        "",
        f"{TASK}: Cargo.lock: {said}\n{TASK}: silent/Cargo.lock: {said}\n",
    )


def test_output_that_is_not_json_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Words cargo-deny does not write as JSON: refused, on the lock."""
    planted.workspace("", "Killed\n" + recorded("clean"))
    said = (
        f"{TASK}: Cargo.lock: the output is not cargo-deny's JSON:"
        " Expecting value: line 1 column 1 (char 0)\n"
    )
    assert audited(capfd) == (1, "", said)


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("[]", "the line is not an object"),
        ('{"type":"summary"}', "fields is not an object"),
        (
            '{"type":"diagnostic","fields":{"severity":"error","code":"replaced-in-std"}}',
            "fields.message is not a string",
        ),
        (
            '{"type":"log","fields":{"level":"ERROR"}}',
            "fields.message is not a string",
        ),
    ],
)
def test_a_line_of_another_shape_is_refused_by_name(line: str, why: str) -> None:
    """A shape cargo-deny does not write names what is wrong, on the lock."""
    with pytest.raises(findings.RefusedError) as refused:
        std_replacements.judged(line.encode(), "Cargo.lock")
    assert (str(refused.value), refused.value.subject) == (
        f"the output is not cargo-deny's JSON: {why}",
        "Cargo.lock",
    )


def test_the_scan_is_handed_the_composed_config_and_the_check(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The root's lists and the policy whole, then the one table; online."""
    lists = '[[bans.skip]]\ncrate = "a"\n'
    planted.workspace("", recorded("clean"), lists)
    assert audited(capfd)[0] == 0
    on = "--manifest-path Cargo.toml"
    fetched, scanned = planted.calls()
    assert fetched == f"cargo fetch --locked --quiet {on}"
    start, _, rest = scanned.partition(" --config ")
    config, _, asked = rest.partition(" ")
    assert (start, asked) == (f"cargo-deny deny {on}", "--format json check bans")
    assert config.endswith("/deny-std-replacements.toml")
    assert not Path(config).exists(), "the config outlived the task"
    policy = deny_config.policy(["x86_64-unknown-linux-gnu"], scripts=False)
    check = std_replacements.CHECK.read_text()
    assert (planted.scans / "config").read_text() == f"{lists}\n{policy}{check}"


def test_an_error_that_names_no_replaced_crate_is_not_this_audit_s() -> None:
    """The config is the gate's, so a ban is lint:deny's to say."""
    lines = recorded("replaced").encode().splitlines(keepends=True)
    lines[0] = lines[0].replace(b'"replaced-in-std"', b'"duplicate"')
    assert std_replacements.judged(b"".join(lines), "Cargo.lock") == (ONCE,)


def test_a_root_with_no_lists_is_refused_on_its_directory(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """As every cargo-deny task refuses it, before cargo-deny starts."""
    planted.workspace("a", recorded("clean"))
    (planted.root / "a" / "deny.toml").unlink()
    planted.track(planted.root)
    assert audited(capfd) == (1, "", f"{TASK}: a: {deny_config.NO_LISTS}\n")
    assert planted.calls() == []


def test_a_clean_scan_is_green(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """INFO lines and a warning are no finding, and the run says it judged."""
    planted.workspace("", recorded("clean"))
    assert audited(capfd) == (0, f"{TASK}: Cargo.lock: 0 replaced crate(s)\n", "")


def test_a_red_root_does_not_hide_the_next(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A refused root, then one with findings: both are said."""
    planted.workspace("a", recorded("unreachable"))
    planted.workspace("b", recorded("replaced"))
    status, _out, err = audited(capfd)
    assert status == 1
    said = [line for line in err.splitlines() if line.startswith(TASK)]
    assert said == [
        f"{TASK}: a/Cargo.lock: cargo-deny logged an error, so nothing was judged",
        f"{TASK}: b/Cargo.lock: {LAZY}",
        f"{TASK}: b/Cargo.lock: {ONCE}",
    ]


def test_a_failed_fetch_reds_the_root_and_the_next_is_still_scanned(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo refuses the first root: no scan of it, red, and the next is judged."""
    monkeypatch.setenv("STUB_UNFETCHED", "a/Cargo.toml")
    planted.workspace("a", recorded("clean"))
    planted.workspace("b", recorded("clean"))
    assert audited(capfd) == (1, f"{TASK}: b/Cargo.lock: 0 replaced crate(s)\n", "")
    scanned = [c.split(" ")[3] for c in planted.calls() if c.startswith("cargo-deny ")]
    assert scanned == ["b/Cargo.toml"]


def test_no_lock_tracked_is_the_skip(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The task's skip line, before cargo is looked for."""
    (planted.bin / "cargo").unlink()
    planted.track(planted.root)
    assert audited(capfd) == (0, f"{TASK}: no Cargo.lock tracked, skipped\n", "")


def test_no_cargo_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked lock and no cargo pinned: refused, and nothing run."""
    planted.workspace("", recorded("clean"))
    (planted.bin / "cargo").unlink()
    assert audited(capfd) == (
        1,
        "",
        standins.refused(TASK, "cargo"),
    )
    assert planted.calls() == []


def test_no_cargo_deny_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Refused on each root as the walk meets it, and never in a traceback."""
    planted.workspace("a", recorded("clean"))
    planted.workspace("b", recorded("clean"))
    (planted.bin / "cargo-deny").unlink()
    said = f"{TASK}: cargo-deny: No such file or directory\n  {support.lacks('rust')}\n"
    assert audited(capfd) == (1, "", said * 2)


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse refuses one by name."""
    with pytest.raises(SystemExit) as ended:
        std_replacements.main(["extra"])
    _out, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert err.startswith("usage: belt std-replacements "), err
    assert "unrecognized arguments: extra" in err, err
