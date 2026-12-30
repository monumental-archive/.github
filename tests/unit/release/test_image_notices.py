"""`belt image-notices` against a stub docker, in process (#3449).

The stub's one image is a directory beside it, `root`, that a row
changes, and it records every call. A copy of what the image has not is
refused as docker 29.7.2 refuses it, in the words it printed on
2026-12-28 for an image with no such directory.
"""

import json
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher
from belt.release import image_notices, notices
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from tests.support import standins

IMAGE = "oci-under-test:amd64"
OWN = "/usr/share/licenses/tool/LICENSES"
THIRD_PARTY = "/usr/share/licenses/tool/THIRD-PARTY-LICENSES"
EMPTY = "it holds no file"

# Beside it: `root`, the image's files; `fails`, the one verb it refuses;
# `mute`, where what it refuses is refused without a word; `calls`, what
# it was asked, a line a call.
STUB = """#!/bin/sh
here=${0%/*}
echo "$*" >> "${here}/calls"
if [ "$2" = "$(cat "${here}/fails")" ]; then
  [ -e "${here}/mute" ] || echo "Error response from daemon: no $2" >&2
  exit 3
fi
case $2 in
  create) echo c0ffee ;;
  cp)
    path=${3#c0ffee:}
    if [ ! -e "${here}/root${path}" ]; then
      [ ! -e "${here}/mute" ] || exit 1
      why="Could not find the file ${path} in container c0ffee"
      echo "Error response from daemon: ${why}" >&2
      exit 1
    fi
    cp -R "${here}/root${path}" "$4"
    ;;
esac
"""


class Docker:
    """The stub docker, the image it holds, and what it was asked."""

    def __init__(self, bin_dir: Path) -> None:
        """Hold an image with a text in each directory, refusing nothing."""
        self.bin_dir = bin_dir
        self.fails("")
        for directory in (OWN, THIRD_PARTY):
            self.at(directory).mkdir(parents=True)
            (self.at(directory) / "MIT.txt").write_text("a text\n")

    def at(self, path: str) -> Path:
        """Find a path of the image's.

        Returns:
            Where the stub keeps it.

        """
        return self.bin_dir / "root" / path.removeprefix("/")

    def fails(self, verb: str) -> None:
        """Name the one `docker container` verb that is refused."""
        (self.bin_dir / "fails").write_text(verb)

    def calls(self) -> list[list[str]]:
        """Read every call the stub was given.

        Returns:
            The words of each, in order.

        """
        lines = (self.bin_dir / "calls").read_text().splitlines()
        return [line.split() for line in lines]


@pytest.fixture
def docker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Docker:
    """Put the stub first on PATH, for a caller that declares a crate.

    The command is named by itself. An empty ORG_FINDINGS records nothing (#1976).

    Returns:
        The stub.

    """
    monkeypatch.setattr(sys, "argv", ["image-notices"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/tool")
    monkeypatch.setenv("UNTRUSTED_BINARY_CRATE", "crates/tool")
    bin_dir = tmp_path / "bin"
    store.plant(bin_dir / "docker", STUB)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return Docker(bin_dir)


def refusal(lacking: dict[str, str]) -> str:
    """Say what the command prints of an image that lacks directories.

    Returns:
        The finding's head, then a line for each directory and its reason.

    """
    return (
        f"::error::image-notices: {IMAGE}: the image lacks licence texts it owes;"
        " its Dockerfile copies them in (docs/release.md)\n"
        + "".join(f"  {directory}/: {why}\n" for directory, why in lacking.items())
    )


def absent(directory: str) -> str:
    """Say what docker prints of a directory an image has not.

    Returns:
        Its line.

    """
    return (
        f"Error response from daemon: Could not find the file {directory}"
        " in container c0ffee"
    )


def workspace(root: Path, *directories: str) -> dict[str, object]:
    """Spell cargo's account of a workspace, one member for each directory.

    Returns:
        The document, each member named `<n>-of-<directory>`, with a bin.

    """
    packages = [
        {
            "id": f"{number}-id",
            "name": f"{number}-of-{directory}",
            "manifest_path": str(root / directory / "Cargo.toml"),
            "targets": [{"name": "tool", "kind": ["bin"]}],
        }
        for number, directory in enumerate(directories)
    ]
    return {"packages": packages, "workspace_default_members": []}


def test_an_image_ships_its_crate_s_package_on_each_arch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The declared directory's package by cargo's name, for the musl targets."""
    monkeypatch.chdir(tmp_path)
    document = workspace(tmp_path.resolve(), "library", "tool")
    with answering(lambda _: Answer(out=json.dumps(document).encode())):
        shipped = image_notices.shipments("tool")
    assert shipped == [
        notices.Shipment(["1-of-tool"], f"{arch}-unknown-linux-musl")
        for arch in ("x86_64", "aarch64")
    ]


def test_an_image_with_no_crate_ships_nothing_compiled() -> None:
    """And cargo is not asked."""
    assert image_notices.shipments("") == []


@pytest.mark.parametrize("held", [(), ("tool", "tool")])
def test_a_crate_directory_that_is_not_one_package_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: tuple[str, ...]
) -> None:
    """In the words of the build step that makes the same demand."""
    monkeypatch.chdir(tmp_path)
    document = workspace(tmp_path.resolve(), *held)
    with (
        answering(lambda _: Answer(out=json.dumps(document).encode())),
        pytest.raises(findings.RefusedError) as refused,
    ):
        image_notices.shipments("tool")
    assert str(refused.value) == f"binary-crate resolves to {len(held)} packages"


def test_an_image_with_both_passes(
    docker: Docker, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its two directories alone are read, and nothing is run, pulled or left."""
    assert image_notices.main([IMAGE]) == 0
    assert capfd.readouterr() == ("", "")
    create, own, third_party, remove = docker.calls()
    assert create == ["container", "create", "--pull", "never", IMAGE, "unstarted"]
    assert own[:3] == ["container", "cp", f"c0ffee:{OWN}"]
    assert third_party[:3] == ["container", "cp", f"c0ffee:{THIRD_PARTY}"]
    assert not Path(own[3]).exists()
    assert not Path(third_party[3]).exists()
    assert remove == ["container", "rm", "--volumes", "c0ffee"]


@pytest.mark.parametrize(
    "lacking",
    [(OWN,), (THIRD_PARTY,), (OWN, THIRD_PARTY)],
    ids=["own", "third-party", "both"],
)
def test_an_image_without_a_directory_is_refused_by_name(
    docker: Docker, capfd: pytest.CaptureFixture[str], lacking: tuple[str, ...]
) -> None:
    """Each directory that is not there is named, and the container removed."""
    for directory in lacking:
        shutil.rmtree(docker.at(directory))
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    want = refusal({directory: absent(directory) for directory in lacking})
    assert capfd.readouterr() == ("", want)
    assert docker.calls()[-1] == ["container", "rm", "--volumes", "c0ffee"]


def test_a_copy_docker_refuses_without_a_word_is_a_lack(
    docker: Docker, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its status alone says the directory was not read."""
    shutil.rmtree(docker.at(OWN))
    (docker.bin_dir / "mute").touch()
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    assert capfd.readouterr() == ("", refusal({OWN: "docker exited 1"}))


def test_an_image_with_no_crate_owes_its_own_texts_alone(
    docker: Docker, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing is compiled in: no notices are asked for, its own texts are."""
    monkeypatch.setenv("UNTRUSTED_BINARY_CRATE", "")
    shutil.rmtree(docker.at(THIRD_PARTY))
    assert image_notices.main([IMAGE]) == 0
    assert capfd.readouterr() == ("", "")
    shutil.rmtree(docker.at(OWN))
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    assert capfd.readouterr() == ("", refusal({OWN: absent(OWN)}))


def test_texts_under_another_name_are_not_read(
    docker: Docker, capfd: pytest.CaptureFixture[str]
) -> None:
    """Another artifact's directories stand in for neither of the image's."""
    licences = docker.at("/usr/share/licenses")
    (licences / "tool").rename(licences / "extension")
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    want = refusal({OWN: absent(OWN), THIRD_PARTY: absent(THIRD_PARTY)})
    assert capfd.readouterr() == ("", want)


@pytest.mark.parametrize("name", ["GITHUB_REPOSITORY", "UNTRUSTED_BINARY_CRATE"])
def test_an_input_not_set_is_refused_before_docker(
    docker: Docker,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    name: str,
) -> None:
    """A step that does not state an input is named, and judges nothing."""
    monkeypatch.delenv(name)
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    want = f"::error::image-notices: {name} must be set\n"
    assert capfd.readouterr() == ("", want)
    assert not (docker.bin_dir / "calls").exists()


def test_a_repository_of_another_shape_is_refused_before_docker(
    docker: Docker, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A finding, annotated as the step's others are, never a traceback (#3723)."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "tool")
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    want = "::error::image-notices: 'tool' is not a repository's owner/name\n"
    assert capfd.readouterr() == ("", want)
    assert not (docker.bin_dir / "calls").exists()


def test_an_empty_directory_is_no_text(
    docker: Docker, capfd: pytest.CaptureFixture[str]
) -> None:
    """A directory holding directories alone is refused; a nested text is one."""
    (docker.at(OWN) / "MIT.txt").unlink()
    (docker.at(OWN) / "nested").mkdir()
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    assert capfd.readouterr() == ("", refusal({OWN: EMPTY}))
    (docker.at(OWN) / "nested" / "MIT.txt").write_text("a text\n")
    assert image_notices.main([IMAGE]) == 0


def test_a_link_is_no_text(
    docker: Docker, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A link to a text is not one, whatever the machine has at its target."""
    text = docker.at(OWN) / "MIT.txt"
    text.rename(tmp_path / "MIT.txt")
    text.symlink_to(tmp_path / "MIT.txt")
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    assert capfd.readouterr() == ("", refusal({OWN: EMPTY}))


@pytest.mark.parametrize("verb", ["create", "rm"])
def test_a_docker_that_refuses_without_a_word_is_its_status(
    docker: Docker, capfd: pytest.CaptureFixture[str], verb: str
) -> None:
    """A refusal always says something."""
    docker.fails(verb)
    (docker.bin_dir / "mute").touch()
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    want = "::error::image-notices: docker exited 3\n"
    assert capfd.readouterr() == ("", want)


@pytest.mark.parametrize("verb", ["create", "rm"])
def test_a_docker_that_refuses_is_the_refusal(
    docker: Docker, capfd: pytest.CaptureFixture[str], verb: str
) -> None:
    """An image with both is still red when docker is, in docker's words."""
    docker.fails(verb)
    assert launcher.ended(lambda: image_notices.main([IMAGE])) == 1
    want = f"::error::image-notices: Error response from daemon: no {verb}\n"
    assert capfd.readouterr() == ("", want)
    assert docker.calls()[-1][1] == verb


def test_a_container_whose_id_is_not_utf8_is_refused() -> None:
    """Docker's answer is read by the belt's one rule (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff\n")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        image_notices.docker("container", "create")


def test_words_that_are_not_utf8_are_shown() -> None:
    """Why docker failed is never lost to its encoding (#3679)."""
    with (
        answering(lambda _: Answer(1, err=b"no \xff\n")),
        pytest.raises(findings.RefusedError, match=r"^no \\xff$"),
    ):
        image_notices.docker("container", "create")
