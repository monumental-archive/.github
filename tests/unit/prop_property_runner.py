"""belt.testing.property_runner, as properties (#1696, #2177).

The example rows over the runner and its stand-in pytest are
`test_property_runner.py`'s; these are the properties.

- Refusal (R): any argument list that names no profile and a file is
  a usage error, exit 2, never a traceback.
- Invariance (V): for any n, the shards 1/n to n/n partition the files:
  every file in exactly one, whatever order the files were listed in
  (#1631); a named shard runs on one worker.
- Invariance (V): the one report a shard keeps gives each file the time
  its own process reported, whatever the file is named (#3780).
"""

from __future__ import annotations

import contextlib
import html
import io
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, launcher, shard_times, tree
from belt.testing import property_runner
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable


def recorder(
    seen: list[tuple[list[Path], dict[str, str]]],
) -> Callable[[str, list[Path], dict[str, str]], int]:
    """Stand in for the run itself, recording what each call was handed.

    Returns:
        The stand-in: it appends its files and environment to `seen`.

    """

    def record(profile: str, files: list[Path], environ: dict[str, str]) -> int:
        del profile
        seen.append((files, environ))
        return 0

    return record


def nothing_run(profile: str, files: list[Path], environ: dict[str, str]) -> int:
    """Stand in for the run itself, running nothing.

    Returns:
        0, as a run that held.

    """
    del profile, files, environ
    return 0


def sharded(spec: str) -> bool:
    """Tell whether a value names a shard, or tries to.

    Returns:
        False for empty and 1/1, which leave the run unsharded.

    """
    return spec not in {"", "1/1"}


# The command line every run takes.
@given(st.integers(1, 16), st.integers(1, 6))
def test_every_run_takes_the_belt_config_and_its_plugin(count: int, files: int) -> None:
    """Every belt run's arguments, the plugin, the profile; workers capped."""
    names = [Path(f"prop_{i}.py") for i in range(files)]
    argv = property_runner.arguments("gate", names, seed=None, count=count, report=None)
    assert argv[:6] == [
        "-c",
        str(tree.MISE / "pytest.toml"),
        "--rootdir",
        str(Path.cwd()),
        "-o",
        f"pythonpath={tree.ROOT}",
    ]
    assert argv[6:8] == ["-p", property_runner.PLUGIN]
    assert "--hypothesis-profile=gate" in argv
    assert argv[-files:] == [str(n) for n in names]
    assert argv[argv.index("-n") + 1] == str(min(count, files))


@given(
    times=st.dictionaries(
        st.text(st.characters(exclude_categories=["C", "Z"]), min_size=1, max_size=8),
        st.floats(min_value=0, max_value=1e6),
        max_size=4,
    ),
    died=st.booleans(),
)
@example(times={"a&b<c>\"d'.py": 0.25}, died=True)
def test_the_joined_report_keeps_every_file_s_time(
    times: dict[str, float], *, died: bool
) -> None:
    """V: a report a file, and one that never came: each time, and no more."""
    with tempfile.TemporaryDirectory() as scratch:
        reports = [Path(scratch) / f"{i}.xml" for i in range(len(times) + died)]
        for report, (file, seconds) in zip(reports, times.items(), strict=False):
            named = html.escape(file)
            report.write_text(f'<a><testcase file="{named}" time="{seconds}"/></a>')
        joined = Path(scratch) / "joined.xml"
        property_runner.join(reports, joined)
        assert shard_times.pytest_report(joined) == times


@given(st.text(max_size=4))
@example("²")
@example("¹")
def test_workers_are_a_positive_number_or_the_cores(named: str) -> None:
    """ORG_TEST_WORKERS when positive digits, else the cores, at most eight."""
    got = property_runner.workers({property_runner.WORKERS: named})
    if named.isdecimal() and int(named) > 0:
        assert got == int(named)
    else:
        assert got == min(os.cpu_count() or 1, property_runner.MAX_WORKERS)


def unlabelled(word: str) -> bool:
    """Tell whether a word is not a profile's name.

    Returns:
        True when it is none.

    """
    return word not in property_runner.LABELS


# Arguments and shards, the run itself a stand-in.
@given(
    st.one_of(
        st.lists(st.text(max_size=6).filter(support.not_help), max_size=1),
        st.lists(
            st.text(max_size=6).filter(unlabelled).filter(support.not_help),
            min_size=2,
            max_size=4,
        ),
    )
)
def test_a_usage_error_is_two(argv: list[str]) -> None:
    """R: argparse's exit 2 with its usage, and nothing run."""
    err = io.StringIO()
    with pytest.MonkeyPatch.context() as patched, contextlib.redirect_stderr(err):
        patched.setattr(property_runner, "run", nothing_run)
        with pytest.raises(SystemExit) as ended:
            property_runner.main(argv)
    assert ended.value.code == support.USAGE
    assert err.getvalue().startswith("usage: belt property-runner ")


@given(
    st.lists(
        st.from_regex(r"[a-z]{1,4}/prop_[a-z]{1,6}\.py", fullmatch=True),
        unique=True,
        min_size=1,
        max_size=12,
    ),
    st.integers(1, 6),
)
def test_the_shards_partition_the_files(files: list[str], n: int) -> None:
    """V: 1/n to n/n run every file once, listed in any order, one worker each."""
    chosen: list[str] = []
    for k in range(1, n + 1):
        seen: list[tuple[list[Path], dict[str, str]]] = []
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(property_runner, "run", recorder(seen))
            patched.setenv("ORG_SHARD", f"{k}/{n}")
            patched.setenv("ORG_SHARD_REPORTS", "")
            patched.setenv("ORG_FINDINGS", "")
            status = property_runner.main(["gate", *reversed(files)])
        assert status == 0
        if seen:
            mine, environ = seen[0]
            chosen += [str(f) for f in mine]
            if n > 1:
                assert environ[property_runner.WORKERS] == "1"
    assert sorted(chosen) == sorted(files)


@given(
    st.text(
        st.characters(exclude_characters="\x00", exclude_categories=["Cs"]),
        max_size=6,
    ).filter(sharded)
)
def test_a_malformed_shard_is_refused_by_name(spec: str) -> None:
    """R: a value that is not k/n is exit 2, the value named; k/n is read."""
    err = io.StringIO()
    with pytest.MonkeyPatch.context() as patched, contextlib.redirect_stderr(err):
        patched.setattr(property_runner, "run", nothing_run)
        patched.setenv("ORG_SHARD", spec)
        patched.setenv("ORG_SHARD_REPORTS", "")
        patched.setenv("ORG_FINDINGS", "")
        status = launcher.ended(lambda: property_runner.main(["gate", "prop_x.py"]))
    if status == property_runner.EXIT_USAGE:
        refusal = findings.RefusedError(
            f"ORG_SHARD={spec!r} is not a shard (k/n, 1 <= k <= n)"
        )
        assert err.getvalue() == f"{refusal.said()}\n"
    else:
        assert (status, err.getvalue()) == (0, "")
