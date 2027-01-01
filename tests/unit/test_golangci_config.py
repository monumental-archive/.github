"""golangci_config.py: the org's Go lint policy and a module's own bans (#3864).

Each row composes from the delivered mise/golangci-org.yml itself. The parts
as `lint:go` hands them on are test_go_lint.py's; here are the forms each part
is refused in, and the tree a module's file is read from. What golangci-lint
makes of the result is tests/repo/test_go_lint.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, go_modules, golangci_config

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

MODULE = "example.com/it"
FORBID = "linters.settings.forbidigo.forbid"
RULES = "linters.settings.depguard.rules"
ENTRIES = "linters.exclusions.rules"


@pytest.fixture
def tree(tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stand a row in a repository whose every module is MODULE.

    Returns:
        Its directory.

    """
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(go_modules, "module_path", lambda _directory: MODULE)
    return tmp_path


def refused(tree: Path, track: support.Track, text: bytes) -> findings.RefusedError:
    """Compose the config of a module whose file is refused, in `a/`.

    Returns:
        The refusal.

    """
    (tree / "a").mkdir()
    (tree / "a" / ".golangci.yml").write_bytes(text)
    track(tree)
    with pytest.raises(findings.RefusedError) as found:
        golangci_config.module("a")
    return found.value


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (
            "linters: {settings: {forbidigo: {forbid: ^a$}}}",
            f"{FORBID} is not a list",
        ),
        ("linters: {settings: {depguard: {rules: [a]}}}", f"{RULES} is not an object"),
        (
            "linters: {settings: {depguard: {rules: {a: 1}}}}",
            f"{RULES}.a is not an object",
        ),
        *(
            (
                f"linters: {{settings: {{depguard: {{rules: {{{name}: {{}}}}}}}}}}",
                (
                    f"{RULES}.{name} is a name golangci-lint reads as another: it is"
                    " to be in lower case, with no dot"
                ),
            )
            for name in ("Stdlib", "stdlib.files", "a.b")
        ),
        ("linters: {exclusions: {rules: {a: 1}}}", f"{ENTRIES} is not a list"),
        ("linters: {exclusions: {rules: [a]}}", f"{ENTRIES}[0] is not an object"),
        *(
            (
                (
                    "linters: {exclusions: {rules: [{path: a, linters: [forbidigo]},"
                    f" {{path: a{linters}}}]}}}}"
                ),
                (
                    f"{ENTRIES}[1] is to name forbidigo alone in its `linters`: no"
                    " other linter's finding is excluded by a module"
                ),
            )
            for linters in ("", ", linters: []", ", linters: [forbidigo, gosec]")
        ),
        (
            "linters: {exclusions: {rules: [{linters: [forbidigo]}]}}",
            f"{ENTRIES}[0].path is not a string",
        ),
        (
            "linters: {exclusions: {rules: [{path: '', linters: [forbidigo]}]}}",
            f"{ENTRIES}[0].path is empty",
        ),
        ("# \xff", "not UTF-8: byte 2 cannot be decoded"),
        ("", "the document is not an object"),
    ],
)
def test_a_part_in_another_form_is_refused_on_the_file(
    tree: Path, track: support.Track, text: str, said: str
) -> None:
    """In words that name where, whatever reader refused it."""
    found = refused(tree, track, text.encode("latin-1"))
    assert (str(found), found.subject) == (said, "a/.golangci.yml")


def test_a_key_is_the_path_to_it_and_not_its_dotted_spelling(
    tree: Path, track: support.Track
) -> None:
    """Every key that is no part, in the file's order; one spelt as a part too."""
    text = (
        "linters.exclusions.rules: []\n"
        "linters: {settings: {gosec: {}, forbidigo: {forbid: [], analyze-types:"
        " false}}, default: none}\nformatters:\n"
    )
    (tree / ".golangci.yml").write_text(text)
    track(tree)
    keys = (
        "linters.exclusions.rules",
        "linters.settings.gosec",
        "linters.settings.forbidigo.analyze-types",
        "linters.default",
        "formatters",
    )
    with pytest.RaisesGroup(
        *[findings.RefusedError] * len(keys),
        match=r"^\.golangci\.yml holds the org's policy$",
    ) as group:
        golangci_config.module(".")
    assert [str(each).split(" is ")[0] for each in group.value.exceptions] == [*keys]


@pytest.mark.parametrize(
    "text",
    [
        "{}",
        "linters: {settings: {forbidigo: {forbid: []}}}",
        "linters: {settings: {depguard: {rules: {}}}, exclusions: {rules: []}}",
    ],
)
def test_a_part_with_nothing_in_it_leaves_the_policy(
    tree: Path, track: support.Track, text: str
) -> None:
    """No pattern above all: forbidigo on with none would ban every print."""
    (tree / ".golangci.yml").write_text(text)
    policy = golangci_config.module(".")
    track(tree)
    assert golangci_config.module(".") == policy


def test_only_a_tracked_file_beside_the_go_mod_is_the_module_s(
    tree: Path, track: support.Track
) -> None:
    """The parent's is never taken, nor one that is not tracked."""
    (tree / ".golangci.yml").write_text("version: 2\n")
    track(tree)
    (tree / "a").mkdir()
    (tree / "a" / ".golangci.yml").write_text("version: 2\n")
    assert golangci_config.module("a") == golangci_config.module("b")


@pytest.mark.usefixtures("tree")
def test_how_a_run_behaves_is_stated_whole() -> None:
    """A path is the module's, and no run waits for another (#3995)."""
    composed = decoded.as_object(decoded.load_json(golangci_config.module(".")), "it")
    assert composed["run"] == {
        "relative-path-mode": "gomod",
        "allow-parallel-runners": True,
    }


def test_a_path_is_filled_as_text_and_never_as_yaml() -> None:
    """A go.mod can quote its module's path, and hold what ends a string."""
    path = 'a": #\\b'
    filled = golangci_config.policy(path)
    gofumpt = golangci_config.under(filled, ("formatters", "settings", "gofumpt"))
    assert gofumpt["module-path"] == path


def test_a_key_of_the_policy_that_is_no_table_is_named() -> None:
    """In the words of the reader."""
    with pytest.raises(decoded.UndecodableError, match=r"^b is not an object$"):
        golangci_config.under({"a": {"b": 1}}, ("a", "b"))
