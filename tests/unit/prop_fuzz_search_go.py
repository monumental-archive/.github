"""fuzz_search_go.py's search, on trees and runs nobody wrote down.

The properties of `test_fuzz_search.py`'s fixed Go rows (#3664), over
drawn modules, trees and searches, with `go` and git answered in this
process:

- Invariance (V): the targets searched are those go lists, module by
  module, narrowed to the one named; one go cannot place in its module
  is named as failed, never searched.
- Invariance (V): a copy is the tracked files as they stand on disk, a
  link as a link and one gone from disk left out; a file that cannot be
  copied is refused by name.
- Invariance (V): whatever each pass finds, crashes on and prints, the
  stage holds each failing input as a crash and the inputs the rule
  keeps, and nothing else; the run ends naming each target's failed step;
  and the repository is as it was.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, fuzz_search_go, launcher, tracked_copy
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.planted import held, plant
from tests.support.prop_fuzz_finds import (
    CORPUS,
    COVERS,
    GO,
    SEED,
    Corpus,
    content,
    covered,
    git,
    kept,
)
from tests.support.prop_log import LINE, LINES, log, text

STATUS = st.sampled_from([0, 0, 0, 0, 1])
NAME = st.sampled_from(["Fuzz", "FuzzA", "FuzzB_c", "Fuzz1"])


@dataclass(frozen=True)
class Package:
    """One package, as go answers for it."""

    path: str
    # Its directory: below its module, or a place go would not name.
    directory: str
    listing: int
    names: list[str]
    # What its test binary printed as it was listed.
    noise: list[bytes]
    placing: int

    def rel(self, module: str) -> str | None:
        """Place the package in the repository.

        Returns:
            Its directory from the root; None where go names none, or one
            outside its module.

        """
        directory = Path(self.directory.strip())
        if self.placing or not directory.is_relative_to(Path(ROOT, module)):
            return None
        return str(directory.relative_to(ROOT))

    def undecodable(self) -> bool:
        """Say whether go's listing of its tests ends well and is no UTF-8.

        Returns:
            True where it does.

        """
        noise = log(self.noise)
        return not self.listing and text(noise).encode() != noise


ROOT = "/repo"
PACKAGES = st.dictionaries(
    st.sampled_from([".", "a", "a/b"]),
    st.tuples(
        st.sampled_from(["", "", "", "/elsewhere/x", f"{ROOT}-2/a", "\n"]),
        STATUS,
        st.lists(NAME, unique=True, max_size=3),
        st.lists(LINE.map(b"> ".__add__) | st.just(b""), max_size=2),
        STATUS,
    ),
    max_size=3,
)


def packages(
    module: str, drawn: dict[str, tuple[str, int, list[str], list[bytes], int]]
) -> list[Package]:
    """Name a module's packages, each in its directory but where one is drawn.

    Returns:
        The packages.

    """
    return [
        Package(
            f"x.org/{module}/{sub}",
            place or str(Path(ROOT, module, sub)),
            listing,
            names,
            noise,
            placing,
        )
        for sub, (place, listing, names, noise, placing) in drawn.items()
    ]


@given(
    st.dictionaries(
        st.sampled_from([".", "tools"]), st.tuples(STATUS, PACKAGES), max_size=2
    ),
    st.sampled_from([None, None, "", "FuzzA", "FuzzNone"]),
    st.sampled_from([None, None, "", ".", "a", "tools/a"]),
)
@example(
    {".": (0, {"a": ("", 0, ["FuzzA"], [b"> \xff"], 0)})},
    None,
    None,
)
# The replacement character itself, which is UTF-8.
@example({".": (0, {"a": ("", 0, [], [b"> \xef\xbf\xbd"], 0)})}, None, None)
@example({".": (0, {"a": ("\0", 0, ["FuzzA"], [], 0)})}, None, None)
@example({".": (0, {"a": ("\0", 0, ["FuzzA"], [], 1)})}, None, None)
def test_the_targets_are_those_go_lists_and_places(
    drawn: dict[
        str, tuple[int, dict[str, tuple[str, int, list[str], list[bytes], int]]]
    ],
    one: str | None,
    where: str | None,
) -> None:
    """In go's order; narrowed to one; each it cannot place is named."""
    modules = {at: (status, packages(at, of)) for at, (status, of) in drawn.items()}
    known = {package.path: package for _, of in modules.values() for package in of}

    def answer(call: Call) -> Answer:
        assert call.cwd is not None
        match call.argv[1:]:
            case ["list", "./..."]:
                status, of = modules[call.cwd]
                return Answer(status, log(package.path.encode() for package in of))
            case ["test", "-list", "^Fuzz", path]:
                package = known[path]
                names = [name.encode() for name in package.names]
                return Answer(package.listing, log([*package.noise, *names]))
            case ["list", "-f", "{{.Dir}}", path]:
                directory = known[path].directory.encode()
                return Answer(known[path].placing, log([directory]))
            case _:
                pytest.fail(f"go is asked something else: {call.argv}")

    asked = [
        (at, package, name)
        for at, (status, of) in modules.items()
        for package in ([] if status else of)
        for name in ([] if package.listing else package.names)
        if not one or name == one
    ]
    found = [
        (at, package.path, name, rel)
        for at, package, name in asked
        if (rel := package.rel(at)) and (not where or rel == where)
    ]
    named = {"FUZZ_TARGET": one, "FUZZ_PACKAGE": where}
    given_ = {name: value for name, value in named.items() if value is not None}
    files = ["go.mod" if at == "." else f"{at}/go.mod" for at in modules]
    # An answer that is none: a listing that is no UTF-8, or no path.
    listings = [x for status, of in modules.values() if not status for x in of]
    garbled = any(package.undecodable() for package in listings) or any(
        "\0" in package.directory and not package.placing for _, package, _ in asked
    )
    with (
        tempfile.TemporaryDirectory() as root,
        contextlib.chdir(root),
        answering(answer, **given_),
    ):
        for at in modules:
            Path(at).mkdir(exist_ok=True)
        if garbled:
            with pytest.raises(decoded.UndecodableError):
                fuzz_search_go.targets(files, Path(ROOT))
            return
        got, unplaced = fuzz_search_go.targets(files, Path(ROOT))
    assert [(t.module, t.package, t.name, t.rel) for t in got] == found
    assert unplaced == [
        f"{package.path}.{name}(list)"
        for at, package, name in asked
        if package.rel(at) is None
    ]


PATHS = st.sampled_from(["a", "d/b", "d/e/c", "two words", "\u00e9"])
# A tracked path: a file, or a link.
TRACKED = st.dictionaries(
    PATHS,
    st.one_of(
        st.binary(max_size=5),
        st.binary(max_size=5),
        st.sampled_from(["a", "nowhere"]),
    ),
)


@given(TRACKED, st.sets(PATHS), st.sampled_from([None, None, None, b"a file"]))
def test_a_copy_is_the_tracked_files_as_they_stand(
    files: dict[str, bytes | str],
    gone: set[str],
    blocked: bytes | None,
) -> None:
    """A link stays one, and what is gone from disk, file or link, is left out.

    A file with no place to go is refused by name.
    """
    links = {name: to for name, to in files.items() if isinstance(to, str)}
    whole = {name: x for name, x in files.items() if isinstance(x, bytes)}
    with (
        trees.standing(whole, untracked={"untracked": b"never copied"}) as root,
        tempfile.TemporaryDirectory() as scratch,
    ):
        for name, to in links.items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).symlink_to(to)
            trees.git(root, "add", "-f", "--", name)
        for name in gone & files.keys():
            Path(name).unlink()
        standing = files.keys() - gone
        dest = Path(scratch) / "copy"
        if blocked:
            dest.write_bytes(blocked)
        if blocked and standing:
            with pytest.raises(findings.RefusedError) as refused:
                tracked_copy.copied(dest)
            first = min(standing, key=str.encode)
            reason = "Not a directory" if "/" in first else "File exists"
            assert refused.value.subject == first
            assert str(refused.value) == f"could not be copied: {reason}"
            return
        tracked_copy.copied(dest)
        copies = [path for path in dest.rglob("*") if path.is_symlink()]
        there = {str(path.relative_to(dest)): str(path.readlink()) for path in copies}
        for path in copies:
            path.unlink()
        assert there == {name: to for name, to in links.items() if name in standing}
        assert held(dest) == {name: x for name, x in whole.items() if name in standing}


@dataclass(frozen=True)
class Pass:
    """One -fuzz pass: how it ends, the inputs it failed on, what it printed."""

    status: int
    crashes: set[str]
    # Whether go says what failed, and which input it wrote.
    says: bool
    printed: list[bytes]

    def answer(self, seeds: Path) -> Answer:
        """Write the failing inputs where go does, and end.

        Returns:
            The pass's end: failed where it wrote one.

        """
        plant(seeds, dict.fromkeys(self.crashes, b"boom"))
        failure = [
            b"--- FAIL: FuzzX (0.02s)",
            *(f"    Failing input written to {name}".encode() for name in self.crashes),
            b"FAIL",
        ]
        said = failure if self.crashes and self.says else []
        return Answer(self.status or bool(self.crashes), log([*self.printed, *said]))


ELAPSED = st.sampled_from([
    b"fuzz: elapsed: 3s, execs: 1 (0/sec), new interesting: 1 (total: 2)",
    b"fuzz: elapsed: 1.2.3s, execs: 1 (0/sec), new interesting: 1 (total: 2)",
])
PASS = st.builds(
    Pass,
    status=STATUS,
    crashes=st.sets(st.sampled_from(["c1", "c2"]), max_size=2) | st.just(set[str]()),
    says=st.booleans(),
    printed=st.one_of(LINES, LINES, LINES, ELAPSED.map(lambda line: [line])),
)


@dataclass(frozen=True)
class Searched:
    """One target's search: what it starts from and what it finds."""

    seed: set[int]
    old: Corpus
    finds: Corpus
    plain: Pass
    race: Pass
    # How `go list -deps`, and then the replay, end.
    listing: int
    measuring: int
    # Whether the stage has a file where the target's inputs would go.
    blocked: bool

    def found(self) -> list[str]:
        """Name the inputs the two passes failed on.

        Returns:
            The names, in order.

        """
        return sorted(self.plain.crashes | self.race.crashes)

    def crashes(self) -> list[str]:
        """Name the failing inputs that can be staged.

        Returns:
            The names, in order.

        """
        return [] if self.blocked else self.found()

    def raising(self, linked: int) -> Corpus:
        """Judge the old inputs and then the finds, as the rule says.

        Returns:
            Each input the rule keeps; none where nothing can be measured.

        """
        if self.listing or self.measuring:
            return {}
        return kept(self.seed, self.old, self.finds, linked, GO)

    def kept(self, linked: int) -> Corpus:
        """Name the inputs that are kept.

        Returns:
            `raising`'s; none where they cannot be staged.

        """
        return {} if self.blocked else self.raising(linked)

    def staged(self, linked: int) -> dict[str, bytes]:
        """Name what the search is to stage of the target.

        Returns:
            Each file's name to its bytes.

        """
        crashes = {f"crash-{name}": b"boom" for name in self.crashes()}
        inputs = self.kept(linked).items()
        return crashes | {name: content(lines) for name, lines in inputs}

    def failed(self, linked: int) -> list[str]:
        """Name the steps that failed with nothing staged to say so.

        Returns:
            The steps, in the order the run names them.

        """
        passes = {"plain": self.plain, "race": self.race}
        red = [step for step, ran in passes.items() if ran.status or ran.crashes]
        steps = ["stage"] * (len(self.found()) - len(self.crashes()))
        steps += [] if self.crashes() else red
        unread = any(b"1.2.3s" in x for p in passes.values() for x in p.printed)
        # An input left among the seeds fails the replay.
        stuck = self.blocked and (self.found() or self.raising(linked))
        if self.listing or self.measuring or unread or stuck:
            steps.append("measure")
        return steps


SEARCHED = st.builds(
    Searched,
    seed=COVERS,
    old=CORPUS | st.just(dict[str, set[int]]()),
    finds=CORPUS,
    plain=PASS,
    race=PASS,
    listing=STATUS,
    measuring=STATUS,
    blocked=st.sampled_from([False, False, False, True]),
)
SEEDS = "p/testdata/fuzz"


@dataclass(frozen=True)
class Run:
    """A tree with one module, and each of its targets' searches."""

    targets: dict[str, Searched]
    linked: int
    root: Path
    # The target searched now: `go list -deps` names its package alone.
    now: list[str]

    def files(self) -> dict[str, bytes]:
        """Name what the repository tracks.

        Returns:
            Each path to its content.

        """
        seeds = {f"{SEEDS}/{t}/{SEED}": s.seed for t, s in self.targets.items()}
        return {"go.mod": b"module x.org\n", "p/x_test.go": b"package p\n"} | {
            path: content(lines) for path, lines in seeds.items()
        }

    def fuzz(self, call: Call) -> Answer:
        """Run one pass in the target's copy, never in the repository.

        Returns:
            How it ended.

        """
        name = call.after("-fuzz").strip("^$")
        searched = self.targets[name]
        assert Path.cwd() != self.root
        self.now[:] = [name]
        cache = Path(call.env["GOCACHE"], "fuzz/x.org/p", name)
        finds = {find: content(lines) for find, lines in searched.finds.items()}
        plant(cache, finds)
        ran = searched.race if "-race" in call.argv else searched.plain
        return ran.answer(Path(SEEDS, name))

    def measured(self, call: Call) -> Answer:
        """Replay a target's seeds, writing their figure as the profile.

        Returns:
            How it ended.

        """
        name = call.after("-run").strip("^$")
        corpus = list(Path(SEEDS, name).iterdir())
        if any(file.name in {"c1", "c2"} for file in corpus):
            assert self.targets[name].blocked
            return Answer(1)
        share = len(covered(corpus)) * 100 / self.linked
        Path(call.after("-coverprofile")).write_text(format(share, GO))
        return Answer(self.targets[name].measuring)

    def answer(self, call: Call) -> Answer:
        """Answer one command.

        Returns:
            The answer.

        """
        match call.argv:
            case ["git", *_]:
                return git(call, {name: s.old for name, s in self.targets.items()})
            case ["go", "test", "-count=1", *_]:
                return self.measured(call)
            case ["go", "test", ("-fuzz" | "-race"), *_]:
                return self.fuzz(call)
            case ["go", "test", "-list", *_]:
                printed = "\n".join(self.targets)
            case ["go", "list", "-f", *_]:
                printed = f"{self.root}/p"
            case ["go", "list", "-deps", *_]:
                return Answer(self.targets[self.now[0]].listing, b"x.org/p\n")
            case ["go", "tool", "cover", *_]:
                figure = Path(call.after("-func")).read_text()
                printed = f"total:\t(statements)\t{figure}%"
            case _:
                printed = "x.org/p"
        return Answer(out=f"{printed}\n".encode())

    def ended(self, stage: Path, one: str | None) -> tuple[int, str, str]:
        """End the search of the tree, or of the one target.

        The summary's file is named from the repository, and the search
        runs in a copy of it.

        Returns:
            Its status, and what it printed on the two streams.

        """
        env = {
            "MISE_TASK_NAME": "audit:go-fuzz",
            "ORG_FINDINGS": "",
            "FUZZ_SECONDS": "8",
            "ORG_FUZZ_CANDIDATES": str(stage),
            "ORG_FUZZ_SUMMARY": "summary.md",
        } | ({} if one is None else {"FUZZ_TARGET": one})
        with answering(self.answer, **env) as tools:
            status = launcher.ended(lambda: fuzz_search_go.main([]))
        return status, tools.out, tools.err


def told(name: str, searched: Searched, linked: int, printed: tuple[str, str]) -> None:
    """Hold what a run printed of one target: its crashes and its summary."""
    out, err = printed
    crashes = [f"{SEEDS}/{name}/crash-{n}" for n in searched.crashes()]
    assert all(f"audit:go-fuzz: {path}: {name} in" in err for path in crashes)
    summary = f"- `{name}` in x.org/p (fuzz-p-{name[-1].lower()}): corpus "
    lines = [line for line in out.split("\n") if line.startswith(summary)]
    count = len(searched.kept(linked))
    kept_ = f"{count} input(s) kept, {len(crashes)} crash(es);"
    measured = "measure" not in searched.failed(linked)
    assert [kept_ in line for line in lines] == [True] * measured


SEARCHES = st.dictionaries(st.sampled_from(["FuzzA", "FuzzB"]), SEARCHED, max_size=2)


@given(SEARCHES, st.sampled_from([30, 7000]), st.sampled_from([None, None, "FuzzA"]))
def test_a_search_stages_what_the_rule_keeps_and_what_crashed(
    targets: dict[str, Searched], linked: int, one: str | None
) -> None:
    """And nothing else; the repository is untouched, and each failure named."""
    chosen = {name: targets[name] for name in targets if one in {None, name}}
    tree = Run(targets, linked, Path(), []).files()
    full = {f"{SEEDS}/{name}": b"" for name in targets if targets[name].blocked}
    with trees.standing(tree) as root, tempfile.TemporaryDirectory() as scratch:
        stage = Path(scratch) / "stage"
        plant(stage, full)
        status, out, err = Run(targets, linked, root, []).ended(stage, one)
        staged, after = held(stage), held(root)
    summary = [x for x in out.split("\n") if x.startswith("- `")]
    assert after.pop("summary.md", b"") == "".join(f"{x}\n" for x in summary).encode()
    assert {x: after[x] for x in after if not x.startswith(".git/")} == tree
    assert staged == full | {
        f"{SEEDS}/{name}/{file}": written
        for name, searched in chosen.items()
        for file, written in searched.staged(linked).items()
    }
    for name, searched in chosen.items():
        told(name, searched, linked, (out, err))
    failed = "".join(
        f" x.org/p.{name}({step})"
        for name, searched in chosen.items()
        for step in searched.failed(linked)
    )
    red = failed or any(searched.crashes() for searched in chosen.values())
    assert status == (1 if red or (one and not chosen) else 0)
    closing = f"audit:go-fuzz: failing target(s):{failed}\n"
    assert (closing in err) is bool(failed)
    if one and not chosen:
        assert err.startswith("audit:go-fuzz: FUZZ_TARGET 'FuzzA' is no fuzz target of")


@given(st.sampled_from([None, "", "FuzzA"]))
def test_a_tree_with_no_module_is_skipped_or_refuses_the_target(
    one: str | None,
) -> None:
    """A target named there is red by its name; else the skip says why."""
    with trees.standing({}) as root:
        status, out, err = Run({}, 30, root, []).ended(root / "stage", one)
    skip = "audit:go-fuzz: no go.mod tracked, skipped\n"
    assert (status, out) == ((1, "") if one else (0, skip))
    why = "audit:go-fuzz: FUZZ_TARGET 'FuzzA' is no fuzz target of this tree (no go.mod"
    assert err.startswith(why) if one else err == ""
