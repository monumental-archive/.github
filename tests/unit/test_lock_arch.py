"""Tests for lock_arch.py, the lock architecture-agreement check.

The readers row by row, then `main` in process on a tree the row makes
and tracks, with a stand-in gh on PATH: the tracked locks it judges
(vendor/ aside), its skip when none is tracked, each lock that does
not read and each listing that does not, said and the rest judged, and
no gh of the belt's, refused (#2706, #3544).
"""

import pathlib
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, lock_arch, pinned
from belt.skipped import Skip
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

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
        assert lock_arch.family(asset, lock_arch.ARCH_TOKENS) == want


def test_longest_token_wins() -> None:
    """`x86_64` must not be read as the 32-bit `x86` it contains."""
    assert lock_arch.family("tool-x86_64-linux.tar.gz", lock_arch.ARCH_TOKENS) == "x64"


def test_no_architecture_named() -> None:
    """A name carrying no architecture is unjudgeable, not a mismatch."""
    assert lock_arch.family("shellcheck-v0.11.0.zip", lock_arch.ARCH_TOKENS) is None
    assert lock_arch.family("ruby-4.0.6.macos.tar.gz", lock_arch.ARCH_TOKENS) is None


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


# Whether a published asset is the one the key should have named.
@pytest.mark.parametrize(
    ("asset", "declared"),
    [
        ("wasm-pack-v0.15.0-aarch64-apple-darwin.tar.gz", "macos/arm64"),
        ("actionlint_1.7.12_darwin_arm64.tar.gz", "macos/arm64"),
        ("protoc-35.1-osx-aarch_64.zip", "macos/arm64"),
        ("tool-macOS-ARM64.zip", "macos/arm64"),
        ("protoc-35.1-win64.zip", "windows/x64"),
        ("linuxkit-windows-amd64.exe", "windows/x64"),
    ],
)
def test_a_native_asset_is_known_by_both_names(asset: str, declared: str) -> None:
    """In either order, and by every spelling an architecture is read by."""
    assert lock_arch.is_native(asset, declared)


@pytest.mark.parametrize(
    ("asset", "declared"),
    [
        ("wasm-pack-v0.15.0-x86_64-apple-darwin.tar.gz", "macos/arm64"),
        ("committed-v1.1.11-aarch64-unknown-linux-musl.tar.gz", "macos/arm64"),
        ("tool-darwin-amd64.tar.gz", "windows/x64"),
        ("tool-amd64.tar.gz", "linux/x64"),
        ("tool-linux.tar.gz", "linux/x64"),
    ],
    ids=["another architecture", "another OS", "darwin is not win", "no OS", "no arch"],
)
def test_an_asset_for_another_platform_is_not_native(asset: str, declared: str) -> None:
    """#811's own x86_64 darwin asset is the first."""
    assert not lock_arch.is_native(asset, declared)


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
OK = f"{TASK}: ok\n"
# The three lines an entry with no native asset to choose prints.
EMULATED = (
    f"{TASK}: {TOOL} [macos-arm64] resolves {ASSET}; {RELEASE}\n"
    "  publishes no macos/arm64 asset at all, so emulation is the only\n"
    "  thing upstream offers — not a defect.\n"
)
SUMMED = f"{TASK}: lock entries naming an architecture they do not carry:"
REMEDY = (
    "  a native asset exists for each, so the registry mise reads resolves them\n"
    "  wrongly: file each for triage, with the asset the lock names and"
    " the one published.\n"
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


# A stand-in gh: the names in the file PLANT_ASSETS names, for the one
# listing the command asks for. Unset, the listing does not read.
GH = f"""#!/bin/sh
[ "$*" = "api {ENDPOINT} --jq .assets[].name" ] || exit 2
[ -n "${{PLANT_ASSETS:-}}" ] || exit 1
cat "${{PLANT_ASSETS}}"
"""


class Planted:
    """A tracked tree holding a lock, and a stand-in gh serving one release's assets."""

    def __init__(
        self,
        tmp_path: pathlib.Path,
        monkeypatch: pytest.MonkeyPatch,
        track: support.Track,
        assets: str | None,
        store: standins.Store,
    ) -> None:
        """Plant the lock and the stand-in, and stand in the tree.

        `assets` is what the listing prints, one name per line, or None
        for a listing that does not read.

        """
        self.root = tmp_path / "repo"
        self.track = track
        self.lock = pathlib.Path("mise.lock")
        self.add(self.lock, DEFECT)
        self.bin = tmp_path / "bin"
        store.plant(self.bin / "gh", GH)
        if assets is not None:
            listing = tmp_path / "assets"
            listing.write_text(assets)
            monkeypatch.setenv("PLANT_ASSETS", str(listing))
        monkeypatch.setenv("PATH", f"{self.bin}:/usr/bin:/bin")
        monkeypatch.setenv("MISE_TASK_NAME", TASK)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.chdir(self.root)

    def add(self, lock: pathlib.Path, text: str) -> None:
        """Write a file into the tree."""
        path = self.root / lock
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run(self, capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
        """Track the tree and run the command in it, ended as the launcher ends it.

        Returns:
            The status, stdout and stderr.

        """
        self.track(self.root)
        status = launcher.ended(lambda: lock_arch.main([]))
        out, err = capfd.readouterr()
        return status, out, err


@pytest.fixture
def planted(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    store: standins.Store,
) -> Callable[[str | None], Planted]:
    """Give a row the planter: the tree, its stand-in serving `assets`.

    Returns:
        The planter.

    """

    def plant(assets: str | None) -> Planted:
        return Planted(tmp_path, monkeypatch, track, assets, store)

    return plant


def test_a_native_asset_unchosen_is_red(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """The release publishes the arm64 build the lock did not name.

    The asset names are matched without regard to case, and the first
    match is the one named.

    """
    upper = NATIVE.upper()
    tree = planted(f"{ASSET}\n{upper}\n{NATIVE}\n")
    want = red_entry(tree.lock, upper) + f"{SUMMED} {TOOL}[macos-arm64]\n" + REMEDY
    assert tree.run(capfd) == (1, "", want)


def test_a_native_asset_is_found_by_every_spelling_a_lock_is_read_by(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """`aarch_64`, as protoc's releases have it."""
    native = "wasm-pack-v0.15.0-osx-aarch_64.zip"
    tree = planted(f"{ASSET}\n{native}\n")
    want = red_entry(tree.lock, native) + f"{SUMMED} {TOOL}[macos-arm64]\n" + REMEDY
    assert tree.run(capfd) == (1, "", want)


def test_a_macos_asset_is_no_windows_one(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """`darwin` holds `win`: an arm64 macOS build is not Windows' either."""
    tree = planted(f"{NATIVE}\n")
    tree.add(tree.lock, DEFECT.replace("macos-arm64", "windows-arm64"))
    said = EMULATED.replace("macos-arm64", "windows-arm64")
    assert tree.run(capfd) == (0, said.replace("macos/arm64", "windows/arm64") + OK, "")


def test_every_red_entry_is_named_then_summed(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """Two locks red together: each entry, then one finding naming both."""
    tree = planted(f"{NATIVE}\n")
    other = pathlib.Path("sub/mise.lock")
    tree.add(other, DEFECT)
    both = f"{SUMMED} {TOOL}[macos-arm64] {TOOL}[macos-arm64]\n"
    want = red_entry(tree.lock, NATIVE) + red_entry(other, NATIVE) + both + REMEDY
    assert tree.run(capfd) == (1, "", want)


def test_no_native_asset_is_emulation_not_a_defect(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """Upstream ships no arm64 build: said, and green."""
    tree = planted(f"{ASSET}\nchecksums.txt\n")
    assert tree.run(capfd) == (0, EMULATED + OK, "")


def test_an_unread_listing_is_not_judged(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """A listing gh cannot read reds: not judged, not passed."""
    tree = planted(None)
    want = (
        f"{TASK}: CANNOT_JUDGE {RELEASE} — the release listing did not read\n"
        "  (rate limit, or a tag that no longer exists). Not judged, not passed.\n"
    )
    assert tree.run(capfd) == (1, "", want)


def test_a_listing_that_is_not_text_does_not_read(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """Bytes that are not UTF-8 are no asset names."""
    store.plant(tmp_path / "gh", "#!/bin/sh\nprintf 'a\\377b\\n'\n")
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert lock_arch.release_assets("o/r", "v1") is None


def test_an_unread_listing_leaves_the_rest_judged(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """One release unread, the next still asked: both said, red once."""
    tree = planted(f"{NATIVE}\n")
    tree.add(pathlib.Path("legacy/mise.lock"), DEFECT.replace("v0.15.0", "v0.14.0"))
    want = (
        f"{TASK}: CANNOT_JUDGE wasm-bindgen/wasm-pack@v0.14.0 — the release"
        " listing did not read\n"
        "  (rate limit, or a tag that no longer exists). Not judged, not passed.\n"
        + red_entry(tree.lock, NATIVE)
        + f"{SUMMED} {TOOL}[macos-arm64]\n"
        + REMEDY
    )
    assert tree.run(capfd) == (1, "", want)


def cannot_read(lock: pathlib.Path, said: str) -> str:
    """Spell the finding for a lock that did not read.

    Returns:
        Its three lines.

    """
    return (
        f"{TASK}: {lock}: CANNOT_JUDGE — the lock did not read\n"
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
        pytest.param(
            b"[tools] # \xff\n", "not UTF-8: byte 10 cannot be decoded", id="not UTF-8"
        ),
    ],
)
def test_a_lock_that_does_not_read_is_refused(
    body: bytes, said: str, tmp_path: pathlib.Path
) -> None:
    """The loader's refusal, raised as the lock's, its words the detail."""
    lock = tmp_path / "mise.lock"
    lock.write_bytes(body)
    with pytest.raises(findings.RefusedError) as refused:
        lock_arch.candidates(lock)
    assert (
        str(refused.value),
        refused.value.detail,
        refused.value.subject,
        refused.value.status,
    ) == (
        "CANNOT_JUDGE — the lock did not read",
        (said, "Not judged, not passed."),
        str(lock),
        1,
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
    planted: Callable[[str | None], Planted],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A lock the loader refuses: named, red, and never `ok`."""
    tree = planted(None)
    (tree.root / tree.lock).write_bytes(body)
    assert tree.run(capfd) == (1, "", cannot_read(tree.lock, said))


def test_a_lock_that_is_not_utf8_is_red_and_named(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """Bytes that are not UTF-8 are the loader's refusal, never a traceback."""
    tree = planted(None)
    (tree.root / tree.lock).write_bytes(b"[tools] # \xff\n")
    said = "not UTF-8: byte 10 cannot be decoded"
    assert tree.run(capfd) == (1, "", cannot_read(tree.lock, said))


def test_an_unreadable_lock_leaves_the_rest_judged(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """The first lock does not read; the second is still judged, red."""
    tree = planted(f"{NATIVE}\n")
    unreadable = pathlib.Path("broken/mise.lock")
    tree.add(unreadable, "tools = 1\n")
    want = (
        cannot_read(unreadable, "tools is not an object")
        + red_entry(tree.lock, NATIVE)
        + f"{SUMMED} {TOOL}[macos-arm64]\n"
        + REMEDY
    )
    assert tree.run(capfd) == (1, "", want)


def test_gh_missing_is_refused(
    planted: Callable[[str | None], Planted],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """No gh, no listing: refused before any lock is read."""
    tree = planted("")
    tree.track(tree.root)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "git"))
    with pytest.raises(findings.RefusedError) as refused:
        lock_arch.main([])
    assert (
        str(refused.value),
        refused.value.detail,
        refused.value.subject,
        refused.value.status,
    ) == (
        "gh is not on PATH",
        (pinned.FIX,),
        "",
        1,
    )


def test_gh_missing_ends_as_one_finding(
    planted: Callable[[str | None], Planted],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """The launcher writes the refusal, and the run is red."""
    tree = planted("")
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "git"))
    want = f"{TASK}: gh is not on PATH\n  {pinned.FIX}\n"
    assert tree.run(capfd) == (1, "", want)


def test_an_agreeing_lock_is_ok(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """No candidate asks nothing: green."""
    tree = planted(None)
    tree.add(tree.lock, DEFECT.replace(ASSET, NATIVE))
    assert tree.run(capfd) == (0, OK, "")


def test_a_tracked_lock_gone_from_the_disk_is_red_and_named(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """A lock git tracks and the tree lacks cannot be read: not judged, not passed."""
    tree = planted(None)
    tree.track(tree.root)
    (tree.root / tree.lock).unlink()
    status = launcher.ended(lambda: lock_arch.main([]))
    said = "[Errno 2] No such file or directory: 'mise.lock'"
    assert (status, capfd.readouterr()) == (1, ("", cannot_read(tree.lock, said)))


def test_a_tree_with_no_lock_skips(
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """No tracked mise.lock, an untracked one beside: the task's skip line.

    gh is not on PATH: a skip asks no release.
    """
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    (tmp_path / "mise.lock").write_text(DEFECT)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "git"))
    monkeypatch.chdir(tmp_path)
    as_task(TASK)
    status = lock_arch.main([])
    assert (status, capfd.readouterr()) == (
        0,
        (f"{TASK}: no mise.lock tracked, skipped\n", ""),
    )


def test_a_lock_under_vendor_is_not_judged(
    planted: Callable[[str | None], Planted], capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked locks are judged; one under vendor/ is not."""
    tree = planted(f"{ASSET}\n")
    tree.add(pathlib.Path("vendor/mise.lock"), DEFECT.replace("v0.15.0", "v9"))
    assert tree.run(capfd) == (0, EMULATED + OK, "")


def test_arguments_are_refused(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none."""
    with pytest.raises(SystemExit) as raised:
        lock_arch.main(["x"])
    assert raised.value.code == support.USAGE
    assert "unrecognized arguments: x" in capfd.readouterr().err


def test_the_tracked_locks_or_the_skip(
    tmp_path: pathlib.Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): what the command works on, or its skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert lock_arch.locks() == Skip("no mise.lock tracked")
    planted = tmp_path / "mise/mise.lock"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("")
    track(tmp_path)
    assert lock_arch.locks() == ["mise/mise.lock"]
