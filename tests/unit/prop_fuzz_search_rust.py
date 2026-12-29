"""fuzz_search_rust.py's search, on crates and runs nobody wrote down.

The properties of `test_fuzz_search.py`'s fixed Rust rows (#3664), over
drawn toolchains, listings and searches, with cargo, rustup, llvm-cov and
git answered in this process:

- Refusal (R): a nightly is the one declared, installed and with
  rust-src, or is refused for the first it lacks.
- Invariance (V): the targets are cargo's, narrowed to the one named; a
  listing that fails, or a name it lacks, is refused.
- Invariance (V): a sanitized build has the declared nightly, and on
  Linux the flag that keeps the coverage tables, after the caller's.
- Invariance (V): whatever a search finds, crashes on and prints, the
  stage holds each crash this run wrote and the inputs the rule keeps,
  and nothing else; the run ends naming each target's failed step; and
  the tracked corpus is as it was.
- Refusal (R): `build` measures every target it builds, and is refused by
  the name of the first one a step fails.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import (
    findings,
    fuzz_corpus,
    fuzz_measure,
    fuzz_search_rust,
    launcher,
    lazy_tools,
)
from tests.support import git_index
from tests.support.answering import Answer, Call, answering
from tests.support.planted import held, plant
from tests.support.prop_fuzz_finds import COVERS, RUST, content, covered, one_at_a_time
from tests.support.prop_log import LINE, LINES, log, text

STATUS = st.sampled_from([0, 0, 0, 0, 1, 77])
VALUE = st.text(st.characters(exclude_characters="\0", exclude_categories=["Cs"]))
TOOLCHAIN = st.sampled_from([
    "nightly-2026-11-01",
    "nightly-2026-11-02",
    "stable",
])


@given(
    st.sampled_from([None, "", "nightly-2026-11-01", "nightly-2026-11-01"]),
    st.tuples(STATUS, st.lists(TOOLCHAIN.map(str.encode) | LINE)),
    st.tuples(
        STATUS, st.lists(st.sampled_from([b"rust-src", b"cargo-x", b"rust-std"]) | LINE)
    ),
)
@example("nightly-2026-11-01", (0, [b"\xff", b"nightly-2026-11-01-x"]), (0, []))
def test_a_nightly_is_refused_for_the_first_thing_it_lacks(
    declared: str | None,
    installed: tuple[int, list[bytes]],
    components: tuple[int, list[bytes]],
) -> None:
    """Declared, installed, with rust-src; else no search is started."""

    def answer(call: Call) -> Answer:
        match call.argv:
            case ["rustup", "toolchain", "list"]:
                return Answer(installed[0], log(installed[1]))
            case ["rustup", "component", "list", "--installed", "--toolchain", name]:
                assert name == declared
                return Answer(components[0], log(components[1]))
            case _:
                pytest.fail(f"asked something else: {call.argv}")

    def there(listing: tuple[int, list[bytes]], name: str) -> bool:
        return not listing[0] and any(text(x).startswith(name) for x in listing[1])

    wrong = {
        "FUZZ_TOOLCHAIN is not declared": not declared,
        f"FUZZ_TOOLCHAIN='{declared}' is declared but not installed": not there(
            installed, declared or ""
        ),
        "the nightly lacks rust-src": not there(components, "rust-src"),
    }
    why = next((words for words in wrong if wrong[words]), None)
    env = {} if declared is None else {"FUZZ_TOOLCHAIN": declared}
    with answering(answer, **env):
        if why is None:
            assert fuzz_search_rust.nightly() == declared
        else:
            with pytest.raises(findings.RefusedError, match=f"^{re.escape(why)}"):
                fuzz_search_rust.nightly()


# Targets as cargo names them.
TARGET = st.from_regex(r"[a-z][a-z0-9_-]{0,5}", fullmatch=True)


@given(
    st.lists(TARGET, unique=True, max_size=4), STATUS, st.none() | st.just("") | TARGET
)
def test_the_targets_are_cargo_s_or_the_one_named(
    names: list[str], status: int, one: str | None
) -> None:
    """The listing in its order; a name it lacks is refused, naming it."""
    printed = Answer(status, log([b"", *map(str.encode, names)]))
    for named in {one, next(iter(names), one)}:
        env = {} if named is None else {"FUZZ_TARGET": named}
        with answering(lambda _: printed, **env):
            if status or (named and named not in names):
                with pytest.raises(findings.RefusedError) as refused:
                    fuzz_search_rust.targets()
                why = "cargo fuzz list failed" if status else f"FUZZ_TARGET '{named}'"
                assert str(refused.value).startswith(why)
            else:
                assert fuzz_search_rust.targets() == ([named] if named else names)


@given(st.sampled_from(["linux", "darwin"]), st.none() | VALUE, TOOLCHAIN, VALUE)
def test_a_sanitized_build_has_the_nightly_and_its_tables(
    platform: str, flags: str | None, toolchain: str, other: str
) -> None:
    """fuzz_corpus's environment, and on Linux one flag after the caller's."""
    environ = {"RUSTUP_TOOLCHAIN": other} | (
        {} if flags is None else {"RUSTFLAGS": flags}
    )
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _: Answer(), **environ),
    ):
        patched.setattr(sys, "platform", platform)
        got = fuzz_search_rust.environment(toolchain)
        wanted = fuzz_corpus.environment() | {"RUSTUP_TOOLCHAIN": toolchain}
    if platform == "linux":
        kept = "-Clink-arg=-Wl,-z,nostart-stop-gc"
        wanted["RUSTFLAGS"] = f"{flags} {kept}" if flags else kept
    assert got == wanted


SEED = "n0"
CORPUS = st.dictionaries(st.sampled_from([SEED, "n1", "n2", "n3", "n4"]), COVERS)
# What libFuzzer leaves in its artifacts; it calls the last two no crash.
ARTIFACTS = st.sets(
    st.sampled_from(["crash-1", "timeout-2", "oom-3", "leak-4", "slow-unit-5"])
)
SAID = st.one_of(
    LINES,
    st.just([b"#9\tNEW cov: 1", b"thread 'x' panicked at a.rs:1:1:", b"SUMMARY: x"]),
)


@dataclass(frozen=True)
class Searched:
    """One target: what it starts from, and what each of its steps does."""

    seed: set[int]
    old: dict[str, set[int]]
    finds: dict[str, set[int]]
    before: set[str]
    wrote: set[str]
    said: list[bytes]
    searching: int
    merging: int
    replaying: int
    exporting: int

    def crashes(self) -> list[str]:
        """Name the crashes this run wrote.

        Returns:
            The names, in order.

        """
        wrote = self.wrote - self.before
        return sorted(n for n in wrote if n.startswith(("crash", "timeout", "oom")))

    def failed(self) -> str | None:
        """Name the step that failed, as the closing finding does.

        Returns:
            What follows the target's name; None where nothing it names did.

        """
        if self.searching and not self.crashes():
            return ""
        if self.merging:
            return "(merge)"
        return "(measure)" if self.replaying or self.exporting else None

    def kept(self) -> list[tuple[str, set[int]]]:
        """Judge the old inputs and then the finds, as the rule says.

        Returns:
            Each input kept, and the lines it covers.

        """
        if self.failed() is not None:
            return []
        turns = [
            *((name, self.old[name]) for name in sorted(self.old) if name != SEED),
            *(
                (name, self.finds[name])
                for name in sorted(self.finds)
                if name != SEED and name not in self.old
            ),
        ]
        names = one_at_a_time(turns, 30, RUST, self.seed)
        return [(name, dict(turns)[name]) for name in names]


SEARCHED = st.builds(
    Searched,
    seed=COVERS,
    old=CORPUS | st.just(dict[str, set[int]]()),
    finds=CORPUS,
    before=ARTIFACTS,
    wrote=ARTIFACTS | st.just(set[str]()),
    said=SAID,
    searching=STATUS,
    merging=STATUS,
    replaying=STATUS,
    exporting=STATUS,
)


@dataclass(frozen=True)
class Run:
    """A fuzz crate, and each of its targets' searches."""

    targets: dict[str, Searched]
    # The corpus each target's replay last read, for llvm-cov's export.
    replayed: dict[str, Path]

    def files(self) -> dict[str, bytes]:
        """Name what the repository tracks.

        Returns:
            Each path to its content.

        """
        seeds = {f"fuzz/corpus/{t}/{SEED}": s.seed for t, s in self.targets.items()}
        return {"fuzz/Cargo.toml": b"", "src/lib.rs": b""} | {
            path: content(lines) for path, lines in seeds.items()
        }

    def git(self, call: Call) -> Answer:
        """Answer git: the index, and each target's unmerged proposal.

        Returns:
            The answer.

        """
        match call.argv[1:]:
            case ["show-ref", *_]:
                proposed = any(s.old for s in self.targets.values())
                return Answer(status=0 if proposed else 2)
            case ["diff-tree", *_, directory]:
                target = Path(directory).name
                fields = (
                    f":000000 100644 0 {target}/{name} A\0{directory}{name}\0"
                    for name in sorted(self.targets[target].old)
                )
                return Answer(out="".join(fields).encode())
            case ["cat-file", "blob", oid]:
                target, _, name = oid.partition("/")
                return Answer(out=content(self.targets[target].old[name]))
            case _:
                return git_index.answer(call, self.files())

    def fuzz(self, target: str, first: Path, second: Path, flag: str) -> Answer:
        """Search, or merge, as libFuzzer does: into the first directory.

        Returns:
            How it ended.

        """
        searched = self.targets[target]
        if flag == "-merge=1":
            corpus = held(second)
            new = {name: x for name, x in corpus.items() if name not in held(first)}
            plant(first, new)
            return Answer(searched.merging)
        assert flag == "-max_total_time=8"
        plant(first, {name: content(x) for name, x in searched.finds.items()})
        plant(Path("fuzz/artifacts", target), dict.fromkeys(searched.wrote, b"boom"))
        return Answer(searched.searching, log(searched.said))

    def answer(self, call: Call) -> Answer:
        """Answer one command.

        Returns:
            The answer.

        """
        match call.argv:
            case ["git", *_]:
                return self.git(call)
            case ["cargo", "metadata", *_]:
                return Answer(out=json.dumps({"target_directory": "/built"}).encode())
            case ["cargo", "fuzz", "list"]:
                return Answer(out=log(map(str.encode, self.targets)))
            case ["cargo", "fuzz", "build", *_, target]:
                return Answer(self.targets[target].searching)
            case ["cargo", "fuzz", "coverage", *_, target, corpus]:
                self.replayed[target] = Path(corpus)
                return Answer(self.targets[target].replaying)
            case ["cargo", "fuzz", "run", *_, target, first, second, "--", flag]:
                return self.fuzz(target, Path(first), Path(second), flag)
            case ["llvm-cov", "export", _, _, binary, *_]:
                target = Path(binary).name
                lines = len(covered(self.replayed[target].iterdir()))
                counts = {"lines": {"count": 30, "covered": lines}}
                export = json.dumps({"data": [{"totals": counts}]}).encode()
                return Answer(self.targets[target].exporting, export)
            case _:
                pytest.fail(f"asked something else: {call.argv}")

    def ended(
        self, argv: list[str], stage: Path, **env: str
    ) -> tuple[int, str, str]:
        """End the command in the crate's tree, its toolchain in order.

        Returns:
            Its status, and what it printed on the two streams.

        """
        plant(Path(), self.files())
        for target, searched in self.targets.items():
            before = dict.fromkeys(searched.before, b"old")
            plant(Path("fuzz/artifacts", target), before)
        kept = fuzz_measure.Toolchain("release: 1\n", "h", Path("llvm-cov"))
        told = {
            "MISE_TASK_NAME": "audit:fuzz",
            "ORG_FINDINGS": "",
            "FUZZ_SECONDS": "8",
            "ORG_FUZZ_CANDIDATES": str(stage),
        }
        with (
            answering(self.answer, **told, **env) as tools,
            pytest.MonkeyPatch.context() as patched,
        ):
            patched.setattr(lazy_tools, "tool", str)
            patched.setattr(fuzz_search_rust, "nightly", lambda: "nightly-x")
            patched.setattr(fuzz_measure, "toolchain", lambda: kept)
            status = launcher.ended(lambda: fuzz_search_rust.main(argv))
        return status, tools.out, tools.err


TARGETS = st.dictionaries(st.sampled_from(["parse", "round_trip"]), SEARCHED, max_size=2)


@given(TARGETS, st.sampled_from([None, None, None, "parse"]))
def test_a_search_stages_what_the_rule_keeps_and_what_crashed(
    targets: dict[str, Searched], one: str | None
) -> None:
    """And nothing else; the corpus is untouched, and each failure named."""
    chosen = {name: targets[name] for name in targets if one in {None, name}}
    run = Run(targets, {})
    env = {} if one is None else {"FUZZ_TARGET": one}
    with (
        tempfile.TemporaryDirectory() as root,
        tempfile.TemporaryDirectory() as stage,
        contextlib.chdir(root),
    ):
        status, out, err = run.ended([], Path(stage), **env)
        staged = held(Path(stage))
        after = held(Path())
    assert {path: after[path] for path in run.files()} == run.files()
    assert not [path for path in after if path.startswith("fuzz/coverage")]
    assert len(held_corpus(after)) == len(targets)
    wanted: dict[str, bytes] = {}
    failed: list[str] = []
    for name, searched in chosen.items():
        kept = searched.kept()
        wanted |= {f"fuzz/corpus/{name}/{n}": content(lines) for n, lines in kept}
        crashes = [f"fuzz/corpus/{name}/{n}" for n in searched.crashes()]
        wanted |= dict.fromkeys(crashes, b"boom")
        step = searched.failed()
        failed += [] if step is None else [f"{name}{step}"]
        assert all(f"audit:fuzz: {path}: {name} crashed;" in err for path in crashes)
        summary = f"- `{name}` (fuzz-{name.replace('_', '-')}): corpus "
        told = f"{len(kept)} input(s) kept, {len(crashes)} crash(es); "
        lines = [line for line in out.split("\n") if line.startswith(summary)]
        assert [told in line for line in lines] == ([True] if step is None else [])
    assert staged == wanted
    if one and not chosen:
        assert (status, out) == (1, "")
        assert err.startswith(f"audit:fuzz: FUZZ_TARGET '{one}' is no fuzz target of")
        return
    crashed = any(searched.crashes() for searched in chosen.values())
    assert status == (1 if failed or crashed else 0)
    closing = "audit:fuzz: failing target(s):" + "".join(f" {x}" for x in failed)
    assert (f"{closing}\n" in err) is bool(failed)


def held_corpus(files: dict[str, bytes]) -> list[str]:
    """Name the files of a tree's corpus.

    Returns:
        The paths.

    """
    return [path for path in files if path.startswith("fuzz/corpus/")]


@given(TARGETS)
def test_a_build_measures_each_target_or_names_the_one_that_fails(
    targets: dict[str, Searched],
) -> None:
    """The first target a step fails ends it; nothing is searched or staged."""
    run = Run(targets, {})
    with (
        tempfile.TemporaryDirectory() as root,
        tempfile.TemporaryDirectory() as stage,
        contextlib.chdir(root),
    ):
        status, out, err = run.ended(["build"], Path(stage))
        assert held(Path(stage)) == {}
    built: list[str] = []
    red = None
    for name, searched in targets.items():
        leg = f"fuzz-{name.replace('_', '-')}"
        steps = {
            f"{name}: cargo fuzz build failed (above)": searched.searching,
            f"{leg}: cargo fuzz coverage failed replaying the committed corpus"
            " (above)": searched.replaying,
            f"{name}: its corpus could not be measured (above)": searched.exporting,
        }
        red = next((words for words in steps if steps[words]), None)
        if red is not None:
            break
        figure = format(len(searched.seed) * 100 / 30, RUST)
        built.append(f"{name} built, and its corpus reaches {figure}%")
    assert out == "".join(f"audit:fuzz: {line}\n" for line in built)
    assert (status, err) == ((1, f"audit:fuzz: {red}\n") if red else (0, ""))


@given(st.none() | st.just("") | TARGET, st.sampled_from([[], ["build"]]))
def test_a_tree_with_no_fuzz_crate_is_skipped_or_refuses_the_target(
    one: str | None, argv: list[str]
) -> None:
    """A target named there is red by its name; else the skip says why."""
    env = {"MISE_TASK_NAME": "audit:fuzz", "ORG_FINDINGS": ""}
    env |= {} if one is None else {"FUZZ_TARGET": one}
    with answering(lambda call: git_index.answer(call, []), **env) as tools:
        status = launcher.ended(lambda: fuzz_search_rust.main(argv))
    assert (status, tools.out) == (
        (1, "") if one else (0, "audit:fuzz: no fuzz/, skipped\n")
    )
    why = f"audit:fuzz: FUZZ_TARGET '{one}' is no fuzz target of this tree (no fuzz/)\n"
    assert tools.err.startswith(why) if one else tools.err == ""


@given(st.none() | st.sets(st.sampled_from(["b", "a", ".c", "d e"])))
def test_a_directory_s_names_are_sorted(names: set[str] | None) -> None:
    """None where it is absent."""
    with tempfile.TemporaryDirectory() as root:
        directory = Path(root) / "artifacts"
        if names is not None:
            directory.mkdir()
            plant(directory, dict.fromkeys(names, b""))
        assert fuzz_search_rust.listed(directory) == sorted(names or [])
