"""fuzz_search_go.py's search, on trees and runs nobody wrote down.

The properties of `test_fuzz_search.py`'s fixed Go rows (#3664), over
drawn modules, trees and searches, with `go` and git answered in this
process:

- Invariance (V): the targets searched are those go lists, module by
  module, narrowed to the one named; one go cannot place in its module
  is named as failed, never searched.
- Invariance (V): a copy is the tracked files as they stand on disk, a
  link as a link; a file that cannot be copied is refused by name.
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

from belt import findings, fuzz_search_go, launcher
from tests.support import git_index
from tests.support.answering import Answer, Call, answering
from tests.support.planted import held, plant
from tests.support.prop_fuzz_finds import COVERS, GO, content, covered, one_at_a_time
from tests.support.prop_log import LINE, LINES, log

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


def packages(module: str, drawn: dict[str, tuple[str, int, list[str], list[bytes], int]]) -> list[Package]:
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
def test_the_targets_are_those_go_lists_and_places(
    drawn: dict[str, tuple[int, dict[str, tuple[str, int, list[str], list[bytes], int]]]],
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

    found: list[tuple[str, str, str, str]] = []
    failed: list[str] = []
    for at, (status, of) in modules.items():
        for package in [] if status else of:
            for name in [] if package.listing else package.names:
                if one and name != one:
                    continue
                directory = Path(package.directory.strip())
                if package.placing or not directory.is_relative_to(Path(ROOT, at)):
                    failed.append(f"{package.path}.{name}(list)")
                    continue
                rel = str(directory.relative_to(ROOT))
                if not where or rel == where:
                    found.append((at, package.path, name, rel))
    named = {"FUZZ_TARGET": one, "FUZZ_PACKAGE": where}
    given_ = {name: value for name, value in named.items() if value is not None}
    with answering(answer, **given_):
        files = ["go.mod" if at == "." else f"{at}/go.mod" for at in modules]
        got, unplaced = fuzz_search_go.targets(files, Path(ROOT))
    assert [(t.module, t.package, t.name, t.rel) for t in got] == found
    assert unplaced == failed


# A tracked path on disk: a file, a link, a directory (a submodule), or gone.
ON_DISK = st.dictionaries(
    st.sampled_from(["a", "d/b", "d/e/c", "two words", "\u00e9"]),
    st.one_of(
        st.binary(max_size=5),
        st.binary(max_size=5),
        st.sampled_from(["a", "nowhere"]),
        st.none(),
    ),
)


@given(ON_DISK, st.sampled_from([None, None, None, "module"]))
def test_a_copy_is_the_tracked_files_as_they_stand(
    files: dict[str, bytes | str | None], submodule: str | None
) -> None:
    """A link stays one, one missing is left out, and a directory is refused."""
    tree = [*files, *([submodule] if submodule else [])]
    with (
        tempfile.TemporaryDirectory() as root,
        tempfile.TemporaryDirectory() as dest,
        contextlib.chdir(root),
        answering(lambda call: git_index.answer(call, tree)),
    ):
        plant(Path(), {name: x for name, x in files.items() if isinstance(x, bytes)})
        plant(Path(), {"untracked": b"never copied"})
        links = {name: to for name, to in files.items() if isinstance(to, str)}
        for name, to in links.items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).symlink_to(to)
        if submodule:
            Path(submodule).mkdir()
            with pytest.raises(findings.RefusedError) as refused:
                fuzz_search_go.copied(Path(dest))
            assert str(refused.value) == f"could not copy {submodule} to search it"
            return
        fuzz_search_go.copied(Path(dest))
        copies = [path for path in Path(dest).rglob("*") if path.is_symlink()]
        there = {str(path.relative_to(dest)): str(path.readlink()) for path in copies}
        assert there == links
        whole = held(Path(dest))
        assert {name: whole[name] for name in whole if name not in links} == {
            name: x for name, x in files.items() if isinstance(x, bytes)
        }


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


# The names of corpus files: a find may be the tracked seed, or proposed.
CORPUS = st.dictionaries(st.sampled_from(["n0", "n1", "n2", "n3", "n4"]), COVERS)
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
SEED = "n0"


@dataclass(frozen=True)
class Searched:
    """One target's search: what it starts from and what it finds."""

    seed: set[int]
    old: dict[str, set[int]]
    finds: dict[str, set[int]]
    plain: Pass
    race: Pass
    measuring: int

    def crashes(self) -> list[str]:
        """Name the inputs the two passes failed on.

        Returns:
            The names, in order.

        """
        return sorted(self.plain.crashes | self.race.crashes)

    def kept(self, linked: int) -> list[tuple[str, set[int]]]:
        """Judge the old inputs and then the finds, as the rule says.

        Returns:
            Each input kept, and the lines it covers.

        """
        if self.measuring:
            return []
        turns = [
            *((name, self.old[name]) for name in sorted(self.old) if name != SEED),
            *(
                (name, self.finds[name])
                for name in sorted(self.finds)
                if name != SEED and name not in self.old
            ),
        ]
        names = one_at_a_time(turns, linked, GO, self.seed)
        return [(name, dict(turns)[name]) for name in names]

    def failed(self) -> list[str]:
        """Name the steps that failed with nothing staged to say so.

        Returns:
            The steps, in the order the run names them.

        """
        passes = {"plain": self.plain, "race": self.race}
        steps = [] if self.crashes() else [s for s in passes if passes[s].status]
        unread = any(b"1.2.3s" in x for p in passes.values() for x in p.printed)
        return [*steps, *(["measure"] if self.measuring or unread else [])]


SEARCHED = st.builds(
    Searched,
    seed=COVERS,
    old=CORPUS | st.just(dict[str, set[int]]()),
    finds=CORPUS,
    plain=PASS,
    race=PASS,
    measuring=STATUS,
)
SEEDS = "p/testdata/fuzz"


@dataclass(frozen=True)
class Run:
    """A tree with one module, and each of its targets' searches."""

    targets: dict[str, Searched]
    linked: int
    root: Path

    def files(self) -> dict[str, bytes]:
        """Name what the repository tracks.

        Returns:
            Each path to its content.

        """
        seeds = {f"{SEEDS}/{t}/{SEED}": s.seed for t, s in self.targets.items()}
        return {"go.mod": b"module x.org\n", "p/x_test.go": b"package p\n"} | {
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
                old = self.targets[Path(directory).name].old
                fields = (
                    f":000000 100644 0 {Path(directory).name}/{name} A"
                    f"\0{directory}{name}\0"
                    for name in sorted(old)
                )
                return Answer(out="".join(fields).encode())
            case ["cat-file", "blob", oid]:
                target, _, name = oid.partition("/")
                return Answer(out=content(self.targets[target].old[name]))
            case _:
                return git_index.answer(call, self.files())

    def fuzz(self, call: Call) -> Answer:
        """Run one pass in the target's copy, never in the repository.

        Returns:
            How it ended.

        """
        name = call.after("-fuzz").strip("^$")
        searched = self.targets[name]
        assert Path.cwd() != self.root
        cache = Path(call.env["GOCACHE"], "fuzz/x.org/p", name)
        finds = {find: content(lines) for find, lines in searched.finds.items()}
        plant(cache, finds)
        ran = searched.race if "-race" in call.argv else searched.plain
        return ran.answer(Path(SEEDS, name))

    def answer(self, call: Call) -> Answer:
        """Answer one command.

        Returns:
            The answer.

        """
        if call.program == "git":
            return self.git(call)
        match call.argv[1:]:
            case ["list", "./..."] | ["list", "-deps", *_]:
                return Answer(out=b"x.org/p\n")
            case ["test", "-list", *_]:
                return Answer(out=log(map(str.encode, self.targets)))
            case ["list", "-f", *_]:
                return Answer(out=f"{self.root}/p\n".encode())
            case ["test", "-count=1", *_]:
                name = call.after("-run").strip("^$")
                corpus = list(Path(SEEDS, name).iterdir())
                assert not [file for file in corpus if file.name in {"c1", "c2"}]
                share = len(covered(corpus)) * 100 / self.linked
                Path(call.after("-coverprofile")).write_text(format(share, GO))
                return Answer(self.targets[name].measuring)
            case ["tool", "cover", *_]:
                figure = Path(call.after("-func")).read_text()
                return Answer(out=f"total:\t(statements)\t{figure}%\n".encode())
            case _:
                return self.fuzz(call)


@given(
    st.dictionaries(st.sampled_from(["FuzzA", "FuzzB"]), SEARCHED, max_size=2),
    st.sampled_from([30, 7000]),
    st.sampled_from([None, None, None, "FuzzA"]),
    st.sampled_from([True, True, True, False]),
)
def test_a_search_stages_what_the_rule_keeps_and_what_crashed(
    targets: dict[str, Searched],
    linked: int,
    one: str | None,
    module: bool,  # noqa: FBT001
) -> None:
    """And nothing else; the repository is untouched, and each failure named."""
    chosen = {name: targets[name] for name in targets if module and one in {None, name}}
    with tempfile.TemporaryDirectory() as scratch:
        root, stage = Path(scratch).resolve() / "tree", Path(scratch) / "stage"
        root.mkdir()
        run = Run(targets, linked, root)
        plant(root, run.files())

        def answer(call: Call) -> Answer:
            return run.answer(call) if module else git_index.answer(call, [])

        env = {
            "MISE_TASK_NAME": "audit:go-fuzz",
            "ORG_FINDINGS": "",
            "FUZZ_SECONDS": "8",
            "ORG_FUZZ_CANDIDATES": str(stage),
        } | ({} if one is None else {"FUZZ_TARGET": one})
        with contextlib.chdir(root), answering(answer, **env) as tools:
            status = launcher.ended(lambda: fuzz_search_go.main([]))
        staged = held(stage)
        after = held(root)
    assert after == run.files()
    wanted: dict[str, bytes] = {}
    failed: list[str] = []
    for name, searched in chosen.items():
        kept = searched.kept(linked)
        wanted |= {f"{SEEDS}/{name}/{n}": content(lines) for n, lines in kept}
        crashes = [f"{SEEDS}/{name}/crash-{n}" for n in searched.crashes()]
        wanted |= dict.fromkeys(crashes, b"boom")
        failed += [f"x.org/p.{name}({step})" for step in searched.failed()]
        assert all(f"audit:go-fuzz: {path}: {name} in" in tools.err for path in crashes)
        told = f"{len(kept)} input(s) kept, {len(crashes)} crash(es);"
        summary = f"- `{name}` in x.org/p (fuzz-p-{name[-1].lower()}): corpus "
        measured = "measure" not in searched.failed()
        lines = [x for x in tools.out.split("\n") if x.startswith(summary)]
        assert [told in line for line in lines] == [True] * measured
    assert staged == wanted
    if not chosen:
        assert status == (1 if one else 0)
        assert tools.out == ("" if one else tools.out)
        assert "is no fuzz target of this tree" in tools.err or not one
        return
    crashed = any(searched.crashes() for searched in chosen.values())
    assert status == (1 if failed or crashed else 0)
    closing = "audit:go-fuzz: failing target(s):" + "".join(f" {x}" for x in failed)
    assert (f"{closing}\n" in tools.err) is bool(failed)
