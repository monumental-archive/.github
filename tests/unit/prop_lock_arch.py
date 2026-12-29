"""lock_arch.py's asset judge, on lock entries nobody wrote down.

The properties of `test_lock_arch.py`'s fixed rows (#1548), over
generated platform keys, release asset names and release listings:

- Invariance (V): an entry is a candidate exactly where a GitHub release's
  asset names one architecture and its key another, in any spelling and in
  either order with the OS: never where the asset names its own, is a
  `universal` build, names none, or is served from elsewhere, nor where the
  key is no platform.
- Invariance (V): `main` is red on exactly the candidates whose release
  publishes an asset of the key's own OS and architecture, and on a listing
  or a lock that did not read.
- Round trip (T): a release download URL reads back as the repository
  and tag it was built from.
- Refusal (R): `entry` judges any value under any key, and `candidates` any
  lock, with candidates, none, or a refusal that names the lock.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, lock_arch
from tests.support import prop_toml, trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

LOCK = Path("mise.lock")
# A tool name carrying no architecture or OS token of its own.
TOOL = st.from_regex(r"[bcdefgh]{3,8}", fullmatch=True)
OWNER = st.from_regex(r"[a-z][a-z0-9-]{0,8}", fullmatch=True)
TAG = st.from_regex(r"v[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True)
SOURCE = st.tuples(st.tuples(OWNER, TOOL).map("/".join), TAG)
# How releases spell each family, and how a platform key does.
ARCHES = {
    "x64": ["x86_64", "x86-64", "amd64", "x64", "win64", "64bit"],
    "arm64": ["aarch64", "arm64", "aarch_64"],
    "arm32": ["armv7", "armv6"],
    "x86": ["i686", "i386", "x86"],
    "universal": ["universal", "universal2"],
}
SYSTEMS = {
    "macos": ["apple-darwin", "darwin", "macOS", "osx"],
    "linux": ["unknown-linux-musl", "linux"],
    "windows": ["pc-windows-msvc", "windows", "win"],
}
KEYED = {"x64": "x64", "arm64": "arm64", "arm32": "armv7", "x86": "x86"}
OS = st.sampled_from(sorted(SYSTEMS))
ARCH = st.sampled_from(sorted(KEYED))
ANY_ARCH = st.none() | st.sampled_from(sorted(ARCHES))
# What an asset is built for: its OS and architecture, each None where the
# name does not say.
Build = tuple[str | None, str | None]


def draw_asset(draw: st.DrawFn, build: Build) -> str:
    """Name an asset of a build, its OS and architecture in either order.

    `win64` says both, so it is no spelling for a build that names no OS.

    Returns:
        The asset's file name.

    """
    os_family, arch_family = build
    parts = [
        draw(st.sampled_from([s for s in spelled[family] if os_family or s != "win64"]))
        for spelled, family in ((SYSTEMS, os_family), (ARCHES, arch_family))
        if family is not None
    ]
    sep = draw(st.sampled_from(["-", "_", "."]))
    return sep.join([draw(TOOL), "1.0", *draw(st.permutations(parts))]) + ".tar.gz"


asset = st.composite(draw_asset)


def url(repo: str, tag: str, name: str) -> str:
    """Spell a GitHub release download URL.

    Returns:
        The URL.

    """
    return f"https://github.com/{repo}/releases/download/{tag}/{name}"


@given(
    data=st.data(),
    key=st.tuples(OS, ARCH, st.sampled_from(["", "-musl"])),
    built=ANY_ARCH,
    source=SOURCE,
    elsewhere=st.booleans(),
)
def test_only_another_architectures_release_asset_is_a_candidate(
    *,
    data: st.DataObject,
    key: tuple[str, str, str],
    built: str | None,
    source: tuple[str, str],
    elsewhere: bool,
) -> None:
    """Named with what its key declares, and where it came from."""
    os_family, arch, suffix = key
    platform = f"{os_family}-{KEYED[arch]}{suffix}"
    name = data.draw(asset((os_family, built)))
    where = f"https://example.org/dl/{name}" if elsewhere else url(*source, name)
    found = lock_arch.entry(LOCK, "t", f"platforms.{platform}", {"url": where})
    if elsewhere or built in {None, "universal", arch}:
        assert found is None
        return
    assert found == lock_arch.Candidate(
        LOCK, "t", platform, f"{os_family}/{arch}", name, *source
    )


@given(
    st.sampled_from(["plan9-x64", "linux", "linux-riscv64", "musl", ""]), SOURCE, TOOL
)
def test_a_key_that_is_no_platform_is_evidence_of_nothing(
    key: str, source: tuple[str, str], name: str
) -> None:
    """Whatever its asset is built for."""
    value = {"url": url(*source, f"{name}-linux-amd64")}
    assert lock_arch.platform_families(key) is None
    assert lock_arch.entry(LOCK, "t", f"platforms.{key}", value) is None


# A release URL names its repository and tag.
@given(OWNER, TOOL, TAG, TOOL)
def test_round_trip(owner: str, repo: str, tag: str, name: str) -> None:
    """Built from (repo, tag), read back as (repo, tag)."""
    assert lock_arch.release_source(url(f"{owner}/{repo}", tag, name)) == (
        f"{owner}/{repo}",
        tag,
    )


ENTRY: st.SearchStrategy[object] = prop_toml.VALUE | st.fixed_dictionaries({
    "url": st.text(max_size=80)
})


# Any entry is judged.
@given(
    st.one_of(st.text(max_size=30), st.text(max_size=20).map("platforms.{}".format)),
    ENTRY,
)
def test_entry_answers_anything(key: str, value: object) -> None:
    """A candidate or None."""
    found = lock_arch.entry(LOCK, "t", key, value)
    assert found is None or found.lock == LOCK


@given(st.binary(max_size=30) | prop_toml.document("tools").map(prop_toml.written))
def test_any_lock_is_read_or_refused_by_name(content: bytes | str) -> None:
    """Not judged is never passed."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch, "mise.lock")
        path.write_bytes(content.encode() if isinstance(content, str) else content)
        subject = str(path)
        try:
            found = lock_arch.candidates(path)
        except findings.RefusedError as refused:
            found, subject = [], refused.subject
    assert (found, subject) == ([], str(path))


BUILDS: st.SearchStrategy[list[Build]] = st.lists(
    st.tuples(st.none() | OS, ANY_ARCH), max_size=4
)


@given(
    st.data(),
    st.lists(st.tuples(OS, ARCH, ARCH, st.none() | BUILDS), max_size=2),
    st.booleans().map(lambda broken: {"a/mise.lock": "tools = 1\n"} if broken else {}),
)
@example(None, [("windows", "x64", "arm64", [("macos", "x64")])], {})
@example(None, [("macos", "arm64", "x64", [("macos", "arm64")])], {})
# The first release's listing is no text where it does not read; the second's fails.
@example(None, [("macos", "arm64", "x64", None)] * 2, {"a/mise.lock": "tools = 1\n"})
@example(None, [], {})
def test_only_a_lock_that_passed_over_a_native_asset_is_red(
    data: st.DataObject | None,
    drawn: list[tuple[str, str, str, list[Build] | None]],
    broken: dict[str, str],
) -> None:
    """Each entry's key, what its asset is built for, and what its release holds."""

    def named(build: Build) -> str:
        if data is not None:
            return data.draw(asset(build))
        return "-".join(["b", *(part or "" for part in build)])

    tools: dict[str, object] = {}
    listings: dict[str, Answer] = {}
    want = {"native": 0, "emulated": 0, "unread": 0}
    for n, (os_family, arch, built, listed) in enumerate(drawn):
        name = named((os_family, built))
        entry = {
            f"platforms.{os_family}-{KEYED[arch]}": {"url": url("o/r", f"v{n}", name)}
        }
        tools[f"t{n}"] = [entry]
        published = [] if listed is None else [named(build) for build in listed]
        endpoint = f"repos/o/r/releases/tags/v{n}"
        # One that does not read failed, or is no text.
        unread = Answer(n, b"\xff") if n == 0 else Answer(n)
        read = Answer(out="\n".join(published).encode())
        listings[endpoint] = unread if listed is None else read
        if built == arch:
            continue
        if listed is None:
            want["unread"] += 1
        else:
            want["native" if (os_family, arch) in listed else "emulated"] += 1

    def gh(call: Call) -> Answer:
        assert call.argv[3:] == ["--jq", ".assets[].name"]
        return listings[call.argv[2]]

    planting = {"mise.lock": prop_toml.written({"tools": tools})} if drawn else {}
    planting |= broken
    with trees.standing(planting), answering(gh, real=["git"]):
        status, out, err = ended("audit:lock-arch", lambda: lock_arch.main([]))
    if not planting:
        skip = "audit:lock-arch: no mise.lock tracked, skipped\n"
        assert (status, out, err) == (0, skip, "")
        return
    assert out.count("so emulation is the only") == want["emulated"]
    assert err.count("the lock names an\n") == want["native"]
    assert err.count("the release listing did not read") == want["unread"]
    assert err.count("the lock did not read") == len(broken)
    red = want["native"] + want["unread"] + len(broken)
    assert status == (1 if red else 0)
    assert out.endswith("audit:lock-arch: ok\n") == (not red)
