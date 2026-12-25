"""Fetch the container images a test needs, before a container is started (#3227).

    belt fetch-images <image>…

The gate installs every other pinned thing a task needs in a step that
fails by name. A container image a test starts was the one left to the
test: the fetch was `docker run`'s, tried once, and a registry that
failed one request read as failed tests. This is that fetch, on its own:
an image the daemon holds is left alone, and any other is asked for with
`docker pull --quiet` until it comes or ATTEMPTS have failed, which is
the refusal, with docker's last words. The images after it are not tried.

It is called from the place a test framework runs once for the tests
that need the image, and the container is then started with
`docker run --pull never`. A fixture calls `fetch` in process, with the
environment its docker runs in.

It is a guard: it manages a registry that fails, and the read of the
network stays, because the tests need the image.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import time
from typing import TYPE_CHECKING

from belt import findings, tool_run

if TYPE_CHECKING:
    from collections.abc import Mapping

# The count and the waits of the canon's other fetch of a pinned thing,
# the cosign install in .github/actions/source-attest/action.yml: after
# each failed attempt but the last, PAUSE seconds times its number.
ATTEMPTS = 5
PAUSE = 10


def docker(*args: str, env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    """Run docker to its end in the environment given, keeping what it says.

    A docker that cannot be started is `tool_run.unstarted`'s refusal.

    Returns:
        The finished command.

    """
    try:
        return subprocess.run(
            ["docker", *args], env=env, capture_output=True, text=True
        )
    except OSError as err:
        tool_run.unstarted(err, "docker")


def fetch(image: str, env: Mapping[str, str]) -> str:
    """Have the daemon hold an image, fetching it where it does not.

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
                f" {pulled.stderr.strip()}"
            )
        time.sleep(attempt * PAUSE)
        attempt += 1
    return f"fetched, attempt {attempt}"


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    images: list[str]


def main(argv: list[str]) -> int:
    """Fetch each image in order, saying how each is held.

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
    for image in args.images:
        print(f"{image}: {fetch(image, os.environ)}", flush=True)
    return 0
