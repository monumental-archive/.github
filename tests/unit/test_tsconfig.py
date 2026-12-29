"""Table tests for the one tsconfig selection and resolver (#2133, #2191).

`tsconfig.resolve` is called in this process with the belt's own tsc:
every row plants a real tsconfig and reads what the compiler did, and
each refusal asserts the compiler's own diagnostic code on the refusal
it raises, a `findings.RefusedError` (#2706).

Both directions are held. A config tsc cannot parse is refused, through
`extends` too; and a fact about the tree rather than the config (a
source that does not parse, an `include` matching nothing, a type
package that is not installed) is not, because `lint:types` owns those.
`tsconfig.listing` is the other way round: it asks the project itself,
so a tree with no source is refused.

`tsconfig.projects` is held the same way, over a planted tracked tree.
The callers' rows are their own: tests/unit/test_types_lint.py,
tests/unit/test_tsconfig_dials.py and tests/unit/test_biome.py. The
canon's own scaffold stub is tests/repo/test_tsconfig.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, tracked, tsconfig
from tests.support import shared as support
from tests.support.tsconfig import STRICT, options

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task the rows report under, as a caller's name reaches the module.
TASK = "lint:tsconfig-dials"

SOURCE = "export const a = 1;\n"
GOOD = '{"compilerOptions": {"strict": true}, "include": ["src"]}\n'

# A tsconfig tsc cannot parse, and the diagnostic it raises for it.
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


def stand_in(tree: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    """Put a stand-in tsc alone on PATH: it notes each run, then does `body`."""
    stubs = tree / "stubs"
    stubs.mkdir()
    (stubs / "tsc").write_text(f"#!/bin/sh\necho run >> '{tree}/runs'\n{body}")
    (stubs / "tsc").chmod(0o755)
    monkeypatch.setenv("PATH", str(stubs))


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
    """One row per way a config is wrong; the diagnostic comes first."""
    plant(tree, config)
    detail = refusal().detail
    assert capfd.readouterr() == ("", "")
    assert detail[0].startswith(said), detail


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
    """The stand-in extends a file that does not exist, which is TS5083."""
    assert not (tree / "tsconfig.json").exists()
    detail = refusal().detail
    assert capfd.readouterr() == ("", "")
    assert detail[0].startswith("error TS5083:"), detail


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


def test_a_config_is_resolved_by_one_run_of_tsc(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run that prints the document is the run that judges the config."""
    plant(tree, GOOD)
    stand_in(tree, monkeypatch, 'printf "{}"\n')
    assert tsconfig.resolve("tsconfig.json") == b"{}"
    assert len((tree / "runs").read_text().splitlines()) == 1


def test_a_listing_names_the_projects_own_files(tree: Path) -> None:
    """Relative to the tsconfig, where `resolve` names none."""
    plant(tree, GOOD)
    document = decoded.as_object(
        decoded.load_json(tsconfig.listing("tsconfig.json")), "listing"
    )
    assert document["files"] == ["./src/a.ts"]
    resolved = decoded.as_object(
        decoded.load_json(tsconfig.resolve("tsconfig.json")), "resolved"
    )
    assert "files" not in resolved


def test_a_listing_of_a_project_with_no_source_is_refused(tree: Path) -> None:
    """The files are the tree's to give, so TS18003 is the refusal."""
    plant(tree, '{"include": ["nowhere"]}')
    with pytest.raises(
        findings.RefusedError, match=r"^tsconfig\.json does not resolve$"
    ) as raised:
        tsconfig.listing("tsconfig.json")
    assert raised.value.detail[0].startswith("error TS18003:"), raised.value.detail


def test_what_tsc_says_on_either_stream_is_shown(
    tree: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both streams, blank lines dropped, bytes that are not UTF-8 escaped."""
    plant(tree, GOOD)
    stand_in(
        tree,
        monkeypatch,
        "printf 'said\\n\\n  more\\n'\nprintf 'error \\377 planted\\n' >&2\nexit 1\n",
    )
    assert refusal().detail == ("said", "  more", "error \\xff planted")
    assert capfd.readouterr() == ("", "")


def test_a_tsc_that_cannot_start_is_refused_by_name(
    tree: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One on PATH whose interpreter is not there: found, and not started."""
    plant(tree, GOOD)
    tsc = tree / "bin" / "tsc"
    tsc.parent.mkdir()
    tsc.write_text("#!/no/such/node\n")
    tsc.chmod(0o755)
    track(tree)
    monkeypatch.setenv("PATH", support.git_only(tree / "bin"))
    tsconfig.require()
    with pytest.raises(findings.RefusedError) as raised:
        tsconfig.resolve("tsconfig.json")
    got = raised.value
    assert (got.status, str(got), got.subject) == (
        support.NOT_FOUND,
        "No such file or directory",
        "tsc",
    )


def test_tsc_missing_is_named(
    tree: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The refusal, its words, no subject and status 1; nothing said."""
    track(tree)
    monkeypatch.setenv("PATH", support.git_only(tree / "bin"))
    with pytest.raises(findings.RefusedError) as raised:
        tsconfig.require()
    refused = raised.value
    assert (str(refused), refused.detail, refused.subject, refused.status) == (
        "tsc missing from the belt",
        (support.lacks("typescript"),),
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
