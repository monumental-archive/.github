"""belt.testing.property_runner, as properties (#1696, #2177).

The example rows over the runner and its stand-in pytest are
`test_property_runner.py`'s; these are the properties.

- Judgment (J): a run holds only where the collection and the run both
  did, and the audit's seed is the one given or a fresh one, said (#3663).
- Refusal (R): any argument list that names no profile and a file is
  a usage error, exit 2, never a traceback.
- Invariance (V): for any n, the shards 1/n to n/n partition the files:
  every file in exactly one, whatever order the files were listed in
  (#1631); a named shard runs on one worker.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import types
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, launcher, tree
from belt.testing import property_runner
from tests.support import shared as support
from tests.support.ended import ended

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


# The command line every run takes, each part drawn there or left out.
@given(
    profile=st.sampled_from(sorted(property_runner.LABELS)),
    count=st.none() | st.integers(0, 16),
    files=st.integers(1, 6),
    seed=st.none() | st.integers(0, 2**64),
    report=st.none() | st.just(Path("reports/x.pytest.xml")),
)
def test_every_run_takes_the_belt_config_and_its_plugin(
    *,
    profile: str,
    count: int | None,
    files: int,
    seed: int | None,
    report: Path | None,
) -> None:
    """The belt's own arguments, then a seed, workers and a report where named."""
    names = [Path(f"prop_{i}.py") for i in range(files)]
    argv = property_runner.arguments(
        profile, names, seed=seed, count=count, report=report
    )
    assert argv[:6] == [
        "-c",
        str(tree.MISE / "pytest.toml"),
        "--rootdir",
        str(Path.cwd()),
        "-o",
        f"pythonpath={tree.ROOT}",
    ]
    assert argv[6:8] == ["-p", property_runner.PLUGIN]
    want = [f"--hypothesis-profile={profile}", "-q"]
    if seed is not None:
        want += [f"--hypothesis-seed={seed}", "--durations=10"]
    if count is not None:
        # At least one worker, at most a file each.
        want += ["-n", str(min(max(count, 1), files))]
    if report is not None:
        want += ["--junitxml", str(report), "-o", "junit_family=xunit1"]
    assert argv[8:] == [*want, *(str(name) for name in names)]


class Plugin(types.ModuleType):
    """The plugin as the runner reads it after a collection: its refusals."""

    def __init__(self, refused: list[str]) -> None:
        """Hold what the collection refused."""
        super().__init__(property_runner.PLUGIN)
        self.REFUSED = refused


LINE = st.from_regex(r"[a-z]{1,4}\.py: [a-z]{1,8}", fullmatch=True)


# A whole run: what the collection says, what the run says, and the seed.
@given(
    profile=st.sampled_from(sorted(property_runner.LABELS)),
    named=st.none() | st.text(max_size=4) | st.integers(0, 2**64).map(str),
    refused=st.lists(LINE, max_size=2),
    ends=st.tuples(st.integers(0, 5), st.integers(0, 5)),
)
@example(profile="audit", named="²", refused=[], ends=(0, 1))
def test_a_run_holds_only_what_collected_and_held(
    *, profile: str, named: str | None, refused: list[str], ends: tuple[int, int]
) -> None:
    """0 where both ended 0 with no refusal; each other end said by name."""
    label = property_runner.LABELS[profile]
    calls: list[list[str]] = []

    def stand_in(argv: list[str]) -> int:
        calls.append(argv)
        return ends[len(calls) - 1]

    def storage(*, prefix: str) -> str:
        return f"/scratch/{prefix}x"

    environ = {} if named is None else {property_runner.SEED: named}
    with pytest.MonkeyPatch.context() as patched:
        patched.setitem(sys.modules, property_runner.PLUGIN, Plugin(refused))
        patched.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
        patched.setattr(tempfile, "mkdtemp", storage)
        # What a run sets for the workers it starts is put back.
        for name in (property_runner.STORAGE, "PYTHONDONTWRITEBYTECODE"):
            patched.setenv(name, "")
        done = ended(
            label,
            lambda: property_runner.run(
                profile, [Path("prop_x.py")], environ, pytest_main=stand_in
            ),
        )
    collected, held = ends
    clean = not refused and collected == 0
    assert done.status == (0 if clean and held == 0 else 1)
    assert "--collect-only" in calls[0]
    assert len(calls) == (2 if clean else 1)
    if refused:
        assert done.err == "".join(f"{label}: {line}\n" for line in refused)
    elif collected:
        said = f"pytest could not collect the files (exit {collected})"
        assert done.err == f"{label}: {said}\n"
    seeds = [word for word in calls[-1] if word.startswith("--hypothesis-seed=")]
    if profile == "gate" or not clean:
        assert seeds == []
        return
    [seed] = seeds
    number = seed.partition("=")[2]
    if named is not None and named.isdecimal():
        assert int(number) == int(named)
    assert f"seed {number} (reproduce: {property_runner.SEED}={number})" in done.out
    assert (f"seed {number} — commit" in done.err) is (held != 0)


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
