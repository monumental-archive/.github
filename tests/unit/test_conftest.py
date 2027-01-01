"""The hooks every test runs under, each run on a planted test (#2177).

Each row plants a test with pytester and runs it in this process, with
a planted conftest that takes the three hooks from tests/conftest.py,
so the row sees each do its work: the environment cleared for a test
and for its file's import, and given back after; the working directory
held. One takes the fixture `hermetic` in their place, as the runner that
runs no hook around a test does (#3881). One takes the run's two as well:
the shims directory, the same for the whole run and gone after it (#3815).
The `flushed` fixture's rows run in this process: a line printed with
`flush=True` is kept, one printed bare is not, and the stand-in is standard
output only while the row runs.
"""

from __future__ import annotations

import functools
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import pinned

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

# What a hook in a linked worktree inherits, and any other job variable.
PLANTED = ("GIT_DIR", "GIT_INDEX_FILE", "ORG_PLANTED_BY_THE_JOB")
CONFTEST = """\
from tests.conftest import (
    pytest_collection,
    pytest_runtest_setup,
    pytest_runtest_teardown,
)
"""
# The one means a runner that runs no hook around a test has (#3881).
FIXTURE_CONFTEST = "from tests.conftest import hermetic\n"
RUN_CONFTEST = f"""\
{CONFTEST}
from tests.conftest import pytest_configure, pytest_unconfigure
"""


def test_a_variable_the_job_sets_never_reaches_a_test(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job's variables outside INHERITED: the planted test sees none of them.

    `GIT_DIR` and `GIT_INDEX_FILE` are what git hands a hook standing in
    a linked worktree (#857): a test that saw them would point its own
    git at the caller's index. `ORG_PLANTED_BY_THE_JOB` stands for any
    other variable a job sets.
    """
    pytester.makepyfile(
        test_reads="""
        import os


        def test_reads():
            planted = {"GIT_DIR", "GIT_INDEX_FILE", "ORG_PLANTED_BY_THE_JOB"}
            assert not planted & set(os.environ)
        """
    )
    pytester.makeconftest(CONFTEST)
    for name in PLANTED:
        monkeypatch.setenv(name, str(pytester.path / "leaked"))
    result = pytester.runpytest_inprocess()
    result.assert_outcomes(passed=1)


def test_without_the_hooks_the_variable_would_reach_it(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: the same test, with no conftest, sees the variable."""
    pytester.makepyfile(
        test_reads="""
        import os


        def test_reads():
            planted = {"GIT_DIR", "GIT_INDEX_FILE", "ORG_PLANTED_BY_THE_JOB"}
            assert not planted & set(os.environ)
        """
    )
    for name in PLANTED:
        monkeypatch.setenv(name, str(pytester.path / "leaked"))
    result = pytester.runpytest_inprocess()
    result.assert_outcomes(failed=1)


def test_without_the_hooks_the_fixture_clears_what_every_fixture_sees(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before another session fixture is set up, and until the last is gone.

    What mise named for another test's tree is forgotten with it, and the
    job's environment is back when the session ends (#3881).
    """
    pytester.makepyfile(
        test_reads="""
        import os

        import pytest

        from belt import pinned

        PLANTED = {"GIT_DIR", "GIT_INDEX_FILE", "ORG_PLANTED_BY_THE_JOB"}


        @pytest.fixture(scope="session", autouse=True)
        def a_fixture():
            assert not PLANTED & set(os.environ)
            yield
            assert not PLANTED & set(os.environ)


        def test_reads():
            assert not PLANTED & set(os.environ)
            assert pinned.toolchain.cache_info().currsize == 0
        """
    )
    pytester.makeconftest(FIXTURE_CONFTEST)
    monkeypatch.setattr(pinned, "toolchain", functools.cache(str.upper))
    pinned.toolchain("cargo")
    for name in PLANTED:
        monkeypatch.setenv(name, "leaked")
    result = pytester.runpytest_inprocess()
    result.assert_outcomes(passed=1)
    assert [os.environ[name] for name in PLANTED] == ["leaked"] * len(PLANTED)


@pytest.mark.parametrize(
    "workers",
    [pytest.param((), id="in process"), pytest.param(("-n", "2"), id="two workers")],
)
def test_a_job_variable_does_not_reach_a_test_files_import(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, workers: tuple[str, ...]
) -> None:
    """A test file's import, alone or in a worker, sees no job variable (#2886)."""
    pytester.makepyfile(
        test_reads="""
        import os

        AT_IMPORT = dict(os.environ)


        def test_reads():
            assert "ORG_PLANTED_BY_THE_JOB" not in AT_IMPORT
        """
    )
    pytester.makeconftest(CONFTEST)
    monkeypatch.setenv("ORG_PLANTED_BY_THE_JOB", "leaked")
    result = pytester.runpytest_inprocess(*workers)
    result.assert_outcomes(passed=1)


def test_the_environment_is_restored_after_collection(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run's own machinery keeps the job's variables (#2886).

    Collection alone, so no test's teardown restores them: a later
    pytest run in this process still reads its `PYTEST_ADDOPTS`.
    """
    pytester.makepyfile(test_reads="def test_reads():\n    pass\n")
    pytester.makeconftest(CONFTEST)
    monkeypatch.setenv("ORG_PLANTED_BY_THE_JOB", "kept")
    before = dict(os.environ)
    result = pytester.runpytest_inprocess("--collect-only", "-q")
    result.stdout.fnmatch_lines(["test_reads.py::test_reads"])
    assert dict(os.environ) == before


def test_a_run_has_one_shims_directory_and_takes_it_away(
    pytester: pytest.Pytester,
) -> None:
    """An import, a session fixture and each test see the one value (#3815)."""
    pytester.makepyfile(
        test_reads="""
        import os
        from pathlib import Path

        import pytest

        AT_IMPORT = os.environ["MISE_SHIMS_DIR"]


        @pytest.fixture(scope="session")
        def of_session():
            return os.environ["MISE_SHIMS_DIR"]


        @pytest.mark.parametrize("row", range(3))
        def test_reads(row, of_session):
            assert os.environ["MISE_SHIMS_DIR"] == of_session == AT_IMPORT
            assert Path(AT_IMPORT).is_dir()
            Path("seen").write_text(AT_IMPORT)
        """
    )
    pytester.makeconftest(RUN_CONFTEST)
    result = pytester.runpytest_inprocess()
    result.assert_outcomes(passed=3)
    assert not Path((pytester.path / "seen").read_text()).exists()


def test_a_test_that_leaves_the_directory_moved_fails_by_name(
    pytester: pytest.Pytester,
) -> None:
    """A planted test chdirs away: it errors at teardown, named."""
    pytester.makepyfile(
        test_moves="""
        import os
        import tempfile


        def test_moves():
            os.chdir(tempfile.gettempdir())
        """
    )
    pytester.makeconftest(CONFTEST)
    start = pytester.path
    result = pytester.runpytest_inprocess()
    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines([
        (
            "*test_moves.py::test_moves left the working directory at *"
            f" (the suite runs from {start}); take monkeypatch.chdir*"
        ),
    ])


def test_flushed_keeps_what_each_flush_saw(
    flushed: Callable[[], support.Flushed],
) -> None:
    """A flushed line is kept at its flush; a bare one is only written."""
    out = flushed()
    print("kept", flush=True)
    print("bare")
    assert sys.stdout is out
    assert out.at == ["kept\n"]
    assert out.getvalue() == "kept\nbare\n"


def test_flushed_is_installed_by_the_row(
    flushed: Callable[[], support.Flushed],
) -> None:
    """Until the row calls it, standard output is the capture's own."""
    before = sys.stdout
    out = flushed()
    assert before is not out
    assert sys.stdout is out
