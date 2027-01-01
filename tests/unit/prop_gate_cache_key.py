"""gate_cache_key.py's cache names, on inputs nobody wrote down.

The properties of `tests/unit/test_gate_cache_key.py`'s fixed rows (#1548), over
generated environments and pins:

- Invariance (V): the key always begins with the fallback prefix, is
  the same at any two moments of one period, and changes when the
  mise version or the config digest change.
- Refusal (R): `answered` reads any answer of mise's and gives the
  version and the data directory it holds, or its refusal.
- Judgment (J): whatever each tool of the runner prints and however it
  ends, the digests and the outputs are of its own words, or it is
  refused by name; an output is read back as it was written (#3663).
- Judgment (J): whatever the mise configs include, mise's copy of the canon
  is kept exactly where one of them takes it by address and every directory
  named is there (#3820).
- Judgment (J): the lock mutmut is built from is named by its bytes (#3310).
- Refusal (R): whatever Go or cargo answers of a package, its files or its
  directory are read from it, or it is refused (#3934).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import datetime as dt
import hashlib
import json
import platform
import re
import shutil
import tempfile
from functools import partial
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import clock, decoded, findings, identity
from belt import gate_cache_key as gk
from tests.support import git_lists, prop_toml, trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome
from tests.support.prop_json import JSON
from tests.support.workflow_command import read_back

VERSION = st.from_regex(r"20[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True)
PERIOD = gk.PERIOD_SECONDS
DATA = Path("/data")


ENV: st.SearchStrategy[dict[str, str]] = st.fixed_dictionaries(
    {},
    optional={
        "ImageOS": st.sampled_from(["ubuntu24", "macos15"]),
        "MISE_ENV": st.sampled_from(["ci", "a,b"]),
    },
)


# One key per input, stable within a period.
@given(ENV, VERSION, st.integers(0, 1000))
def test_prefix_and_period(env: dict[str, str], version: str, period: int) -> None:
    """The prefix leads; the period's first and last second agree."""
    start = gk.Facts(version, "linux-x64", period * PERIOD, "c0", DATA)
    end = start._replace(now=(period + 1) * PERIOD - 1)
    one = gk.names("tools", env, start)
    assert one["key"].startswith(one["prefix"])
    assert one == gk.names("tools", env, end)


@given(ENV, VERSION, st.sampled_from(["version", "config", "period"]))
def test_each_input_moves_the_key(env: dict[str, str], version: str, what: str) -> None:
    """Change one input, a different key."""
    facts = gk.Facts(version, "linux-x64", 0.0, "c0", DATA)
    before = gk.names("tools", env, facts)["key"]
    if what == "version":
        facts = facts._replace(version=version + "1")
    elif what == "config":
        facts = facts._replace(config=facts.config + "f")
    else:
        facts = facts._replace(now=float(PERIOD))
    assert gk.names("tools", env, facts)["key"] != before


# Any answer: the version and the directory it holds, or the refusal.
WORD = VERSION.map(lambda v: f"{v} linux-x64 (2026-12-23)")


@given(st.binary(max_size=60) | JSON.map(lambda a: json.dumps(a).encode()))
@example(b"")
@example(b"\xff")
def test_an_answer_that_is_not_mises_is_refused(source: bytes) -> None:
    """Whatever was printed: the decoder's refusal, and no other end."""
    try:
        got = gk.answered(source)
    except decoded.UndecodableError:
        return
    assert json.dumps(str(got.data)) in json.dumps(decoded.load_json(source))


@given(WORD | JSON, st.text(max_size=20) | JSON)
def test_an_answer_gives_what_it_holds_or_its_refusal(
    version: object, data: object
) -> None:
    """The release that opens the version, and the directory unchanged."""
    source = json.dumps({"version": version, "dirs": {"data": data}}).encode()
    try:
        got = gk.answered(source)
    except decoded.UndecodableError:
        return
    assert isinstance(data, str)
    assert got.data == Path(data)
    assert isinstance(version, str)
    assert version.startswith(f"{got.version} ")


# What each tool of the runner answers, and what the key makes of it (#3663).
RELEASE = st.sampled_from([
    b"rustc 1.97.1\nrelease: 1.97.1\n",
    b"rustc\r\nrelease: 1.97.1\r\n",
    b"binary: rustc\n",
    b"release: \xff\n",
    b"",
])
STATUS = st.sampled_from([0, 0, 0, 1, 101])
SAID = st.sampled_from([
    b"cc 15.1\n",
    b"\nlate\n",
    b" \n",
    b"",
    b"a\xff\n",
]) | st.binary(max_size=6)
ANSWER = st.builds(Answer, STATUS, SAID, SAID)


def text_of(answer: Answer) -> str | None:
    """Read what a tool printed, where it ended well and printed text.

    Returns:
        The text, its line ends read as a file's, or None.

    """
    if answer.status:
        return None
    try:
        return decoded.load_text(answer.out)
    except decoded.UndecodableError:
        return None


@given(st.builds(Answer, STATUS, RELEASE | SAID, SAID) | st.none())
def test_a_compiler_is_named_by_its_release_or_refused(answer: Answer | None) -> None:
    """The digest of all it printed, where a line of it names the release."""

    def told(call: Call) -> Answer:
        assert call.argv == ["rustc", "-vV"]
        if answer is None:
            raise FileNotFoundError(2, "No such file or directory")
        return answer

    with answering(told) as tools:
        got = outcome(lambda: gk.directory_digest(gk.rustc_verbose()))
    assert tools.programs() == ["rustc"]
    said = None if answer is None else text_of(answer)
    if said is None or not re.search(r"(?m)^release: \S+$", said):
        assert isinstance(got, findings.RefusedError)
        return
    assert got == hashlib.sha256(said.encode()).hexdigest()[:16]


NAMES = ("cc", "c++", "clang", "ldd", "xcrun", "gcc-15")


class Image(NamedTuple):
    """A runner's image: its system, the tools on it, and what each answers."""

    system: str
    there: set[str]
    answers: dict[str, Answer]

    def which(self, command: str) -> str | None:
        """Find a command as `shutil.which` does.

        Returns:
            Its path on the image, or None.

        """
        name = Path(command).name
        return f"/image/{name}" if name in self.there else None

    def compiler(self, command: str) -> str | None:
        """Name a compiler as the key does.

        Returns:
            Its path and its words; None where it must be refused.

        """
        found = self.which(command)
        if found is None:
            return gk.ABSENT
        said = text_of(self.answers[Path(found).name])
        return None if said is None else f"{found}\n{said}"

    def clang(self) -> str | None:
        """Name the clang pgrx runs where no variable names it.

        Returns:
            What `compiler` says of it; None where xcrun must be refused.

        """
        if self.system == "Linux":
            return self.compiler("clang")
        if "xcrun" not in self.there or self.answers["xcrun"].status:
            return gk.ABSENT
        said = text_of(self.answers["xcrun"])
        if said is None:
            return None
        return self.compiler(said.strip()) if said.strip() else gk.ABSENT

    def libc(self) -> str | None:
        """Name the C library.

        Returns:
            The first line of ldd's words; None where they are no text.

        """
        if "ldd" not in self.there or self.answers["ldd"].status:
            return gk.ABSENT
        said = text_of(self.answers["ldd"])
        if said is None:
            return None
        return decoded.lines(said)[0] if said.strip() else gk.ABSENT


IMAGE = st.builds(
    Image,
    st.sampled_from(["Linux", "Darwin"]),
    st.sets(st.sampled_from(NAMES)),
    st.fixed_dictionaries({
        **dict.fromkeys(NAMES, ANSWER),
        "xcrun": ANSWER | st.just(Answer(out=b"/xcode/clang\n")),
    }),
)


@given(
    IMAGE,
    st.fixed_dictionaries(
        {},
        optional={
            "CC": st.sampled_from(["", "gcc-15"]),
            "CXX": st.sampled_from(["", "gcc-15"]),
            "CLANG_PATH": st.sampled_from(["", "clang"]),
        },
    ),
)
def test_the_toolchain_is_each_tools_own_words_or_a_refusal(
    image: Image, env: dict[str, str]
) -> None:
    """Absent where no tool is there; else its path and all that it printed."""
    named = env.get("CLANG_PATH")
    entries = {
        "cc": image.compiler(env.get("CC") or "cc"),
        "c++": image.compiler(env.get("CXX") or "c++"),
        "clang": image.compiler(named) if named else image.clang(),
        "libc": image.libc(),
    }
    with (
        answering(lambda call: image.answers[call.program]),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(shutil, "which", image.which)
        patched.setattr(platform, "system", lambda: image.system)
        got = outcome(lambda: gk.toolchain(env))
    if None in entries.values():
        assert isinstance(got, findings.RefusedError)
        return
    assert got == "".join(f"{name}\0{said}\n" for name, said in entries.items())


FILE = st.sampled_from(["mise.toml", "mise.lock", "a/Cargo.toml", "Cargo.lock"])
SHA = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)


@given(st.dictionaries(FILE, st.binary(max_size=12), max_size=4), SHA, SHA)
def test_the_configs_digest_moves_with_all_but_the_belts_commit(
    files: dict[str, bytes], old: str, new: str
) -> None:
    """The belt's ref names no tool; any other byte of any file does."""
    include = "git::https://x.git//mise/include/base.toml?ref="

    def listed(call: Call) -> Answer:
        assert call.program == "git"
        return git_lists.listed(call, files)

    def digest(root: Path, ref: str, extra: bytes = b"") -> str:
        for name, content in files.items():
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_bytes(content + f"{include}{ref}".encode() + extra)
        return gk.config_digest(root)

    with tempfile.TemporaryDirectory() as scratch, answering(listed):
        root = Path(scratch)
        first = digest(root, old)
        assert digest(root, new) == first
        assert (digest(root, new, b"#") == first) is (not files)
        spelt = gk.contents(root, "*")
        assert spelt == b"".join(
            name.encode()
            + b"\0"
            + hashlib.sha256((root / name).read_bytes()).hexdigest().encode()
            + b"\n"
            for name in sorted(files)
        )


RUST = b"rustc 1.97.1\nrelease: 1.97.1\n"


class Runner(NamedTuple):
    """The gate's runner as a cache's step meets it."""

    env: dict[str, str]
    # The tools its mise has installed, and what that mise calls its version.
    kept: set[str]
    version: object
    machine: str
    now: dt.datetime
    # What is wrong with it, if anything.
    wrong: str
    # What its mise's data directory is called.
    held: str

    def step(self, *argv: str) -> tuple[int, dict[str, str], Path]:
        """Run a step on it.

        Returns:
            Its status, the outputs it wrote, and mise's data directory.

        """
        with tempfile.TemporaryDirectory() as scratch:
            data, out = Path(scratch, self.held), Path(scratch, "out")
            for name in self.kept:
                (data / "installs" / name).mkdir(parents=True)

            def which(command: str) -> str | None:
                return "/image/cc" if (command, self.wrong) == ("cc", "cc") else None

            with (
                answering(partial(self.answer, data), GITHUB_OUTPUT=str(out)),
                pytest.MonkeyPatch.context() as patched,
            ):
                for name in ("ImageOS", "MISE_ENV"):
                    patched.setenv(name, self.env.get(name, ""))
                patched.setattr(platform, "system", lambda: "Linux")
                patched.setattr(platform, "machine", lambda: self.machine)
                patched.setattr(shutil, "which", which)
                patched.setattr(clock, "now", lambda: self.now)
                patched.chdir(scratch)
                done = ended("cache", lambda: gk.main([*argv]))
            written = dict(read_back(out.read_text())) if out.exists() else {}
        return done.status, written, data

    def answer(self, data: Path, call: Call) -> Answer:
        """Answer a tool of the runner's.

        Returns:
            What it prints.

        Raises:
            PermissionError: it is the one that does not start.

        """
        if call.program == self.wrong:
            raise PermissionError(13, "Permission denied")
        if call.program == "mise":
            assert call.env["MISE_OFFLINE"] == "1"
            said = {"version": self.version, "dirs": {"data": str(data)}}
            # It ends 1 where a pinned tool is not installed yet.
            return Answer(1, json.dumps(said).encode())
        if call.program == "git":
            gone = ["mise.toml"] if self.wrong == "config gone" else []
            return git_lists.listed(call, gone)
        return Answer(out=RUST)

    @property
    def released(self) -> bool:
        """Say whether its mise starts and names a release."""
        named = self.version
        release = isinstance(named, str) and re.match(r"\d{4}\.\d+\.\d+ ", named)
        return bool(release) and self.wrong != "mise"


RUNNER = st.builds(
    Runner,
    ENV,
    st.sets(st.sampled_from(["cargo-x", "go-y", "aqua-z"])),
    WORD | st.just("mise 2026.1.1 x") | JSON,
    st.sampled_from(["x86_64", "AMD64", "arm64", "riscv64"]),
    st.floats(0, 1e10).map(lambda at: dt.datetime.fromtimestamp(at, dt.UTC)),
    st.sampled_from(["", "", "", "mise", "cc", "config gone"]),
    # An output of several lines, one of them the cache's own name, or one
    # that reads as another output (#3708).
    st.sampled_from(["data", f"a\n{gk.NAME}\nb", "a\nkey=planted", "a\nkey<<b"]),
)


@given(RUNNER)
def test_the_tool_cache_is_named_for_the_runner_or_refused(runner: Runner) -> None:
    """Its key, its prefix and its paths, for a machine and a mise it knows."""
    status, written, data = runner.step("tool", "mise-v2")
    if (
        not runner.released
        or runner.machine == "riscv64"
        or runner.wrong == "config gone"
    ):
        assert (status, written) == (1, {})
        return
    assert (status, set(written)) == (0, {"key", "prefix", "paths"})
    assert written["key"].startswith(written["prefix"])
    assert written["paths"] == f"{data}/installs/cargo-*\n{data}/installs/go-*"


@given(RUNNER)
def test_a_job_built_a_tool_where_mise_keeps_one(runner: Runner) -> None:
    """A tool of a compiler's backend, and no other; no mise is a refusal."""
    status, written, _ = runner.step("built")
    kept = "true" if runner.kept - {"aqua-z"} else "false"
    want = (0, {"built": kept}) if runner.released else (1, {})
    assert (status, written) == want


@given(RUNNER)
def test_the_cargo_caches_name_the_compiler_and_the_inputs(runner: Runner) -> None:
    """Every output, or a refusal where one cannot be read."""
    status, written, _ = runner.step("cargo")
    if runner.wrong in {"cc", "config gone"}:
        assert (status, written) == (1, {})
        return
    assert (status, set(written)) == (0, {"digest", "inputs", "content"})
    assert written["digest"] == hashlib.sha256(RUST).hexdigest()
    assert written["content"] == written["inputs"]


@given(
    JSON
    | st.fixed_dictionaries(
        {"Dir": WORD | JSON},
        optional={"GoFiles": st.lists(WORD), "EmbedFiles": JSON, "Match": JSON},
    )
)
def test_a_packages_files_are_read_or_refused(package: object) -> None:
    """Every name of every list of files, and of no other field."""
    try:
        got = gk.package_files(package)
    except findings.RefusedError:
        return
    assert isinstance(package, dict)
    names = [n for field in ("GoFiles", "EmbedFiles") for n in package.get(field, [])]
    assert sorted(got) == sorted(Path(package["Dir"]) / name for name in names)


MANIFEST = st.sampled_from(["/w/Cargo.toml", "/w/a/Cargo.toml", "/w/b/c/Cargo.toml"])


@given(JSON | st.lists(st.fixed_dictionaries({"manifest_path": MANIFEST | st.none()})))
def test_the_members_are_read_or_refused(packages: object) -> None:
    """One directory a package, under the workspace's root."""
    try:
        got = gk.member_directories({"workspace_root": "/w", "packages": packages})
    except findings.RefusedError:
        return
    assert isinstance(packages, list)
    assert [Path("/w", name) for name in got] == [
        Path(package["manifest_path"]).parent for package in packages
    ]


@given(st.binary(max_size=40))
def test_the_mutants_are_named_by_the_locks_bytes(lock: bytes) -> None:
    """Whatever it holds: its sha256, the one output."""
    with (
        trees.standing({"belt/pytest/uv.lock": lock}) as root,
        answering(lambda _: Answer(), GITHUB_OUTPUT=str(root / "out")),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(gk, "MISE", root / "belt")
        done = ended("cache", lambda: gk.main(["mutmut"]))
        written = dict(read_back((root / "out").read_text()))
    want = {"digest": hashlib.sha256(lock).hexdigest()}
    assert (done.status, written) == (0, want)


@st.composite
def configs(draw: st.DrawFn) -> tuple[dict[str, str], bool]:
    """Draw the tracked mise configs of a repository.

    Returns:
        Each one's text by its name, and whether one takes the canon by address.

    """
    canon = f"git::https://github.com/{identity.repository()}.git//"
    source = st.sampled_from([canon, canon, "git::https://github.com/o/r.git//", ""])
    path = st.sampled_from(["mise/include/base.toml", "mise/tasks"])
    ref = st.sampled_from(["", f"?ref={'a' * 40}"])
    entries = st.lists(st.builds("{}{}{}".format, source, path, ref), max_size=2)
    names = st.sampled_from(["mise.toml", "mise.rust.toml", ".config/mise/config.toml"])
    drawn = draw(st.dictionaries(names, st.tuples(entries, entries), max_size=2))
    texts = {
        name: prop_toml.written({
            "include": include,
            "task_config": {"includes": tasks},
        })
        for name, (include, tasks) in drawn.items()
    }
    listed = [entry for lists in drawn.values() for each in lists for entry in each]
    return texts, any(entry.startswith(canon) for entry in listed)


@given(
    held=configs(),
    where=st.sampled_from(["cache", "elsewhere"]),
    named=st.lists(
        st.tuples(st.sampled_from(["cache", "elsewhere"]), st.sampled_from("ab")),
        max_size=3,
    ),
    there=st.sets(st.sampled_from("ab")),
    status=st.sampled_from([0, 0, 0, 1, None]),
)
def test_what_a_config_includes_is_kept_where_mise_keeps_it(
    *,
    held: tuple[dict[str, str], bool],
    where: str,
    named: list[tuple[str, str]],
    there: set[str],
    status: int | None,
) -> None:
    """Refused where none is named, or one is elsewhere, or is due and not there."""
    files, taken = held
    with trees.standing(files) as root:
        out = root / "out"
        for name in there:
            (root / "cache" / name).mkdir(parents=True)

        def told(call: Call) -> Answer:
            assert call.argv == ["mise", "cache", "path"]
            if status is None:
                raise FileNotFoundError(2, "No such file or directory")
            return Answer(status, f"{root / where}\n".encode(), b"mise: \xff\n")

        paths = "\n".join(str(root / parent / name) for parent, name in named)
        with answering(told, real=["git"], GITHUB_OUTPUT=str(out), DIRECTORIES=paths):
            got = ended("cache", lambda: gk.main(["includes"]))
        written = dict(read_back(out.read_text())) if out.exists() else {}
    missing = any(parent != "cache" or name not in there for parent, name in named)
    if (
        status != 0
        or not named
        or any(parent != where for parent, _ in named)
        or (taken and missing)
    ):
        assert (got.status, written) == (1, {})
        return
    assert (got.status, written) == (0, {"kept": "true" if taken else "false"})


@given(st.binary(max_size=8))
@example(b"a\0b")
@example(b"a\xff")
@example(b"\n")
def test_any_word_of_mises_is_a_directory_or_refused(said: bytes) -> None:
    """The path it printed, its line end aside; what names none is refused."""
    with answering(lambda _: Answer(out=said)):
        got = outcome(gk.cache_directory)
    text = text_of(Answer(out=said))
    if text is None or not text.strip() or "\0" in text:
        assert isinstance(got, findings.RefusedError)
        return
    assert got == Path(text.strip())
