"""rust_lint.py's readers and its runs, on workspaces nobody wrote down.

The properties of `test_rust_lint.py`'s fixed rows (#3658):

- Round trip (T): `clippy_pass` keeps and prints every line a pass said,
  whatever its bytes, with its status.
- Invariance (V): `local_config` names every tracked config of clippy's
  or rustfmt's, less the canon's own two in the canon; `rustfmt_skips`
  names exactly the sources that skip formatting whole, or in part with
  no reason written.
- Invariance (V): `format_check` is red for a status, for a warning, and
  for both, each said.
- Invariance (V): `unheld_names` reads each of rustc's reports of a lint
  name out of what is around it, coloured or not, once for each place the
  name is written, and `written_in` names that place.
- Invariance (V): every check that reads text says its finding whatever
  another found.
- Invariance (V): each command visits every workspace and ends 0 exactly
  when every step it ran did; no step runs after the one it needs failed,
  each crate is built apart from the ones it cannot be built with, and
  `fix` formats every workspace last.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, pinned, rust_lint, rust_task
from tests.support import prop_cargo_metadata, trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

TASK = "lint:rust"
STATUS = st.sampled_from([0, 0, 0, 1, 101])


@given(st.binary(max_size=60), st.integers(0, 255))
@example(b"a\xff\r\nb", 101)
def test_a_pass_is_kept_as_it_is_said(said: bytes, status: int) -> None:
    """Every line, a byte that is not UTF-8 as its escape."""
    with answering(lambda _: Answer(status, said)) as tools:
        code, kept = rust_lint.clippy_pass(["cargo", "clippy"], {"A": "b"})
    shown = said.decode(errors="backslashreplace")
    assert (code, "".join(kept)) == (status, shown)
    assert [line.count("\n") for line in kept[:-1]] == [1] * len(kept[:-1])
    assert tools.out == "".join(f"{line.removesuffix('\n')}\n" for line in kept)
    assert [call.env for call in tools.calls] == [{"A": "b"}]


DELIVERED = ("mise/clippy.toml", "mise/rustfmt.toml")
OWN = (
    ".clippy.toml",
    ".rustfmt.toml",
    "a/.clippy.toml",
    "a/.rustfmt.toml",
    "a/clippy.toml",
    "a/rustfmt.toml",
    "clippy.toml",
    "rustfmt.toml",
)
NEAR = ("a/xclippy.toml", "clippy.toml.md", "mise/taplo.toml")


@given(canon=st.booleans(), names=st.sets(st.sampled_from([*DELIVERED, *OWN, *NEAR])))
@example(canon=True, names={*DELIVERED, *OWN, *NEAR})
@example(canon=False, names={*DELIVERED})
def test_only_the_canon_holds_its_two_configs(*, canon: bool, names: set[str]) -> None:
    """Every other config of either tool's names is the repository's own."""
    identity = ["security/identity.toml"] if canon else []
    with trees.standing(dict.fromkeys([*names, *identity], "")):
        found = rust_lint.local_config()
    refused = {*OWN} if canon else {*OWN, *DELIVERED}
    assert found == sorted(names & refused)


WHOLE = (b"#![rustfmt::skip]", b" \t#![rustfmt::skip::macros(a)]")
NARROW = (b"#[rustfmt::skip]", b"  #[rustfmt::skip]\r")
REASON = b"// rustfmt-skip: a table"
UNSKIPPED = (
    b"// #[rustfmt::skip]",
    b"// \x0c\r#![rustfmt::skip]",
    b"fn a() {}",
    b"\xff",
    b"",
)
SOURCE = st.lists(st.sampled_from([*WHOLE, *NARROW, REASON, *UNSKIPPED]), max_size=5)


@given(st.lists(SOURCE, max_size=4))
@example([[NARROW[0]], [REASON, NARROW[0]], [WHOLE[0], REASON]])
def test_exactly_the_sources_that_skip(drawn: list[list[bytes]]) -> None:
    """A whole file's skip has no reason that excuses it."""
    names = [f"{at}.rs" for at in range(len(drawn))]
    files: dict[str, bytes] = {}
    expected: list[str] = []
    for name, lines in zip(names, drawn, strict=True):
        files[name] = b"\n".join(lines)
        if any(line in WHOLE for line in lines):
            expected.append(f"{name}(whole-file)")
        elif any(line in NARROW for line in lines) and REASON not in lines:
            expected.append(f"{name}(no marker)")
    with trees.standing(files):
        assert rust_lint.rustfmt_skips(names) == expected


@given(
    st.lists(st.sampled_from([b"Warning: a", b"a Warning", b"Diff in \xff", b""])),
    STATUS,
)
@example([b"Diff in \xff", b"Warning: a"], 1)
def test_a_warning_and_a_red_format_are_each_said(
    lines: list[bytes], status: int
) -> None:
    """Its output is shown, whatever its bytes, only where it is red."""
    said = b"\n".join(lines)
    warned = b"Warning: a" in lines
    with answering(lambda _: Answer(status, said)):
        ran = ended(TASK, lambda: rust_lint.format_check("a/Cargo.toml"))
    assert ran.status == int(warned or status != 0)
    assert ("rustfmt warned" in ran.err) == warned
    assert ("formatting differs" in ran.err) == (status != 0)
    shown = said.decode(errors="backslashreplace")
    clean = f"{TASK}: a/Cargo.toml: formatting clean\n"
    assert ran.out == ("" if ran.status else clean)
    assert ran.err.startswith(shown if ran.status else "")


LINT = st.sampled_from(["clippy::no_such_lint", "old_name"])
PLACES = {
    "  = note: requested on the command line with `-A {0}`\n": (
        "the org's ladder, belt/clippy_ladder.py"
    ),
    "  = note: requested on the command line with `-W {0}`\n": (
        "a [lints] or [workspace.lints] table of this repository's"
    ),
    " --> src/lib.rs:3:9\n  |\n3 | #[expect({0})]\n": (
        "the attribute at src/lib.rs:3:9"
    ),
}
SAID = {
    "E0602": ("[E0602]: ", "unknown lint: `{0}`"),
    "renamed": (": ", "lint `{0}` has been renamed to `b`"),
    "removed": (": ", "lint `{0}` has been removed: why"),
}
REPORT = st.tuples(
    st.sampled_from(["warning", "error"]),
    st.sampled_from(sorted(SAID)),
    LINT,
    st.sampled_from(sorted(PLACES)),
)
NOISE = st.sampled_from([
    "warning: unused variable: `a`\n --> src/lib.rs:1:1\n\n",
    "error: could not compile `a`\n\n",
    "    Checking a v0.1.0\n",
    "warning: \f\x85\u2028\rerror: x\n\n",
])


@given(drawn=st.lists(st.one_of(REPORT, NOISE), max_size=6), coloured=st.booleans())
@example(drawn=[("error", "E0602", "old_name", min(PLACES))], coloured=True)
def test_each_name_once_for_each_place(
    *, drawn: list[tuple[str, str, str, str] | str], coloured: bool
) -> None:
    """In the order rustc said them, its own words kept."""
    output: list[str] = []
    expected: list[tuple[str, str]] = []
    for each in drawn:
        if isinstance(each, str):
            output += decoded.ended_lines(each)
            continue
        level, kind, lint, place = each
        if coloured:
            level = f"\x1b[1m\x1b[33m{level}\x1b[0m"
        lead, words = SAID[kind]
        said = words.format(lint)
        report = place.format(lint)
        assert rust_lint.written_in(report) == PLACES[place]
        output += decoded.ended_lines(f"{level}{lead}{said}\n{report}\n")
        if (said, PLACES[place]) not in expected:
            expected.append((said, PLACES[place]))
    assert rust_lint.unheld_names(output) == expected


TEXTS = (*WHOLE, *NARROW, *UNSKIPPED, b"#![allow(x)]")


@given(
    st.lists(st.sampled_from(["clippy-x", "rustfmt-x", "cargo-x"]), unique=True),
    st.none() | st.lists(st.sampled_from(["minimal", "default", ""]), max_size=3),
    st.sets(st.sampled_from(OWN)),
    st.sampled_from(TEXTS),
)
@example([], [""], {"clippy.toml"}, WHOLE[0])
@example(["rustfmt-x"], None, set(), b"fn a() {}")
def test_every_text_check_says_its_own_finding(
    installed: list[str], profiles: list[str] | None, configs: set[str], source: bytes
) -> None:
    """None is hidden by another."""
    pins = ", ".join(
        f'{{ version = "1.{at}.0"{f', profile = "{name}"' if name else ""} }}'
        for at, name in enumerate(profiles or [])
    )
    files = {"a.rs": source, "Cargo.toml": b"[package]\n"}
    files |= dict.fromkeys(configs, b"")
    if profiles is not None:
        files["mise.toml"] = f"[tools]\nrust = [{pins}]\n".encode()
    with trees.standing(files):
        ran = ended(
            TASK, lambda: rust_lint.checks_before_clippy(installed, ["Cargo.toml"])
        )
    assert ran.err.count("names no profile") == (profiles or []).count("")
    red = {
        "names no profile": "" in (profiles or []),
        "repo-local Rust tool configuration": bool(configs),
        "rustfmt component missing": "rustfmt-x" not in installed,
        "without a written decision": source in {*WHOLE, *NARROW},
        "allow_attributes cannot see": source == b"#![allow(x)]",
        "a.rs: not UTF-8": source == b"\xff",
    }
    assert {said: said in ran.err for said in red} == red
    assert ran.status == int(any(red.values()))


# Each workspace of a tree, by its root manifest.
Workspaces = dict[str, prop_cargo_metadata.Workspace]
WORKSPACES = st.dictionaries(
    st.sampled_from(["Cargo.toml", "b/Cargo.toml"]), prop_cargo_metadata.WORKSPACES
)
EMPTY = prop_cargo_metadata.Workspace((), {}, ())


def member(
    name: str, *features: str, harness: bool = False
) -> prop_cargo_metadata.Package:
    """Write one member: a pgrx extension where it has features, else plain.

    Returns:
        The package.

    """
    return prop_cargo_metadata.Package(
        name=name,
        version="1.0.0",
        member=True,
        directory=name,
        rust_version=None,
        publish=None,
        features=features,
        default=None,
        pgrx=bool(features),
        harness=harness,
        license=None,
        license_file=None,
        targets=(),
    )


# A workspace with a crate of each kind a command builds in its own way.
KINDS = (member("a"), member("a-fuzz", harness=True), member("ext", "pg17", "pg18"))
EACH = prop_cargo_metadata.Workspace(KINDS, {each.id: () for each in KINDS}, ())
BOTH = ["clippy-x", "rustfmt-x"]
# What a pass says: nothing, a feature no crate has, a name no toolchain holds.
FEATURE = "error: the package 'a' does not contain this feature: x\n"
UNKNOWN = "error[E0602]: unknown lint: `x`\n --> src/lib.rs:1:1\n\n"
COMPONENTS = st.sampled_from([
    ["clippy-x", "rustfmt-x"],
    ["rustfmt-x"],
    ["clippy-x"],
    [],
])


class Cargo:
    """A cargo whose steps each end with the next status drawn."""

    def __init__(
        self, crates: Workspaces, statuses: list[int], said: str, installed: list[str]
    ) -> None:
        """Take what it answers with; a step past the last status ends 0."""
        self.crates = crates
        self.statuses = iter(statuses)
        self.said = said
        self.installed = installed
        # Each step: its workspace, what it is, and its status.
        self.steps: list[tuple[str, str, int]] = []

    def step(self, root: str, what: str) -> int:
        """Record one step.

        Returns:
            Its status.

        """
        self.steps.append((root, what, next(self.statuses, 0)))
        return self.steps[-1][2]

    def answer(self, call: Call) -> Answer:
        """Answer for rustup, and for cargo.

        Returns:
            The step's status, and what the command prints.

        """
        if call.program == "rustup":
            return Answer(out="".join(f"{x}\n" for x in self.installed).encode())
        root, what = call.after("--manifest-path"), call.argv[1]
        if what == "locate-project":
            return Answer(out=f"{Path.cwd()}/{root}\n".encode())
        status = self.step(root, what)
        if what == "metadata":
            return Answer(status, json.dumps(self.crates[root].document()).encode())
        return Answer(status, self.said.encode() if what == "clippy" else b"")

    def registered(self, _majors: Sequence[int]) -> tuple[int, dict[str, str]]:
        """Stand in for the provisioning of Postgres, belt/pgrx_env.py's.

        Returns:
            The step's status, and no variable.

        """
        return self.step("", "register"), {}


def at_major(_major: str | None, argv: Sequence[str], _env: Mapping[str, str]) -> int:
    """Stand in for the environment of one Postgres, belt/pgrx_env.py's.

    Returns:
        The compile's status.

    """
    return rust_task.run(argv)


def fuzzing(call: Call) -> bool:
    """Say whether a command is built as cargo-fuzz builds.

    Returns:
        True where either variable cargo reads rustc's flags from says so.

    """
    names = ("RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS")
    return any("fuzzing" in call.env.get(name, "") for name in names)


@given(
    st.sampled_from(["lint", "clippy"]),
    WORKSPACES,
    st.lists(STATUS, max_size=12),
    st.sampled_from(["", FEATURE, UNKNOWN]),
    COMPONENTS,
)
@example("lint", {}, [], "", ["clippy-x", "rustfmt-x"])
@example("lint", {"Cargo.toml": EMPTY}, [], "", ["clippy-x", "rustfmt-x"])
@example("lint", {"Cargo.toml": EACH}, [], "", BOTH)
@example("lint", {"Cargo.toml": EACH}, [], FEATURE, BOTH)
@example(
    "lint", {"Cargo.toml": EACH, "b/Cargo.toml": EACH}, [0, 0, 0, 101], UNKNOWN, BOTH
)
def test_the_lint_is_red_exactly_where_a_step_is(
    mode: str, crates: Workspaces, statuses: list[int], said: str, installed: list[str]
) -> None:
    """Every workspace is visited, and every plain crate of one that reads."""
    cargo = Cargo(crates, statuses, said, installed)
    with (
        trees.standing(dict.fromkeys(crates, "[package]\n")),
        answering(cargo.answer, real=["git"], CLIPPY_FEATURES="") as tools,
    ):
        ran = ended(TASK, lambda: rust_lint.main([mode]))
    if not crates:
        assert ran == (0, f"{TASK}: no Cargo.toml tracked, skipped\n", "")
        return
    expected: list[tuple[str, str]] = []
    built: list[tuple[str, bool]] = []
    formats = mode == "lint" and "rustfmt-x" in installed
    red = "clippy-x" not in installed or (mode == "lint" and not formats)
    left = iter([status for *_, status in cargo.steps])
    for root in sorted(crates):
        members = crates[root].members
        expected.append((root, "fetch"))
        fetched = next(left)
        if formats:
            expected.append((root, "fmt"))
            next(left)
        if fetched or "clippy-x" not in installed:
            continue
        expected.append((root, "metadata"))
        if next(left):
            continue
        plain = [(crate.spec, crate.harness) for crate in members if not crate.majors]
        built += plain
        red |= not members or bool(plain and said)
        for _ in plain:
            expected.append((root, "clippy"))
            next(left)
    assert [(root, what) for root, what, _ in cargo.steps] == expected
    passes = [call for call in tools.calls if "clippy" in call.argv]
    assert [(call.after("-p"), fuzzing(call)) for call in passes] == built
    red |= any(status for *_, status in cargo.steps)
    assert (ran.status != 0) == red
    # The checks that read text red the task apart from cargo's legs.
    legs = red and (mode == "clippy" or "rustfmt-x" in installed)
    assert not (legs and "clean at" in ran.out)
    assert red or "clean at" in ran.out
    assert ("clippy component missing" in ran.err) == ("clippy-x" not in installed)


@given(WORKSPACES, st.lists(STATUS, max_size=12), COMPONENTS)
@example({"Cargo.toml": EMPTY}, [], ["clippy-x", "rustfmt-x"])
@example({"Cargo.toml": EACH}, [], BOTH)
@example({"Cargo.toml": EACH}, [0, 0, 0, 0, 1], BOTH)
@example({"Cargo.toml": EACH}, [0, 0, 0, 0, 0, 1], BOTH)
@example({"Cargo.toml": EACH}, [0, 0, 0, 1], BOTH)
@example({"Cargo.toml": EACH}, [0, 1], BOTH)
@example({"Cargo.toml": EACH}, [1, 1], BOTH)
def test_the_fixer_formats_last_and_stops_at_a_step_it_needs(
    crates: Workspaces, statuses: list[int], installed: list[str]
) -> None:
    """A crate the workspace pass cannot build is fixed in its own."""
    cargo = Cargo(crates, statuses, "", installed)
    with (
        trees.standing(dict.fromkeys(crates, "[package]\n")),
        answering(cargo.answer, real=["git"], CLIPPY_FEATURES="") as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(rust_lint, "register", cargo.registered)
        patched.setattr(rust_lint, "at_major", at_major)
        ran = ended("fix:rust", lambda: rust_lint.main(["fix"]))
    if not crates:
        assert ran == (0, "fix:rust: no Cargo.toml tracked, skipped\n", "")
        return
    if len(installed) < 2:
        missing = "clippy" if "clippy-x" not in installed else "rustfmt"
        assert (ran.status, cargo.steps) == (1, [])
        assert f"fix:rust: {missing} component missing" in ran.err
        return
    steps = iter(cargo.steps)
    for root in sorted(crates):
        members = crates[root].members
        harnesses = [crate for crate in members if crate.harness]
        extensions = [crate for crate in members if crate.majors]
        passes = [
            (root, "fetch"),
            (root, "metadata"),
            (root, "clippy"),
            *[(root, "clippy")] * len(harnesses),
            *[("", "register")] * bool(extensions),
            *[(root, "clippy")] * len(extensions),
        ]
        for expected in passes:
            at, step, status = next(steps)
            assert (at, step) == expected
            if status:
                break
        assert next(steps)[:2] == (root, "fmt")
    assert list(steps) == []
    red = any(status for *_, status in cargo.steps)
    assert (ran.status != 0) == red
    assert ("applied what is machine-applicable" in ran.out) == (not red)
    for call in tools.calls:
        if "--workspace" in call.argv and "clippy" in call.argv:
            members = crates[call.after("--manifest-path")].members
            apart = [crate.name for crate in members if crate.majors]
            apart += [crate.name for crate in members if crate.harness]
            words = zip(call.argv, call.argv[1:], strict=False)
            named = [name for flag, name in words if flag == "--exclude"]
            assert (sorted(named), fuzzing(call)) == (sorted(apart), False)


@given(st.sampled_from(["lint", "clippy", "fix"]), COMPONENTS)
def test_no_cargo_runs_no_step(mode: str, installed: list[str]) -> None:
    """In a repository that pins none, each says so and is red."""
    cargo = Cargo({"Cargo.toml": EACH}, [], "", installed)

    def toolchain(name: str) -> str:
        if name == "cargo":
            raise findings.RefusedError("mise names no cargo")
        return name

    with (
        trees.standing({"Cargo.toml": "[package]\n"}),
        answering(cargo.answer, real=["git"]),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(pinned, "toolchain", toolchain)
        ran = ended(TASK, lambda: rust_lint.main([mode]))
    assert (ran.status, cargo.steps) == (1, [])
    assert "mise names no cargo" in ran.err
