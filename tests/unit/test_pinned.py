"""Rows for belt/pinned.py: the belt's own install of a tool, or none (#3544).

Each row plants a stand-in `gh` where the row says and names mise's data
directory, so which copy the machine has decides nothing. The refusal's
exact words are held here; a command's own rows hold that it ends in it.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, pinned

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

GH = "#!/bin/sh\necho the stand-in\n"
FIX = "take the canon action in the job, or run the tree's install (`mise install`)"
HELD = (
    "mise.pypi.toml holds it: track that file, as the scaffold has it, and its"
    " lock, and run `MISE_ENV=pypi mise install`"
)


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


def refusal(environment: str = "") -> tuple[str, tuple[str, ...], str, int]:
    """Ask for `gh`, a tool of `environment`, which is refused.

    Returns:
        The refusal's message, detail, subject and status.

    """
    with pytest.raises(findings.RefusedError) as refused:
        pinned.tool("gh", environment)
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


def test_a_tool_of_an_environment_is_refused_naming_its_file(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """Not found, and found elsewhere: the file that holds the pin (#3580)."""
    assert refusal("pypi") == ("gh is not on PATH", (HELD,), "", 1)
    image = store.plant(tmp_path / "usr" / "bin" / "gh", GH)
    monkeypatch.setenv("PATH", str(image.parent))
    assert refusal("pypi") == (
        f"{image} is not the belt's gh: it is outside {data / 'installs'}",
        (HELD,),
        "",
        1,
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
