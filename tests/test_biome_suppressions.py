"""Tests for biome_suppressions.py, one row per branch (#2137).

The helper's rows hold each form (`-all`, `-start`, `-end`), each
comment shape biome honours (line, block, JSDoc, a block's later line,
CSS, JSONC, GraphQL), and each place the text is not a suppression (a
one-line ignore, a string, a template literal, a regex, prose).

`LintBiome` runs the belt's real `lint:biome` over a planted tree: the
`-all` and `-start`/`-end` plants are red by file, line and remedy, and
a one-line ignore that suppresses a finding, or the form inside a
string, is clean. Those rows are the before/after test: before the
helper, `lint:biome` was green on both red plants.
"""

import io
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import biome_suppressions as bsup
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:biome"
BELT = support.MISE
SCAFFOLD = BELT.parent / "scaffold"
# biome colours its report whatever NO_COLOR says; the rows read words.
STYLE = re.compile(r"\x1b\[[0-9;]*m")

Found = list[tuple[int, str]]
NOTHING: Found = []


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def wide(name: str, text: str) -> Found:
    """Run the scan on `text` as the file `name`.

    Returns:
        What `wide_ignores` found.

    """
    return bsup.wide_ignores(Path(name), text)


# Each wide form is found; the one-line form is not.
def test_all_is_found() -> None:
    """A file-wide ignore, as a line comment and as JSDoc."""
    text = (
        "// biome-ignore-all lint/suspicious/noDebugger: x\n"
        "/** biome-ignore-all lint/style/noMagicNumbers: y */\n"
    )
    want: Found = [(1, "biome-ignore-all"), (2, "biome-ignore-all")]
    assert want == wide("a.ts", text)


def test_start_and_end_are_found() -> None:
    """Both ends of a range, each on its own line."""
    text = (
        "// biome-ignore-start lint/suspicious/noConsole: x\n"
        "export const a = 1;\n"
        "// biome-ignore-end lint/suspicious/noConsole: x\n"
    )
    want: Found = [(1, "biome-ignore-start"), (3, "biome-ignore-end")]
    assert want == wide("a.js", text)


def test_a_block_comments_later_line_is_found() -> None:
    """The form past a JSDoc `*` on a later line, which biome honours."""
    text = "const a = 1;\n/*\n * biome-ignore-all lint/x/y: z\n */\n"
    want: Found = [(3, "biome-ignore-all")]
    assert want == wide("a.tsx", text)


def test_the_one_line_form_passes() -> None:
    """The one-line form, which biome reports when it suppresses nothing."""
    text = "// biome-ignore lint/suspicious/noDebugger: x\ndebugger;\n"
    assert wide("a.ts", text) == NOTHING


def test_a_longer_word_is_not_the_form() -> None:
    """`biome-ignore-allx` and `biome-ignore-all-y` are not forms."""
    text = "// biome-ignore-allx\n// biome-ignore-all-y\n// biome-ignore-ends\n"
    assert wide("a.ts", text) == NOTHING


def test_prose_that_mentions_the_form_passes() -> None:
    """Mid-sentence, biome does not read it, and neither does this."""
    text = "// never write biome-ignore-all here\n/* see biome-ignore-start */\n"
    assert wide("a.ts", text) == NOTHING


# In JavaScript and TypeScript, a literal's text is not a comment.
def test_the_form_in_a_string_passes() -> None:
    """Both quote styles, an escaped quote inside one."""
    text = (
        'const a = "// biome-ignore-all lint/x/y: z";\n'
        "const b = '\\' /* biome-ignore-start */';\n"
    )
    assert wide("a.ts", text) == NOTHING


def test_the_form_in_a_template_literal_passes() -> None:
    """A template's text, across lines, is not a comment."""
    text = "const a = `\n// biome-ignore-all lint/x/y: z\n`;\n"
    assert wide("a.ts", text) == NOTHING


def test_a_template_expression_holds_code_again() -> None:
    """A comment in `${…}` is one; the text after it is not."""
    text = (
        "const a = `${{ b: 1 }.b /* biome-ignore-all x */}\n"
        "// biome-ignore-end x\n`;\n"
        "// biome-ignore-start x\n"
    )
    want: Found = [(1, "biome-ignore-all"), (4, "biome-ignore-start")]
    assert want == wide("a.ts", text)


def test_the_form_in_a_regex_passes() -> None:
    """A regex literal, a class holding `/`, after `return`."""
    text = (
        "const a = /\\/\\/ biome-ignore-all/u;\n"
        "const b = /[/]\\/* biome-ignore-start */u;\n"
        "function f() {\n  return /'/u;\n}\n"
    )
    assert wide("a.ts", text) == NOTHING


def test_division_is_not_a_regex() -> None:
    """After an operand, `/` divides, so a comment after it counts."""
    text = "const a = (4) / 2; // biome-ignore-all x\nconst b = c / d;\n"
    want: Found = [(1, "biome-ignore-all")]
    assert want == wide("a.ts", text)


def test_an_unterminated_string_ends_at_its_line() -> None:
    """A stray quote (JSX text, `don't`) cannot hide the next line."""
    text = "const a = <p>don't</p>;\n// biome-ignore-all x\n"
    want: Found = [(2, "biome-ignore-all")]
    assert want == wide("a.tsx", text)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("/* biome-ignore-all x", [(1, "biome-ignore-all")]),
        ("const a = `abc", []),
        ("const a = /abc", []),
    ],
)
def test_unterminated_input_ends_the_scan(text: str, want: object) -> None:
    """An open comment, template or regex at the end is no crash."""
    assert want == wide("a.js", text)


# The lexer, comment by comment: each row's every comment, its line and
# its text with the markers removed.
@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param("a; // c", [(1, " c")], id="a line comment"),
        pytest.param("a;// c", [(1, " c")], id="a line comment after a semicolon"),
        pytest.param("a\n// b\n// c", [(2, " b"), (3, " c")], id="later lines"),
        pytest.param("a /* x */ b", [(1, " x ")], id="a block comment"),
        pytest.param("/**/", [(1, "")], id="an empty block"),
        pytest.param("/* a */ /* b */", [(1, " a "), (1, " b ")], id="two blocks"),
        pytest.param("a;/*/ x */", [(1, "/ x ")], id="a slash opens the text"),
        pytest.param('a = "*/"; /* x */', [(1, " x ")], id="a close in a string"),
        pytest.param("/* x", [(1, " x")], id="an open block"),
        pytest.param("/* a */ // b", [(1, " a "), (1, " b")], id="block then line"),
        pytest.param("a\n/* b\nc */ d", [(2, " b\nc ")], id="a block over lines"),
        pytest.param('a = "x"; // c', [(1, " c")], id="after a string"),
        pytest.param('a = "x" / 2; // c', [(1, " c")], id="a string divides"),
        pytest.param('a = "abc', [], id="an open string at the end"),
        pytest.param('"\\"" // c', [(1, " c")], id="an escaped quote"),
        pytest.param('"\\" // b"', [], id="an escaped quote hides"),
        pytest.param("a = `x` / 2; // c", [(1, " c")], id="a template divides"),
        pytest.param("a = `x`// c", [(1, " c")], id="a comment after a template"),
        pytest.param("a = `\\`x`; // c", [(1, " c")], id="an escaped backtick"),
        pytest.param("a = `\\``; // c", [(1, " c")], id="an escape then the close"),
        pytest.param(
            "a = `${{b: {c: 1}}.d + '`'}`; // c", [(1, " c")], id="nested braces"
        ),
        pytest.param(
            "a = `${`${{a: 1}.a}`}`; // c", [(1, " c")], id="a template in a template"
        ),
        pytest.param(
            "a = `${`${{a: {b: 1}}.a}`}`; // c", [(1, " c")], id="deeper braces"
        ),
        pytest.param(
            "a = `${`${{a: {b: 1}, c: '`'}.a}`}`; // c",
            [(1, " c")],
            id="a quote after inner braces",
        ),
        pytest.param(
            "a = `${`${{a: {b: 1}}.a} // c`}`;", [], id="text after inner braces"
        ),
        pytest.param("a = /x/ / 2; // c", [(1, " c")], id="a regex divides"),
        pytest.param("a = /x/; // c", [(1, " c")], id="a regex"),
        pytest.param("a = /'/; // c", [(1, " c")], id="a quote in a regex"),
        pytest.param("a = /x/// c", [(1, " c")], id="a comment after a regex"),
        pytest.param("a = /[/]/; // c", [(1, " c")], id="a slash in a class"),
        pytest.param("a = /[x]/; // c", [(1, " c")], id="a class closes"),
        pytest.param("a = /\\//; // c", [(1, " c")], id="an escaped slash"),
        pytest.param("a = /\\/'/; // c", [(1, " c")], id="an escape then a quote"),
        pytest.param("a = /x\n// c", [(2, " c")], id="an open regex ends its line"),
        pytest.param("a = /x", [], id="an open regex at the end"),
        pytest.param("/'/; // c", [(1, " c")], id="a regex opens the file"),
        pytest.param(";x / '/; // c'", [], id="a word divides"),
        pytest.param("return /'/; // c", [(1, " c")], id="a keyword takes a regex"),
        pytest.param("X = 1; // c", [(1, " c")], id="a capital is a word"),
        pytest.param("}", [], id="a lone close brace"),
        pytest.param("{/'/; // c", [(1, " c")], id="a brace takes a regex"),
        pytest.param("'\\", [], id="an escape ends the text in a string"),
        pytest.param("/\\", [], id="an escape ends the text in a regex"),
        pytest.param("*/x//", [], id="a regex after a stray close"),
        pytest.param("*/a''/*[(]\\]", [], id="a class after quotes"),
        pytest.param('("//*\n// c', [(2, " c")], id="a string opens after a paren"),
        pytest.param("//*x\n /[**/(", [(1, "*x")], id="a regex after an indent"),
        pytest.param("return /x/*/c", [], id="a regex before a star"),
        pytest.param("`/*${a}`", [], id="a template's text before its code"),
        pytest.param(
            "/**/ // c", [(1, ""), (1, " c")], id="a line comment after a space"
        ),
        pytest.param(
            'a; "*/" /* c */', [(1, " c ")], id="a close in a string before a block"
        ),
    ],
)
def test_script_comments(text: str, want: list[tuple[int, str]]) -> None:
    """Each JavaScript or TypeScript comment, nothing a literal holds."""
    assert bsup.script_comments(text) == want


@pytest.mark.parametrize(
    ("name", "text", "want"),
    [
        pytest.param("a.css", "a {}\n", [], id="css without a comment"),
        pytest.param("a.CSS", "/* a */", [(1, " a ")], id="an upper-case suffix"),
        pytest.param("a.css", "a { b: 'c */' } /* d */", [(1, " d ")], id="css quotes"),
        pytest.param("a.json", '{\n// c\n"/*": 1}', [(2, " c")], id="json"),
        pytest.param("a.json", "{'// c'}", [(1, " c'}")], id="json has no '"),
        pytest.param("a.gql", "a\n# c", [(2, " c")], id="graphql"),
        pytest.param("a.gql", "/* x */", [], id="graphql has no block"),
        pytest.param("a.gql", "'# c'", [(1, " c'")], id="graphql has no '"),
        pytest.param("a.gql", '"""\n# c', [], id="an open block string"),
        pytest.param("a.gql", '"""a"""\n# c', [(2, " c")], id="a block string"),
        pytest.param(
            "a.gql", '"""a"""\n"""b"""\n# c', [(3, " c")], id="two block strings"
        ),
        pytest.param("a.gql", '""""""\n# c', [(2, " c")], id="an empty block string"),
        pytest.param("a.gql", '"""x""" # c', [(1, " c")], id="after a block string"),
        pytest.param("a.json", "X // c", [(1, " c")], id="json: X opens nothing"),
        pytest.param("a.gql", "X # c", [(1, " c")], id="graphql: X opens nothing"),
        pytest.param("a.css", "X /* c */", [(1, " c ")], id="css: X opens nothing"),
        pytest.param("a.css", "XXXX /* c */", [(1, " c ")], id="css: XXXX is code"),
        pytest.param(
            "a.json", '// c"', [(1, ' c"')], id="an open line comment at the end"
        ),
        pytest.param("a.json", "ab", [], id="json without a comment"),
        pytest.param(
            "a.gql",
            '"""x"""# c',
            [(1, " c")],
            id="a comment right after a block string",
        ),
        pytest.param(
            "a.gql", '"""a"""# c\n"""b"""', [(1, " c")], id="the next block string"
        ),
        pytest.param("a.css", '"""/*\n(a}"', [], id="css: quotes open strings"),
        pytest.param("a.css", '"""/*c\\=*/', [], id="css: an escape in a string"),
    ],
)
def test_comments(name: str, text: str, want: list[tuple[int, str]]) -> None:
    """Each JSON, CSS or GraphQL comment, by the file's extension."""
    assert bsup.comments(Path(name), text) == want


# CSS, JSONC and GraphQL comments, by each one's own syntax.
def test_css_block_comment_is_found() -> None:
    """CSS has `/* */` only, and its strings are not comments."""
    text = (
        "/* biome-ignore-all lint/suspicious/noDuplicateProperties: x */\n"
        'a { content: "/* biome-ignore-start */"; }\n'
    )
    want: Found = [(1, "biome-ignore-all")]
    assert want == wide("a.css", text)


def test_css_has_no_line_comment() -> None:
    """`//` in CSS is not a comment: the text after it is code."""
    text = "a { background: url(//x); } // biome-ignore-all x\n"
    assert wide("a.css", text) == NOTHING


def test_jsonc_comments_are_found() -> None:
    """Line and block comments; a string value is not one."""
    text = (
        "// biome-ignore-all lint/suspicious/noDuplicateObjectKeys: x\n"
        '{"a": "// biome-ignore-start", /* biome-ignore-end x */ "b": 1}\n'
    )
    want: Found = [(1, "biome-ignore-all"), (2, "biome-ignore-end")]
    assert want == wide("a.jsonc", text)
    assert want == wide("a.json", text)


def test_graphql_hash_comment_is_found() -> None:
    """`#` comments; quoted and block strings are not."""
    text = (
        "# biome-ignore-all lint/suspicious/noDuplicateFields: x\n"
        'query Q { a(s: "# biome-ignore-start") }\n'
        '"""\n# biome-ignore-end\n"""\n'
    )
    want: Found = [(1, "biome-ignore-all")]
    assert want == wide("a.graphql", text)
    assert want == wide("a.gql", text)


def test_an_extension_biome_is_not_handed_is_passed_over() -> None:
    """The task hands biome only the extensions it parses."""
    assert wide("a.md", "// biome-ignore-all x\n") == NOTHING


def test_only_space_and_stars_open_a_line() -> None:
    """A block's later line opens past space and `*`, and nothing else."""
    assert wide("a.ts", "/*\nX biome-ignore-all\n*/") == NOTHING


# The command: paths on stdin, findings and remedy on stderr.
@fixture
def listed(monkeypatch: pytest.MonkeyPatch) -> Callable[[Path, str], None]:
    """Stand each row in a tree as the task does, the files named on stdin.

    Returns:
        A function that steps into `root` with `names` on stdin.

    """

    def stand(root: Path, names: str) -> None:
        monkeypatch.setenv("MISE_TASK_NAME", TASK)
        monkeypatch.chdir(root)
        monkeypatch.setattr(sys, "stdin", io.StringIO(names))

    return stand


def test_findings_name_each_file_line_and_the_remedy(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """Every file's forms together, then the remedy; exit 1."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_text("\n// biome-ignore-all x\n")
        (root / "b.css").write_text("/* biome-ignore-start x */\n")
        listed(root, "a.ts\0\0b.css\0gone.ts\0")
        status = bsup.main([])
        out, err = capfd.readouterr()
    assert status == 1
    assert not out
    assert (
        f"lint:biome: {bsup.HEAD}\n"
        "  a.ts:2: biome-ignore-all\n"
        "  b.css:1: biome-ignore-start\n"
        "lint:biome: suppress one line, or change the config\n"
        + "".join(f"  {line}\n" for line in bsup.REMEDY)
    ) == err


def test_clean_input_prints_nothing(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """No finding: exit 0, silent."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_text("// biome-ignore lint/x/y: z\n")
        listed(root, "a.ts\0")
        status = bsup.main([])
        out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")


def test_a_file_that_is_not_utf8_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """Name a file biome could not read either."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "a.ts").write_bytes(b"\xff\n")
        listed(Path(tmp), "a.ts\0")
        status = bsup.main([])
        _out, err = capfd.readouterr()
    assert status == 1
    assert err == "lint:biome: a.ts: not UTF-8: byte 0 cannot be decoded\n"


def test_a_file_that_is_not_utf8_does_not_hide_the_next(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """A refused file stops its own scan only; the next is still judged."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_bytes(b"\xff\n")
        (root / "b.ts").write_text("// biome-ignore-all x\n")
        listed(root, "a.ts\0b.ts\0")
        status = bsup.main([])
        err = capfd.readouterr().err
    assert status == 1
    assert "lint:biome: a.ts: not UTF-8: byte 0 cannot be decoded\n" in err
    assert "  b.ts:1: biome-ignore-all\n" in err


def test_a_missing_path_is_passed_over(
    capfd: pytest.CaptureFixture[str], listed: Callable[[Path, str], None]
) -> None:
    """A tracked path gone from the tree does not end the check."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_text("// biome-ignore-all x\n")
        listed(root, "gone.ts\0a.ts\0")
        status = bsup.main([])
        err = capfd.readouterr().err
    assert status == 1
    assert "  a.ts:1: biome-ignore-all\n" in err


def test_help_says_what_it_checks(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` at 80 columns: the usage and what it checks, exit 0."""
    monkeypatch.setenv("COLUMNS", "80")
    with pytest.raises(SystemExit) as ended:
        bsup.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines() == [
        "usage: belt biome-suppressions [-h]",
        "",
        "Check every path on stdin",
        "",
        "options:",
        "  -h, --help  show this help message and exit",
    ]


PACKAGE = (
    '{\n  "name": "fixture",\n  "private": true,\n  "type": "module",\n'
    '  "engines": {\n    "node": ">=24"\n  }\n}\n'
)
ALL = (
    "/** biome-ignore-all lint/suspicious/noDebugger: planted */\n"
    "export const PLANT_ALL: number = 0;\n"
)
RANGE = (
    "// biome-ignore-start lint/suspicious/noConsole: planted\n"
    "export const PLANT_RANGE: number = 1;\n"
    "// biome-ignore-end lint/suspicious/noConsole: planted\n"
)
ONE_LINE = (
    "export function plantLine(): void {\n"
    "  // biome-ignore lint/suspicious/noDebugger: planted\n"
    "  debugger;\n"
    "}\n"
)
IN_STRING = (
    'export const PLANT_STRING: string = "// biome-ignore-all lint/x/y: planted";\n'
)


def lint_biome(
    base: Path, source: str, *, env: support.Env
) -> subprocess.CompletedProcess[str]:
    """Plant `source` as `src/plant.ts` in a scaffolded tree; run the task.

    Returns:
        The finished `mise run lint:biome`, its output uncoloured.

    """
    tree = base / "tree"
    (tree / "src").mkdir(parents=True)
    # Installed, for a repository that declares no dependencies.
    (tree / "node_modules").mkdir()
    for name, dest in (("mise.toml", "mise.toml"), ("biome.json.stub", "biome.json")):
        text = (SCAFFOLD / name).read_text()
        (tree / dest).write_text(text)
    (tree / "package.json").write_text(PACKAGE)
    (tree / "src" / "plant.ts").write_text(source)
    environ = env()
    for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
        subprocess.run(argv, cwd=tree, env=environ, check=True)
    config = base / "config"
    config.mkdir()
    scratch = base / "tmp"
    scratch.mkdir()
    done = subprocess.run(
        ["mise", "run", TASK],
        cwd=tree,
        env=env(
            MISE_CONFIG_DIR=str(config),
            XDG_CONFIG_HOME=str(config),
            MISE_GLOBAL_CONFIG_FILE=str(BELT / "config.toml"),
            MISE_TRUSTED_CONFIG_PATHS=f"{base}:{BELT.parent}",
            MISE_OFFLINE="1",
            MISE_YES="1",
            MISE_AUTO_INSTALL="0",
            MISE_TASK_RUN_AUTO_INSTALL="0",
            NO_COLOR="1",
            TMPDIR=str(scratch),
        ),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=600,
    )
    done.stdout = STYLE.sub("", done.stdout)
    done.stderr = STYLE.sub("", done.stderr)
    return done


# The belt's real task: the before/after rows of #2137.
def assert_red(source: str, *where: str, env: support.Env) -> None:
    """Assert the plant reds the task by file:line and remedy."""
    with tempfile.TemporaryDirectory() as tmp:
        done = lint_biome(Path(tmp), source, env=env)
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert bsup.HEAD in out
    for line in where:
        assert f"  {line}\n" in out
    for line in bsup.REMEDY:
        assert f"  {line}\n" in out
    assert "lint:biome: clean across" not in out


def assert_clean(source: str, *, env: support.Env) -> None:
    """Assert the plant leaves the task green."""
    with tempfile.TemporaryDirectory() as tmp:
        done = lint_biome(Path(tmp), source, env=env)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert "lint:biome: clean across" in out


@pytest.mark.belt_child
def test_a_file_wide_ignore_is_red(env: support.Env) -> None:
    """`biome-ignore-all`, which biome never reports unused."""
    assert_red(ALL, "src/plant.ts:1: biome-ignore-all", env=env)


@pytest.mark.belt_child
def test_a_range_ignore_is_red(env: support.Env) -> None:
    """`biome-ignore-start` and `-end`, both named."""
    assert_red(
        RANGE,
        "src/plant.ts:1: biome-ignore-start",
        "src/plant.ts:3: biome-ignore-end",
        env=env,
    )


@pytest.mark.belt_child
def test_a_one_line_ignore_is_clean(env: support.Env) -> None:
    """The form that expires, suppressing the finding it names."""
    assert_clean(ONE_LINE, env=env)


@pytest.mark.belt_child
def test_the_form_in_a_string_is_clean(env: support.Env) -> None:
    """Text in a literal is not a suppression."""
    assert_clean(IN_STRING, env=env)
