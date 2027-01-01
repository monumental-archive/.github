"""The paths `belt/no_repository.py` names can never be made (#3943)."""

from pathlib import Path

import pytest

from belt import no_repository


def test_git_dir_is_below_a_regular_file() -> None:
    """The module's own file, which a reader of git's message then opens."""
    above = Path(no_repository.GIT_DIR).parent
    assert above.is_file()
    assert above == Path(no_repository.__file__).resolve()
    with pytest.raises(NotADirectoryError):
        Path(no_repository.GIT_DIR).mkdir()


def test_the_index_is_below_git_dir() -> None:
    """And the two are all that is set."""
    assert {
        "GIT_DIR": no_repository.GIT_DIR,
        "GIT_INDEX_FILE": str(Path(no_repository.GIT_DIR, "index")),
    } == no_repository.NO_REPOSITORY
