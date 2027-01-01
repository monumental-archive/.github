"""`belt python-properties`, called in this process (#1332, #2191, #2706).

What the command decides before the runner, and the runner it starts:
a property file is one named `prop_*.py`; with none tracked it skips by
the task's name; the gate holds the line that no other file imports
Hypothesis, raising the refusal the launcher writes; otherwise the
runner starts on the environment with every property file, and its
status is the command's. The environment is a stand-in:
`pytest_env.python`'s own refusals are its rows' (test_pytest_env.py).
The rows that run real properties are
tests/repo/test_python_properties.py's.
"""

import dataclasses
import os
import re
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import findings, launcher, pytest_env, python_properties
from belt.no_repository import NO_REPOSITORY
from belt.skipped import Skip
from belt.tree import ROOT
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

GATE = "test:python-properties"
AUDIT = "audit:python-properties"
FUZZ = "audit:python-fuzz"

HOLDS = """\
from hypothesis import given, strategies as st


@given(st.integers())
def test_double_is_even(n):
    assert (2 * n) % 2 == 0
"""

NO_PROPERTY = """\
def test_plain():
    assert True
"""
# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"


@pytest.mark.parametrize(
    ("path", "held"),
    [
        ("prop_x.py", True),
        ("tests/deep/prop_x.py", True),
        ("tests/prop_x/test_y.py", False),
        ("tests/prop_x.pyi", False),
        ("tests/x_prop_y.py", False),
    ],
)
def test_a_property_file_is_named_prop_py(path: str, *, held: bool) -> None:
    """The file's own name, wherever it sits, is `prop_*.py`."""
    assert python_properties.is_property(path) is held


# The stand-in environment: it records what it was started with.
VENV_STUB = """\
#!/bin/sh
printf '%s\\n' "$@" > "$STUB_LOG"
printf '%s\\n' "$GIT_DIR" "$GIT_INDEX_FILE" > "$STUB_LOG.git"
exit "$STUB_STATUS"
"""
LEAK_REMEDY = (
    "  property tests live in prop_*.py, so the ordinary suites run with"
    " nothing installed\n"
)


@dataclasses.dataclass(frozen=True)
class Front:
    """One in-process call's outcome."""

    status: int
    out: str
    err: str
    checks: list[str]
    started: list[str]


class FrontCall(Protocol):
    """The `front` fixture's caller."""

    def __call__(
        self,
        profile: str,
        files: dict[str, str],
        *,
        refuse: bool = False,
        status: int = 0,
    ) -> Front:
        """Call the command in a planted tree."""
        ...


@pytest.fixture
def front(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> FrontCall:
    """Give a row the command, called in a planted tree over a stand-in environment.

    Returns:
        A caller: `front(profile, files, refuse=..., status=...)`, where
        `refuse` makes the environment answer None, and `status` is the
        stand-in runner's exit.

    """

    def call(
        profile: str,
        files: dict[str, str],
        *,
        refuse: bool = False,
        status: int = 0,
    ) -> Front:
        tree = tmp_path / "repo"
        for name, text in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        tree.mkdir(exist_ok=True)
        track(tree)
        venv = store.plant(tmp_path / "python", VENV_STUB)
        log = tmp_path / "started.log"
        checks: list[str] = []

        def python(*, subject: str = "") -> str:
            checks.append(subject)
            if refuse:
                raise findings.RefusedError(PLANTED)
            return str(venv)

        monkeypatch.setattr(pytest_env, "python", python)
        monkeypatch.setenv("STUB_LOG", str(log))
        monkeypatch.setenv("STUB_STATUS", str(status))
        monkeypatch.delenv("MISE_TASK_NAME", raising=False)
        monkeypatch.chdir(tree)
        got = launcher.ended(lambda: python_properties.main([profile]))
        out, err = capfd.readouterr()
        started = log.read_text().splitlines() if log.exists() else []
        return Front(status=got, out=out, err=err, checks=checks, started=started)

    return call


@pytest.mark.parametrize(
    ("profile", "label"), [("gate", GATE), ("audit", AUDIT), ("fuzz", FUZZ)]
)
@pytest.mark.parametrize(
    "files",
    [
        {"myprop_x.py": HOLDS, "vendor/prop_v.py": HOLDS},
        {"test_x.py": NO_PROPERTY},
        {},
    ],
    ids=["none named prop_", "no property file", "nothing tracked"],
)
def test_no_file_named_prop_skips_clean_by_name(
    profile: str, label: str, files: dict[str, str], front: FrontCall
) -> None:
    """No tracked file named `prop_*.py`, a vendored one aside: skipped."""
    done = front(profile, files)
    assert (done.status, done.out, done.err) == (
        0,
        f"{label}: no prop_*.py tracked, skipped\n",
        "",
    )
    assert done.checks == []


def test_the_runner_starts_on_the_environment_with_every_property_file(
    front: FrontCall,
) -> None:
    """Every prop_*.py at any depth, outside vendor/, to the runner, in order."""
    done = front(
        "gate",
        {
            "prop_a.py": HOLDS,
            "pkg/deep/prop_b.py": HOLDS,
            "pkg/myprop_c.py": NO_PROPERTY,
            "vendor/prop_v.py": HOLDS,
            "belt/testing/property_profiles.py": HOLDS,
            "test_x.py": f"SOURCE = {HOLDS!r}\n",
        },
    )
    assert (done.status, done.err) == (0, "")
    assert done.checks == [""]
    assert done.started == [
        "-I",
        str(ROOT),
        "property-runner",
        "gate",
        "pkg/deep/prop_b.py",
        "prop_a.py",
    ]
    assert os.environ["MISE_TASK_NAME"] == GATE


@pytest.mark.parametrize("profile", ["gate", "audit", "fuzz"])
def test_the_runner_is_given_git_s_variables_naming_no_repository(
    profile: str, front: FrontCall, tmp_path: Path
) -> None:
    """Every process it runs a property in inherits them (#3943)."""
    assert front(profile, {"prop_a.py": HOLDS}).status == 0
    given = (tmp_path / "started.log.git").read_text().splitlines()
    assert given == [*NO_REPOSITORY.values()]


@pytest.mark.parametrize("status", [1, 2])
def test_the_runners_status_is_the_commands(status: int, front: FrontCall) -> None:
    """A failed run, or the runner's usage error, is this command's status."""
    done = front("audit", {"prop_a.py": HOLDS}, status=status)
    assert done.status == status
    assert done.started[2:] == ["property-runner", "audit", "prop_a.py"]


def test_an_environment_refused_starts_no_runner(front: FrontCall) -> None:
    """The environment's refusal is red, and nothing runs."""
    done = front("gate", {"prop_a.py": HOLDS}, refuse=True)
    assert (done.status, done.started, done.checks) == (1, [], [""])


def test_an_environment_no_python3_builds_is_refused_in_its_words(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The refusal itself, under the task's name and no subject."""
    tree = tmp_path / "repo"
    tree.mkdir()
    (tree / "prop_a.py").write_text(HOLDS)
    track(tree)
    monkeypatch.chdir(tree)
    monkeypatch.setenv("MISE_TASK_NAME", GATE)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    assert launcher.ended(lambda: python_properties.main(["gate"])) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"{GATE}: python3 missing — the pytest environment is built on the"
            " belt's python pin; run: mise install\n"
        ),
    )


def test_an_ordinary_importer_is_red_by_name(front: FrontCall) -> None:
    """A test and a helper that import Hypothesis: each named, nothing run."""
    done = front(
        "gate",
        {
            "prop_a.py": HOLDS,
            "pkg/test_leak.py": HOLDS,
            "helper.py": "def f():\n    import hypothesis\n",
        },
    )
    assert (done.status, done.out, done.started, done.checks) == (1, "", [], [])
    assert done.err == (
        "test:python-properties: these import Hypothesis (or cannot be read)"
        " but are not prop_*.py files:\n"
        "  helper.py\n"
        "  pkg/test_leak.py\n" + LEAK_REMEDY
    )


def test_an_ordinary_importer_raises_the_refusal(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate raises it, for the launcher to write: each file, the remedy."""
    (tmp_path / "prop_a.py").write_text(HOLDS)
    (tmp_path / "test_leak.py").write_text(HOLDS)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    with pytest.raises(findings.RefusedError) as refused:
        python_properties.main(["gate"])
    got = refused.value
    assert (str(got), got.detail, got.subject, got.status, got.task) == (
        "these import Hypothesis (or cannot be read) but are not prop_*.py files:",
        ("test_leak.py", python_properties.REMEDY),
        "",
        1,
        GATE,
    )


def test_an_unreadable_python_file_is_red_with_its_reason(
    front: FrontCall,
) -> None:
    """A tracked .py that does not parse cannot be cleared."""
    done = front("gate", {"prop_a.py": HOLDS, "broken.py": "def (:\n"})
    assert done.status == 1
    assert re.fullmatch(
        r"test:python-properties: these import Hypothesis \(or cannot be read\)"
        r" but are not prop_\*\.py files:\n"
        r"  broken\.py \(could not be read: invalid syntax[^\n]*\)\n"
        + re.escape(LEAK_REMEDY),
        done.err,
    )


@pytest.mark.parametrize("profile", ["audit", "fuzz"])
def test_the_deep_tests_do_not_hold_the_line(profile: str, front: FrontCall) -> None:
    """They run the properties; the importer line is the gate's."""
    done = front(profile, {"prop_a.py": HOLDS, "test_leak.py": HOLDS})
    assert (done.status, done.err) == (0, "")
    assert done.started[2:] == ["property-runner", profile, "prop_a.py"]


def test_a_profile_that_is_neither_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Only gate, audit and fuzz: anything else is argparse's 2, named."""
    with pytest.raises(SystemExit) as ended:
        python_properties.main(["weekly"])
    assert ended.value.code == support.USAGE
    assert capfd.readouterr().err == (
        "usage: belt python-properties [-h] {gate,audit,fuzz}\n"
        "belt python-properties: error: argument profile: invalid choice:"
        " 'weekly' (choose from 'gate', 'audit', 'fuzz')\n"
    )


def test_the_tracked_property_files_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): what the command works on, or its skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert python_properties.property_files() == Skip("no prop_*.py tracked")
    planted = tmp_path / "pkg/prop_x.py"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("")
    track(tmp_path)
    assert python_properties.property_files() == ["pkg/prop_x.py"]
