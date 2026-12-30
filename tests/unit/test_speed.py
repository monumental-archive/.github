"""Rows for `belt speed`: a repository against its last release (#3296).

Each row plants a repository with one release, a program or a server in both
trees, and on a PATH of its own a stand-in mise, which notes where it ran and
what it was asked and builds nothing: the trees track what they would build.

THE COUNT IS THE ROW'S OWN too: a stand-in Valgrind runs the program it is
given and says the next count in the file beside it, or 100. The belt's own
is run in tests/repo/test_speed.py.

THE CLOCK IS THE ROW'S OWN: a file of seconds, and the time is their sum. A
program takes as long as what it adds to the file, so no row waits for a time
to pass, and every figure is exact. The servers are real processes, started
bare as anywhere but on Linux (tests/support/sessions.py). A real mise, a real
clock and a real scope are tests/repo/test_speed.py's.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, session, speed, tracked
from belt.skipped import Skip
from tests.support import sessions, standins
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    import contextlib
    from collections.abc import Callable

    from belt import limits

TASK = "audit:speed"
TAG = "v1.0.0"

MISE = """#!/bin/sh
[ "$1" = -C ] || exit 64
cd "$2" && shift 2
printf '%s|%s|%s\\n' "$(pwd -P)" "$*" "${MISE_TRUSTED_CONFIG_PATHS-none}" >> "${BUILDS}"
echo "$2|${OWN-none}|${ELSE-none}|${BELTS-none}" >> "${BUILDS}.given"
case "$(pwd -P) $*" in *${BUILD_FAILS:-nothing fails}*) exit 7 ;; esac
[ "$1" != env ] || cat "${VARIABLES}"
if [ "$1" = which ]; then
  grep -qx "$2" bin/pins 2> /dev/null && echo "/pin/$2" && exit
  echo "mise ERROR $2 is not a mise bin" >&2
  exit 1
fi
"""
# A program that takes as long as the file beside it says: both trees' programs
# are given one environment, so what differs between them is in the tree.
STEADY = """#!/bin/sh
read -r seconds < "$0.takes"
echo "${seconds}" >> "${CLOCK}"
"""
# One whose every run takes what the next line of its own times says.
UNEVEN = """#!/bin/sh
echo run >> "$0.runs"
sed -n "$(($(wc -l < "$0.runs")))p" "$0.times" >> "${CLOCK}"
"""
# A Valgrind that notes its options and the program, runs it, and says a count
# as cachegrind does, after a line that holds a byte that is no text. It ends
# as the program did, by its signal too.
VALGRIND = """#!/bin/sh
for word; do
  case "${word}" in
    --log-file=*) log="${word#*=}" ;;
    --*) printf '%s ' "${word}" >> "${COUNTED}" ;;
    *) break ;;
  esac
  shift
done
echo "$1" >> "${COUNTED}"
printf '==7== Command: \\377\\n' > "${log}"
UNDER=valgrind "$@"
status=$?
[ ! -e "$1.silent" ] || exit "${status}"
echo run >> "$1.counted"
said="$(sed -n "$(($(wc -l < "$1.counted")))p" "$1.counts" 2> /dev/null)"
echo "==7== I refs:        ${said:-100}" >> "${log}"
[ "${status}" -lt 128 ] || kill -"$((status - 128))" "$$"
[ "${status}" -eq 0 ] || exit "${status}"
"""
# What a case's line ends with where neither tree's program names a count.
ALIKE = "; 100 instructions in this tree, 100 in v1.0.0, x1.000"
REFUSES = "#!/bin/sh\nexit 3\n"
# A server that spends a half of its time before its answer, and a half before
# the answer's last byte. The file beside it says how long, and which paths it has.
SERVER = f"""#!{sys.executable}
import http.server, json, os, socketserver, sys

with open(__file__ + ".json") as told:
    TOLD = json.load(told)


def spend():
    with open(os.environ["CLOCK"], "a") as clock:
        clock.write(f"{{TOLD['cost'] / 2}}\\n")


class Answers(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/broken":
            return
        spend()
        self.send_response(200 if self.path in TOLD['paths'] else 404)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"o")
        spend()
        self.wfile.write(b"k")

    def log_message(self, *_):
        pass


with open(os.environ["PIDS"], "a") as pids:
    pids.write(f"{{os.getpid()}}\\n")
host, port = sys.argv[1].split(":")
socketserver.TCPServer((host, int(port)), Answers).serve_forever()
"""
# A git that fails the question FAILS_AT names, and is the real one for the rest.
GIT = """#!/bin/sh
[ "$1" = "${FAILS_AT}" ] && { echo broken >&2; exit 9; }
exec "${REAL_GIT}" "$@"
"""
COMMAND = """build = ["make", "all"]

[[case]]
name = "validate"
run = ["bin/tool", "check"]
"""
SERVE = """build = ["make", "all"]

[serve]
run = ["bin/server", "{address}"]
"""
TILE = """
[[case]]
name = "a tile"
get = "/tile"
"""


def steady(name: str, seconds: float) -> dict[str, str]:
    """Spell a program that takes so long, for `Repository.commit`.

    Returns:
        The program, and the file beside it.

    """
    return {name: STEADY, f"{name}_takes": f"{seconds}\n"}


def server(cost: float, *paths: str) -> dict[str, str]:
    """Spell a server that has these paths, for `Repository.commit`.

    Returns:
        The server, and the file beside it.

    """
    return {"server": SERVER, "server_json": json.dumps({"cost": cost, "paths": paths})}


class Repository:
    """A planted repository, the row's clock, and what its processes noted."""

    def __init__(self, base: Path, store: standins.Store) -> None:
        """Name the places; the fixture makes them."""
        self.store = store
        self.top = base / "repo"
        self.clock = base / "clock"
        self.builds = base / "builds"
        self.counted = base / "counted"
        self.variables = base / "variables"
        self.pids = base / "pids"
        self.summary = base / "summary"

    def seconds(self) -> float:
        """Read the clock.

        Returns:
            All that the programs have spent.

        """
        return sum(map(float, self.clock.read_text().split()))

    def git(self, *args: str) -> None:
        """Run git in the repository."""
        subprocess.run(["git", *args], cwd=self.top, check=True)

    def commit(self, **files: str) -> None:
        """Commit speed.toml and files of `bin/`, a script as a program."""
        for name, text in files.items():
            path = self.top / (
                speed.FILE if name == "plan" else f"bin/{name.replace('_', '.')}"
            )
            path.parent.mkdir(exist_ok=True)
            if text.startswith("#!"):
                self.store.plant(path, text)
            else:
                path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-gpg-sign", "--allow-empty", "-m", "planted")

    def tag(self, name: str) -> None:
        """Tag HEAD."""
        self.git("tag", "--no-sign", name)

    def left(self) -> list[int]:
        """Read which servers are still there.

        Returns:
            Their ids.

        """
        started = [int(pid) for pid in self.pids.read_text().split()]
        assert len(started) == 2
        return [pid for pid in started if sessions.there(pid)]


@pytest.fixture
def repository(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    store: standins.Store,
) -> Repository:
    """Plant an empty repository, the stand-in mise and the clock; stand in it.

    Returns:
        The repository, with no commit yet.

    """
    base = tmp_path.resolve()
    planted = Repository(base, store)
    planted.top.mkdir()
    planted.clock.touch()
    mise = store.plant(base / "path" / "mise", MISE)
    store.plant(base / "path" / "valgrind", VALGRIND)
    monkeypatch.setenv("COUNTED", str(planted.counted))
    monkeypatch.setenv("PATH", str(mise.parent), prepend=os.pathsep)
    monkeypatch.setenv("CLOCK", str(planted.clock))
    monkeypatch.setenv("BUILDS", str(planted.builds))
    monkeypatch.setenv("VARIABLES", str(planted.variables))
    planted.variables.write_text("{}")
    monkeypatch.setenv("PIDS", str(planted.pids))
    monkeypatch.chdir(planted.top)
    as_task(TASK)
    clock = SimpleNamespace(perf_counter=planted.seconds, sleep=time.sleep)
    monkeypatch.setattr(speed, "time", clock)
    sessions.bare(monkeypatch)
    planted.git("init", "-q")
    return planted


def ended(capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], str]:
    """Run the command as the launcher ends it.

    Returns:
        Its status, its lines but the two that say what is being built, and
        its standard error.

    """
    status = launcher.ended(lambda: speed.main([]))
    out, err = capfd.readouterr()
    building = [f"{TASK}: building {TAG}", f"{TASK}: building this tree"]
    lines = out.splitlines()
    assert lines[:2] == building
    return status, lines[2:], err


def test_a_case_more_than_the_limit_is_red(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """More than 1.25 times as long: the case, the tag and both times."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    repository.commit(**steady("tool", 0.75))
    line = f"{TASK}: validate: 750.0 ms in this tree, 500.0 ms in {TAG}, x1.50{ALIKE}"
    said = (
        f"{TASK}: validate: takes 750.0 ms, more than 1.25 times the"
        f" 500.0 ms it took in {TAG}\n"
    )
    assert ended(capfd) == (1, [line], said)


def test_exactly_the_limit_is_not(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """1.25 times as long is not more than 1.25 times as long."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    repository.commit(**steady("tool", 0.625))
    line = f"{TASK}: validate: 625.0 ms in this tree, 500.0 ms in {TAG}, x1.25{ALIKE}"
    assert ended(capfd) == (0, [line], "")


def test_a_command_that_does_more_work_is_a_finding_though_no_slower(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """100 instructions and 106 in one time: the case, the tag and both counts."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    repository.commit(tool_counts="106\n106\n")
    line = (
        f"{TASK}: validate: 500.0 ms in this tree, 500.0 ms in {TAG}, x1.00;"
        f" 106 instructions in this tree, 100 in {TAG}, x1.060"
    )
    said = (
        f"{TASK}: validate: executes 106 instructions, more than 1.05 times the"
        f" 100 it executed in {TAG} (x1.060)\n"
    )
    assert ended(capfd) == (1, [line], said)


def test_a_case_slower_and_with_more_work_is_two_findings(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """The count is judged beside the time, and neither hides the other."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    repository.commit(**steady("tool", 1), tool_counts="200\n200\n")
    status, lines, err = ended(capfd)
    assert (status, len(lines)) == (1, 1)
    slower, more = err.splitlines()
    assert slower.startswith(f"{TASK}: validate: takes 1000.0 ms, more than")
    assert more.startswith(f"{TASK}: validate: executes 200 instructions, more")


def test_exactly_the_limit_of_work_is_not(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """1.05 times is not more than 1.05 times; a count is read past its commas."""
    release = "2,000,000\n2,000,000\n"
    repository.commit(plan=COMMAND, **steady("tool", 0.5), tool_counts=release)
    repository.tag(TAG)
    repository.commit(tool_counts="2,100,000\n2,100,000\n")
    line = (
        f"{TASK}: validate: 500.0 ms in this tree, 500.0 ms in {TAG}, x1.00;"
        f" 2,100,000 instructions in this tree, 2,000,000 in {TAG}, x1.050"
    )
    assert ended(capfd) == (0, [line], "")


@pytest.mark.parametrize(
    ("release", "now"),
    [
        pytest.param(("1,000", "1,000"), ("9,000", "8,000"), id="this tree's"),
        pytest.param(("1,000", "1,200"), ("9,000", "9,000"), id="the release's"),
    ],
)
def test_a_count_that_does_not_repeat_is_said_and_time_alone_judges(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    release: tuple[str, str],
    now: tuple[str, str],
) -> None:
    """Either tree's: both counts of each, and no verdict however far apart."""
    first = "\n".join(release)
    repository.commit(plan=COMMAND, **steady("tool", 0.5), tool_counts=f"{first}\n")
    repository.tag(TAG)
    second = "\n".join(now)
    repository.commit(tool_counts=f"{second}\n")
    line = (
        f"{TASK}: validate: 500.0 ms in this tree, 500.0 ms in {TAG}, x1.00;"
        " instructions do not repeat, so time alone judges:"
        f" {' then '.join(now)} in this tree, {' then '.join(release)} in {TAG}"
    )
    assert ended(capfd) == (0, [line], "")


def test_a_program_is_counted_twice_in_each_tree(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Under cachegrind, no cache simulated, and no file left where it runs."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    assert ended(capfd)[0] == 0
    options = (
        "--tool=cachegrind --cache-sim=no --cachegrind-out-file=/dev/null"
        " --child-silent-after-fork=yes"
    )
    runs = repository.counted.read_text().splitlines()
    assert [run.rpartition(" ")[0] for run in runs] == [options] * 4
    programs = [Path(run.rpartition(" ")[2]).parts[-3:] for run in runs]
    release, tree = (("release", "bin", "tool"), ("repo", "bin", "tool"))
    assert programs == [release, release, tree, tree]


def test_no_valgrind_is_said_once_and_nothing_is_counted(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two commands, one line saying so, and both timed as ever."""
    path = repository.top.parent / "path"
    (path / "valgrind").unlink()
    (path / "cat").symlink_to(support.tool("cat"))
    monkeypatch.setenv("PATH", support.git_only(path))
    other = '\n[[case]]\nname = "other"\nrun = ["bin/tool"]\n'
    plan = f"{COMMAND}{other}"
    repository.commit(plan=plan, **steady("tool", 0.5), tool_counts="1\n1\n")
    repository.tag(TAG)
    repository.commit(tool_counts="9\n9\n")
    times = f"500.0 ms in this tree, 500.0 ms in {TAG}, x1.00"
    lines = [
        f"{TASK}: Valgrind is not installed here, so nothing is counted",
        f"{TASK}: validate: {times}",
        f"{TASK}: other: {times}",
    ]
    assert ended(capfd) == (0, lines, "")
    assert not repository.counted.exists()


# Programs that end well, but not under the stand-in Valgrind: at once, by a
# signal, and in the second counted run alone.
EXITS = """#!/bin/sh
echo 0.5 >> "${CLOCK}"
[ -z "${UNDER}" ] || exit 5
"""
CRASHES = """#!/bin/sh
echo 0.5 >> "${CLOCK}"
[ -z "${UNDER}" ] || kill -SEGV "$$"
"""
SOMETIMES = """#!/bin/sh
echo 0.5 >> "${CLOCK}"
[ -z "${UNDER}" ] || [ ! -e "$0.counted" ] || exit 5
"""


@pytest.mark.parametrize(
    ("programs", "why", "runs"),
    [
        pytest.param(
            (EXITS, STEADY), f"exited 5 under Valgrind in {TAG}", 1, id="the release"
        ),
        pytest.param(
            (STEADY, EXITS), "exited 5 under Valgrind in this tree", 3, id="this tree"
        ),
        pytest.param(
            (STEADY, SOMETIMES),
            "exited 5 under Valgrind in this tree",
            4,
            id="the second run",
        ),
        pytest.param(
            (CRASHES, CRASHES),
            f"ended by signal 11 under Valgrind in {TAG}",
            1,
            id="a crash",
        ),
    ],
)
def test_a_program_that_fails_only_under_valgrind_is_judged_by_time_alone(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    programs: tuple[str, str],
    why: str,
    runs: int,
) -> None:
    """Said with how it ended and where, and red for nothing.

    Every run gives a count, the failed ones too, and this tree's is nine
    times the release's: two equal counts of runs that crashed are no count.
    """
    release, now = programs
    seconds = {"tool_takes": "0.5\n"}
    repository.commit(
        plan=COMMAND, tool=release, tool_counts="1,827\n1,827\n", **seconds
    )
    repository.tag(TAG)
    repository.commit(tool=now, tool_counts="16,443\n16,443\n")
    line = (
        f"{TASK}: validate: 500.0 ms in this tree, 500.0 ms in {TAG}, x1.00;"
        f" not counted, so time alone judges: {why}"
    )
    assert ended(capfd) == (0, [line], "")
    assert len(repository.counted.read_text().splitlines()) == runs


def test_a_slower_program_that_fails_under_valgrind_is_found_by_its_time(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not being counted hides no slowdown: one finding, the time's."""
    repository.commit(plan=COMMAND, **steady("tool", 0.25))
    repository.tag(TAG)
    repository.commit(tool=CRASHES)
    status, lines, err = ended(capfd)
    why = "ended by signal 11 under Valgrind in this tree"
    assert status == 1
    assert [line.partition("; ")[2] for line in lines] == [
        f"not counted, so time alone judges: {why}"
    ]
    assert err == (
        f"{TASK}: validate: takes 500.0 ms, more than 1.25 times the"
        f" 250.0 ms it took in {TAG}\n"
    )


@pytest.mark.parametrize("said", [",", "0", "1,23"])
def test_a_count_valgrind_never_writes_is_no_count(
    repository: Repository, capfd: pytest.CaptureFixture[str], said: str
) -> None:
    """Refused with what it wrote, never read as a figure."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5), tool_counts=f"{said}\n")
    repository.tag(TAG)
    status, lines, err = ended(capfd)
    assert (status, lines) == (1, [])
    assert err.startswith(f"{TASK}: validate: Valgrind said no count in {TAG}\n")
    assert err.endswith(f"  ==7== I refs:        {said}\n")


def test_a_valgrind_that_says_no_count_is_a_refusal(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """In this tree, where the release's was counted."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    repository.commit(tool_silent="")
    said = (
        f"{TASK}: validate: Valgrind said no count in this tree\n"
        "  ==7== Command: \\xff\n"
    )
    assert ended(capfd) == (1, [], said)


def test_the_fastest_run_after_the_first_is_the_time(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """16 runs: the first is the quickest and is not counted, the second is.

    Two more are under Valgrind, and quicker still.
    """
    times = [0.25, 0.5, *([4.0] * 14), 0.125, 0.125]
    repository.commit(
        plan=COMMAND, tool=UNEVEN, tool_times="".join(f"{t}\n" for t in times)
    )
    repository.tag(TAG)
    line = f"{TASK}: validate: 500.0 ms in this tree, 500.0 ms in {TAG}, x1.00{ALIKE}"
    assert ended(capfd) == (0, [line], "")
    runs = repository.top / "bin" / "tool.runs"
    assert runs.read_text().splitlines() == ["run"] * 18


@pytest.mark.parametrize(
    ("release", "why"),
    [
        pytest.param({"tool": REFUSES}, "exited 3", id="a status"),
        pytest.param({}, "not started: No such file or directory", id="no program"),
    ],
)
def test_a_case_the_release_refuses_is_new(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    release: dict[str, str],
    why: str,
) -> None:
    """It is said, with how the release refused it, and not compared."""
    other = '\n[[case]]\nname = "other"\nrun = ["bin/other"]\n'
    repository.commit(plan=f"{COMMAND}{other}", **steady("other", 0.5), **release)
    repository.tag(TAG)
    repository.commit(**steady("tool", 8))
    new = f"{TASK}: validate: 8000.0 ms in this tree, new since {TAG} ({why})"
    line = f"{TASK}: other: 500.0 ms in this tree, 500.0 ms in {TAG}, x1.00{ALIKE}"
    assert ended(capfd) == (0, [f"{new}, not compared", line], "")
    assert "bin/tool" not in repository.counted.read_text()


def test_a_run_that_compared_no_case_is_red(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every case is new: said each, and then that nothing was judged."""
    repository.commit(plan=COMMAND)
    repository.tag(TAG)
    repository.commit(**steady("tool", 0.5))
    status, lines, err = ended(capfd)
    said = f"{TASK}: judged nothing: every case is new since {TAG}\n"
    assert (status, len(lines), err) == (1, 1, said)
    assert lines[0].endswith(", not compared")


def test_a_case_the_tree_refuses_is_a_refusal(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """The release answers it and this tree does not: red, naming the case."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    repository.commit(tool=REFUSES)
    said = f"{TASK}: validate: this tree refuses it: exited 3\n"
    assert ended(capfd) == (1, [], said)


def test_a_program_is_given_todays_inputs_at_the_top(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both programs: the other words, the input and the directory are today's.

    So are they under Valgrind, the last two runs of each. What a program
    writes is on neither stream.
    """
    notes = repository.top.parent / "notes"
    monkeypatch.setenv("NOTES", str(notes))
    tool = """#!/bin/sh
echo 1 >> "${CLOCK}"
echo "$(pwd -P) $* $(cat)" >> "${NOTES}"
echo said
echo said >&2
"""
    case = 'run = ["bin/tool", "check", "bin/input"]\nstdin = "bin/input"\n'
    plan = f'build = ["make"]\n[[case]]\nname = "validate"\n{case}'
    repository.commit(plan=plan, tool=tool, input="the release's")
    repository.tag(TAG)
    repository.commit(input="today's")
    line = f"{TASK}: validate: 1000.0 ms in this tree, 1000.0 ms in {TAG}, x1.00{ALIKE}"
    assert ended(capfd) == (0, [line], "")
    want = f"{repository.top} check bin/input today's"
    assert notes.read_text().splitlines() == [want] * 36


def test_an_input_that_is_not_there_is_a_refusal(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named, and never read as the release refusing the case."""
    repository.commit(plan=f'{COMMAND}stdin = "absent.txt"\n', **steady("tool", 0.5))
    repository.tag(TAG)
    assert ended(capfd) == (
        1,
        [],
        f"{TASK}: absent.txt: No such file or directory\n",
    )


def test_no_file_is_the_skip(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing adopted: said, and nothing built."""
    repository.commit()
    repository.tag(TAG)
    (repository.top / speed.FILE).write_text(COMMAND)
    assert speed.main([]) == 0
    assert capfd.readouterr() == (f"{TASK}: no speed.toml tracked, skipped\n", "")
    assert not repository.builds.exists()


def test_no_release_is_the_skip(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """No v* tag HEAD descends from: said, and nothing built."""
    repository.commit(plan=COMMAND)
    repository.tag("nightly")
    repository.git("checkout", "-q", "-b", "side")
    repository.commit()
    repository.tag(TAG)
    repository.git("checkout", "-q", "-")
    assert speed.main([]) == 0
    why = "no v* tag reachable from HEAD, so no release to compare with"
    assert capfd.readouterr() == (f"{TASK}: {why}, skipped\n", "")
    assert not repository.builds.exists()


def test_the_nearest_release_is_the_last(repository: Repository) -> None:
    """Not an older one, a newer tag that is no release, or a later branch's."""
    repository.commit(plan=COMMAND)
    repository.tag("v9.0.0")
    repository.commit()
    repository.tag("v1.0.1")
    repository.commit()
    repository.tag("nightly")
    found = speed.adoption()
    assert not isinstance(found, Skip)
    plan, tag = found
    assert tag == "v1.0.1"
    assert plan == speed.Plan(
        ["make", "all"],
        [],
        [speed.Command("validate", ["bin/tool", "check"], Path("/dev/null"))],
    )


def test_a_plan_with_a_server_is_read_whole(repository: Repository) -> None:
    """Each kind of case, in the file's order."""
    command = COMMAND.partition("\n\n")[2]
    repository.commit(plan=f'{SERVE}{TILE}{command}stdin = "a.txt"\n')
    repository.tag(TAG)
    found = speed.adoption()
    assert not isinstance(found, Skip)
    assert found[0] == speed.Plan(
        ["make", "all"],
        ["bin/server", "{address}"],
        [
            speed.Request("a tile", "/tile"),
            speed.Command("validate", ["bin/tool", "check"], Path("a.txt")),
        ],
    )


@pytest.mark.parametrize(
    ("asked", "what"),
    [
        ("tag", "list the releases"),
        ("describe", "name the last release"),
        ("archive", f"archive {TAG}"),
    ],
)
def test_a_git_that_cannot_answer_is_no_skip(
    repository: Repository, monkeypatch: pytest.MonkeyPatch, asked: str, what: str
) -> None:
    """Each question's failure is git's own words, and what was asked."""
    repository.commit(plan=COMMAND)
    repository.tag(TAG)
    monkeypatch.setenv("FAILS_AT", asked)
    monkeypatch.setenv("REAL_GIT", support.tool("git"))
    repository.store.plant(repository.top.parent / "path" / "git", GIT)
    monkeypatch.setattr(speed, "build", support.answers_none)
    with pytest.raises(tracked.GitUnanswerableError) as refused:
        speed.main([])
    assert str(refused.value) == f"git could not {what} (exit 9): broken"


BUILD = 'build = ["make"]\n'
CASE = f'{BUILD}[[case]]\nname = "x"\n'


@pytest.mark.parametrize(
    ("text", "why"),
    [
        pytest.param("build = [", "Invalid value", id="not TOML"),
        pytest.param(
            f'{BUILD}runs = 3\nlimit = 2\n[[case]]\nname = "x"\nrun = ["x"]\n',
            "the document: unknown key: limit, runs",
            id="unknown keys",
        ),
        pytest.param(
            f'{CASE}run = ["x"]\nlimit = 2\n', "x: unknown key: limit", id="a case's"
        ),
        pytest.param(
            f'{BUILD}[serve]\nrun = ["x"]\nport = 1\n',
            "[serve]: unknown key: port",
            id="the server's",
        ),
        pytest.param(f'{CASE}get = "/"\n', "x: a get needs a [serve] to ask", id="get"),
        pytest.param(
            f'{CASE}run = ["x"]\nget = "/"\n',
            "x: a case has one of run and get",
            id="run and get",
        ),
        pytest.param(CASE, "x: a case has one of run and get", id="neither"),
        pytest.param(
            f'{CASE}get = "/"\nstdin = "a"\n', "x: a get takes no stdin", id="stdin"
        ),
        pytest.param(f"{CASE}run = []\n", "x: run is not a list of words", id="empty"),
        pytest.param(
            f'{CASE}run = ["x", "a\\u0000"]\n',
            "x: run is not a list of words",
            id="a NUL",
        ),
        pytest.param(
            f'{CASE}run = "x"\n', "x: run is not a list of words", id="a bare word"
        ),
        pytest.param(
            f'{CASE}run = ["x"]\nstdin = 1\n', "x: stdin is not a string", id="stdin 1"
        ),
        pytest.param(
            f'{CASE}run = ["x"]\nstdin = "a\\u0000"\n',
            "x: stdin is not a path",
            id="stdin NUL",
        ),
        pytest.param(
            f"{SERVE}{CASE.removeprefix(BUILD)}get = 1\n",
            "x: get is not a string",
            id="get 1",
        ),
        pytest.param("[[case]]\n", "build is not a list of words", id="no build"),
        pytest.param(BUILD, "[[case]] is not a list", id="no case"),
        pytest.param(f"{BUILD}case = []\n", "[[case]] is empty", id="case = []"),
        pytest.param(
            f"{BUILD}case = [1]\n", "[[case]] 1 is not an object", id="case 1"
        ),
        pytest.param(
            f"{BUILD}[[case]]\n", "[[case]] 1.name is not a string", id="no name"
        ),
        pytest.param(f"{BUILD}serve = 1\n", "[serve] is not an object", id="serve = 1"),
        pytest.param(
            f"{BUILD}[serve]\n", "[serve] run is not a list of words", id="no run"
        ),
        pytest.param(
            f'{BUILD}[serve]\nrun = ["x"]\n',
            "[serve] run holds no {address}",
            id="no address",
        ),
    ],
)
def test_a_file_off_its_shape_is_refused_by_name(
    repository: Repository, text: str, why: str
) -> None:
    """Whether or not there is a release; the file is the finding's subject."""
    repository.commit(plan=text)
    with pytest.raises(findings.RefusedError) as refused:
        speed.adoption()
    assert refused.value.subject == speed.FILE
    assert str(refused.value).partition(" (")[0] == why


def test_a_file_gone_from_disk_is_refused_by_name(repository: Repository) -> None:
    """Tracked, then deleted: neither a skip nor a traceback (#3712)."""
    repository.commit(plan=COMMAND)
    (repository.top / speed.FILE).unlink()
    with pytest.raises(findings.RefusedError) as refused:
        speed.adoption()
    assert refused.value.subject == speed.FILE
    said = "[Errno 2] No such file or directory: 'speed.toml'"
    assert str(refused.value) == said


@pytest.mark.parametrize("trusted", [None, "/a:/b"], ids=["none", "some"])
def test_the_release_is_built_from_inside_its_own_tree(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    trusted: str | None,
) -> None:
    """After its tools are installed, and trusted beside what already was.

    Then this tree, where it stands. The export is gone with the command.
    """
    if trusted is not None:
        monkeypatch.setenv("MISE_TRUSTED_CONFIG_PATHS", trusted)
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    assert ended(capfd)[0] == 0
    asked, *lines = repository.builds.read_text().splitlines()
    assert asked == f"{repository.top}|env --json-extended|{trusted or 'none'}"
    release = Path(lines[0].partition("|")[0])
    both = str(release) if trusted is None else f"{release}:{trusted}"
    assert lines == [
        f"{release}|install|{both}",
        f"{release}|exec -- make all|{both}",
        f"{repository.top}|exec -- make all|{trusted or 'none'}",
    ]
    assert not release.is_relative_to(repository.top)
    assert not release.exists()


def test_only_the_belts_variables_reach_the_releases_build(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One this tree's config sets does not, and one the belt's sets does.

    The tree's is a file it tracks, in whatever directory; the belt's is under
    the top of a clone and not tracked, or outside it on a runner. This tree's
    build is given them all.
    """
    clone = repository.top / ".config" / "mise" / "conf.d" / "belt.toml"
    runner = repository.top.parent / "mise" / "config.toml"
    own = repository.top / "bin" / "mise.toml"
    sources = {"OWN": own, "ELSE": clone, "BELTS": runner}
    variables: dict[str, dict[str, str]] = {"PATH": {"value": "/x"}}
    for name, source in sources.items():
        variables[name] = {"source": str(source), "value": "set"}
        monkeypatch.setenv(name, "set")
    repository.variables.write_text(json.dumps(variables))
    repository.commit(plan=COMMAND, **steady("tool", 0.5), mise_toml="")
    repository.tag(TAG)
    clone.parent.mkdir(parents=True)
    clone.touch()
    assert ended(capfd)[0] == 0
    _, *given = Path(f"{repository.builds}.given").read_text().splitlines()
    # The second word of `install`, which has none, then of each `exec --`.
    assert given == ["|none|set|set", "--|none|set|set", "--|set|set|set"]


CARGO = COMMAND.replace('["make", "all"]', '["cargo", "build"]')


@pytest.mark.parametrize(
    ("pins", "label", "built"),
    [
        pytest.param(("", "cargo\n"), TAG, [], id="the release"),
        pytest.param(("cargo\n", ""), "this tree", ["release"], id="this tree"),
    ],
)
def test_a_tree_that_pins_no_toolchain_for_its_build_is_refused(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    pins: tuple[str, str],
    label: str,
    built: list[str],
) -> None:
    """Before it is built, whatever the other tree pins (#3568).

    `mise exec` starts another copy on PATH where the tree names none, so the
    build would be the runner image's.
    """
    before, after = pins
    repository.commit(plan=CARGO, pins=before, **steady("tool", 0.5))
    repository.tag(TAG)
    repository.commit(pins=after)
    status = launcher.ended(lambda: speed.main([]))
    said = standins.refused(f"{TASK}: {label}", "cargo")
    assert (status, capfd.readouterr().err) == (1, said)
    started = [line for line in builds(repository) if "|exec -- " in line]
    assert [Path(line.partition("|")[0]).name for line in started] == built


def test_a_tree_that_pins_its_builds_toolchain_is_built(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each tree is asked in its own directory and its own build's environment."""
    monkeypatch.setenv("OWN", "set")
    own = {"OWN": {"source": str(repository.top / "bin" / "pins"), "value": "set"}}
    repository.variables.write_text(json.dumps(own))
    repository.commit(plan=CARGO, pins="cargo\n", **steady("tool", 0.5))
    repository.tag(TAG)
    assert ended(capfd)[0] == 0
    release, top = [line for line in builds(repository) if "|which cargo|" in line]
    assert release.partition("|")[0].endswith("/release")
    assert top.partition("|")[0] == str(repository.top)
    _, *given = Path(f"{repository.builds}.given").read_text().splitlines()
    assert [line for line in given if line.startswith("cargo|")] == [
        "cargo|none|none|none",
        "cargo|set|none|none",
    ]


def builds(repository: Repository) -> list[str]:
    """Read what mise was asked, in order.

    Returns:
        One line a call: where, what, and what it trusted.

    """
    return repository.builds.read_text().splitlines()


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        pytest.param("[]", "the answer is not an object", id="no object"),
        pytest.param('{"A": 1}', "A is not an object", id="no variable"),
        pytest.param(
            '{"A": {"source": []}}', "A's source is not a string", id="no file"
        ),
    ],
)
def test_an_answer_that_names_no_variables_is_a_refusal(
    repository: Repository, answer: str, why: str
) -> None:
    """Never read as a config that sets none."""
    repository.variables.write_text(answer)
    with pytest.raises(findings.RefusedError) as refused:
        speed.own_variables()
    assert refused.value.subject == "this tree"
    assert str(refused.value) == f"mise env --json-extended: {why}"


@pytest.mark.parametrize(
    ("fails", "said"),
    [
        pytest.param(
            "repo env",
            "this tree: mise env --json-extended exited 7",
            id="its variables",
        ),
        pytest.param(
            "release install", f"{TAG}: mise install exited 7", id="its tools"
        ),
        pytest.param(
            "release exec", f"{TAG}: mise exec -- make all exited 7", id="the release"
        ),
        pytest.param(
            "repo exec", "this tree: mise exec -- make all exited 7", id="this tree"
        ),
    ],
)
def test_a_tree_that_does_not_build_is_a_refusal(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    fails: str,
    said: str,
) -> None:
    """Named with its command, and nothing is timed."""
    monkeypatch.setenv("BUILD_FAILS", fails)
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    status = launcher.ended(lambda: speed.main([]))
    assert (status, capfd.readouterr().err) == (1, f"{TASK}: {said}\n")
    assert repository.clock.read_text() == ""


def test_a_request_is_timed_to_its_last_byte(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each tree's own server is asked, and one new path is not compared.

    A server is given the command's own environment and no cap.
    """
    given: list[tuple[str, ...]] = []
    started = session.started

    def noting(
        argv: list[str],
        env: dict[str, str],
        cwd: Path | None,
        cap: limits.Cap | None,
        output: Path | None,
    ) -> contextlib.AbstractContextManager[session.Tool]:
        assert (env, cwd, cap) == (dict(os.environ), None, None)
        given.append(tuple(argv))
        return started(argv, env, cwd, cap, output)

    monkeypatch.setattr(session, "started", noting)
    new = '\n[[case]]\nname = "new"\nget = "/new"\n'
    repository.commit(plan=f"{SERVE}{TILE}{new}", **server(0.5, "/tile"))
    repository.tag(TAG)
    repository.commit(**server(0.625, "/tile", "/new"))
    tile = f"{TASK}: a tile: 625.0 ms in this tree, 500.0 ms in {TAG}, x1.25"
    added = f"{TASK}: new: 625.0 ms in this tree, new since {TAG} (answered 404)"
    assert ended(capfd) == (0, [tile, f"{added}, not compared"], "")
    assert [Path(argv[0]).parts[-3:] for argv in given] == [
        ("release", "bin", "server"),
        ("repo", "bin", "server"),
    ]
    assert repository.left() == []
    # A request is never counted, though Valgrind is here.
    assert not repository.counted.exists()


def test_both_servers_are_ended_when_a_request_fails(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """A server that gives no answer is a refusal, and neither one is left."""
    broken = '\n[[case]]\nname = "broken"\nget = "/broken"\n'
    repository.commit(plan=f"{SERVE}{broken}", **server(0.5))
    repository.tag(TAG)
    said = (
        f"{TASK}: broken: {TAG}: no answer to /broken: RemoteDisconnected("
        "'Remote end closed connection without response')\n"
    )
    assert ended(capfd) == (1, [], said)
    assert repository.left() == []


def test_a_path_no_request_line_can_hold_is_refused(repository: Repository) -> None:
    """Named with its case, as an answer that never came."""
    repository.commit()
    with socket.create_server((speed.HOST, 0)) as listening:
        address: tuple[str, int] = listening.getsockname()
        tree = speed.Tree("this tree", repository.top, address[1], Path())
        with pytest.raises(findings.RefusedError) as refused:
            speed.request(speed.Request("a tile", "/\u00e9"), tree)
    assert refused.value.subject == "a tile"
    assert str(refused.value).startswith("this tree: no answer to /\u00e9: Unicode")


ENDS = "#!/bin/sh\necho no such flag\nprintf 'a\\377b\\n' >&2\nexit 2\n"


def test_a_releases_server_that_ends_first_makes_its_requests_new(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each is said with that status; a command is compared as ever."""
    command = COMMAND.partition("\n\n")[2]
    repository.commit(
        plan=f"{SERVE}{TILE}{command}", server=ENDS, **steady("tool", 0.5)
    )
    repository.tag(TAG)
    repository.commit(**server(0.5, "/tile"))
    new = f"{TASK}: a tile: 500.0 ms in this tree, new since {TAG}"
    line = f"{TASK}: validate: 500.0 ms in this tree, 500.0 ms in {TAG}, x1.00{ALIKE}"
    assert ended(capfd) == (
        0,
        [f"{new} (its server exited 2), not compared", line],
        "",
    )


def test_a_trees_server_that_ends_first_is_a_refusal(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Whatever else could be timed; what it wrote is the detail.

    A byte that is no text is written as its escape.
    """
    command = COMMAND.partition("\n\n")[2]
    repository.commit(
        plan=f"{SERVE}{command}",
        **server(0.5),
        **steady("tool", 0.5),
    )
    repository.tag(TAG)
    repository.commit(server=ENDS)
    said = (
        f"{TASK}: this tree: the server exited 2 before it accepted a connection\n"
        "  no such flag\n  a\\xffb\n"
    )
    assert ended(capfd) == (1, [], said)


def test_a_server_that_never_listens_is_given_up(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At 30 seconds of the clock, which here pass ten at a look."""
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        with repository.clock.open("a") as clock:
            clock.write("10\n")

    clock = SimpleNamespace(perf_counter=repository.seconds, sleep=sleep)
    monkeypatch.setattr(speed, "time", clock)
    never = '#!/bin/sh\necho "$$" >> "${PIDS}"\nexec sleep 600\n'
    repository.commit(plan=f"{SERVE}{TILE}", server=never)
    repository.tag(TAG)
    status, lines, err = ended(capfd)
    said = f"{TASK}: {TAG}: the server accepted no connection in 30 seconds\n"
    assert (status, lines, err) == (1, [], said)
    assert slept == [session.TICK] * 3


STOP = 'kill -TERM "${PPID}"'
STOPS = f"#!/bin/sh\n{STOP}\n"


@pytest.mark.usefixtures("outer_stops")
def test_a_stop_ends_the_comparison_and_both_servers(
    repository: Repository, capfd: pytest.CaptureFixture[str]
) -> None:
    """Told to stop as a case is timed: no verdict, and the signal's status."""
    command = COMMAND.partition("\n\n")[2]
    repository.commit(
        plan=f"{SERVE}{command}",
        **server(0.5),
        tool=STOPS,
    )
    repository.tag(TAG)
    with pytest.raises(SystemExit) as stopped:
        speed.main([])
    assert stopped.value.code == 143
    assert "validate" not in "".join(capfd.readouterr())
    assert repository.left() == []


@pytest.mark.parametrize("run", [1, 2])
@pytest.mark.usefixtures("outer_stops")
def test_a_stop_ends_the_counting(
    repository: Repository, capfd: pytest.CaptureFixture[str], run: int
) -> None:
    """Told to stop in either counted run of the release's: no run after it."""
    stops = f'{VALGRIND}[ "$(wc -l < "$1.counted")" -ne {run} ] || {STOP}\n'
    repository.store.plant(repository.top.parent / "path" / "valgrind", stops)
    command = COMMAND.partition("\n\n")[2]
    repository.commit(plan=f"{SERVE}{command}", **server(0.5), **steady("tool", 0.5))
    repository.tag(TAG)
    with pytest.raises(SystemExit) as stopped:
        speed.main([])
    assert stopped.value.code == 143
    assert "validate" not in "".join(capfd.readouterr())
    assert len(repository.counted.read_text().splitlines()) == run


@pytest.mark.usefixtures("outer_stops")
def test_a_stop_ends_the_wait_for_a_server(repository: Repository) -> None:
    """Told to stop before either listens: neither is waited for."""
    repository.commit(plan=f"{SERVE}{TILE}", server=f"{STOPS}exec sleep 600\n")
    repository.tag(TAG)
    with pytest.raises(SystemExit) as stopped:
        speed.main([])
    assert stopped.value.code == 143


def test_every_cases_line_reaches_the_summary(
    repository: Repository,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compared, new and slower alike, after what the page already held."""
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(repository.summary))
    repository.summary.write_text("# A page\n")
    others = "".join(
        f'\n[[case]]\nname = "{name}"\nrun = ["bin/{name}"]\n'
        for name in ("new", "slower")
    )
    repository.commit(
        plan=f"{COMMAND}{others}", **steady("tool", 0.5), **steady("slower", 0.5)
    )
    repository.tag(TAG)
    repository.commit(**steady("new", 0.5), **steady("slower", 1))
    status, lines, _ = ended(capfd)
    assert (status, len(lines)) == (1, 3)
    said = "".join(f"- {line.removeprefix(f'{TASK}: ')}\n" for line in lines)
    assert repository.summary.read_text() == f"# A page\n{said}"


def test_a_line_is_out_as_it_is_known(
    repository: Repository, flushed: Callable[[], support.Flushed]
) -> None:
    """A run that is cut off shows how far it came."""
    repository.commit(plan=COMMAND, **steady("tool", 0.5))
    repository.tag(TAG)
    out = flushed()
    assert speed.main([]) == 0
    lines = out.getvalue().splitlines(keepends=True)
    assert len(lines) == 3
    assert [f"{''.join(lines[: n + 1])}" in out.at for n in range(3)] == [True] * 3


def test_two_ports_are_never_one() -> None:
    """Both are free, so each can be listened on at once."""
    one, other = speed.ports()
    assert one != other
    assert min(one, other) > 0


def test_a_bad_call_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """The usage error names `belt speed`."""
    with pytest.raises(SystemExit) as refused:
        speed.main(["--x"])
    assert refused.value.code == support.USAGE
    assert capfd.readouterr().err.startswith("usage: belt speed ")


def test_a_release_whose_tag_is_not_utf8_is_refused(repository: Repository) -> None:
    """Git's answer is read by the belt's one rule (#3679)."""
    repository.commit(plan=COMMAND)

    def git(call: Call) -> Answer:
        named = "describe" in call.argv
        return Answer(out=b"\xff\n" if named else f"{speed.FILE}\0".encode())

    with (
        answering(git),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        speed.adoption()
