"""The canon identity's one reader (#579; in the package since #2191).

`identity.field` is one field of the canon tree's
`security/identity.toml`, and refuses, by name, every identity it
cannot produce: no declaration, a declaration that is not TOML, a
field that is absent, empty or not a string. The refusal is
`IdentityError`, a kind of `findings.RefusedError` (#2706): each row
calls the reader and asserts its message. The canon tree is
belt/tree.py's `ROOT`, planted on the module.
"""

from typing import TYPE_CHECKING

import pytest

from belt import identity

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

DECLARED = 'owner = "monumental-archive"\nrepo = ".github"\nempty = ""\nnumber = 1\n'


@pytest.fixture
def declared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plant a canon tree with a declaration, as the package's tree.

    Returns:
        The declaration's path.

    """
    path = tmp_path / "security" / "identity.toml"
    path.parent.mkdir()
    path.write_text(DECLARED)
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    return path


@pytest.mark.usefixtures("declared")
def test_a_declared_field_is_its_value() -> None:
    """The string the declaration holds, and nothing around it."""
    assert identity.field("owner") == "monumental-archive"


@pytest.mark.usefixtures("declared")
def test_the_repository_is_the_owner_and_the_repo() -> None:
    """`repository()` joins the two declared fields with a slash."""
    assert identity.repository() == "monumental-archive/.github"


@pytest.mark.usefixtures("declared")
def test_the_repository_of_a_tree_handed_in_is_that_trees(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Both halves come from that tree, neither from the package's."""
    other = tmp_path_factory.mktemp("other")
    (other / "security").mkdir()
    (other / "security" / "identity.toml").write_text('owner = "o"\nrepo = "r"\n')
    assert identity.repository(other) == "o/r"


def test_a_repository_with_a_half_undeclared_is_refused(tmp_path: Path) -> None:
    """A missing `repo` is `field`'s refusal, never `owner/` (#579)."""
    (tmp_path / "security").mkdir()
    (tmp_path / "security" / "identity.toml").write_text('owner = "o"\n')
    with pytest.raises(identity.IdentityError, match=r"^field 'repo' missing from "):
        identity.repository(tmp_path)


@pytest.mark.parametrize("name", ["absent", "empty", "number"])
def test_a_field_that_is_not_a_declared_string_is_refused(
    declared: Path, name: str
) -> None:
    """Absent, empty or not a string: never a default (#579)."""
    with pytest.raises(identity.IdentityError) as refused:
        identity.field(name)
    assert str(refused.value) == (
        f"field '{name}' missing from {declared} — declare it; a task never"
        " defaults an identity (#579)"
    )
    assert (refused.value.subject, refused.value.status) == ("", 1)


def test_a_missing_declaration_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tree carrying the belt owes the declaration."""
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    with pytest.raises(identity.IdentityError) as refused:
        identity.field("owner")
    path = tmp_path / "security" / "identity.toml"
    assert str(refused.value) == (
        f"{path} missing — a tree carrying the belt owes the identity"
        " declaration (#579)"
    )


def test_a_declaration_that_is_not_toml_is_refused(declared: Path) -> None:
    """A broken file is named, never read as an absent field."""
    declared.write_text('owner = "\n')
    with pytest.raises(identity.IdentityError) as refused:
        identity.field("owner")
    assert refused.value.subject == str(declared)


@pytest.mark.usefixtures("declared")
def test_a_tree_handed_in_is_read_in_place_of_the_packages(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """`field(name, canon)` reads that tree's declaration, not the package's."""
    other = tmp_path_factory.mktemp("other")
    (other / "security").mkdir()
    (other / "security" / "identity.toml").write_text('repo = "other"\n')
    assert identity.field("repo", other) == "other"


def test_a_tree_tracking_the_declaration_is_the_canon(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`is_canon()` asks git of the working directory (#738)."""
    (tmp_path / "security").mkdir()
    (tmp_path / "security" / "identity.toml").write_text(DECLARED)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert identity.is_canon()


def test_an_untracked_declaration_makes_no_canon(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On disk and untracked, the declaration is not the tree's (#2013)."""
    track(tmp_path)
    (tmp_path / "security").mkdir()
    (tmp_path / "security" / "identity.toml").write_text(DECLARED)
    monkeypatch.chdir(tmp_path)
    assert not identity.is_canon()
