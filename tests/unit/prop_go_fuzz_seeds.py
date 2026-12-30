"""go_fuzz_seeds.py's reading of go's listing, on modules nobody wrote down.

The properties of `test_go_fuzz_seeds.py`'s fixed rows (#3664), over drawn
listings, with whatever a test binary printed among go's own lines:

- Invariance (V): the packages run are those whose `ok` line follows a
  target's name, once each, in the listing's order.
- Refusal (R): each module's listing or replay that fails, and targets
  no package owns, end the lint by that module's name, the listing
  printed where it is the reason; else the targets of every module are
  counted.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from dataclasses import dataclass

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, go_fuzz_seeds, launcher
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.prop_log import LINE, log, text
from tests.support.workflow_command import printed

TASK = {"MISE_TASK_NAME": "lint:go-fuzz-seeds", "ORG_FINDINGS": ""}
IMPORT = st.from_regex(r"x\.org/[a-z]{1,3}(/[a-z]{1,3})?", fullmatch=True)
TARGET = st.from_regex(r"Fuzz[A-Z0-9_][A-Za-z0-9_]{0,4}|Fuzz", fullmatch=True)


@dataclass(frozen=True)
class Listed:
    """One package of a module's listing: the lines printed before its own."""

    path: str
    targets: list[str]
    # What the package's own code printed as its test binary was asked.
    noise: list[bytes]
    # go's line that closes it: `ok`, or one that owns no target.
    ending: str

    def lines(self) -> list[bytes]:
        """Write the package's lines.

        Returns:
            The lines, as `go test -list` prints them.

        """
        ends = {
            "ok": f"ok  \t{self.path}\t0.601s",
            "none": f"?   \t{self.path}\t[no test files]",
            "fail": f"FAIL\t{self.path} [setup failed]",
        }
        return [
            *(target.encode() for target in self.targets),
            *self.noise,
            ends[self.ending].encode(),
        ]


NOISE = st.lists(LINE.map(b"> ".__add__), max_size=2)
PACKAGE = st.builds(
    Listed,
    path=IMPORT,
    targets=st.lists(TARGET, max_size=3, unique=True),
    noise=NOISE,
    ending=st.sampled_from(["ok", "ok", "ok", "none", "fail"]),
)
PACKAGES = st.lists(PACKAGE, max_size=4, unique_by=lambda package: package.path)


def owning(packages: list[Listed]) -> list[str]:
    """Name the packages whose `ok` line ends a run of target names.

    Returns:
        The packages, in order.

    """
    waiting = False
    owned: list[str] = []
    for package in packages:
        waiting = waiting or bool(package.targets)
        if waiting and package.ending == "ok":
            owned.append(package.path)
            waiting = False
    return owned


@given(PACKAGES)
def test_the_packages_run_are_those_that_own_a_target(packages: list[Listed]) -> None:
    """An `ok` line with no name before it owns nothing, whatever is between."""
    printed = text(log(line for package in packages for line in package.lines()))
    assert go_fuzz_seeds.owners(printed) == owning(packages)


def undecodable(printed: bytes) -> int | None:
    """Find the first byte that is no UTF-8.

    Returns:
        Where it is; None where every byte is.

    """
    try:
        printed.decode()
    except UnicodeDecodeError as err:
        return err.start
    return None


@dataclass(frozen=True)
class Module:
    """One module: what go lists in it, and how its two commands end."""

    packages: list[Listed]
    listing: int
    replay: int

    def answer(self, call: Call) -> Answer:
        """Answer one go command run in the module.

        Returns:
            The answer.

        """
        match call.argv[1:]:
            case ["test", "-list", "^Fuzz", "./..."]:
                lines = [line for package in self.packages for line in package.lines()]
                return Answer(status=self.listing, out=log(lines))
            case ["test", "-race", "-run", "^Fuzz", *packages]:
                assert packages == owning(self.packages)
                return Answer(status=self.replay)
            case _:
                pytest.fail(f"go is asked something else: {call.argv}")

    def count(self) -> int:
        """Count the module's targets.

        Returns:
            How many it lists.

        """
        return sum(len(package.targets) for package in self.packages)

    def refusal(self, directory: str) -> str | None:
        """Say what the lint prints of the module.

        Returns:
            Its words on stderr, or None where the module is clean.

        """
        said = log(x for package in self.packages for x in package.lines())
        listing = printed(decoded.shown_text(said))
        owned = owning(self.packages)
        if not self.listing and (at := undecodable(said)) is not None:
            return f"lint:go-fuzz-seeds: not UTF-8: byte {at} cannot be decoded\n"
        if self.listing:
            why = f"go test -list failed in {directory} — the fuzz targets cannot be"
            return f"{listing}lint:go-fuzz-seeds: {why} enumerated\n"
        if not self.count():
            return None
        if not owned:
            why = f"{self.count()} target(s) listed in {directory} but no package line"
            return f"{listing}lint:go-fuzz-seeds: {why} owns them\n"
        if self.replay:
            why = f"a seed corpus failed in {directory} — packages run:"
            return f"lint:go-fuzz-seeds: {why} {' '.join(owned)}\n"
        return None


STATUS = st.sampled_from([0, 0, 0, 1, 2])
MODULES = st.dictionaries(
    st.sampled_from([".", "a", "a/b", "tools"]),
    st.builds(Module, packages=PACKAGES, listing=STATUS, replay=STATUS),
    max_size=3,
)


@given(MODULES)
@example({
    ".": Module([Listed("x.org/a", ["FuzzA"], [b"\xff"], "ok")], listing=0, replay=0)
})
@example({".": Module([Listed("x.org/a", [], [b"> ##["], "ok")], listing=1, replay=0)})
def test_the_first_module_that_is_red_ends_the_lint(modules: dict[str, Module]) -> None:
    """Skipped, counted, or refused by the module's name, whatever was printed."""
    tree = {"go.mod" if at == "." else f"{at}/go.mod": at for at in modules}

    def answer(call: Call) -> Answer:
        assert call.cwd is not None
        return modules[call.cwd].answer(call)

    with (
        trees.standing(dict.fromkeys(tree, "module x.org\n")),
        answering(answer, real=["git"], **TASK) as tools,
    ):
        status = launcher.ended(lambda: go_fuzz_seeds.main([]))
    in_order = [tree[path] for path in sorted(tree)]
    red = [words for at in in_order if (words := modules[at].refusal(at))]
    total = sum(module.count() for module in modules.values())
    if not modules:
        said = "lint:go-fuzz-seeds: no go.mod tracked, skipped\n"
    elif total:
        said = f"lint:go-fuzz-seeds: {total} target(s) built, seed corpora clean\n"
    else:
        said = "lint:go-fuzz-seeds: no Go fuzz targets, skipped\n"
    wanted = (1, "", red[0]) if red else (0, said, "")
    assert (status, tools.out, tools.err) == wanted
