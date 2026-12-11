"""Table tests for the one tsconfig selection and resolver (#2133, #2191).

`tsconfig.resolve` is called in this process with the belt's own tsc:
every row plants a real tsconfig and reads what the compiler did. tsc
7.0.2's `--showConfig` exits 0 on a tsconfig it cannot parse and prints
the keys it could read, so a row here that only checked the exit
status of that flag would pass before the fix and after it; each
refusal asserts the compiler's own diagnostic code on the refusal it
raises, a `findings.RefusedError` (#2706).

Both directions are held. A config tsc cannot parse is refused, through
`extends` too; and a fact about the tree rather than the config (a
source that does not parse, an `include` matching nothing, a type
package that is not installed) is not, because `lint:types` owns those.

`tsconfig.projects` is held the same way, over a planted tracked tree.
The callers' rows are their own: tests/unit/test_types_lint.py,
tests/repo/test_types_lint.py, tests/unit/test_tsconfig_dials.py and
tests/unit/test_biome.py. The
canon's own scaffold stub is tests/repo/test_tsconfig.py's.
"""

import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, tracked, tsconfig

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests import support

# The task the rows report under, as a caller's name reaches the module.
TASK = "lint:tsconfig-dials"

SOURCE = "export const a = 1;\n"
GOOD = '{"compilerOptions": {"strict": true}, "include": ["src"]}\n'
# What every accepted row's document states.
STRICT = True
# The file list `--listFilesOnly` prints beside a diagnostic.
LIB = "lib.es5.d.ts"

# A tsconfig tsc cannot parse, and the diagnostic it raises for it.
# Every one of these `--showConfig` resolves with exit 0.
REFUSED: tuple[tuple[str, str, str], ...] = (
    ("truncated", "{", "tsconfig.json(1,2): error TS1005:"),
    (
        "an unknown option beside a real one",
        '{"compilerOptions": {"strict": true, "nonsense": true}}',
        "tsconfig.json(1,38): error TS5023:",
    ),
    (
        "a value outside the option's enum",
        '{"compilerOptions": {"module": "zzz"}}',
        "tsconfig.json(1,32): error TS6046:",
    ),
    (
        "a value of the wrong type",
        '{"compilerOptions": {"strict": "yes"}}',
        "tsconfig.json(1,32): error TS5024:",
    ),
    (
        "a parent that does not exist",
        '{"extends": "./gone.json", "compilerOptions": {"strict": true}}',
        "error TS5083:",
    ),
)

# A config tsc parses, in a tree that would red `lint:types`.
ACCEPTED: tuple[tuple[str, str, str], ...] = (
    ("a plain project", GOOD, SOURCE),
    (
        "a type package that is not installed",
        '{"compilerOptions": {"strict": true, "types": ["node"]}}',
        SOURCE,
    ),
    ("a source that does not parse", GOOD, "export const = ;;; {{{\n"),
    (
        "an include matching nothing",
        '{"compilerOptions": {"strict": true}, "include": ["nowhere"]}',
        SOURCE,
    ),
    (
        "comments and a trailing comma",
        '{\n  // the level\n  "compilerOptions": {"strict": true,},\n}\n',
        SOURCE,
    ),
)


@pytest.fixture
def tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> Path:
    """Stand the row in an empty tree, under a caller's task name.

    Returns:
        The tree, the working directory.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def plant(tree: Path, config: str, source: str = SOURCE) -> None:
    """Write one project at the tree's root."""
    (tree / "src").mkdir()
    (tree / "src" / "a.ts").write_text(source)
    (tree / "tsconfig.json").write_text(config)


def options(shown: bytes) -> dict[str, object]:
    """Read a resolved document's compiler options.

    Returns:
        The `compilerOptions` table tsc printed.

    """
    document = decoded.as_object(decoded.load_json(shown), "resolved")
    return decoded.as_object(document["compilerOptions"], "compilerOptions")


def refusal() -> findings.RefusedError:
    """Resolve the tree's tsconfig, expecting tsc to refuse it.

    Returns:
        The refusal, which says it does not resolve, with no subject and
        status 1, the caller's to write.

    """
    with pytest.raises(findings.RefusedError) as raised:
        tsconfig.resolve("tsconfig.json")
    refused = raised.value
    assert (str(refused), refused.subject, refused.status) == (
        "tsconfig.json does not resolve",
        "",
        1,
    )
    return refused


# A tsconfig tsc cannot parse is refused with the compiler's message.
@pytest.mark.parametrize(
    ("config", "said"),
    [pytest.param(config, said, id=name) for name, config, said in REFUSED],
)
def test_each_malformed_config_is_refused_by_its_diagnostic(
    config: str, said: str, tree: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """One row per way `--showConfig` reads a bad config as a good one."""
    plant(tree, config)
    detail = refusal().detail
    assert capfd.readouterr() == ("", "")
    assert detail[0].startswith(said), detail
    assert all(LIB not in line for line in detail), "the file list was shown"


def test_a_malformed_parent_is_named_through_extends(
    tree: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The diagnostic points at the config that is wrong, not the child."""
    plant(tree, '{"extends": "./base.json", "include": ["src"]}')
    (tree / "base.json").write_text(
        '{"compilerOptions": {"strict": true, "nonsense": 1}}'
    )
    detail = refusal().detail
    assert capfd.readouterr() == ("", "")
    assert detail[0].startswith("base.json(1,38): error TS5023:"), detail


def test_a_tsconfig_that_is_not_there_carries_the_reason(
    tree: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """TS5058 is printed on stdout; the refusal has it all the same."""
    assert not (tree / "tsconfig.json").exists()
    detail = refusal().detail
    assert capfd.readouterr() == ("", "")
    assert detail[0].startswith("error TS5058:"), detail


# What `lint:types` owns is not the resolver's to refuse.
@pytest.mark.parametrize(
    ("config", "source"),
    [pytest.param(config, source, id=name) for name, config, source in ACCEPTED],
)
def test_each_parsed_config_resolves_whatever_its_tree(
    config: str, source: str, tree: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The document is returned and nothing is said or left behind."""
    plant(tree, config, source)
    resolved = tsconfig.resolve("tsconfig.json")
    assert capfd.readouterr() == ("", "")
    assert options(resolved)["strict"] == STRICT
    leftovers = sorted(p.name for p in tree.iterdir())
    assert leftovers == ["src", "tsconfig.json"], "the run left residue"


def test_a_value_inherited_through_extends_is_resolved(tree: Path) -> None:
    """The reason the document is tsc's and not the file's text."""
    plant(tree, '{"extends": "./base.json", "include": ["src"]}')
    (tree / "base.json").write_text('{"compilerOptions": {"types": ["node"]}}')
    assert options(tsconfig.resolve("tsconfig.json"))["types"] == ["node"]


# What a refusal shows of tsc's output.
SAID: tuple[tuple[str, str, list[str]], ...] = (
    (
        "the diagnostics only, the file list dropped",
        "/x/lib.es5.d.ts\na.json(1,2): error TS1005: '}' expected.\n/x/stub.d.ts\n",
        ["a.json(1,2): error TS1005: '}' expected."],
    ),
    (
        "every line when none is a diagnostic, blanks dropped",
        "something else\n\n  went wrong\n",
        ["something else", "  went wrong"],
    ),
    ("nothing for nothing", "", []),
)


@pytest.mark.parametrize(
    ("text", "want"),
    [pytest.param(text, want, id=name) for name, text, want in SAID],
)
def test_what_a_refusal_shows(text: str, want: list[str]) -> None:
    """`error TS<n>:` lines where there are any."""
    assert tsconfig.said(text) == want


def test_what_tsc_says_on_either_stream_is_shown(
    tree: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A parse run that fails on stderr: its words shown, bytes not UTF-8 replaced."""
    plant(tree, GOOD)
    stubs = tree / "stubs"
    stubs.mkdir()
    (stubs / "tsc").write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "if '--showConfig' in sys.argv:\n"
        "    print('{}')\n"
        "else:\n"
        "    sys.stderr.buffer.write(b'error TS5024: \\xff planted\\n')\n"
        "    sys.exit(1)\n"
    )
    (stubs / "tsc").chmod(0o755)
    monkeypatch.setenv("PATH", str(stubs))
    assert refusal().detail == ("error TS5024: \ufffd planted",)
    assert capfd.readouterr() == ("", "")


def test_tsc_missing_is_named(
    tree: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The refusal, its words, no subject and status 1; nothing said."""
    monkeypatch.setenv("PATH", str(tree))
    with pytest.raises(findings.RefusedError) as raised:
        tsconfig.require()
    refused = raised.value
    assert (str(refused), refused.subject, refused.status) == (
        "tsc missing from the belt",
        "",
        1,
    )
    assert capfd.readouterr() == ("", "")


def test_tsc_on_path_is_found(capfd: pytest.CaptureFixture[str]) -> None:
    """No refusal, and nothing said."""
    tsconfig.require()
    assert capfd.readouterr() == ("", "")


# Tracked files, and whether each is one of the repository's projects.
PROJECTS: tuple[tuple[str, bool], ...] = (
    ("tsconfig.json", True),
    ("apps/a/tsconfig.json", True),
    ("one/two/three/four/five/tsconfig.json", True),
    ("vendor/lib/tsconfig.json", False),
    ("apps/a/xtsconfig.json", False),
    ("apps/a/tsconfig.build.json", False),
    ("apps/a/tsconfig.json.bak", False),
)


def test_a_project_is_a_tracked_tsconfig_at_any_depth(
    tree: Path, track: support.Track
) -> None:
    """Named exactly, outside vendor/, and tracked."""
    for name, _ in PROJECTS:
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text("{}")
    track(tree)
    (tree / "untracked").mkdir()
    (tree / "untracked" / "tsconfig.json").write_text("{}")
    want = sorted(name for name, selected in PROJECTS if selected)
    assert sorted(tsconfig.projects()) == want


def test_a_tree_with_none_selects_nothing(tree: Path, track: support.Track) -> None:
    """An empty list, and git's success."""
    (tree / "README").write_text("x")
    track(tree)
    assert tsconfig.projects() == []


def test_a_git_that_cannot_answer_is_the_selection_s_failure(tree: Path) -> None:
    """Outside a repository the selection fails; it is never empty."""
    assert tree.is_dir()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the tracked files \(exit 128\): fatal: ",
    ):
        tsconfig.projects()
