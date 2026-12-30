"""`belt fetch-images` against a stub docker, in process (#3227).

The stub holds the images a row names, fails as many of an image's
`docker pull`s as the row says, answers for no daemon where the row
stops it, and records every call it is given. The waits asked for are
recorded and never slept. The one fetch from a registry is the
fixture's, in tests/repo/test_plpgsql_coverage.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from belt import fetch_images, findings, launcher, tool_run
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

# No row sleeps, whether or not it reads what was asked for.
pytestmark = pytest.mark.usefixtures("waits")

TASK = "test"
DATABASE = "database@sha256:01"
CACHE = "cache@sha256:02"
BROKER = "broker@sha256:03"

# The question asked before any image, as the stub records it.
ASKED = "version --format {{.Server.Version}}"

# Beside it: `stopped`, there when its daemon does not answer; `held`,
# the images it has; `fails-<image>`, how many of an image's pulls fail;
# `calls`, what it was asked, a line a call.
STUB = """#!/bin/sh
here=${0%/*}
echo "$*" >> "${here}/calls"
case $1 in
  version)
    if [ -e "${here}/stopped" ]; then
      echo "failed to connect to the docker API" >&2
      exit 1
    fi
    echo 29.7.2
    ;;
  image) grep -qxF "$3" "${here}/held" ;;
  pull)
    tries=$(grep -cxF -e "$*" "${here}/calls")
    if [ "${tries}" -le "$(cat "${here}/fails-$3")" ]; then
      echo "failed to copy: failed to do request ${tries}" >&2
      exit 1
    fi
    echo "$3"
    ;;
esac
"""


def refusal(image: str) -> str:
    """Say what the command prints of an image five attempts failed.

    Returns:
        The finding's one line, the fifth pull's words its end.

    """
    return (
        f"{TASK}: could not fetch the test image {image} after 5 attempts:"
        " failed to copy: failed to do request 5\n"
    )


@dataclass(frozen=True)
class Docker:
    """The stub docker, and what it was asked."""

    bin_dir: Path

    def holds(self, *images: str) -> None:
        """Name the images the daemon has before the row."""
        (self.bin_dir / "held").write_text("".join(f"{each}\n" for each in images))

    def fails(self, image: str, times: int) -> None:
        """Say how many of an image's pulls fail; the next one fetches it."""
        (self.bin_dir / f"fails-{image}").write_text(str(times))

    def stops(self) -> None:
        """Have the daemon answer nothing."""
        (self.bin_dir / "stopped").touch()

    def path(self) -> str:
        """Name the PATH the stub is found on, before the system's tools.

        Returns:
            The search path.

        """
        return f"{self.bin_dir}:/usr/bin:/bin"

    def calls(self) -> list[str]:
        """Read every call the stub was given.

        Returns:
            The arguments of each, a line a call, in order.

        """
        return (self.bin_dir / "calls").read_text().splitlines()


@pytest.fixture
def docker(tmp_path: Path, store: standins.Store) -> Docker:
    """Plant the stub, holding no image, on no PATH yet.

    Returns:
        The stub.

    """
    bin_dir = tmp_path / "bin"
    store.plant(bin_dir / "docker", STUB)
    planted = Docker(bin_dir)
    planted.holds()
    return planted


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record the seconds asked for between attempts, sleeping none.

    Returns:
        The waits, in order, filled as they are asked for.

    """
    asked: list[float] = []
    monkeypatch.setattr(fetch_images, "time", SimpleNamespace(sleep=asked.append))
    return asked


@pytest.fixture
def run(
    docker: Docker,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[list[str]], int]:
    """Run the command as the launcher ends it, the stub its docker.

    Returns:
        The command, taking its arguments and giving its status.

    """
    as_task(TASK)
    monkeypatch.setenv("PATH", docker.path())
    return lambda argv: launcher.ended(lambda: fetch_images.main(argv))


def test_an_image_the_daemon_holds_is_not_pulled(
    run: Callable[[list[str]], int], docker: Docker, capfd: pytest.CaptureFixture[str]
) -> None:
    """Asked for once, and no registry is."""
    docker.holds(CACHE, DATABASE)
    assert run([DATABASE]) == 0
    assert capfd.readouterr() == (f"{DATABASE}: present\n", "")
    assert docker.calls() == [ASKED, f"image inspect {DATABASE}"]


def test_an_absent_image_is_pulled_once(
    run: Callable[[list[str]], int],
    docker: Docker,
    waits: list[float],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The first attempt fetches it, and docker's own output is kept back."""
    docker.holds(CACHE)
    docker.fails(DATABASE, 0)
    assert run([DATABASE]) == 0
    assert capfd.readouterr() == (f"{DATABASE}: fetched, attempt 1\n", "")
    assert docker.calls() == [
        ASKED,
        f"image inspect {DATABASE}",
        f"pull --quiet {DATABASE}",
    ]
    assert waits == []


def test_a_pull_that_fails_twice_is_fetched_on_the_third_attempt(
    run: Callable[[list[str]], int],
    docker: Docker,
    waits: list[float],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The regression (#3227): a registry that fails is asked again."""
    docker.fails(DATABASE, 2)
    assert run([DATABASE]) == 0
    assert capfd.readouterr() == (f"{DATABASE}: fetched, attempt 3\n", "")
    assert docker.calls() == [
        ASKED,
        f"image inspect {DATABASE}",
        *[f"pull --quiet {DATABASE}"] * 3,
    ]
    assert waits == [10, 20]


def test_a_pull_that_fails_five_times_is_refused_by_name(
    run: Callable[[list[str]], int],
    docker: Docker,
    waits: list[float],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Docker's words are the last attempt's, and no wait follows it."""
    docker.fails(DATABASE, 5)
    assert run([DATABASE]) == 1
    assert capfd.readouterr() == ("", refusal(DATABASE))
    assert docker.calls() == [
        ASKED,
        f"image inspect {DATABASE}",
        *[f"pull --quiet {DATABASE}"] * 5,
    ]
    assert waits == [10, 20, 30, 40]


def test_the_second_of_two_images_fails_and_the_refusal_names_it(
    run: Callable[[list[str]], int], docker: Docker, capfd: pytest.CaptureFixture[str]
) -> None:
    """The first is fetched, and the one after the refusal is not tried."""
    docker.fails(DATABASE, 0)
    docker.fails(CACHE, 5)
    assert run([DATABASE, CACHE, BROKER]) == 1
    assert capfd.readouterr() == (
        f"{DATABASE}: fetched, attempt 1\n",
        refusal(CACHE),
    )
    assert docker.calls() == [
        ASKED,
        f"image inspect {DATABASE}",
        f"pull --quiet {DATABASE}",
        f"image inspect {CACHE}",
        *[f"pull --quiet {CACHE}"] * 5,
    ]


def test_each_image_is_said_as_it_is_held(
    run: Callable[[list[str]], int],
    docker: Docker,
    flushed: Callable[[], support.Flushed],
) -> None:
    """A fetch can take minutes, so its line does not wait for the next."""
    docker.holds(DATABASE, CACHE)
    out = flushed()
    assert run([DATABASE, CACHE]) == 0
    assert out.at == [
        f"{DATABASE}: present\n",
        f"{DATABASE}: present\n{CACHE}: present\n",
    ]


def test_a_fixture_s_docker_runs_in_the_environment_it_gives(
    docker: Docker,
    waits: list[float],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each call finds the stub on the PATH handed in; the row's has none."""
    monkeypatch.setenv("PATH", str(tmp_path))
    docker.fails(DATABASE, 1)
    fetch_images.fetch([DATABASE], {"PATH": docker.path()})
    assert capfd.readouterr() == (f"{DATABASE}: fetched, attempt 2\n", "")
    assert waits == [10]


def test_no_docker_is_refused_by_name(
    run: Callable[[list[str]], int],
    waits: list[float],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A machine without docker is told so at once, with no attempt made."""
    monkeypatch.setenv("PATH", str(tmp_path))
    assert run([DATABASE]) == tool_run.NOT_FOUND
    assert capfd.readouterr() == (
        "",
        f"{TASK}: docker: No such file or directory\n",
    )
    assert waits == []


def test_a_daemon_that_does_not_answer_is_refused_at_once(
    run: Callable[[list[str]], int],
    docker: Docker,
    waits: list[float],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No registry was asked, so no image is looked at and nothing waits."""
    docker.stops()
    assert run([DATABASE, CACHE]) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: docker's daemon does not answer:"
            " failed to connect to the docker API\n"
        ),
    )
    assert docker.calls() == [ASKED]
    assert waits == []


def test_no_image_named_is_a_usage_error(
    run: Callable[[list[str]], int], capfd: pytest.CaptureFixture[str]
) -> None:
    """Fetching nothing is never a success."""
    with pytest.raises(SystemExit) as ended:
        run([])
    assert ended.value.code == support.USAGE
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines()[-1] == (
        "belt fetch-images: error: the following arguments are required: IMAGE"
    )


@pytest.mark.parametrize(
    ("fails", "said"),
    [
        ("version", "docker's daemon does not answer: no \\xff"),
        (
            "pull",
            f"could not fetch the test image {DATABASE} after 5 attempts: no \\xff",
        ),
    ],
)
def test_docker_output_that_is_not_utf8_is_refused_by_name(
    fails: str, said: str
) -> None:
    """Its words are escaped, and what it prints that nobody reads is no fault."""

    def docker(call: Call) -> Answer:
        failed = call.argv[1] in {fails, "image"}
        return Answer(int(failed), out=b"\xff", err=b"no \xff\n")

    with answering(docker), pytest.raises(findings.RefusedError) as refused:
        fetch_images.fetch([DATABASE])
    assert str(refused.value) == said
