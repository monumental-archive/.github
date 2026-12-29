"""fuzz_corpus.py's build and replay, on crates and tools nobody wrote down.

The properties of `test_fuzz_corpus.py`'s fixed rows (#3664), over drawn
environments, corpora, harness manifests, workspaces and tools' answers:

- Invariance (V): whatever environment the caller has, a build takes
  cargo's own release profile and keeps every other variable; on macOS
  alone the coverage hooks follow the caller's flags.
- Invariance (V): a target's copy is its tracked files, byte for byte,
  and nothing of another target's; a file that cannot be copied is
  refused by name.
- Refusal (R): a harness is refused for the first thing wrong with it,
  in the order the module says, and for nothing else.
- Refusal (R): a workspace that does not resolve is red with cargo's
  words, whatever bytes they are, and called stale only in cargo's own.
- Invariance (V): the lint ends with the first failing step's status;
  else it is red by the name of each target that lacks a seed or fails.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, launcher, lazy_tools
from belt import fuzz_corpus as fc
from tests.support import git_index
from tests.support.answering import Answer, Call, answering
from tests.support.planted import held, plant
from tests.support.prop_cargo_metadata import WORKSPACES, Workspace
from tests.support.prop_log import LINES, log, text
from tests.support.prop_toml import document, written

TASK = {"MISE_TASK_NAME": "lint:fuzz-build", "ORG_FINDINGS": ""}
STATUS = st.one_of(st.just(0), st.just(0), st.integers(1, 255))
VALUE = st.text(st.characters(exclude_characters="\0", exclude_categories=["Cs"]))
# A target as cargo names one, and a corpus file's path below its directory.
# No upper case: a Mac's disk has one file for `A` and `a`.
TARGET = st.from_regex(r"[a-z][a-z0-9_-]{0,5}", fullmatch=True)
SEED = st.tuples(
    st.sampled_from(["", "d/", "d/e/"]), st.text("ab \n*[é.-", max_size=4)
).map(lambda parts: f"{parts[0]}f{parts[1]}")
SEEDS = st.dictionaries(SEED, st.binary(max_size=6), max_size=4)


@given(
    st.sampled_from(["linux", "darwin", "win32"]),
    st.none() | VALUE,
    st.dictionaries(
        st.sampled_from([*fc.RELEASE, "CARGO_PROFILE_DEV_LTO", "HOME", "PATH"]), VALUE
    ),
)
def test_a_build_takes_cargo_s_profile_and_the_caller_s_rest(
    platform: str, flags: str | None, given_: dict[str, str]
) -> None:
    """The belt's keys over the caller's; RUSTFLAGS grows on macOS alone."""
    environ = given_ | ({} if flags is None else {"RUSTFLAGS": flags})
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _: Answer(), **environ),
    ):
        patched.setattr(sys, "platform", platform)
        got = fc.environment()
    wanted = environ | fc.RELEASE
    if platform == "darwin":
        hooks = [f"-Clink-arg=-Wl,-U,{hook}" for hook in fc.COVERAGE_HOOKS]
        wanted["RUSTFLAGS"] = " ".join([*([flags] if flags else []), *hooks])
    assert got == wanted


@given(
    TARGET,
    st.dictionaries(TARGET, SEEDS, max_size=2),
    SEEDS,
    st.sets(SEED, max_size=1),
    st.booleans(),
)
def test_a_copy_is_the_target_s_tracked_files(
    target: str,
    others: dict[str, dict[str, bytes]],
    seeds: dict[str, bytes],
    gone: set[str],
    git: bool,  # noqa: FBT001
) -> None:
    """Every file at its path; a missing one, or no git, is refused by name."""
    corpora = others | {target: seeds}
    tree = [f"fuzz/corpus/{t}/{seed}" for t in corpora for seed in corpora[t]]

    def answer(call: Call) -> Answer:
        if not git:
            raise FileNotFoundError(call.program)
        return git_index.answer(call, tree)

    own = f"fuzz/corpus/{target}/"
    listed = git_index.listed(tree, [own])
    missing = [file for file in listed if file.removeprefix(own) in gone]
    with (
        tempfile.TemporaryDirectory() as root,
        contextlib.chdir(root),
        answering(answer),
    ):
        for t, files in corpora.items():
            there = files.keys() - (gone if t == target else set())
            plant(Path("fuzz/corpus") / t, {seed: files[seed] for seed in there})
        dest = Path("copy")
        if not git or missing:
            with pytest.raises(findings.RefusedError) as refused:
                fc.copy(target, dest)
            assert str(refused.value) == (
                f"could not copy {missing[0]} out of the tree"
                if git
                else f"git could not list the tracked {own}"
            )
        else:
            assert fc.copy(target, dest) == len(seeds)
            assert held(dest) == seeds


# A manifest: tables with a `workspace` of their own and without, no TOML,
# and no UTF-8.
MANIFEST: st.SearchStrategy[bytes | dict[str, object]] = st.one_of(
    document("workspace", "package"),
    document("package"),
    st.sampled_from([b"[[", b"\xff"]),
)


@dataclass(frozen=True)
class Harness:
    """A harness and its workspace, as the lint meets them."""

    # Whether cargo-fuzz can be had.
    tool: bool
    second_lock: bool
    manifest: bytes | dict[str, object]
    lock: bool
    workspace: Workspace
    # Which of cargo's packages is the harness; past the last, none is.
    package: int

    @property
    def tree(self) -> list[str]:
        """The files git tracks."""
        named = {fc.SECOND_LOCK: self.second_lock, fc.LOCK: self.lock}
        return [fc.MANIFEST, *(name for name in named if named[name])]

    def metadata(self) -> bytes:
        """Write cargo's account of the workspace, the harness in this tree.

        Returns:
            What cargo prints.

        """
        said = self.workspace.document()
        packages = [
            package.document([]) for package in self.workspace.packages
        ]
        for package in packages[self.package : self.package + 1]:
            package["manifest_path"] = str(Path.cwd() / fc.MANIFEST)
        return json.dumps(said | {"packages": packages}).encode()

    def refusal(self) -> str | None:
        """Say the first thing wrong with it, in the module's own order.

        Returns:
            How the refusal begins; None for a harness nothing is wrong with.

        """
        rooted = isinstance(self.manifest, dict) and "workspace" in self.manifest
        named = self.workspace.packages[self.package : self.package + 1]
        wrong = {
            "cargo-fuzz missing": not self.tool,
            f"{fc.SECOND_LOCK} is committed": self.second_lock,
            f"{fc.MANIFEST} declares a [workspace] table": rooted,
            f"{fc.LOCK} is not committed": not self.lock,
            f"{fc.MANIFEST} is not a member": not any(p.member for p in named),
        }
        return next((words for words in wrong if wrong[words]), None)


# Mostly right, so that every later check is reached.
MOSTLY = st.sampled_from([True, True, True, False])
HARNESS = st.builds(
    Harness,
    tool=MOSTLY,
    second_lock=MOSTLY.map(lambda right: not right),
    manifest=MANIFEST,
    lock=MOSTLY,
    workspace=WORKSPACES,
    package=st.integers(0, 3),
)


@given(HARNESS)
def test_a_harness_is_refused_for_the_first_thing_wrong(harness: Harness) -> None:
    """One lockfile, one workspace, a member of it; TOML's errors are cargo's."""

    def tool(name: str) -> str:
        if not harness.tool:
            raise findings.RefusedError(f"{name} missing")
        return name

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return git_index.answer(call, harness.tree)
        return Answer(out=harness.metadata())

    with (
        tempfile.TemporaryDirectory() as root,
        contextlib.chdir(root),
        answering(answer),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(lazy_tools, "tool", tool)
        manifest = harness.manifest
        if isinstance(manifest, dict):
            manifest = written(manifest).encode()
        plant(Path(), {fc.MANIFEST: manifest})
        wanted = harness.refusal()
        if wanted is None:
            fc.guard()
        else:
            with pytest.raises(findings.RefusedError) as refused:
                fc.guard()
            assert str(refused.value).startswith(wanted)


# cargo's two dialects of a lockfile it would have to write end alike.
SAID = st.tuples(LINES, st.booleans()).map(
    lambda drawn: [*drawn[0], *([f"help: {fc.STALE}".encode()] if drawn[1] else [])]
)


@given(STATUS, SAID)
@example(1, [b"\xff"])
def test_a_workspace_that_does_not_resolve_is_red_in_cargo_s_words(
    status: int, said: list[bytes]
) -> None:
    """Stale where cargo says so, unresolved otherwise; its words either way."""
    with answering(lambda _: Answer(status=status, err=log(said)), **TASK) as tools:
        assert fc.locked() is (status == 0)
    stale = any(fc.STALE in text(line) for line in said)
    head = (
        "Cargo.lock is stale — it would be rewritten by the build\n"
        "  fix with: cargo update --workspace"
        if stale
        else "the workspace does not resolve — cargo says:"
    )
    words = text(log(said)).rstrip("\n")
    wanted = f"lint:fuzz-build: {head}\n{words}\n" if status else ""
    assert tools.err == wanted


@dataclass(frozen=True)
class Built:
    """A harness that is right: how each cargo step ends, and its targets."""

    build: int
    listing: int
    # Each target's seeds, and how its replay ends and what it prints.
    targets: dict[str, tuple[dict[str, bytes], int, list[bytes]]]

    def answer(self, call: Call, replays: dict[str, dict[str, bytes]]) -> Answer:
        """Answer one command, keeping what each replay was given.

        Returns:
            The answer.

        """
        if call.program == "git":
            tree = [f"fuzz/corpus/{t}/{s}" for t in self.targets for s in self.targets[t][0]]
            return git_index.answer(call, [fc.MANIFEST, *tree])
        match call.argv[1:]:
            case ["metadata", *_]:
                return Answer()
            case ["fuzz", "build", *_]:
                return Answer(status=self.build)
            case ["fuzz", "list"]:
                return Answer(status=self.listing, out=log(map(str.encode, self.targets)))
            case ["fuzz", "run", "-s", "none", target, corpus, "--", "-runs=0", _]:
                replays[target] = held(Path(corpus))
                return Answer(status=self.targets[target][1], out=log(self.targets[target][2]))
            case _:
                pytest.fail(f"cargo is asked something else: {call.argv}")

    def red(self) -> list[str]:
        """Say what the lint prints of the targets that are not clean.

        Returns:
            Its lines on stderr: the targets with no seed, or where every
            one has a seed, those that fail.

        """
        bare = [target for target in self.targets if not self.targets[target][0]]
        if bare:
            return [
                line
                for target in bare
                for line in (
                    f"lint:fuzz-build: fuzz target '{target}' has no committed corpus"
                    f" (no tracked file under fuzz/corpus/{target}/)",
                    *(f"  {remedy}" for remedy in fc.SEED),
                )
            ]
        return [
            line
            for target, (_, status, said) in self.targets.items()
            if status
            for line in (
                f"lint:fuzz-build: fuzz target '{target}' fails on its committed"
                " corpus — libFuzzer says:",
                *(f"  {remedy}" for remedy in fc.FIX),
                *text(log(said)).rstrip("\n").split("\n"),
            )
        ]


BUILT = st.builds(
    Built,
    build=STATUS,
    listing=STATUS,
    targets=st.dictionaries(TARGET, st.tuples(SEEDS, STATUS, LINES), max_size=3),
)


@given(st.booleans(), BUILT)
def test_the_lint_is_red_by_the_name_of_what_failed(
    tracked: bool,  # noqa: FBT001
    built: Built,
) -> None:
    """Skipped, a step's own status, or a verdict on every target."""
    replays: dict[str, dict[str, bytes]] = {}
    with (
        tempfile.TemporaryDirectory() as root,
        contextlib.chdir(root),
        answering(
            lambda call: built.answer(call, replays) if tracked else Answer(status=1),
            **TASK,
        ) as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(fc, "guard", lambda: None)
        for target, (seeds, _, _) in built.targets.items():
            plant(Path("fuzz/corpus") / target, seeds)
        status = launcher.ended(lambda: fc.main([]))
    seeds = sum(len(drawn[0]) for drawn in built.targets.values())
    red = built.red()
    stopped = built.build or built.listing
    if not tracked:
        wanted = (0, "lint:fuzz-build: no fuzz/, skipped\n", "")
    elif stopped:
        wanted = (stopped, "", "")
    elif red:
        wanted = (1, "", "".join(f"{line}\n" for line in red))
    else:
        green = (
            f"lint:fuzz-build: {len(built.targets)} target(s) build, lockfile"
            f" current, {seeds} committed seed(s) replay clean\n"
        )
        wanted = (0, green, "")
    assert (status, tools.out, tools.err) == wanted
    if replays:
        assert replays == {target: drawn[0] for target, drawn in built.targets.items()}
