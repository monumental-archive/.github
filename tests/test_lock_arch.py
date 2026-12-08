"""Tests for lock_arch.py, the lock architecture-agreement check."""

import io
import pathlib
import re
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import lock_arch

if TYPE_CHECKING:
    from tests import support

# A lock with nothing to name, as a typed list.
NO_CANDIDATES: list[lock_arch.Candidate] = []


# The architecture a release asset's filename claims.
def test_real_org_asset_names() -> None:
    """Every spelling the org's own locks actually contain."""
    cases = {
        "wasm-pack-v0.15.0-aarch64-apple-darwin.tar.gz": "arm64",
        "wasm-pack-v0.15.0-x86_64-apple-darwin.tar.gz": "x64",
        "committed-v1.1.11-x86_64-apple-darwin.tar.gz": "x64",
        "committed-v1.1.11-aarch64-unknown-linux-musl.tar.gz": "arm64",
        "actionlint_1.7.12_darwin_arm64.tar.gz": "arm64",
        "cargo-deny-0.20.2-aarch64-apple-darwin.tar.gz": "arm64",
    }
    for asset, want in cases.items():
        assert lock_arch.asset_arch(asset) == want


def test_longest_token_wins() -> None:
    """`x86_64` must not be read as the 32-bit `x86` it contains."""
    assert lock_arch.asset_arch("tool-x86_64-linux.tar.gz") == "x64"


def test_no_architecture_named() -> None:
    """A name carrying no architecture is unjudgeable, not a mismatch."""
    assert lock_arch.asset_arch("shellcheck-v0.11.0.zip") is None
    assert lock_arch.asset_arch("ruby-4.0.6.macos.tar.gz") is None


# The OS and architecture a mise platform key declares.
def test_keys_the_org_locks_use() -> None:
    """Including the ABI-suffixed forms, whose suffix is not an arch."""
    cases = {
        "macos-arm64": ("macos", "arm64"),
        "macos-x64": ("macos", "x64"),
        "linux-arm64-musl": ("linux", "arm64"),
        "linux-x64-musl": ("linux", "x64"),
        "windows-x64": ("windows", "x64"),
    }
    for key, want in cases.items():
        assert lock_arch.platform_families(key) == want


def test_unrecognised_key_is_not_evidence() -> None:
    """An unknown OS or a key with no architecture yields nothing."""
    assert lock_arch.platform_families("plan9-arm64") is None
    assert lock_arch.platform_families("linux") is None


# The expression the caller matches against a real asset list.
def test_matches_both_naming_orders() -> None:
    """Architecture-first and architecture-last are both real."""
    pattern = lock_arch.native_regex("macos", "arm64")
    assert re.search(pattern, "wasm-pack-v0.15.0-aarch64-apple-darwin.tar.gz")
    assert re.search(pattern, "actionlint_1.7.12_darwin_arm64.tar.gz")


def test_rejects_the_wrong_architecture() -> None:
    """The x86_64 darwin asset is what #811 is about; it must not match."""
    pattern = lock_arch.native_regex("macos", "arm64")
    assert not re.search(pattern, "wasm-pack-v0.15.0-x86_64-apple-darwin.tar.gz")


def test_rejects_the_right_arch_on_the_wrong_os() -> None:
    """An arm64 LINUX asset does not make macos-arm64 satisfiable."""
    pattern = lock_arch.native_regex("macos", "arm64")
    assert not re.search(pattern, "committed-v1.1.11-aarch64-unknown-linux-musl.tar.gz")


def test_is_a_valid_ere() -> None:
    """The caller hands this to grep -E; it must compile."""
    for os_family in ("macos", "linux", "windows"):
        for arch in ("x64", "arm64"):
            re.compile(lock_arch.native_regex(os_family, arch))


# Recovering owner/repo and tag from a download URL.
def test_release_download_url() -> None:
    """The shape every aqua github_release asset URL takes."""
    url = (
        "https://github.com/wasm-bindgen/wasm-pack/releases/download/"
        "v0.15.0/wasm-pack-v0.15.0-aarch64-apple-darwin.tar.gz"
    )
    assert lock_arch.release_source(url) == ("wasm-bindgen/wasm-pack", "v0.15.0")


def test_non_release_url_has_no_asset_list() -> None:
    """A tool served from elsewhere cannot be checked this way."""
    assert (
        lock_arch.release_source("https://nodejs.org/dist/v24.0.0/node.tar.gz") is None
    )


# End to end over a lock file, which is what the task runs.
def _lock(tmp_path: pathlib.Path, body: str) -> pathlib.Path:
    """Write a lock file into the row's directory.

    Returns:
        The path written.

    """
    path = tmp_path / "mise.lock"
    path.write_text(body)
    return path


def test_reports_the_811_defect(tmp_path: pathlib.Path) -> None:
    """The real wasm-pack entry, verbatim from a consumer's lock."""
    path = _lock(
        tmp_path,
        '[[tools."aqua:rustwasm/wasm-pack"]]\n'
        'version = "0.15.0"\n\n'
        '[tools."aqua:rustwasm/wasm-pack"."platforms.macos-arm64"]\n'
        'checksum = "sha256:d3f1a4a3"\n'
        'url = "https://github.com/wasm-bindgen/wasm-pack/releases/'
        'download/v0.15.0/wasm-pack-v0.15.0-x86_64-apple-darwin.tar.gz"\n',
    )
    assert lock_arch.candidates(path) == [
        lock_arch.Candidate(
            path,
            "aqua:rustwasm/wasm-pack",
            "macos-arm64",
            "macos/arm64",
            "wasm-pack-v0.15.0-x86_64-apple-darwin.tar.gz",
            "wasm-bindgen/wasm-pack",
            "v0.15.0",
            lock_arch.native_regex("macos", "arm64"),
        )
    ]


def test_agreeing_entry_is_silent(tmp_path: pathlib.Path) -> None:
    """The corrected entry must produce nothing at all."""
    path = _lock(
        tmp_path,
        '[[tools."aqua:rustwasm/wasm-pack"]]\n'
        'version = "0.15.0"\n\n'
        '[tools."aqua:rustwasm/wasm-pack"."platforms.macos-arm64"]\n'
        'url = "https://github.com/wasm-bindgen/wasm-pack/releases/'
        'download/v0.15.0/wasm-pack-v0.15.0-aarch64-apple-darwin.tar.gz"\n',
    )
    assert lock_arch.candidates(path) == NO_CANDIDATES


def test_unjudgeable_asset_is_not_reported(tmp_path: pathlib.Path) -> None:
    """No architecture in the name means no disagreement to claim."""
    path = _lock(
        tmp_path,
        "[[tools.shellcheck]]\n"
        'version = "0.11.0"\n\n'
        '[tools.shellcheck."platforms.windows-x64"]\n'
        'url = "https://github.com/koalaman/shellcheck/releases/'
        'download/v0.11.0/shellcheck-v0.11.0.zip"\n',
    )
    assert lock_arch.candidates(path) == NO_CANDIDATES


def test_a_lock_with_no_tools_says_nothing(
    tmp_path: pathlib.Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """No `tools` table at all: no candidate, nothing said."""
    assert (
        lock_arch.candidates(_lock(tmp_path, "lockfile_version = 4\n")) == NO_CANDIDATES
    )
    assert capfd.readouterr() == ("", "")


WASM_PACK = (
    "https://github.com/wasm-bindgen/wasm-pack/releases/download/v0.15.0/"
    "wasm-pack-v0.15.0-x86_64-apple-darwin.tar.gz"
)


@pytest.mark.parametrize(
    "tool",
    [
        pytest.param(
            f'[tools.wasm-pack."platforms.macos-arm64"]\nurl = "{WASM_PACK}"\n',
            id="one table, not an array",
        ),
        pytest.param(
            f'tools.wasm-pack = [1, {{ "platforms.macos-arm64" = {{ url ='
            f' "{WASM_PACK}" }} }}]\n',
            id="a block that is not a table, then one that is",
        ),
    ],
)
def test_every_block_of_a_tool_is_judged(tool: str, tmp_path: pathlib.Path) -> None:
    """A tool's entry is read whatever shape holds it."""
    found = lock_arch.candidates(_lock(tmp_path, tool))
    assert found is not None
    assert [(c.tool, c.platform) for c in found] == [("wasm-pack", "macos-arm64")]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        pytest.param("macos-arm64", {"url": WASM_PACK}, id="not a platform key"),
        pytest.param("platforms.macos-arm64", WASM_PACK, id="not a table"),
        pytest.param("platforms.macos-arm64", {"url": 1}, id="a url not a string"),
        pytest.param(
            "platforms.macos-arm64",
            {"url": WASM_PACK.replace("x86_64-apple-darwin", "universal-apple-darwin")},
            id="a universal build",
        ),
    ],
)
def test_an_entry_that_cannot_disagree_is_not_judged(key: str, value: object) -> None:
    """Each case `entry` leaves alone: no candidate."""
    assert lock_arch.entry(pathlib.Path("mise.lock"), "t", key, value) is None


def test_empty_lock_is_clean(tmp_path: pathlib.Path) -> None:
    """A lock with no tools is not an error."""
    assert lock_arch.candidates(_lock(tmp_path, "[tools]\n")) == NO_CANDIDATES


DEFECT = (
    '[[tools."aqua:rustwasm/wasm-pack"]]\n'
    'version = "0.15.0"\n\n'
    '[tools."aqua:rustwasm/wasm-pack"."platforms.macos-arm64"]\n'
    'checksum = "sha256:d3f1a4a3"\n'
    'url = "https://github.com/wasm-bindgen/wasm-pack/releases/'
    'download/v0.15.0/wasm-pack-v0.15.0-x86_64-apple-darwin.tar.gz"\n'
)
ASSET = "wasm-pack-v0.15.0-x86_64-apple-darwin.tar.gz"
NATIVE = "wasm-pack-v0.15.0-aarch64-apple-darwin.tar.gz"
RELEASE = "wasm-bindgen/wasm-pack@v0.15.0"
ENDPOINT = "repos/wasm-bindgen/wasm-pack/releases/tags/v0.15.0"
TOOL = "aqua:rustwasm/wasm-pack"
TASK = "audit:lock-arch"
USAGE = 2
OK = f"{TASK}: ok\n"
# The three lines an entry with no native asset to choose prints.
EMULATED = (
    f"{TASK}: {TOOL} [macos-arm64] resolves {ASSET}; {RELEASE}\n"
    "  publishes no macos/arm64 asset at all, so emulation is the only\n"
    "  thing upstream offers — not a defect.\n"
)
SUMMED = f"{TASK}: lock entries naming an architecture they do not carry:"
REMEDY = (
    "  a native asset exists for each. Correct the resolution — the belt's\n"
    "  mise/aqua-registry.yaml is the delivered channel for an aqua package.\n"
)


def red_entry(lock: pathlib.Path, native: str) -> str:
    """Spell the finding for one entry whose release has a native asset.

    Returns:
        Its three lines.

    """
    return (
        f"{TASK}: {TOOL} [macos-arm64] in {lock} resolves {ASSET},\n"
        f"  but {RELEASE} publishes {native} — the lock names an\n"
        "  architecture it does not carry.\n"
    )


class Planted:
    """A lock, and a stand-in gh on PATH serving one release's assets."""

    def __init__(
        self,
        tmp_path: pathlib.Path,
        monkeypatch: pytest.MonkeyPatch,
        assets: str | None,
    ) -> None:
        """Plant the lock and the stand-in.

        `assets` is what the listing prints, one name per line, or None
        for a listing that does not read.

        """
        self.monkeypatch = monkeypatch
        self.lock = tmp_path / "mise.lock"
        self.lock.write_text(DEFECT)
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        listing = tmp_path / "assets"
        answer = "exit 1\n"
        if assets is not None:
            listing.write_text(assets)
            answer = f'cat "{listing}"\n'
        gh = self.bin / "gh"
        gh.write_text(
            "#!/bin/sh\n"
            f'[ "$*" = "api {ENDPOINT} --jq .assets[].name" ] || exit 2\n' + answer
        )
        gh.chmod(0o755)
        monkeypatch.setenv("PATH", f"{self.bin}:/usr/bin:/bin")
        monkeypatch.setenv("MISE_TASK_NAME", TASK)
        monkeypatch.setenv("ORG_FINDINGS", "")

    def run(
        self, capfd: pytest.CaptureFixture[str], *names: str
    ) -> tuple[int, str, str]:
        """Run the command on the lock paths given, else the planted lock.

        Returns:
            The status, stdout and stderr.

        """
        listing = "".join(f"{name}\0" for name in names or (str(self.lock),))
        self.monkeypatch.setattr(sys, "stdin", io.StringIO(listing))
        status = lock_arch.main([])
        out, err = capfd.readouterr()
        return status, out, err


def test_a_native_asset_unchosen_is_red(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The release publishes the arm64 build the lock did not name.

    The asset names are matched without regard to case, and the first
    match is the one named.

    """
    upper = NATIVE.upper()
    tree = Planted(tmp_path, monkeypatch, f"{ASSET}\n{upper}\n{NATIVE}\n")
    want = red_entry(tree.lock, upper) + f"{SUMMED} {TOOL}[macos-arm64]\n" + REMEDY
    assert tree.run(capfd) == (1, "", want)


def test_every_red_entry_is_named_then_summed(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two locks red together: each entry, then one finding naming both."""
    tree = Planted(tmp_path, monkeypatch, f"{NATIVE}\n")
    other = tmp_path / "sub" / "mise.lock"
    other.parent.mkdir()
    other.write_text(DEFECT)
    both = f"{SUMMED} {TOOL}[macos-arm64] {TOOL}[macos-arm64]\n"
    want = red_entry(tree.lock, NATIVE) + red_entry(other, NATIVE) + both + REMEDY
    assert tree.run(capfd, str(tree.lock), str(other)) == (1, "", want)


def test_no_native_asset_is_emulation_not_a_defect(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Upstream ships no arm64 build: said, and green."""
    tree = Planted(tmp_path, monkeypatch, f"{ASSET}\nchecksums.txt\n")
    assert tree.run(capfd) == (0, EMULATED + OK, "")


def test_an_unread_listing_is_not_judged(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A listing gh cannot read reds: not judged, not passed."""
    tree = Planted(tmp_path, monkeypatch, None)
    want = (
        f"{TASK}: CANNOT_JUDGE {RELEASE} — the release listing did not read\n"
        "  (rate limit, or a tag that no longer exists). Not judged, not passed.\n"
    )
    assert tree.run(capfd) == (1, "", want)


def test_an_unread_listing_leaves_the_rest_judged(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One release unread, the next still asked: both said, red once."""
    tree = Planted(tmp_path, monkeypatch, f"{NATIVE}\n")
    older = tmp_path / "older" / "mise.lock"
    older.parent.mkdir()
    older.write_text(DEFECT.replace("v0.15.0", "v0.14.0"))
    want = (
        f"{TASK}: CANNOT_JUDGE wasm-bindgen/wasm-pack@v0.14.0 — the release"
        " listing did not read\n"
        "  (rate limit, or a tag that no longer exists). Not judged, not passed.\n"
        + red_entry(tree.lock, NATIVE)
        + f"{SUMMED} {TOOL}[macos-arm64]\n"
        + REMEDY
    )
    assert tree.run(capfd, str(older), str(tree.lock)) == (1, "", want)


def cannot_read(lock: pathlib.Path, said: str) -> str:
    """Spell the finding for a lock that did not read.

    Returns:
        Its three lines.

    """
    return (
        f"{TASK}: CANNOT_JUDGE {lock} — the lock did not read\n"
        f"  {said}\n"
        "  Not judged, not passed.\n"
    )


@pytest.mark.parametrize(
    ("body", "said"),
    [
        pytest.param(
            b"[tools\n",
            "Expected ']' at the end of a table declaration (at line 1, column 7)",
            id="not TOML",
        ),
        pytest.param(b"tools = 1\n", "tools is not an object", id="tools not a table"),
    ],
)
def test_an_unreadable_lock_is_red_and_named(
    body: bytes,
    said: str,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A lock the loader refuses: named, red, and never `ok`."""
    tree = Planted(tmp_path, monkeypatch, None)
    tree.lock.write_bytes(body)
    assert tree.run(capfd) == (1, "", cannot_read(tree.lock, said))


def test_a_lock_that_is_not_utf8_is_red_and_named(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Bytes that are not UTF-8 are the loader's refusal, never a traceback."""
    tree = Planted(tmp_path, monkeypatch, None)
    tree.lock.write_bytes(b"[tools] # \xff\n")
    said = "not UTF-8: byte 10 cannot be decoded"
    assert tree.run(capfd) == (1, "", cannot_read(tree.lock, said))


def test_an_unreadable_lock_leaves_the_rest_judged(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The first lock does not read; the second is still judged, red."""
    tree = Planted(tmp_path, monkeypatch, f"{NATIVE}\n")
    unreadable = tmp_path / "broken" / "mise.lock"
    unreadable.parent.mkdir()
    unreadable.write_text("tools = 1\n")
    want = (
        cannot_read(unreadable, "tools is not an object")
        + red_entry(tree.lock, NATIVE)
        + f"{SUMMED} {TOOL}[macos-arm64]\n"
        + REMEDY
    )
    assert tree.run(capfd, str(unreadable), str(tree.lock)) == (1, "", want)


def test_gh_missing_cannot_judge(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No gh, no listing: red before any lock is read."""
    tree = Planted(tmp_path, monkeypatch, "")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    want = (
        f"{TASK}: gh is missing — CANNOT_JUDGE. This check asks a\n"
        "  release which assets it published; without gh it cannot ask.\n"
    )
    assert tree.run(capfd) == (1, "", want)


def test_agreeing_and_absent_locks_are_ok(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No candidate asks nothing; an empty entry and a missing file pass."""
    tree = Planted(tmp_path, monkeypatch, None)
    tree.lock.write_text(DEFECT.replace(ASSET, NATIVE))
    absent = str(tmp_path / "absent")
    assert tree.run(capfd, "", str(tree.lock), absent) == (0, OK, "")


def test_the_help_is_argparses(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as raised:
        lock_arch.main(["--help"])
    assert raised.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt lock-arch [-h]\n\n"
            "Judge every lock on stdin against the releases it names\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


def test_arguments_are_refused(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none."""
    with pytest.raises(SystemExit) as raised:
        lock_arch.main(["x"])
    assert raised.value.code == USAGE
    assert "unrecognized arguments: x" in capfd.readouterr().err


@pytest.mark.belt_child
def test_the_task_skips_a_tree_with_no_lock(
    tmp_path: pathlib.Path,
    env: support.Env,
    task_run: support.TaskRunner,
    track: support.Track,
) -> None:
    """No tracked mise.lock: the guard skips before the belt starts."""
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=env(ORG_FINDINGS="") | as_mise.env,
        capture_output=True,
        text=True,
    )
    skipped = f"{TASK}: no mise.lock tracked, skipped\n"
    assert (done.returncode, done.stdout) == (0, skipped), done.stderr


@pytest.mark.belt_child
def test_the_task_hands_its_locks_to_the_command(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    task_run: support.TaskRunner,
    track: support.Track,
) -> None:
    """Tracked locks reach the command; one under vendor/ does not."""
    tree = Planted(tmp_path, monkeypatch, f"{ASSET}\n")
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "mise.lock").write_text(DEFECT)
    track(tmp_path)
    as_mise = task_run(TASK)
    environ = env(ORG_PYTHON=sys.executable, ORG_FINDINGS="")
    environ["PATH"] = f"{tree.bin}:{environ['PATH']}"
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout) == (0, EMULATED + OK), done.stderr
