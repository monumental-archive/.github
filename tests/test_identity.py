"""The canon identity's one reader (#579; in the package since #2191).

`belt identity FIELD` prints one field of
`${ORG_CANON_DIR}/security/identity.toml`, and refuses, by name, every
identity it cannot produce: no belt, no declaration, a declaration that
is not TOML, a field that is absent, empty or not a string. Each row
calls the command in process and asserts its message.
"""

from typing import TYPE_CHECKING

import pytest

from belt import identity
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:canon-pins"
DECLARED = 'owner = "monumental-archive"\nrepo = ".github"\nempty = ""\nnumber = 1\n'


@fixture
def _named(as_task: Callable[[str], None]) -> None:
    """Name the task the reader's findings are written for."""
    as_task(TASK)


@fixture
def declared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plant a canon tree with a declaration, named by ORG_CANON_DIR.

    Returns:
        The declaration's path.

    """
    path = tmp_path / "security" / "identity.toml"
    path.parent.mkdir()
    path.write_text(DECLARED)
    monkeypatch.setenv("ORG_CANON_DIR", str(tmp_path))
    return path


@pytest.mark.usefixtures("_named", "declared")
def test_a_declared_field_is_printed(capfd: pytest.CaptureFixture[str]) -> None:
    """The value alone, on stdout."""
    assert identity.main(["repo"]) == 0
    assert capfd.readouterr() == (".github\n", "")


@pytest.mark.usefixtures("_named", "declared")
def test_the_package_reads_the_same_field() -> None:
    """`field` is the reader the command prints."""
    assert identity.field("owner") == "monumental-archive"


@pytest.mark.usefixtures("_named")
@pytest.mark.parametrize("name", ["absent", "empty", "number"])
def test_a_field_that_is_not_a_declared_string_is_refused(
    declared: Path, name: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Absent, empty or not a string: never a default (#579)."""
    assert identity.main([name]) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: field '{name}' missing from {declared} — declare it; a task"
            " never defaults an identity (#579)\n"
        ),
    )


@pytest.mark.usefixtures("_named")
def test_a_missing_declaration_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A tree carrying the belt owes the declaration."""
    monkeypatch.setenv("ORG_CANON_DIR", str(tmp_path))
    assert identity.main(["owner"]) == 1
    path = tmp_path / "security" / "identity.toml"
    assert capfd.readouterr().err == (
        f"{TASK}: {path} missing — a tree carrying the belt owes the identity"
        " declaration (#579)\n"
    )


@pytest.mark.usefixtures("_named")
def test_a_declaration_that_is_not_toml_is_refused(
    declared: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A broken file is named, never read as an absent field."""
    declared.write_text('owner = "\n')
    assert identity.main(["owner"]) == 1
    err = capfd.readouterr().err
    assert err.startswith(f"{TASK}: {declared} is not TOML: ")


@pytest.mark.usefixtures("_named")
@pytest.mark.parametrize("value", [None, ""])
def test_no_belt_is_refused(
    value: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """ORG_CANON_DIR unset or empty names the belt's two set-ups."""
    if value is None:
        monkeypatch.delenv("ORG_CANON_DIR", raising=False)
    else:
        monkeypatch.setenv("ORG_CANON_DIR", value)
    assert identity.main(["owner"]) == 1
    assert capfd.readouterr().err == (
        f"{TASK}: ORG_CANON_DIR unset — no belt (CI: MISE_GLOBAL_CONFIG_FILE;"
        " local: lefthook run post-checkout)\n"
    )


def test_the_help_is_argparses(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help` names the command, what it does and its one argument."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        identity.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt identity [-h] field\n\n"
            "Print one field of the canon identity\n\n"
            "positional arguments:\n"
            "  field       a key of security/identity.toml\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


def test_no_field_is_a_usage_error() -> None:
    """Argparse's own refusal, and its status."""
    with pytest.raises(SystemExit) as stopped:
        identity.main([])
    assert stopped.value.code == support.USAGE


def test_a_tree_handed_in_is_read_without_the_environment(
    declared: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`field(name, canon)` reads that tree's declaration, whatever is stated."""
    monkeypatch.delenv("ORG_CANON_DIR")
    assert identity.field("repo", declared.parent.parent) == ".github"
