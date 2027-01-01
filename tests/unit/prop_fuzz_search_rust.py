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
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.planted import held, plant
from tests.support.prop_fuzz_finds import (
    CORPUS,
    COVERS,
    RUST,
    SEED,
    Corpus,
    content,
    covered,
    git,
    kept,
)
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

    def garbled(listing: tuple[int, list[bytes]]) -> bool:
        return not listing[0] and "\ufffd" in text(log(listing[1]))

    wrong = {
        "FUZZ_TOOLCHAIN is not declared": not declared,
        f"FUZZ_TOOLCHAIN='{declared}' is declared but not installed": not there(
            installed, declared or ""
        ),
        "the nightly lacks rust-src": not there(components, "rust-src"),
    }
    why = next((words for words in wrong if wrong[words]), None)
    env = {} if declared is None else {"FUZZ_TOOLCHAIN": declared}
    # A listing that is no UTF-8 is refused before it is read.
    reached = why is None or "rust-src" in why
    if declared and (garbled(installed) or (reached and garbled(components))):
        why = "not UTF-8: byte "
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
    printed = Answer(status, out=log([b"", *map(str.encode, names)]))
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

    # None is a target with no tracked corpus.
    seed: set[int] | None
    old: Corpus
    finds: Corpus
    before: set[str]
    wrote: set[str]
    said: list[bytes]
    searching: int
    merging: int
    replaying: int
    exporting: int
    # Whether the stage has a file where the target's inputs would go.
    blocked: bool

    def found(self) -> list[str]:
        """Name the crashes this run wrote.

        Returns:
            The names, in order.

        """
        wrote = self.wrote - self.before
        return sorted(n for n in wrote if n.startswith(("crash", "timeout", "oom")))

    def crashes(self) -> list[str]:
        """Name the crashes that can be staged.

        Returns:
            The names, in order.

        """
        return [] if self.blocked else self.found()

    def ended(self) -> str | None:
        """Name the step that ended the target, as the closing finding does.

        Returns:
            What follows the target's name; None where its finds are judged.

        """
        if self.searching and not self.crashes():
            return ""
        if self.merging or (self.seed is None and not self.old):
            return "(merge)"
        unmeasured = self.seed is None or self.replaying or self.exporting
        return "(measure)" if unmeasured or (self.blocked and self.raising()) else None

    def failed(self) -> list[str]:
        """Name every step that failed, a crash that cannot be staged first.

        Returns:
            What follows the target's name for each, in the run's order.

        """
        unstaged = ["(stage)"] * (len(self.found()) - len(self.crashes()))
        step = self.ended()
        return unstaged if step is None else [*unstaged, step]

    def raising(self) -> Corpus:
        """Judge the old inputs and then the finds, as the rule says.

        Returns:
            Each input the rule keeps.

        """
        return kept(self.seed or set(), self.old, self.finds, 30, RUST)

    def kept(self) -> Corpus:
        """Name the inputs that are kept.

        Returns:
            `raising`'s; none where a step ended the target.

        """
        return self.raising() if self.ended() is None else {}

    def staged(self) -> dict[str, bytes]:
        """Name what the search is to stage of the target.

        Returns:
            Each file's name to its bytes.

        """
        inputs = {name: content(lines) for name, lines in self.kept().items()}
        return inputs | dict.fromkeys(self.crashes(), b"boom")


SEARCHED = st.builds(
    Searched,
    seed=st.one_of(COVERS, COVERS, COVERS, st.none()),
    old=CORPUS | st.just(dict[str, set[int]]()),
    finds=CORPUS,
    before=ARTIFACTS,
    wrote=ARTIFACTS | st.just(set[str]()),
    said=SAID,
    searching=STATUS,
    merging=STATUS,
    replaying=STATUS,
    exporting=STATUS,
    blocked=st.sampled_from([False, False, False, True]),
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
        return {"fuzz/Cargo.toml": b"", "src/lib.rs": b""} | {
            f"fuzz/corpus/{target}/{SEED}": content(searched.seed)
            for target, searched in self.targets.items()
            if searched.seed is not None
        }

    def fuzz(self, target: str, first: Path, second: Path, flags: list[str]) -> Answer:
        """Search, or merge, as libFuzzer does: into the first directory.

        Returns:
            How it ended.

        """
        searched = self.targets[target]
        if flags == ["-merge=1"]:
            corpus = held(second)
            new = {name: x for name, x in corpus.items() if name not in held(first)}
            plant(first, new)
            return Answer(searched.merging)
        assert flags == ["-max_total_time=8", "-timeout=9"]
        plant(first, {name: content(x) for name, x in searched.finds.items()})
        plant(Path("fuzz/artifacts", target), dict.fromkeys(searched.wrote, b"boom"))
        return Answer(searched.searching, log(searched.said))

    def exported(self, target: str) -> Answer:
        """Count the lines the target's last replay covered, as llvm-cov does.

        Returns:
            The export.

        """
        lines = len(covered(self.replayed[target].iterdir()))
        counts = {"lines": {"count": 30, "covered": lines}}
        export = json.dumps({"data": [{"totals": counts}]}).encode()
        return Answer(self.targets[target].exporting, export)

    def answer(self, call: Call) -> Answer | None:
        """Answer one command.

        Returns:
            The answer; None for one the search has no reason to start.

        """
        match call.argv:
            case ["git", *_]:
                return git(call, {name: s.old for name, s in self.targets.items()})
            case ["llvm-cov", "export", _, _, binary, *_]:
                return self.exported(Path(binary).name)
            case ["cargo", "metadata", *_]:
                return Answer(out=json.dumps({"target_directory": "/built"}).encode())
            case ["cargo", "fuzz", *words]:
                return self.cargo_fuzz(words)
            case _:
                return None

    def cargo_fuzz(self, words: list[str]) -> Answer | None:
        """Answer one of cargo-fuzz's commands.

        Returns:
            The answer; None for one the search has no reason to start.

        """
        match words:
            case ["list"]:
                return Answer(out=log(map(str.encode, self.targets)))
            case ["build", *_, target]:
                return Answer(self.targets[target].searching)
            case ["coverage", *_, target, corpus]:
                self.replayed[target] = Path(corpus)
                return Answer(self.targets[target].replaying)
            case ["run", "-s", _, _, target, first, second, "--", *flags]:
                return self.fuzz(target, Path(first), Path(second), flags)
            case _:
                return None

    def ended(self, argv: list[str], stage: Path, **env: str) -> tuple[int, str, str]:
        """End the command in the crate's tree, its toolchain in order.

        Returns:
            Its status, and what it printed on the two streams.

        """
        for target, searched in self.targets.items():
            before = dict.fromkeys(searched.before, b"old")
            plant(Path("fuzz/artifacts", target), before)
        measuring = fuzz_measure.Toolchain("release: 1\n", "h", Path("llvm-cov"))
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
            patched.setattr(fuzz_measure, "toolchain", lambda: measuring)
            status = launcher.ended(lambda: fuzz_search_rust.main(argv))
        return status, tools.out, tools.err


def told(name: str, searched: Searched, printed: tuple[str, str]) -> None:
    """Hold what a run printed of one target: its crashes and its summary."""
    out, err = printed
    crashes = [f"fuzz/corpus/{name}/{n}" for n in searched.crashes()]
    assert all(f"audit:fuzz: {path}: {name} failed;" in err for path in crashes)
    summary = f"- `{name}` (fuzz-{name.replace('_', '-')}): corpus "
    lines = [line for line in out.split("\n") if line.startswith(summary)]
    kept_ = f"{len(searched.kept())} input(s) kept, {len(crashes)} crash(es); "
    assert [kept_ in line for line in lines] == [True] * (searched.ended() is None)


TARGETS = st.dictionaries(
    st.sampled_from(["parse", "round_trip"]), SEARCHED, max_size=2
)


@given(TARGETS, st.sampled_from([None, None, None, "parse"]))
def test_a_search_stages_what_the_rule_keeps_and_what_crashed(
    targets: dict[str, Searched], one: str | None
) -> None:
    """And nothing else; the corpus is untouched, and each failure named."""
    chosen = {name: targets[name] for name in targets if one in {None, name}}
    run = Run(targets, {})
    env = {} if one is None else {"FUZZ_TARGET": one}
    full = {f"fuzz/corpus/{name}": b"" for name in targets if targets[name].blocked}
    with trees.standing(run.files()), tempfile.TemporaryDirectory() as stage:
        plant(Path(stage), full)
        status, out, err = run.ended([], Path(stage), **env)
        staged, after = held(Path(stage)), held(Path())
    ignored = (".git/", "fuzz/artifacts/")
    assert {x: after[x] for x in after if not x.startswith(ignored)} == run.files()
    assert staged == full | {
        f"fuzz/corpus/{name}/{file}": written
        for name, searched in chosen.items()
        for file, written in searched.staged().items()
    }
    for name, searched in chosen.items():
        told(name, searched, (out, err))
    failed = "".join(
        f" {name}{step}"
        for name, searched in chosen.items()
        for step in searched.failed()
    )
    red = failed or any(searched.crashes() for searched in chosen.values())
    assert status == (1 if red or (one and not chosen) else 0)
    closing = f"audit:fuzz: failing target(s):{failed}\n"
    assert (closing in err) is bool(failed)
    if one and not chosen:
        assert err.startswith(f"audit:fuzz: FUZZ_TARGET '{one}' is no fuzz target of")


@given(TARGETS)
def test_a_build_measures_each_target_or_names_the_one_that_fails(
    targets: dict[str, Searched],
) -> None:
    """The first target a step fails ends it; nothing is searched or staged."""
    run = Run(targets, {})
    with trees.standing(run.files()), tempfile.TemporaryDirectory() as stage:
        status, out, err = run.ended(["build"], Path(stage))
        assert held(Path(stage)) == {}
    built: list[str] = []
    red = None
    for name, searched in targets.items():
        leg = f"fuzz-{name.replace('_', '-')}"
        steps = {
            f"{name}: cargo fuzz build failed (above)": searched.searching,
            f"{leg}: fuzz target '{name}' has no committed corpus — a\n"
            "  measurement that reads nothing must not decide what the search keeps"
            " (lint:fuzz-build names the remedy)": searched.seed is None,
            f"{leg}: cargo fuzz coverage failed replaying the committed corpus"
            " (above)": searched.replaying,
            f"{name}: its corpus could not be measured (above)": searched.exporting,
        }
        red = next((words for words in steps if steps[words]), None)
        if red is not None:
            break
        figure = format(len(searched.seed or ()) * 100 / 30, RUST)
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
    with trees.standing({}), answering(lambda _: None, real=["git"], **env) as tools:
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
