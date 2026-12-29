"""Table tests for the lint of a repository's fast-check properties (#1549).

`belt typescript-properties-lint` reads source and runs nothing. Its
judgment (`lint_findings`) is called over planted files, and its readers
over text; the command itself is called in process in a planted git
tree, as its task file starts it, and ended as the launcher does.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import launcher
from belt import typescript_properties_lint as tl
from belt.skipped import Skip

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

LOCK = "packages:\n\n  fast-check@4.9.0:\n    x\n"
LOCK_VITEST = "packages:\n\n  vitest@4.1.12:\n    x\n"

PROPERTY = """\
import { fc, test } from "@fast-check/vitest";

test.prop([fc.integer()])("doubles are even", (n) => (2 * n) % 2 === 0);
"""


@dataclass(frozen=True)
class Ran:
    """A finished lint: exit status and output."""

    returncode: int
    stdout: str
    stderr: str


class Lint(Protocol):
    """Run the command in a planted tree, in this process."""

    def __call__(self, files: dict[str, str], *, lock: str = LOCK) -> Ran:
        """Plant the files beside the lockfile and lint them.

        Returns:
            The finished lint.

        """
        ...


@pytest.fixture
def lint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> Lint:
    """Give a row the command, run in a tree it plants, by no task's name.

    Returns:
        The lint.

    """

    def linted(files: dict[str, str], *, lock: str = LOCK) -> Ran:
        for name, text in {"pnpm-lock.yaml": lock, **files}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("MISE_TASK_NAME", raising=False)
        monkeypatch.setenv("ORG_FINDINGS", "")
        status = launcher.ended(lambda: tl.main([]))
        return Ran(status, *capfd.readouterr())

    return linted


def test_no_fast_check_skips_clean_by_name(lint: Lint) -> None:
    """A vitest lockfile without fast-check: the lint skips."""
    done = lint({"a.prop.test.ts": PROPERTY}, lock=LOCK_VITEST)
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "lint:typescript-properties: no fast-check in a tracked lockfile, skipped\n"
    )


def test_the_sources_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): no fast-check, no source, then the sources."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "a.js").write_text("")
    track(tmp_path)
    assert tl.sources() == Skip("no fast-check in a tracked lockfile")
    (tmp_path / "pnpm-lock.yaml").write_text(LOCK)
    track(tmp_path)
    assert tl.sources() == Skip("no TypeScript or JavaScript tracked")
    (tmp_path / "a.js").write_text("")
    track(tmp_path)
    assert tl.sources() == ["a.js"]


class Judge(Protocol):
    """Judge planted files with the lint's own judgment, in this process."""

    def __call__(self, files: dict[str, str]) -> tuple[int, str]:
        """Write the files and judge them all.

        Returns:
            1 with a finding, else 0, and the findings, a line each.

        """
        ...


@pytest.fixture
def judge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Judge:
    """Give a row the lint's judgment over files it plants, by relative name.

    Returns:
        The judge.

    """
    monkeypatch.chdir(tmp_path)

    def judged(files: dict[str, str]) -> tuple[int, str]:
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        found = tl.lint_findings(list(files))
        return (1 if found else 0), "".join(f"{line}\n" for line in found)

    return judged


# The judgment itself, in process: imports outside a property file, and
# restated seeds and times, by name.
def test_an_import_outside_a_property_file_is_red_by_name(judge: Judge) -> None:
    """Every import form, in an ordinary test and a .js file."""
    status, out = judge({
        "a.prop.test.ts": PROPERTY,
        "src/plain.test.ts": PROPERTY,
        "src/more.ts": (
            'import fc from "fast-check";\n'
            'const m = await import("fast-check/lib/x");\n'
            'const r = require("@fast-check/jest");\n'
            'import "@fast-check/worker";\n'
        ),
        "src/helper.prop.test.js": 'export * from "fast-check";\n',
    })
    assert status == 1
    suffix = " but is not a *.prop.test.{ts,tsx,mts,cts} file\n"
    for site, package in (
        ("src/helper.prop.test.js:1", "fast-check"),
        ("src/more.ts:1", "fast-check"),
        ("src/more.ts:2", "fast-check"),
        ("src/more.ts:3", "@fast-check/jest"),
        ("src/more.ts:4", "@fast-check/worker"),
        ("src/plain.test.ts:1", "@fast-check/vitest"),
    ):
        assert f"{site}: imports {package}{suffix}" in out
    assert "a.prop.test.ts" not in out


@pytest.mark.parametrize(
    ("site", "what"),
    [
        ("g.prop.test.cts:4", "configureGlobal()"),
        ("h.prop.test.mts:4", "seed"),
        ("n.prop.test.tsx:4", "numRuns"),
        ("s.prop.test.ts:4", "seed"),
    ],
)
def test_a_property_restating_the_seed_is_red_by_name(
    site: str, what: str, judge: Judge
) -> None:
    """seed, shorthand seed, numRuns, configureGlobal: each named."""
    status, out = judge({
        "s.prop.test.ts": PROPERTY + "fc.assert(p, { seed: 4 });\n",
        "h.prop.test.mts": PROPERTY + "fc.assert(p, { seed });\n",
        "n.prop.test.tsx": PROPERTY
        + 'test.prop([fc.nat()], { numRuns: 5 })("x", () => true);\n',
        "g.prop.test.cts": PROPERTY + "fc.configureGlobal({});\n",
    })
    assert status == 1
    tail = "; the belt's seed, run count and time bound own every property\n"
    assert f"{site}: restates {what}{tail}" in out


def test_a_property_setting_its_own_time_is_red_by_name(judge: Judge) -> None:
    """Each of the six forms #2144 names, by name, file and line."""
    status, out = judge({
        "a.prop.test.ts": PROPERTY
        + 'test.prop([fc.nat()])("x", (n) => n >= 0, 20_000);\n',
        "b.prop.test.ts": PROPERTY
        + 'it("x", { timeout: 9000 }, () => {});\n'
        + 'test("y", () => {\n  return;\n}, { timeout });\n',
        "c.prop.test.ts": PROPERTY + "vi.setConfig({ testTimeout: 1 });\n",
        "d.prop.test.ts": PROPERTY + "fc.assert(p, { timeout: 100 });\n",
        "e.prop.test.ts": PROPERTY
        + 'test.prop([fc.nat()], { interruptAfterTimeLimit: 5 })("x", f);\n',
        "f.prop.test.ts": PROPERTY + "fc.assert(p, { skipAllAfterTimeLimit: 5 });\n",
    })
    assert status == 1
    tail = "; the belt's seed, run count and time bound own every property\n"
    for site, what in (
        ("a.prop.test.ts:4", "a per-test timeout (test()'s third argument)"),
        ("b.prop.test.ts:4", "vitest's timeout option"),
        ("b.prop.test.ts:7", "vitest's timeout option"),
        ("c.prop.test.ts:4", "vi.setConfig()"),
        ("d.prop.test.ts:4", "fast-check's timeout"),
        ("e.prop.test.ts:4", "interruptAfterTimeLimit"),
        ("f.prop.test.ts:4", "skipAllAfterTimeLimit"),
    ):
        assert f"{site}: restates {what}{tail}" in out
    assert out.count(": restates ") == 7, out


@pytest.mark.parametrize(
    ("line", "what"),
    [
        (
            "fc.assert(p, { plugins: [fc.interruptAfterTimeLimit(200)] });",
            "interruptAfterTimeLimit()",
        ),
        ("fc.installGlobalPlugin(mine);", "installGlobalPlugin()"),
        ("fc.assert(p, { plugins: [fc.timeout(200)] });", "fc.timeout()"),
        ("fc.assert(p, { noGlobalPlugins: true });", "noGlobalPlugins"),
        ("fc.assert(p, { noDefaultPlugins: true });", "noDefaultPlugins"),
    ],
)
def test_fast_check_5_s_spellings_are_red_by_line(
    line: str, what: str, judge: Judge
) -> None:
    """A limit or a plugin switch, as 5 writes it: named once, at its line (#3057)."""
    assert judge({"a.prop.test.ts": f"{PROPERTY}{line}\n"}) == (
        1,
        (
            f"a.prop.test.ts:4: restates {what}; the belt's seed, run count and"
            " time bound own every property\n"
        ),
    )


def test_a_quote_in_a_regex_hides_no_bound(judge: Judge) -> None:
    """A regex literal's quote masks nothing: each bound still red."""
    status, out = judge({
        "a.prop.test.ts": 'import fc from "fast-check";\n'
        "const q = /'/; fc.assert(p, { seed: 1, timeout: 9 });\n"
        'const r = /"/; fc.assert(p, { numRuns: 5 });\n',
    })
    assert status == 1
    tail = "; the belt's seed, run count and time bound own every property\n"
    for site, what in (
        ("a.prop.test.ts:2", "seed"),
        ("a.prop.test.ts:2", "fast-check's timeout"),
        ("a.prop.test.ts:3", "numRuns"),
    ):
        assert f"{site}: restates {what}{tail}" in out
    assert out.count(": restates ") == 3, out


@pytest.mark.parametrize(
    ("site", "what"),
    [
        ("a.prop.test.ts:4", "fast-check's timeout"),
        ("a.prop.test.ts:5", "vi.setConfig()"),
    ],
)
def test_a_bound_named_in_text_is_red(site: str, what: str, judge: Judge) -> None:
    """A comment or string naming a bound reds: loud, never silent."""
    status, out = judge({
        "a.prop.test.ts": PROPERTY
        + "// fc.assert(p, { timeout: 1 })\n"
        + 'const note = "vi.setConfig({})";\n',
    })
    assert status == 1
    tail = "; the belt's seed, run count and time bound own every property\n"
    assert f"{site}: restates {what}{tail}" in out


def test_a_two_argument_call_and_other_options_are_clean(judge: Judge) -> None:
    """A number inside a body, and options without timeout: clean."""
    status, out = judge({
        "a.prop.test.ts": PROPERTY
        + 'it("waits, 5000", () => {\n  expect(Math.max(f(1), 5)).toBe(5);\n});\n'
        + 'it("named", { retry: 2 }, () => {});\n',
    })
    assert (status, out) == (0, "")


def test_clean_files_pass_and_text_is_not_an_import(lint: Lint) -> None:
    """A property file importing it, and the name in a string: clean."""
    done = lint({
        "a.prop.test.ts": PROPERTY,
        "b.ts": 'export const name = "fast-check";\n// from fast-check\n',
    })
    assert done.returncode == 0, done.stderr
    assert done.stdout == "lint:typescript-properties: 2 file(s) clean\n"


def test_a_finding_reds_the_lint_by_name(lint: Lint) -> None:
    """Each finding under the one sentence, exit 1."""
    done = lint({"b.ts": 'import fc from "fast-check";\n'})
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == (
        "lint:typescript-properties: properties live in *.prop.test.* files and"
        " take the belt's bounds:\n"
        "  b.ts:1: imports fast-check but is not a *.prop.test.{ts,tsx,mts,cts}"
        " file\n"
    )


def test_vendored_code_is_not_the_repository_s(lint: Lint) -> None:
    """vendor/ is upstream's code (the belt's walk rule)."""
    done = lint({"vendor/x.ts": 'import fc from "fast-check";\n'})
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "lint:typescript-properties: no TypeScript or JavaScript tracked, skipped\n"
    )


# The lint reads a property file's code: strings and comments blank.
def test_strings_and_comments_blank_with_offsets_kept() -> None:
    """Each literal form, escapes and a template's code included."""
    rows = (
        ('a("x\\"y", 1)', 'a("    ", 1)'),
        ("a('it''s')", "a('  '' ')"),
        ("a(/* x */ 1) // y\nb()", "a(        1)     \nb()"),
        ("a(1) /* open", "a(1)        "),
        ('a("open\nb()', 'a("    \nb()'),
        ("{ x } }", "{ x } }"),
        ('a("", 1)', 'a("", 1)'),
        ('a("\\"", 1)', 'a("  ", 1)'),
        ('a("open', 'a("    '),
        ('"ab\\', '"   '),
        ("`ab\\", "`   "),
        ("// x\ny\nz", "    \ny\nz"),
        ("a(1) // open", "a(1)        "),
        ("/*/ x */ y", "         y"),
        ("`a`'b'", "` `' '"),
    )
    for text, want in rows:
        assert tl.masked(text) == want


def test_a_template_s_code_is_code_and_its_close_closes_it() -> None:
    """Text blanks, `${...}` stays code, and code follows the closing backtick.

    The first row ends in code, so a scanner that loses its place at a
    `${` fails here rather than running on.
    """
    rows = (
        ("`ab${c}` + x", "`  ${c}` + x"),
        ("a(`t\\`${b({ c: 1 })}u`)", "a(`   ${b({ c: 1 })} `)"),
        ("`a${'x'}b`", "` ${' '} `"),
        ("`a${bc}d` + e", "` ${bc} ` + e"),
    )
    for text, want in rows:
        assert tl.masked(text) == want


def test_a_timeout_is_vitest_s_only_inside_a_test_s_options() -> None:
    """Before a test's options object it is fast-check's; inside it, vitest's."""
    text = 'fc.assert(p, { timeout: 1 });\nit("x", { timeout: 2 }, () => {});\n'
    tail = "; the belt's seed, run count and time bound own every property"
    assert tl.time_bounds("a.prop.test.ts", text) == [
        f"a.prop.test.ts:1: restates fast-check's timeout{tail}",
        f"a.prop.test.ts:2: restates vitest's timeout option{tail}",
    ]


def test_an_unclosed_call_and_a_bare_chain_still_read() -> None:
    """An unclosed group runs to the end; `test.each` uncalled stops."""
    assert tl.arguments_of("(a, b", 0) == ([(1, 2), (3, 5)], 5)
    assert len(tl.test_calls("test.each(rows);")) == 1


@pytest.mark.parametrize(
    ("planted", "reason"),
    [
        (None, "[Errno 2] No such file or directory: 'a.ts'"),
        (b"\xff\xfe", "not UTF-8: byte 0 cannot be decoded"),
    ],
    ids=["missing", "not UTF-8"],
)
def test_a_file_the_lint_cannot_read_is_named(
    planted: bytes | None,
    reason: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source it cannot read is a finding, never a pass."""
    monkeypatch.chdir(tmp_path)
    if planted is not None:
        (tmp_path / "a.ts").write_bytes(planted)
    assert [f"a.ts: {reason}"] == tl.lint_findings(["a.ts"])


def test_the_lint_goes_on_past_a_file_it_cannot_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A spaced `vi . setConfig(` after an unreadable file is still named."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.prop.test.ts").write_text("vi . setConfig({});\n")
    assert tl.lint_findings(["a.ts", "b.prop.test.ts"]) == [
        "a.ts: [Errno 2] No such file or directory: 'a.ts'",
        (
            "b.prop.test.ts:1: restates vi.setConfig(); the belt's seed, run count"
            " and time bound own every property"
        ),
    ]


def test_a_curried_test_with_no_second_call_is_read_as_one() -> None:
    """`test.prop(...)` with no call after it: its own arguments, no more."""
    code = tl.masked("test.prop([fc.nat()]);\n")
    assert tl.test_calls(code) == [[(10, 20)]]


def test_a_chain_is_one_test_call_with_its_last_arguments() -> None:
    """`test.prop(a)(b, c)`: the property's arguments are not the test's."""
    assert tl.test_calls("test.prop(a)(b, c);\n") == [[(13, 14), (15, 17)]]


def test_a_name_that_is_not_called_is_no_test_call() -> None:
    """`test` imported, compared or a member's name: no call to read."""
    code = 'import { test } from "vitest";\nit = test;\nvi.test(1);\nlatest(2);\n'
    assert tl.test_calls(tl.masked(code)) == []


@pytest.mark.parametrize(
    "head",
    [
        "test",
        "it.concurrent",
        "test.each(rows)",
        "test.prop([fc.nat()])",
        "test.concurrent.prop([fc.nat()])",
        "test.skipIf(ci)",
        "test.runIf(ci)",
        "test.skipIf(ci).each(rows)",
        "test.each<number>(rows)",
        "test.each<Array<() => void>>(rows)",
        "test.each`a | b\n${1} | ${`x`}\n`",
        "test.each<{ a: number }>`a\n${1}\n`",
    ],
)
def test_a_test_s_own_arguments_end_its_chain(head: str) -> None:
    """However the test is built, the last call's third argument is its timeout."""
    found = tl.time_bounds("a.prop.test.ts", f'{head}("x", f, 5000);\nf(1, 2, 3);\n')
    line = head.count("\n") + 1
    assert found == [
        (
            f"a.prop.test.ts:{line}: restates a per-test timeout (test()'s third"
            " argument); the belt's seed, run count and time bound own every"
            " property"
        )
    ]


def test_a_comment_across_lines_keeps_its_newline() -> None:
    """A block comment over two lines blanks to spaces, the newline kept."""
    assert tl.masked("a /* b\nc */ d") == "a     \n     d"


def test_a_nested_group_is_one_argument() -> None:
    """`(a(b), c)`: the inner call is inside the first argument."""
    assert tl.arguments_of("(a(b), c)", 0) == ([(1, 5), (6, 8)], 9)


def test_only_brackets_and_commas_split_a_group() -> None:
    """Letters, whatever their case, are an argument's text."""
    assert tl.arguments_of("(X, b)", 0) == ([(1, 2), (3, 5)], 6)


def test_a_timeout_on_its_own_line_is_named_there() -> None:
    """The finding's line is the timeout's, not the comma's before it."""
    found = tl.time_bounds("a.prop.test.ts", 'test("x", f,\n  5000);\n')
    assert found == [
        (
            "a.prop.test.ts:2: restates a per-test timeout (test()'s third"
            " argument); the belt's seed, run count and time bound own every"
            " property"
        )
    ]


@pytest.mark.parametrize("inside", ["-", "\f", "\u2028", "\r"])
def test_every_bound_of_a_line_is_named_there(inside: str) -> None:
    """A line ends at a newline alone, whichever way a bound is found (#3566)."""
    text = f"// a {inside} b\nfc.assert(p, {{ numRuns: 1, timeout: 2 }});\n"
    found = tl.restated("a.prop.test.ts", text)
    assert [line.partition(": ")[0] for line in found] == ["a.prop.test.ts:2"] * 2
