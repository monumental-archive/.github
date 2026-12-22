"""Report lock entries whose asset is not the architecture they promise.

A mise lock records, per platform, the exact URL and checksum a tool
installs from. Nothing checks that the asset it names is built for the
platform the key declares, and aqua's `rosetta2` makes the disagreement
easy to reach: a package whose registry entry predates its first arm64
build keeps resolving the amd64 asset forever, so `macos-arm64` carries
an x86_64 binary's checksum (#811). That is a pin describing a platform
other than the one it names, and it is silent — the install succeeds,
the binary runs under emulation, and the lock looks complete.

Reads the tracked locks itself (`mise.lock` or `*/mise.lock`, vendor/
aside: belt/selections.py), skips a tree with none, and finds every
entry whose asset names another architecture than its key.
Offline, that cannot tell two cases apart: a native asset EXISTS and
was not chosen (a defect), or upstream ships none for that platform
and emulation is the only thing on offer (not a defect). So each
candidate's release is asked, through `gh api`, which assets it
publishes. That is why this is an `audit:*` and not a `lint:*` — the
answer lives in a release listing, not in the diff.

Red on any entry whose release publishes a native asset, and on any
lock or listing that cannot be read: not judged is not passed.
"""

import argparse
import pathlib
import re
import shutil
import subprocess
from typing import NamedTuple

from belt import findings, selections
from belt.decoded import UndecodableError, as_object, is_object, load_toml
from belt.skipped import Skip, skipped

# Architecture tokens as they appear in release asset names, longest
# first: the first a name holds decides, so `x86_64` is decided before
# `x86`. The family is the equivalence class we compare: an asset is
# wrong for a platform when its family differs, not when its spelling
# does.
ARCH_TOKENS: tuple[tuple[str, str], ...] = (
    ("universal", "universal"),
    ("aarch_64", "arm64"),
    ("aarch64", "arm64"),
    ("x86_64", "x64"),
    ("x86-64", "x64"),
    ("amd64", "x64"),
    ("arm64", "arm64"),
    ("armv7", "arm32"),
    ("armv6", "arm32"),
    ("win64", "x64"),
    ("64bit", "x64"),
    ("i686", "x86"),
    ("i386", "x86"),
    ("x64", "x64"),
    ("x86", "x86"),
)

# Spellings that count as native for a family, used to build the regex
# the caller matches against a release's asset names.
ARCH_SPELLINGS: dict[str, tuple[str, ...]] = {
    "x64": ("x86_64", "x86-64", "amd64", "x64"),
    "arm64": ("aarch64", "arm64"),
    "arm32": ("armv7", "armv6"),
    "x86": ("i686", "i386"),
}

OS_SPELLINGS: dict[str, tuple[str, ...]] = {
    "macos": ("apple-darwin", "darwin", "macos", "osx"),
    "linux": ("linux",),
    "windows": ("pc-windows", "windows", "win"),
}

# A GitHub release download: the owner/repo, then the tag, which runs
# to the last `/` before the asset's name.
RELEASE = re.compile(
    r"://github\.com/(?P<repo>[^/]*/[^/]*)/releases/download/(?P<tag>.*)/"
)

# The architecture half of a mise platform key (`macos-arm64`,
# `linux-x64-musl`). Only these name an architecture; `musl` and the
# like are ABI suffixes and are ignored.
KEY_ARCH: dict[str, str] = {
    "x64": "x64",
    "arm64": "arm64",
    "x86": "x86",
    "armv7": "arm32",
}


def asset_arch(asset_name: str) -> str | None:
    """Architecture family named by an asset filename.

    Returns:
        The family, or None when the name carries no architecture at
        all — a Windows zip built for one architecture and not saying
        so, or a single macOS tarball with no sibling to choose
        between. Judging those would invent a disagreement.

    """
    low = asset_name.lower()
    return next((family for token, family in ARCH_TOKENS if token in low), None)


def platform_families(platform_key: str) -> tuple[str, str] | None:
    """Split a lock platform key into its OS and architecture families.

    Returns:
        The (os, arch) pair, or None when either half is unrecognised —
        an unknown key is not evidence of anything.

    """
    os_family, *rest = platform_key.split("-")
    if os_family not in OS_SPELLINGS:
        return None
    for part in rest:
        if part in KEY_ARCH:
            return (os_family, KEY_ARCH[part])
    return None


def native_regex(os_family: str, arch_family: str) -> str:
    """Build an ERE matching an asset native to this OS and architecture.

    Both orders are accepted because release naming does not agree on
    one: `wasm-pack-v0.15.0-aarch64-apple-darwin.tar.gz` puts the
    architecture first, `actionlint_1.7.12_darwin_arm64.tar.gz` puts it
    last.

    Returns:
        An extended regular expression, unanchored.

    """
    arch = "|".join(ARCH_SPELLINGS[arch_family])
    plat = "|".join(OS_SPELLINGS[os_family])
    return f"({arch}).*({plat})|({plat}).*({arch})"


def release_source(url: str) -> tuple[str, str] | None:
    """Recover the owner/repo and tag a release download URL came from.

    Returns:
        The (repo, tag) pair, or None when the URL is not a GitHub
        release download — a tool served from elsewhere has no asset
        list to consult.

    """
    release = RELEASE.search(url)
    return None if release is None else (release["repo"], release["tag"])


class Candidate(NamedTuple):
    """One lock entry whose asset names another architecture than its key."""

    lock: pathlib.Path
    tool: str
    platform: str
    declared: str
    asset: str
    repo: str
    tag: str
    native: str


def entry(
    lock_path: pathlib.Path, tool: str, key: str, value: object
) -> Candidate | None:
    """Judge one platform entry of one tool.

    Returns:
        A candidate when the asset contradicts the key, or None —
        which covers agreement and every case that cannot be judged at
        all: a key that is not a platform, an entry with no URL, an
        unrecognised platform, an asset naming no architecture, and a
        download that is not a GitHub release.

    """
    if not key.startswith("platforms.") or not is_object(value):
        return None
    url = value.get("url")
    if not isinstance(url, str):
        return None
    platform_key = key.removeprefix("platforms.")
    families = platform_families(platform_key)
    if families is None:
        return None
    os_family, arch_family = families
    asset = url.rpartition("/")[2]
    found = asset_arch(asset)
    # `universal` is a deliberate single build covering every
    # architecture, not a disagreement.
    if found is None or found in {"universal", arch_family}:
        return None
    source = release_source(url)
    if source is None:
        return None
    repo, tag = source
    return Candidate(
        lock_path,
        tool,
        platform_key,
        f"{os_family}/{arch_family}",
        asset,
        repo,
        tag,
        native_regex(os_family, arch_family),
    )


def candidates(lock_path: pathlib.Path) -> list[Candidate]:
    """Find every entry in one lock whose asset contradicts its key.

    Returns:
        The candidates, tool by tool and key by key.

    Raises:
        findings.RefusedError: the lock did not read.

    """
    try:
        data = load_toml(lock_path.read_bytes())
        tools = as_object(data.get("tools", {}), "tools")
    except (OSError, UndecodableError) as exc:
        raise findings.RefusedError(
            f"CANNOT_JUDGE {lock_path} — the lock did not read",
            [str(exc), "Not judged, not passed."],
        ) from exc
    found: list[Candidate] = []
    for tool, entries in sorted(tools.items()):
        blocks: list[object] = entries if isinstance(entries, list) else [entries]
        for block in filter(is_object, blocks):
            for key, value in sorted(block.items()):
                candidate = entry(lock_path, tool, key, value)
                if candidate is not None:
                    found.append(candidate)
    return found


def release_assets(repo: str, tag: str) -> list[str] | None:
    """Ask a release which assets it publishes, through `gh api`.

    Returns:
        The asset names, or None when the listing did not read.

    """
    done = subprocess.run(
        ["gh", "api", f"repos/{repo}/releases/tags/{tag}", "--jq", ".assets[].name"],
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        return None
    return done.stdout.splitlines()


def judge(found: list[Candidate]) -> int:
    """Ask each candidate's release whether a native asset exists.

    A listing that does not read leaves its candidate unjudged and the
    rest still asked.

    Returns:
        0 when every candidate's release publishes no native asset, 1
        when one does or a listing did not read.

    """
    listed = [(c, release_assets(c.repo, c.tag)) for c in found]
    failed: list[str] = []
    for c, assets in listed:
        if assets is None:
            findings.finding(
                "",
                f"CANNOT_JUDGE {c.repo}@{c.tag} — the release listing did not read",
                [
                    (
                        "(rate limit, or a tag that no longer exists)."
                        " Not judged, not passed."
                    )
                ],
            )
            continue
        native = next(
            (a for a in assets if re.search(c.native, a, re.IGNORECASE)), None
        )
        if native is None:
            print(
                f"audit:lock-arch: {c.tool} [{c.platform}] resolves {c.asset};"
                f" {c.repo}@{c.tag}"
            )
            print(f"  publishes no {c.declared} asset at all, so emulation is the only")
            print("  thing upstream offers — not a defect.")
        else:
            failed.append(f"{c.tool}[{c.platform}]")
            findings.finding(
                "",
                f"{c.tool} [{c.platform}] in {c.lock} resolves {c.asset},",
                [
                    f"but {c.repo}@{c.tag} publishes {native} — the lock names an",
                    "architecture it does not carry.",
                ],
            )
    if failed:
        named = " ".join(failed)
        findings.finding(
            "",
            f"lock entries naming an architecture they do not carry: {named}",
            [
                "a native asset exists for each. Correct the resolution — the belt's",
                "mise/aqua-registry.yaml is the delivered channel for an aqua package.",
            ],
        )
    return 1 if failed or any(assets is None for _, assets in listed) else 0


def locks() -> list[str] | Skip:
    """List the tracked mise.locks the command works on: its first step.

    Returns:
        The paths, or the skip where none is tracked.

    """
    return selections.selected("mise-locks") or Skip("no mise.lock tracked")


def main(argv: list[str]) -> int:
    """Judge every tracked lock against the releases its entries name.

    Every lock that reads is judged, whichever others did not.

    Returns:
        0 when no lock names an architecture it does not carry, or no
        lock is tracked (a skip); 1 when one does, or a lock or a
        release cannot be read.

    Raises:
        findings.RefusedError: gh is missing.

    """
    argparse.ArgumentParser(
        prog="belt lock-arch",
        description="Judge every tracked lock against the releases it names",
    ).parse_args(argv)
    tracked = locks()
    if isinstance(tracked, Skip):
        return skipped(tracked.why)
    if shutil.which("gh") is None:
        raise findings.RefusedError(
            "gh is missing — CANNOT_JUDGE. This check asks a",
            ["release which assets it published; without gh it cannot ask."],
        )
    found: list[Candidate] = []
    unread = False
    for lock in filter(pathlib.Path.is_file, map(pathlib.Path, tracked)):
        try:
            found += candidates(lock)
        except findings.RefusedError as refused:
            refused.write()
            unread = True
    if judge(found) or unread:
        return 1
    print("audit:lock-arch: ok")
    return 0
