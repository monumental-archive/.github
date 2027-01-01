"""Planted rows for lint:coverage-exclusions (#1522).

One row per marker the lint refuses, each asserting the finding's
file, line and rule, not just the status. A Rust attribute is found
wherever it stands and however it is laid out (#3838), and a marker in a
script or in Go by its words, a comment or not (#3863). Then
where a marker does NOT count: quoted in a string literal of Python or
Rust it is text, by the belt's reader of each, a file git does not track and a tracked
`vendor/` tree are never read, and a tree with none of the languages
skips. The task's file is the one command (#2706), so each row calls its
`main` in this process, in a repository the row makes and tracks. The
canon's own row is tests/repo/test_coverage_exclusions.py's.
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_exclusions as ce

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:coverage-exclusions"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


# The markers are assembled, never written whole, so this file's own
# comments and strings stay outside the lint's reach by construction.
NO = "no"
PRAGMA = "# pragma: " + NO

MARKERS = [
    ("a.py", f"x = 1  {PRAGMA} cover\n", "python: pragma no cover"),
    ("a.py", f"if x:  {PRAGMA} branch\n    pass\n", "python: pragma no branch"),
    ("a.py", f"x = 1  #pragma:{NO}cover\n", "python: pragma no cover"),
    ("a.rs", "#[coverage(off)]\nfn f() {}\n", "rust: coverage(off)"),
    (
        "a.rs",
        "#[cfg_attr(coverage_nightly, coverage(off))]\nfn f() {}\n",
        "rust: coverage(off)",
    ),
    ("a.rs", "#![coverage(off)]\n", "rust: coverage(off)"),
    ("a.rs", "#[cfg(not(coverage))]\nfn f() {}\n", "rust: cfg(coverage)"),
    ("a.ts", "/* istanbul ignore next */\nf();\n", "script: istanbul ignore"),
    ("a.js", "// c8 ignore next\nf();\n", "script: c8 ignore"),
    ("a.mjs", "/* v8 ignore start */\n", "script: v8 ignore"),
    ("a.go", "//go:build !coverage\n\npackage a\n", "go: build constraint on coverage"),
    ("a.go", "package a\n\nfunc f() {} // coverage:ignore\n", "go: coverage:ignore"),
]

# The same markers, quoted, in the languages the belt has a reader of: text
# in a string, not an exclusion.
QUOTED = [
    ("a.py", f'FIXTURE = "x = 1  {PRAGMA} cover"\n'),
    ("a.py", f'FIXTURE = """\n{PRAGMA} cover\n"""\n'),
    ("a.rs", 'const S: &str = "#[coverage(off)]";\n'),
    ("a.rs", 'const S: &str = "\n#[coverage(off)]\n";\n'),
    ("a.rs", "/// #[coverage(off)]\nfn f() {}\n"),
    ("a.rs", "/*\n#[cfg(coverage)]\n*/\n"),
    ("a.rs", '#[doc = "coverage(off)"]\nfn f() {}\n'),
    ("a.rs", '#[cfg(feature = "coverage")]\nfn f() {}\n'),
    ("a.rs", "#[cfg(test /* not coverage */)]\nfn f() {}\n"),
]

# Rust that names coverage, and buys nothing by it.
UNMARKED = [
    "#[derive(coverage)]\nstruct S;\n",
    "#[cfg(coverages)]\nfn f() {}\n",
    "#[cfg(test)]\nfn coverage() {}\n",
    "#[coverage(on)]\nfn f() {}\n",
]


class Markers:
    """The lint over a repository the row plants, from its top."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
    ) -> None:
        """Give the row's repositories one home, removed after it."""
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.track = track

    def plant(self, name: str, body: str) -> Path:
        """Make a repository tracking one file, and stand in it.

        Returns:
            The repository.

        """
        return self.repo({name: body})

    def repo(self, files: dict[str, str]) -> Path:
        """Make a repository tracking `files`, and stand in it.

        Returns:
            The repository.

        """
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        for name, body in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(body)
        self.track(root)
        self.monkeypatch.chdir(root)
        return root


@pytest.fixture
def markers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> Markers:
    """Give each row its own Markers.

    Returns:
        The row's Markers.

    """
    return Markers(tmp_path, monkeypatch, track)


@pytest.mark.parametrize(
    "row", [pytest.param(row, id=f"{row[0]}: {row[1].strip()}") for row in MARKERS]
)
def test_each_marker_is_red_by_file_line_and_rule(
    row: tuple[str, str, str],
    markers: Markers,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every marker of every measured language is a finding, located."""
    name, body, rule = row
    markers.plant(name, body)
    status = ce.main([])
    err = capfd.readouterr().err
    assert status == 1, err
    line = next(
        i
        for i, text in enumerate(body.splitlines(), 1)
        if ("cover" in text or "ignore" in text or "branch" in text)
    )
    assert f"{name}:{line}: {rule}\n" in err
    assert "lint:coverage-exclusions: 1 coverage exclusion(s)" in err
    assert "There is no allow-list." in err


@pytest.mark.parametrize(("name", "body"), QUOTED)
def test_a_quoted_marker_is_text_not_an_exclusion(
    markers: Markers,
    name: str,
    body: str,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A marker inside a literal of Python or Rust is not a finding."""
    markers.plant(name, body)
    status = ce.main([])
    err = capfd.readouterr().err
    assert status == 0, err
    assert not err


@pytest.mark.parametrize("body", UNMARKED)
def test_rust_that_names_coverage_is_no_exclusion(tmp_path: Path, body: str) -> None:
    """Only a condition on it, or its `off`, takes code out of the figure."""
    path = tmp_path / "a.rs"
    path.write_text(body)
    assert ce.scan(str(path)) == []


@pytest.mark.parametrize(
    ("body", "line", "rule"),
    [
        pytest.param(
            "fn a() {} #[coverage(off)] fn b() {}\n",
            1,
            "rust: coverage(off)",
            id="after another item",
        ),
        pytest.param(
            "fn a() {}\r#[coverage(off)]\nfn b() {}\n",
            1,
            "rust: coverage(off)",
            id="after a lone carriage return",
        ),
        pytest.param(
            "#[\n    coverage(off)\n]\nfn b() {}\n",
            1,
            "rust: coverage(off)",
            id="over lines",
        ),
        pytest.param(
            "#[rustfmt::skip]\n"
            "pub mod m { pub fn a() {} #[coverage(off)] pub fn b() {} }\n",
            2,
            "rust: coverage(off)",
            id="in a module rustfmt skips",
        ),
        pytest.param(
            "fn a() {}\n"
            "#[cfg_attr(\n"
            '    all(coverage_nightly, target_os = "linux", target_pointer_width ='
            ' "64"),\n'
            "    coverage(off)\n"
            ")]\nfn b() {}\n",
            2,
            "rust: coverage(off)",
            id="a long cfg_attr as rustfmt lays it out",
        ),
        pytest.param(
            "fn a() {}\n"
            "#[cfg(all(\n"
            "    not(coverage),\n"
            '    any(target_os = "linux", target_os = "macos", target_os = "windows")\n'
            "))]\nfn b() {}\n",
            2,
            "rust: cfg(coverage)",
            id="a long cfg as rustfmt lays it out",
        ),
        pytest.param(
            "#[cfg(not(coverage_nightly))]\nfn b() {}\n",
            1,
            "rust: cfg(coverage)",
            id="the nightly name",
        ),
        pytest.param(
            "# ! [ cfg_attr ( coverage, x ) ]\n",
            1,
            "rust: cfg(coverage)",
            id="spaced out, inner",
        ),
    ],
)
def test_a_rust_attribute_is_named_wherever_it_stands(
    tmp_path: Path, body: str, line: int, rule: str
) -> None:
    """The one finding, on the line the attribute opens (#3838)."""
    path = tmp_path / "a.rs"
    path.write_bytes(body.encode())
    assert ce.scan(str(path)) == [ce.Finding(str(path), line, rule)]


@pytest.mark.parametrize(
    ("name", "above", "hint", "rule"),
    [
        (
            "a.ts",
            "",
            "/* node:coverage ignore next */",
            "script: node:coverage ignore",
        ),
        (
            "a.tsx",
            "const a = <p>a ` b</p>;\n",
            "/* v8 ignore next */",
            "script: v8 ignore",
        ),
        ("a.ts", "if (x) /`/.test(y);\n", "/* v8 ignore next */", "script: v8 ignore"),
        (
            "a.ts",
            "function f(){}\n/`/.test(y);\n",
            "/* v8 ignore next */",
            "script: v8 ignore",
        ),
    ],
    ids=[
        "node's own name",
        "below a backtick in JSX text",
        "below a regex after a parenthesis",
        "below a regex after a brace",
    ],
)
def test_a_node_coverage_hint_is_named(
    tmp_path: Path, name: str, above: str, hint: str, rule: str
) -> None:
    """And any hint, below a backtick that opens no template (#3838)."""
    path = tmp_path / name
    path.write_text(f"{above}{hint}\nexport const a = 1;\n")
    line = above.count("\n") + 1
    assert ce.scan(str(path)) == [ce.Finding(str(path), line, rule)]


def test_other_languages_are_not_read(
    markers: Markers, capfd: pytest.CaptureFixture[str]
) -> None:
    """A marker in a file of a language the belt does not measure passes."""
    markers.repo({"notes.md": f"{PRAGMA} cover\n", "a.py": "x = 1\n"})
    status = ce.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == "lint:coverage-exclusions: 1 file(s), no coverage exclusions\n"


def test_no_measured_language_skips_clean_by_name(
    markers: Markers, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tree with none of the languages says so and exits 0 (#2706)."""
    markers.repo({"README.md": f"{PRAGMA} cover\n"})
    assert ce.main([]) == 0
    assert capfd.readouterr() == (
        (
            "lint:coverage-exclusions: no Python, Rust, Go, TypeScript or "
            "JavaScript tracked, skipped\n"
        ),
        "",
    )


def test_a_tracked_marker_is_red(
    markers: Markers, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked source in a subdirectory is read (#2706)."""
    markers.repo({"src/a.py": f"x = 1  {PRAGMA} cover\n"})
    assert ce.main([]) == 1
    assert f"{TASK}: src/a.py:1: python: pragma no cover\n" in capfd.readouterr().err


def test_vendor_and_untracked_files_are_not_read(
    markers: Markers, capfd: pytest.CaptureFixture[str]
) -> None:
    """A marker under vendor/, or in a file git does not track, is outside it."""
    root = markers.repo({
        "vendor/x/a.py": f"x = 1  {PRAGMA} cover\n",
        "src/b.py": "y = 2\n",
    })
    (root / "c.py").write_text(f"x = 1  {PRAGMA} cover\n")
    assert ce.main([]) == 0
    assert capfd.readouterr() == (
        "lint:coverage-exclusions: 1 file(s), no coverage exclusions\n",
        "",
    )


# The leg's survivors, killed in this process (#1872).
def test_a_finding_names_the_standard_in_full(
    markers: Markers, capfd: pytest.CaptureFixture[str]
) -> None:
    """The finding, the count, and the standard's words, nothing else."""
    markers.plant("a.py", f"x = 1  {PRAGMA} cover\n")
    assert ce.main([]) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: a.py:1: python: pragma no cover\n"
            f"{TASK}: 1 coverage exclusion(s).\n"
            '  The testing standard forbids them (CONTRIBUTING.md, "No number\n'
            '  can be bought"): an excluded line is a bought number. Test the\n'
            "  code, or delete code no test can reach. There is no allow-list.\n"
            "  Where the words in a script or in Go are no marker, write the\n"
            "  text so that the file does not hold them.\n"
        ),
    )


def test_python_that_does_not_tokenize_is_read_by_the_line(tmp_path: Path) -> None:
    """The marker is found on its own line."""
    path = tmp_path / "a.py"
    path.write_text(f'x = "open\n{PRAGMA} cover\n')
    assert ce.scan(str(path)) == [ce.Finding(str(path), 2, "python: pragma no cover")]


@pytest.mark.parametrize(
    ("name", "body", "line", "rule"),
    [
        pytest.param(
            "a.tsx",
            "const a = <p>don't</p>; /* v8 ignore next */ const b = <p>isn't</p>;\n",
            1,
            "script: v8 ignore",
            id="between apostrophes in JSX text",
        ),
        pytest.param(
            "a.ts",
            "const r = /'/; /* v8 ignore next */ const s = /'/;\n",
            1,
            "script: v8 ignore",
            id="between quotes in regexes",
        ),
        pytest.param(
            "a.ts",
            "/*\n v8 ignore next\n*/\n",
            2,
            "script: v8 ignore",
            id="a block comment's later line",
        ),
        pytest.param(
            "a.ts",
            "f();\n/* v8\nignore next */\n",
            2,
            "script: v8 ignore",
            id="a hint over two lines",
        ),
        pytest.param(
            "a.ts",
            "/* istanbul\ufeffignore next */\n",
            1,
            "script: istanbul ignore",
            id="a hint spaced by U+FEFF",
        ),
        pytest.param(
            "a.ts",
            'const s = "istanbul ignore next";\n',
            1,
            "script: istanbul ignore",
            id="a script's string",
        ),
        pytest.param(
            "a.js",
            "const s = `c8  ignore`;\n",
            1,
            "script: c8 ignore",
            id="a script's template",
        ),
        pytest.param(
            "a.ts",
            "const s = /node:coverage ignore/u;\n",
            1,
            "script: node:coverage ignore",
            id="a script's regex",
        ),
        pytest.param(
            "a.go",
            'package a\n\nvar s = "coverage:ignore"\n',
            3,
            "go: coverage:ignore",
            id="a Go string",
        ),
        pytest.param(
            "a.go",
            "package a\n\n/* coverage:ignore */\n",
            3,
            "go: coverage:ignore",
            id="a Go block comment",
        ),
        pytest.param(
            "a.go",
            "//go:build `x` && coverage && `y`\n",
            1,
            "go: build constraint on coverage",
            id="a build constraint between quotes",
        ),
    ],
)
def test_a_script_or_go_marker_is_refused_by_its_words(
    tmp_path: Path, name: str, body: str, line: int, rule: str
) -> None:
    """On the line they start on, a comment or not (#3863)."""
    path = tmp_path / name
    path.write_text(body)
    assert ce.scan(str(path)) == [ce.Finding(str(path), line, rule)]


def test_every_hint_of_a_script_is_a_finding(tmp_path: Path) -> None:
    """Two on one line, and one below them, in order."""
    path = tmp_path / "a.ts"
    path.write_text("/* v8 ignore start */ f(); /* c8 ignore next */\n// v8 ignore\n")
    assert ce.scan(str(path)) == [
        ce.Finding(str(path), 1, "script: v8 ignore"),
        ce.Finding(str(path), 1, "script: c8 ignore"),
        ce.Finding(str(path), 2, "script: v8 ignore"),
    ]


@pytest.mark.parametrize(
    ("name", "body"),
    [
        pytest.param("a.ts", "// v8 ignored\n// v8ignore\n", id="other words"),
        pytest.param("a.go", "// coverage:ignored\n", id="a longer word"),
        pytest.param("a.go", "x := a+build(coverage)\n", id="no build constraint"),
    ],
)
def test_a_line_without_the_words_is_no_marker(
    tmp_path: Path, name: str, body: str
) -> None:
    """Words near a marker's are text."""
    path = tmp_path / name
    path.write_text(body)
    assert ce.scan(str(path)) == []


def test_a_file_not_utf8_is_still_read(
    markers: Markers, capfd: pytest.CaptureFixture[str]
) -> None:
    """A byte that is not UTF-8 is replaced, and the marker beside it found."""
    root = markers.plant("a.rs", "")
    (root / "a.rs").write_bytes(b"// \xff\n#[coverage(off)]\nfn f() {}\n")
    assert ce.main([]) == 1
    assert f"{TASK}: a.rs:2: rust: coverage(off)\n" in capfd.readouterr().err


@pytest.mark.parametrize(
    ("name", "first", "marker"),
    [
        pytest.param("a.py", "x = 1  # a\rb", f"{PRAGMA} cover", id="python"),
        pytest.param("a.py", "x = '''a\rb", f"{PRAGMA} cover", id="python-by-line"),
        pytest.param("a.rs", "// a\rb", "#[coverage(off)]", id="rust"),
        pytest.param("a.ts", "// a\rb", "/* c8 ignore next */", id="script"),
        pytest.param("a.go", "// a\rb", "// coverage:ignore", id="go"),
    ],
)
@pytest.mark.parametrize("end", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_carriage_return_that_stands_alone_ends_no_line(
    tmp_path: Path, name: str, first: str, marker: str, end: str
) -> None:
    """A line is git's, whichever end the file's lines have (#3566, #3658)."""
    path = tmp_path / name
    path.write_bytes(f"{first}{end}{marker}{end}".encode())
    assert [found.line for found in ce.scan(str(path))] == [2]


def test_a_pragma_after_a_lone_carriage_return_is_an_exclusion(
    tmp_path: Path,
) -> None:
    """coverage.py reads one there and excludes its line (#3834)."""
    path = tmp_path / "a.py"
    path.write_bytes(f"a = 1\r{PRAGMA} cover\nb = 2\n".encode())
    assert ce.scan(str(path)) == [ce.Finding(str(path), 1, "python: pragma no cover")]


@pytest.mark.parametrize(("name", "body", "rule"), MARKERS)
def test_a_crlf_file_is_read_as_an_lf_one(
    tmp_path: Path, name: str, body: str, rule: str
) -> None:
    """The same marker, at the same line."""
    path = tmp_path / name
    path.write_bytes(body.encode())
    (found,) = ce.scan(str(path))
    assert found.rule == rule
    path.write_bytes(body.replace("\n", "\r\n").encode())
    assert ce.scan(str(path)) == [found]
