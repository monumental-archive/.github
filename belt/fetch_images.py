"""Fetch the container images a test needs, before a container is started (#3227).

    belt fetch-images <image>…

The gate installs every other pinned thing a task needs in a step that
fails by name. A container image a test starts was the one left to the
test: the fetch was `docker run`'s, tried once, and a registry that
failed one request read as failed tests. This is that fetch, on its own:
an image the daemon holds is left alone, and any other is asked for with
`docker pull --quiet` until it comes or ATTEMPTS have failed, which is
the refusal, with docker's last words. The images after it are not tried.

The daemon is asked for its version first, once, before any image is
looked at. One that does not answer is refused at once, with docker's
words: no registry was asked, so there is nothing to retry, and
`docker image inspect` fails alike for it and for an image it lacks.

It is called from the place a test framework runs once for the tests
that need the image, and the container is then started with
`docker run --pull never`. A fixture calls `fetch` in process, with the
environment its docker runs in; the command's docker runs in its own.

It is a guard: it manages a registry that fails, and the read of the
network stays, because the tests need the image.
"""

from __future__ import annotations

import argparse
import subprocess
import time
from typing import TYPE_CHECKING

from belt import decoded, findings, tool_run, workflow_command

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

# The count and the waits of the canon's other fetch of a pinned thing,
# the cosign install in .github/actions/source-attest/action.yml: after
# each failed attempt but the last, PAUSE seconds times its number.
ATTEMPTS = 5
PAUSE = 10


def docker(
    *args: str, env: Mapping[str, str] | None
) -> subprocess.CompletedProcess[bytes]:
    """Run docker to its end, keeping what it says.

    A docker that cannot be started is `tool_run.unstarted`'s refusal.

    Returns:
        The finished command.

    """
    try:
        return subprocess.run(["docker", *args], env=env, capture_output=True)
    except OSError as err:
        tool_run.unstarted(err, "docker")


def fetch(images: Iterable[str], env: Mapping[str, str] | None = None) -> None:
    """Have the daemon hold each image, in order, saying how each is held.

    `env` is the environment docker runs in; without one, this process's.

    Raises:
        findings.RefusedError: the daemon does not answer, with docker's
            words. An image that cannot be fetched is `held`'s.

    """
    asked = docker("version", "--format", "{{.Server.Version}}", env=env)
    if asked.returncode != 0:
        raise findings.RefusedError(
            "docker's daemon does not answer:"
            f" {decoded.shown_text(asked.stderr).strip()}"
        )
    for image in images:
        workflow_command.say(f"{image}: {held(image, env)}")


def held(image: str, env: Mapping[str, str] | None) -> str:
    """Have a daemon that answers hold an image, fetching it where it does not.

    Returns:
        How it is held: `present`, or `fetched, attempt <n>`.

    Raises:
        findings.RefusedError: every attempt failed, naming the image,
            with docker's words for the last.

    """
    if docker("image", "inspect", image, env=env).returncode == 0:
        return "present"
    attempt = 1
    while (pulled := docker("pull", "--quiet", image, env=env)).returncode != 0:
        if attempt == ATTEMPTS:
            raise findings.RefusedError(
                f"could not fetch the test image {image} after {attempt} attempts:"
                f" {decoded.shown_text(pulled.stderr).strip()}"
            )
        time.sleep(attempt * PAUSE)
        attempt += 1
    return f"fetched, attempt {attempt}"


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    images: list[str]


def main(argv: list[str]) -> int:
    """Fetch the images the arguments name.

    Returns:
        0 when the daemon holds them all; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt fetch-images",
        description="Fetch the container images a test needs, retrying each",
    )
    parser.add_argument(
        "images", nargs="+", metavar="IMAGE", help="an image's reference"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    fetch(args.images)
    return 0
