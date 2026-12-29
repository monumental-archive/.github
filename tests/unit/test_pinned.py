"""Rows for belt/pinned.py: a tool PATH gives, a pinned toolchain, or none.

Each row names its own PATH and stands in for what is on it, so which
copy the machine has decides nothing (#3568, #3583). The refusal's exact
words are held here; a command's own rows hold that it ends in it.
"""

import os
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, pinned
from tests.support import shared as support
from tests.support import standins

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


GH = "#!/bin/sh\necho the stand-in\n"
FIX = "take the canon action in the job, or run the tree's install (`mise install`)"


@pytest.fixture
def standing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> Callable[[str], None]:
    """Stand a row at `tmp_path`, no task running, its PATH `bin` with git in it.

    Returns:
        The tracker: a file the tree is to hold, in.

    """
    path = support.git_only(tmp_path / "bin")
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.chdir(tmp_path)

    def stand(name: str) -> None:
        (tmp_path / name).touch()
        track(tmp_path)
        monkeypatch.setenv("PATH", path)

    return stand


def refusal(environment: str = "") -> tuple[str, tuple[str, ...], str, int]:
    """Ask for `gh`, a tool of `environment`, which is refused.

    Returns:
        The refusal's message, detail, subject and status.

    """
    with pytest.raises(findings.RefusedError) as refused:
        pinned.tool("gh", environment)
    got = refused.value
    return str(got), got.detail, got.subject, got.status


def test_the_copy_path_gives_is_started_wherever_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """The first on PATH, as PATH gives it, and it runs."""
    first = store.plant(tmp_path / "one" / "gh", GH)
    second = store.plant(tmp_path / "two" / "gh", "#!/bin/sh\n")
    monkeypatch.setenv("PATH", os.pathsep.join([str(first.parent), str(second.parent)]))
    assert pinned.tool("gh") == str(first)
    ran = subprocess.run([pinned.tool("gh")], capture_output=True, text=True)
    assert ran.stdout == "the stand-in\n"


def test_a_windows_install_is_the_belts_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """Where mise installs there is mise's to say, and is not asked (#3583)."""
    install = r"D:\mise\i\cli-42ukeadv\.mise-bins\gh.EXE"
    monkeypatch.setattr(shutil, "which", {"gh": install}.get)
    assert pinned.tool("gh") == install


@pytest.mark.parametrize(
    ("environment", "fix"),
    [
        pytest.param("", FIX, id="the base"),
        pytest.param("pypi", "run `MISE_ENV=pypi mise install`", id="its install"),
    ],
)
def test_a_tool_path_does_not_give_is_refused_with_its_fix(
    environment: str, fix: str, standing: Callable[[str], None]
) -> None:
    """By name; a tool of an environment the tree has takes that one's install."""
    standing("mise.pypi.toml")
    assert refusal(environment) == ("gh is not on PATH", (fix,), "", 1)


def test_a_tool_of_an_environment_the_tree_lacks_is_refused_though_found(
    tmp_path: Path, standing: Callable[[str], None], store: standins.Store
) -> None:
    """The file is named, with no task running; tracked, the path is given (#3589)."""
    yamllint = store.plant(tmp_path / "bin" / "yamllint", GH)
    standing("a.yml")
    with pytest.raises(findings.RefusedError) as refused:
        pinned.tool("yamllint", "pypi")
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        "yamllint is of the pypi environment, which this tree lacks",
        (support.lacks("pypi"),),
        1,
    )
    standing("mise.pypi.toml")
    assert pinned.tool("yamllint", "pypi") == str(yamllint)


def test_missing_collects_the_refusal_or_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """For a command that says every missing input at once."""
    monkeypatch.setenv("PATH", str(tmp_path))
    assert [str(each) for each in pinned.missing("gh")] == ["gh is not on PATH"]
    store.plant(tmp_path / "gh", GH)
    assert pinned.missing("gh") == []


# A mise that logs what it is asked, and names a cargo where the row's tree
# pins one.
ASKED = """#!/bin/sh
echo "$*" >> "$ASKED"
if [ -n "$PINNED" ]; then echo "$PINNED"; exit; fi
echo "mise ERROR $2 is not currently active. NO_COLOR=$NO_COLOR" >&2
exit 1
"""


@pytest.fixture
def image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Path:
    """Put a cargo of the machine's own on PATH, and a mise beside it.

    Returns:
        The machine's cargo, which writes `ran` beside itself.

    """
    bins = tmp_path / "bin"
    store.plant(bins / "mise", ASKED)
    monkeypatch.setenv("PATH", str(bins))
    monkeypatch.setenv("ASKED", str(tmp_path / "asked"))
    return store.plant(bins / "cargo", '#!/bin/sh\n: > "${0%/*}/ran"\n')


def test_a_toolchain_the_config_pins_is_started(
    image: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """The path mise gives, and not the first on PATH; mise is asked once."""
    cargo = store.plant(tmp_path / "pin" / "cargo", GH)
    monkeypatch.setenv("PINNED", str(cargo))
    ran = subprocess.run(
        [pinned.toolchain("cargo")], capture_output=True, text=True, check=True
    )
    assert ran.stdout == "the stand-in\n"
    assert pinned.toolchain("cargo") == str(cargo)
    assert (tmp_path / "asked").read_text() == "which cargo\n"
    assert not image.with_name("ran").exists()


def test_a_toolchain_no_config_pins_is_refused(image: Path) -> None:
    """A runner image's cargo, on PATH, is never the repository's (#3568)."""
    with pytest.raises(findings.RefusedError) as refused:
        subprocess.run([pinned.toolchain("cargo")], check=True)
    assert not image.with_name("ran").exists()
    assert str(refused.value) == "mise names no cargo that this repository pins"
    assert refused.value.detail == (
        "mise ERROR cargo is not currently active. NO_COLOR=1",
        "pin its toolchain in this repository's mise config, and install it",
        (
            "a belt task that starts a toolchain says"
            " `# gate: repository-toolchain` in its file"
        ),
    )


def test_a_toolchain_with_no_mise_to_ask_is_refused(image: Path) -> None:
    """Nothing says which cargo is the repository's, so none is started."""
    image.with_name("mise").unlink()
    with pytest.raises(findings.RefusedError) as refused:
        pinned.toolchain("cargo")
    assert str(refused.value) == (
        "mise is not on PATH, so nothing names this repository's cargo"
    )


def test_a_mise_that_cannot_be_started_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the system's words, where PATH ends in a file."""
    (tmp_path / "file").touch()
    monkeypatch.setenv("PATH", str(tmp_path / "file"))
    with pytest.raises(findings.RefusedError) as refused:
        pinned.toolchain("cargo")
    assert (str(refused.value), refused.value.subject) == ("Not a directory", "mise")


@pytest.mark.parametrize(
    ("answer", "refusal"),
    [
        pytest.param(
            "exit 0",
            ("mise names no cargo that this repository pins", ""),
            id="no path",
        ),
        pytest.param(
            "printf '/pin/\\377\\n'",
            ("not UTF-8: byte 5 cannot be decoded", "mise"),
            id="not UTF-8",
        ),
        pytest.param(
            "printf '/pin/\\000\\n'",
            ("what it names is not a path", "mise"),
            id="a NUL",
        ),
    ],
)
def test_an_answer_that_names_no_path_is_refused(
    answer: str,
    refusal: tuple[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
) -> None:
    """Though mise ended with 0: an empty path would be started as a command."""
    store.plant(tmp_path / "mise", f"#!/bin/sh\n{answer}\n")
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as refused:
        pinned.toolchain("cargo")
    assert (str(refused.value), refused.value.subject) == refusal


def test_mises_words_are_shown_whatever_their_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """A byte that is not UTF-8 is written as its escape."""
    store.plant(tmp_path / "mise", "#!/bin/sh\nprintf 'no \\377' >&2\nexit 1\n")
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as refused:
        pinned.toolchain("cargo")
    assert refused.value.detail[0] == "no \\xff"


@pytest.mark.parametrize("pins", [True, False])
@pytest.mark.usefixtures("image")
def test_another_tree_is_held_to_its_own_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, pins: bool
) -> None:
    """Asked in that tree, and refused on its label; `sh` is no toolchain's."""
    if pins:
        monkeypatch.setenv("PINNED", "/pin/cargo")
    refused = []
    try:
        pinned.held("cargo", tmp_path / "other", os.environ, "v1")
    except findings.RefusedError as err:
        refused = [(str(err), err.subject)]
    said = "mise names no cargo that this repository pins"
    assert refused == ([] if pins else [(said, "v1")])
    pinned.held("sh", tmp_path / "other", os.environ, "v1")
    asked = (tmp_path / "asked").read_text()
    assert asked == f"-C {tmp_path / 'other'} which cargo\n"


@pytest.mark.usefixtures("image")
def test_missing_collects_a_toolchains_refusal_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one collector, asked for either kind."""
    assert [str(each) for each in pinned.missing("cargo", pinned.toolchain)] == [
        "mise names no cargo that this repository pins"
    ]
    monkeypatch.setenv("PINNED", "/pin/cargo")
    assert pinned.missing("cargo", pinned.toolchain) == []


@pytest.fixture
def handed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Path:
    """Put a mise on PATH that knows one pin handed over, and its cargo.

    Returns:
        The cargo that `rust@1.99.1` provides.

    """
    bins = tmp_path / "bin"
    store.plant(bins / "mise", standins.given("rust@1.99.1"))
    monkeypatch.setenv("PATH", str(bins))
    return store.plant(bins / "cargo", GH)


def test_a_pin_handed_over_is_asked_for_in_the_belts_own_tree(handed: Path) -> None:
    """A step that holds an identity reads no config of the caller's (#3459)."""
    assert pinned.toolchain("cargo", "rust@1.99.1") == str(handed)


@pytest.mark.parametrize(
    ("command", "pin"), [("npm", "rust@1.99.1"), ("cargo", "node@24.11.1")]
)
@pytest.mark.usefixtures("handed")
def test_a_command_the_pin_does_not_provide_is_refused(command: str, pin: str) -> None:
    """The command and the pin by name, mise's words the detail."""
    with pytest.raises(findings.RefusedError) as refused:
        pinned.toolchain(command, pin)
    assert (str(refused.value), refused.value.detail) == (
        f"mise names no {command} that {pin} provides",
        (f"mise ERROR {command} is not a mise bin",),
    )


@pytest.mark.usefixtures("handed")
def test_a_pin_handed_over_is_not_the_configs() -> None:
    """Asked with no pin, the config decides, and there it names none."""
    pinned.toolchain("cargo", "rust@1.99.1")
    with pytest.raises(findings.RefusedError, match=r"that this repository pins$"):
        pinned.toolchain("cargo")


def test_a_tasks_command_is_put_on_the_pinned_toolchain(
    image: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its first word where it is a toolchain's; every other word as written."""
    monkeypatch.setenv("PINNED", str(tmp_path / "pin" / "cargo"))
    command = ["cargo", "nextest", "run"]
    want = [str(tmp_path / "pin" / "cargo"), "nextest", "run"]
    assert pinned.resolved(command) == want
    assert command == ["cargo", "nextest", "run"]
    assert pinned.resolved(["sh", "-c", "cargo"]) == ["sh", "-c", "cargo"]
    assert not image.with_name("ran").exists()


def test_a_command_is_spelled_by_its_programs_name() -> None:
    """What a message says is what a person types, not where mise put it."""
    assert pinned.spelled(["/pin/cargo", "fetch", "a/b"]) == "cargo fetch a/b"
