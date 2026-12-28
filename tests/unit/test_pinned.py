"""Rows for belt/pinned.py: the pinned copy of a command, or none (#3544, #3568).

Each row plants a stand-in `gh` where the row says and names mise's data
directory, so which copy the machine has decides nothing. The refusal's
exact words are held here; a command's own rows hold that it ends in it.
"""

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
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Name a data directory for mise, and a PATH of one directory in it.

    Returns:
        The data directory; PATH is its `installs/gh/1.0.0`.

    """
    where = tmp_path / "data"
    monkeypatch.setenv("MISE_DATA_DIR", str(where))
    monkeypatch.delenv("MISE_INSTALLS_DIR", raising=False)
    monkeypatch.setenv("PATH", str(where / "installs" / "gh" / "1.0.0"))
    return where


def refusal() -> tuple[str, tuple[str, ...], str, int]:
    """Ask for `gh`, which is refused.

    Returns:
        The refusal's message, detail, subject and status.

    """
    with pytest.raises(findings.RefusedError) as refused:
        pinned.tool("gh")
    got = refused.value
    return str(got), got.detail, got.subject, got.status


def test_a_tool_inside_mises_installs_directory_is_started(
    data: Path, store: standins.Store
) -> None:
    """The path PATH gives is handed back, and it runs."""
    gh = store.plant(data / "installs" / "gh" / "1.0.0" / "gh", GH)
    assert pinned.tool("gh") == str(gh)
    ran = subprocess.run([pinned.tool("gh")], capture_output=True, text=True)
    assert ran.stdout == "the stand-in\n"


def test_a_tool_elsewhere_on_path_is_refused_naming_it_and_the_fix(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """A runner image's copy, first on PATH, is never the belt's."""
    image = store.plant(tmp_path / "usr" / "bin" / "gh", GH)
    monkeypatch.setenv("PATH", str(image.parent))
    assert refusal() == (
        f"{image} is not the belt's gh: it is outside {data / 'installs'}",
        (FIX,),
        "",
        1,
    )


def test_a_shim_in_the_data_directory_is_refused(
    data: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """A shim is a link to mise, which can live in the data directory itself."""
    mise = store.plant(data / "bin" / "mise", GH)
    shim = data / "shims" / "gh"
    shim.parent.mkdir()
    shim.symlink_to(mise)
    monkeypatch.setenv("PATH", str(shim.parent))
    assert refusal() == (
        f"{shim} is not the belt's gh: it is outside {data / 'installs'}",
        (FIX,),
        "",
        1,
    )


def test_a_link_in_the_installs_directory_to_a_tool_outside_is_refused(
    data: Path, tmp_path: Path, store: standins.Store
) -> None:
    """The real path decides, not the one PATH gives."""
    image = store.plant(tmp_path / "usr" / "bin" / "gh", GH)
    link = data / "installs" / "gh" / "1.0.0" / "gh"
    link.parent.mkdir(parents=True)
    link.symlink_to(image)
    assert refusal()[0] == (
        f"{link} is not the belt's gh: it is outside {data / 'installs'}"
    )


def test_an_installs_directory_reached_by_a_link_holds_its_tools(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """An installs directory named by a link is where the link leads."""
    gh = store.plant(data / "installs" / "gh" / "1.0.0" / "gh", GH)
    (tmp_path / "link").symlink_to(data / "installs")
    monkeypatch.setenv("MISE_INSTALLS_DIR", str(tmp_path / "link"))
    assert pinned.tool("gh") == str(gh)


@pytest.mark.usefixtures("data")
def test_a_tool_not_found_is_refused() -> None:
    """The same refusal: the tool and the fix."""
    assert refusal() == ("gh is not on PATH", (FIX,), "", 1)


@pytest.fixture
def yamllint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
    as_task: Callable[[str], None],
) -> Path:
    """Run lint:yaml at `tmp_path`, PATH holding git and mise's yamllint.

    Returns:
        The yamllint.

    """
    bins = tmp_path / "installs" / "bin"
    monkeypatch.setenv("MISE_INSTALLS_DIR", str(tmp_path / "installs"))
    monkeypatch.setenv("PATH", support.git_only(bins))
    monkeypatch.chdir(tmp_path)
    as_task("lint:yaml")
    return store.plant(bins / "yamllint", GH)


def test_a_tool_of_an_environment_the_tree_lacks_is_refused_though_found(
    yamllint: Path,
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The file is named, with no task running (#3589)."""
    assert yamllint.is_file()
    monkeypatch.delenv("MISE_TASK_NAME")
    track(tmp_path)
    with pytest.raises(findings.RefusedError) as refused:
        pinned.tool("yamllint", "pypi")
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        "yamllint is of the pypi environment, which this tree lacks",
        (support.lacks("pypi"),),
        1,
    )


def test_a_tool_of_an_environment_the_tree_has_is_looked_for(
    yamllint: Path, tmp_path: Path, track: support.Track
) -> None:
    """Its path, or where it is not installed the environment's own install."""
    (tmp_path / "mise.pypi.toml").touch()
    track(tmp_path)
    assert pinned.tool("yamllint", "pypi") == str(yamllint)
    yamllint.unlink()
    with pytest.raises(findings.RefusedError) as refused:
        pinned.tool("yamllint", "pypi")
    assert (str(refused.value), refused.value.detail) == (
        "yamllint is not on PATH",
        ("run `MISE_ENV=pypi mise install`",),
    )


def test_missing_collects_the_refusal_or_nothing(
    data: Path, store: standins.Store
) -> None:
    """For a command that says every missing input at once."""
    assert [str(each) for each in pinned.missing("gh")] == ["gh is not on PATH"]
    store.plant(data / "installs" / "gh" / "1.0.0" / "gh", GH)
    assert pinned.missing("gh") == []


@pytest.mark.parametrize(
    ("stated", "where"),
    [
        pytest.param(
            {"MISE_INSTALLS_DIR": "/tools", "MISE_DATA_DIR": "/data"},
            "/tools",
            id="its own",
        ),
        pytest.param(
            {"MISE_DATA_DIR": "/data", "XDG_DATA_HOME": "/xdg"},
            "/data/installs",
            id="in the data directory",
        ),
        pytest.param(
            {"XDG_DATA_HOME": "/xdg"}, "/xdg/mise/installs", id="in the shared one"
        ),
        pytest.param({}, "/home/x/.local/share/mise/installs", id="none"),
        pytest.param(
            {"MISE_INSTALLS_DIR": "", "MISE_DATA_DIR": "", "XDG_DATA_HOME": ""},
            "/home/x/.local/share/mise/installs",
            id="all empty",
        ),
    ],
)
def test_the_installs_directory_is_named_as_mise_names_it(
    stated: dict[str, str], where: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MISE_INSTALLS_DIR, else in MISE_DATA_DIR, XDG_DATA_HOME or the home."""
    monkeypatch.setenv("HOME", "/home/x")
    for name in ("MISE_INSTALLS_DIR", "MISE_DATA_DIR", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in stated.items():
        monkeypatch.setenv(name, value)
    assert str(pinned.installs_dir()) == where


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
