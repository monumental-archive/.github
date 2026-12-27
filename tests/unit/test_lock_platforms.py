"""Table tests for lint:lock-platforms (#810).

edtf v1.3.0's publish failed its x86_64-apple-darwin leg after the tag
was minted: wasm-pack and node were locked for three platforms, not the
four the release builds on, and the gate never asks for macos-x64. The
lint joins the publish stub's declared binary targets to the lock.

The command runs in process, in a git tree each row plants and tracks
(#2706). The defaults come from the canon's real publish.yml, read
through the package's own tree, so the lint and the input it derives
from cannot drift apart.

Each guard is planted both directions: the baseline tree is red with
its exact message, and removing the guard's input turns that same tree
into the guard's skip line. Red rows assert the message, not just the
exit status (#650).
"""

import itertools
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, findings, launcher, lock_platforms
from belt.release import matrix

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

NAME = "lint:lock-platforms"
STUB_PATH = ".github/workflows/publish.yml"
REMOTE = "monumental-archive/.github/.github/workflows/publish.yml@" + "a" * 40


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding (#1934)."""
    as_task(NAME)


pytestmark = pytest.mark.usefixtures("_task")


def stub(with_lines: str, uses: str = REMOTE) -> str:
    """Build a publish caller with the given `with:` body.

    Returns:
        The workflow text.

    """
    return (
        "---\n"
        "name: publish\n"
        '"on":\n'
        "  push:\n"
        "    tags:\n"
        "      - v*\n"
        "permissions: {}\n"
        "jobs:\n"
        "  publish:\n"
        f"    uses: {uses} # v1.0.0\n"
        "    with:\n"
        f"{with_lines}"
        "    permissions:\n"
        "      contents: read\n"
        "...\n"
    )


RUST_BINARY = stub("      classes: rust-crate,rust-binary # the CLI\n")
ICU = '"github:unicode-org/icu" = { version = "78.3", os = ["macos"] }\n'
CONFIG = '[tools]\nnode = "26.5.1"\n"cargo:cargo-fuzz" = "0.13.2"\n'


def entry(tool: str, version: str, platforms: tuple[str, ...]) -> str:
    """Build one lock entry with a table per platform.

    Returns:
        The entry's TOML.

    """
    out = f'[[tools."{tool}"]]\nversion = "{version}"\nbackend = "x:{tool}"\n\n'
    for key in platforms:
        out += f'[tools."{tool}"."platforms.{key}"]\nchecksum = "sha256:00"\n\n'
    return out


THREE = ("linux-arm64", "linux-x64", "macos-arm64")
FOUR = (*THREE, "macos-x64")
# The baseline: v1.3.0's shape — node locked for three of four.
LOCK = entry("node", "26.5.1", THREE) + entry("cargo:cargo-fuzz", "0.13.2", ())

# The words a target declaration this cannot read is refused with.
TARGETS = "cannot read the declared release targets"
DECLARE = (
    "declare them as a comma-separated string, e.g. binary-targets: a,b — a target",
    "list this cannot read is not one it may pass",
)

RED = (
    f"{NAME}: mise.lock lacks platforms the release builds on:\n"
    "  macos-x64: node@26.5.1\n"
    f"    declared by {STUB_PATH} (rust-binary: binary-targets, the canon default)\n"
    "  each binary leg runs `mise install --locked` on its target's own runner\n"
    "  and fails there, after the tag is minted (#810). Resolve them with:\n"
    "    mise lock --platform macos-x64 node\n"
)


def plant(
    root: Path, files: dict[str, str], untracked: dict[str, str], *, env: support.Env
) -> None:
    """Write a git tree holding `files` tracked and `untracked` beside them."""
    environ = env()
    for rel, text in (files | untracked).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=root, env=environ, check=True)
    if files:
        subprocess.run(["git", "add", "--", *files], cwd=root, env=environ, check=True)


class Checked(Protocol):
    """What the `checked` fixture hands a row."""

    def __call__(
        self, files: dict[str, str], untracked: dict[str, str] | None = ...
    ) -> None:
        """Run checked."""
        ...


@pytest.fixture
def checked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env: support.Env
) -> Checked:
    """Plant a tree and stand in it, as the task runs (#1697, #2706).

    The command lists the tree's tracked workflows and finds its config
    and lock itself.

    Returns:
        A function that plants `files` (and `untracked`) and steps in.

    """
    made = itertools.count()

    def lay_out(files: dict[str, str], untracked: dict[str, str] | None = None) -> None:
        root = tmp_path / f"tree{next(made)}"
        root.mkdir()
        plant(root, files, untracked or {}, env=env)
        monkeypatch.chdir(root)

    return lay_out


def tree(**overrides: str | None) -> dict[str, str]:
    """Build the baseline tree with files replaced or (None) removed.

    Returns:
        path -> text.

    """
    files = {"mise.toml": CONFIG, "mise.lock": LOCK, STUB_PATH: RUST_BINARY}
    for key, value in overrides.items():
        rel = {"config": "mise.toml", "lock": "mise.lock", "stub": STUB_PATH}[key]
        if value is None:
            files.pop(rel)
        else:
            files[rel] = value
    return files


# Assertions shared by the rows.
def assert_red(
    files: dict[str, str],
    message: str = RED,
    *,
    capfd: pytest.CaptureFixture[str],
    checked: Checked,
) -> None:
    """Assert exit 1 with exactly `message` on stderr."""
    checked(files)
    status = lock_platforms.main([])
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == message
    assert not out


def assert_out(
    files: dict[str, str],
    line: str,
    *,
    capfd: pytest.CaptureFixture[str],
    checked: Checked,
    **kw: dict[str, str],
) -> None:
    """Assert exit 0 with exactly one stdout line and no stderr."""
    checked(files, **kw)
    status = lock_platforms.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == f"{NAME}: {line}\n"
    assert not err


def assert_ok(
    files: dict[str, str],
    count: int,
    platforms: str,
    *,
    capfd: pytest.CaptureFixture[str],
    checked: Checked,
) -> None:
    """Assert the green summary line."""
    assert_out(
        files,
        f"{count} configured entries with platform tables in mise.lock"
        f" cover {platforms}",
        capfd=capfd,
        checked=checked,
    )


ALL = "linux-arm64,linux-x64,macos-arm64,macos-x64"


# Each guard planted both directions against the baseline.
def test_the_baseline_is_red(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Every guard's input present: the v1.3.0 shape reds."""
    assert_red(tree(), capfd=capfd, checked=checked)


def test_no_mise_config_skips(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """No config: nothing installs, nothing to cover."""
    assert_out(
        tree(config=None), "no mise config, skipped", capfd=capfd, checked=checked
    )


def test_no_lock_skips(capfd: pytest.CaptureFixture[str], checked: Checked) -> None:
    """No lock: --locked is not in play."""
    assert_out(tree(lock=None), "no mise.lock, skipped", capfd=capfd, checked=checked)


def test_an_untracked_config_is_no_config(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """A mise.toml on disk and not in git is not the tree's (#2013)."""
    assert_out(
        tree(config=None),
        "no mise config, skipped",
        untracked={"mise.toml": CONFIG},
        capfd=capfd,
        checked=checked,
    )


def test_an_untracked_lock_is_no_lock(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """A mise.lock on disk and not in git is not the tree's (#2013)."""
    assert_out(
        tree(lock=None),
        "no mise.lock, skipped",
        untracked={"mise.lock": LOCK},
        capfd=capfd,
        checked=checked,
    )


def test_no_tracked_workflow_skips(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """No workflows at all: no publish stub."""
    assert_out(
        tree(stub=None), "no publish stub, skipped", capfd=capfd, checked=checked
    )


def test_an_untracked_stub_is_not_read(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Tracked files only: a stub on disk but not in git is not the stub."""
    assert_out(
        tree(stub=None),
        "no publish stub, skipped",
        untracked={STUB_PATH: RUST_BINARY},
        capfd=capfd,
        checked=checked,
    )


def test_a_workflow_calling_something_else_skips(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Only a caller of publish.yml is the publish stub."""
    other = RUST_BINARY.replace("workflows/publish.yml", "workflows/release.yml")
    assert_out(
        tree(stub=other), "no publish stub, skipped", capfd=capfd, checked=checked
    )


def test_no_binary_class_skips(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """The canon's own shape: source-archive builds on no target runner."""
    assert_out(
        tree(stub=stub("      classes: source-archive\n")),
        f"{STUB_PATH} declares no binary class, skipped",
        capfd=capfd,
        checked=checked,
    )


# Shapes the lint must pass.
def test_all_four_platforms_pass(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """The fixed lock: edtf after #185."""
    assert_ok(
        tree(lock=entry("node", "26.5.1", FOUR)), 1, ALL, capfd=capfd, checked=checked
    )


def test_a_tool_without_platform_tables_is_outside(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """cargo: and rust entries carry no tables; nothing to judge."""
    lock = entry("node", "26.5.1", FOUR) + entry("cargo:cargo-fuzz", "0.13.2", ())
    assert_ok(tree(lock=lock), 1, ALL, capfd=capfd, checked=checked)


def test_a_stale_lock_entry_is_not_installed(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """v1.3.0's lock carried nine unconfigured entries; the leg named none."""
    lock = entry("node", "26.5.1", FOUR) + entry("gitleaks", "8.30.1", THREE)
    assert_ok(tree(lock=lock), 1, ALL, capfd=capfd, checked=checked)


def test_an_os_restricted_tool_is_held_only_where_it_installs(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Edtf's icu is macos-only; its linux tables are not owed."""
    config = CONFIG + ICU
    lock = entry("node", "26.5.1", FOUR) + entry(
        "github:unicode-org/icu", "78.3", ("macos-arm64", "macos-x64")
    )
    assert_ok(tree(config=config, lock=lock), 2, ALL, capfd=capfd, checked=checked)


def test_a_declared_subset_is_all_that_is_owed(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """binary-targets read from the stub override the canon default."""
    subset = stub(
        "      classes: rust-binary\n"
        '      binary-targets: "x86_64-unknown-linux-musl,aarch64-apple-darwin"\n'
    )
    assert_ok(
        tree(stub=subset), 1, "linux-x64,macos-arm64", capfd=capfd, checked=checked
    )


def test_the_windows_target_owes_the_windows_x64_lock(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """No default names it: a stub that does owes its runner's platform (#3332)."""
    windows = stub(
        "      classes: rust-binary\n      binary-targets: x86_64-pc-windows-msvc\n"
    )
    held = entry("node", "26.5.1", ("windows-x64",))
    assert_ok(
        tree(stub=windows, lock=held), 1, "windows-x64", capfd=capfd, checked=checked
    )
    assert_red(
        tree(stub=windows),
        RED.replace("macos-x64", "windows-x64").replace(", the canon default", ""),
        capfd=capfd,
        checked=checked,
    )


def test_the_canons_local_caller_is_read(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """self-publish.yml's `uses: ./.github/workflows/publish.yml` counts."""
    local = stub("      classes: rust-binary\n", uses="./.github/workflows/publish.yml")
    assert_red(tree(stub=local), capfd=capfd, checked=checked)


# Planted defects red with the stated message.
def test_an_os_restricted_tool_missing_its_own_platform_is_red(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Os = ["macos"] still owes macos-x64."""
    config = "[tools]\n" + ICU
    lock = entry("github:unicode-org/icu", "78.3", ("macos-arm64",))
    assert_red(
        tree(config=config, lock=lock),
        RED.replace("node@26.5.1", "github:unicode-org/icu@78.3").replace(
            "macos-x64 node", "macos-x64 github:unicode-org/icu"
        ),
        capfd=capfd,
        checked=checked,
    )


def test_go_binary_reads_its_own_input(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """go-binary's default is go-targets', named as such."""
    assert_red(
        tree(stub=stub("      classes: go-binary\n")),
        RED.replace("rust-binary: binary-targets", "go-binary: go-targets"),
        capfd=capfd,
        checked=checked,
    )


def test_every_missing_platform_gets_its_command(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Two platforms missing: two resolve lines, sorted."""
    lock = entry("node", "26.5.1", ("linux-x64", "macos-arm64"))
    source = (
        f"    declared by {STUB_PATH}"
        " (rust-binary: binary-targets, the canon default)\n"
    )
    assert_red(
        tree(lock=lock),
        f"{NAME}: mise.lock lacks platforms the release builds on:\n"
        "  linux-arm64: node@26.5.1\n"
        + source
        + "  macos-x64: node@26.5.1\n"
        + source
        + "  each binary leg runs `mise install --locked`"
        " on its target's own runner\n"
        "  and fails there, after the tag is minted (#810). Resolve them with:\n"
        "    mise lock --platform linux-arm64 node\n"
        "    mise lock --platform macos-x64 node\n",
        capfd=capfd,
        checked=checked,
    )


# A declaration that cannot be read is refused, never passed.
def assert_refused(
    files: dict[str, str],
    detail: str,
    *,
    capfd: pytest.CaptureFixture[str],
    checked: Checked,
) -> None:
    """Assert the refusal naming `detail`, with its remedy, ended 2."""
    checked(files)
    status = launcher.ended(lambda: lock_platforms.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (2, "")
    assert err == (
        f"{NAME}: cannot read the declared release targets — {detail}\n"
        f"  {DECLARE[0]}\n"
        f"  {DECLARE[1]}\n"
    )


@pytest.mark.parametrize(
    ("files", "said"),
    [
        (tree(config="[tools\n"), "mise.toml: cannot be read — "),
        (
            tree(config="tools = 1\n"),
            "mise.toml: cannot be read — tools is not an object",
        ),
        (
            tree(lock="tools = 1\n"),
            "mise.lock: cannot be read — tools is not an object",
        ),
        (
            tree(lock='[tools]\nnode = ["26.5.1"]\n'),
            "mise.lock: cannot be read — tools.node[0] is not an object",
        ),
    ],
)
def test_a_config_or_lock_it_cannot_read_is_refused_by_name(
    files: dict[str, str],
    said: str,
    capfd: pytest.CaptureFixture[str],
    checked: Checked,
) -> None:
    """Not TOML, or `tools` / an entry not a table: named, ended 2."""
    checked(files)
    status = launcher.ended(lambda: lock_platforms.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (2, "")
    lines = err.splitlines()
    assert lines[0].startswith(f"{NAME}: {said}"), err
    assert lines[1] == "  a file this cannot read is not one it may pass"


# The five targets, longer than a line of a workflow may be (#3431).
FIVE = (
    "x86_64-unknown-linux-musl,aarch64-unknown-linux-musl,"
    "x86_64-apple-darwin,aarch64-apple-darwin,x86_64-pc-windows-msvc"
)


@pytest.mark.parametrize(
    "written",
    [
        pytest.param(f">-\n        {FIVE}", id="folded"),
        pytest.param(f"\n        {FIVE}", id="on the line below its key"),
        pytest.param(f'"{FIVE}"', id="quoted"),
        pytest.param(f"|\n        {FIVE}", id="literal"),
        pytest.param(
            ">-\n        " + FIVE.replace(",", ",\n        "), id="folded, one a line"
        ),
    ],
)
def test_a_list_of_five_targets_is_read_as_the_five(
    written: str, capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """One string to YAML and to GitHub, however it was written (#3431)."""
    five = stub(f"      classes: rust-binary\n      binary-targets: {written}\n")
    lock = entry("node", "26.5.1", (*FOUR, "windows-x64"))
    assert_ok(
        tree(stub=five, lock=lock),
        1,
        f"{ALL},windows-x64",
        capfd=capfd,
        checked=checked,
    )
    assert_red(
        tree(stub=five, lock=entry("node", "26.5.1", FOUR)),
        RED.replace("macos-x64", "windows-x64").replace(", the canon default", ""),
        capfd=capfd,
        checked=checked,
    )


def test_an_expression_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """A value known only at run time cannot be checked here."""
    expr = stub("      classes: ${{ vars.CLASSES }}\n")
    assert_refused(
        tree(stub=expr),
        f"{STUB_PATH} classes: '${{{{ vars.CLASSES }}}}' is not a comma-separated"
        " string",
        capfd=capfd,
        checked=checked,
    )


def test_a_list_that_is_a_yaml_sequence_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """A list under `classes:` would otherwise read as no class at all."""
    listed = stub("      classes:\n        - rust-binary\n")
    assert_refused(
        tree(stub=listed),
        f"{STUB_PATH} classes: ['rust-binary'] is not a comma-separated string",
        capfd=capfd,
        checked=checked,
    )


def test_an_unknown_target_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """No runner platform known: the build would refuse it too."""
    win = stub(
        "      classes: rust-binary\n      binary-targets: x86_64-pc-windows-gnu\n"
    )
    assert_refused(
        tree(stub=win),
        f"{STUB_PATH}: rust-binary target 'x86_64-pc-windows-gnu' has no known"
        " runner platform",
        capfd=capfd,
        checked=checked,
    )


# The canon's declared defaults, read from the real publish.yml.
def test_every_default_target_maps(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Each canon default target has a platform key — all four, both classes."""
    lock = entry("node", "26.5.1", ("windows-x64",))
    both = stub("      classes: rust-binary,go-binary\n")
    checked(tree(lock=lock, stub=both))
    status = lock_platforms.main([])
    err = capfd.readouterr().err
    assert status == 1, err
    for key in ALL.split(","):
        assert f"  {key}: node@26.5.1\n" in err


# `readable` in process: both files read, or one refused.
def documents(root: Path, config: str, lock: str) -> tuple[Path, Path]:
    """Plant mise.toml and mise.lock for `readable`.

    Returns:
        Both paths.

    """
    config_path, lock_path = root / "mise.toml", root / "mise.lock"
    config_path.write_text(config)
    lock_path.write_text(lock)
    return config_path, lock_path


def test_both_files_read(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """The baseline tree: node and cargo-fuzz configured, node locked."""
    config, lock = documents(tmp_path, CONFIG, LOCK)
    got = (
        lock_platforms.readable(config, lock_platforms.configured),
        lock_platforms.readable(lock, lock_platforms.lock_entries),
    )
    err = capfd.readouterr().err
    assert not err
    assert (
        {
            "node": [("26.5.1", None)],
            "cargo:cargo-fuzz": [("0.13.2", None)],
        },
        [("node", "26.5.1", set(THREE))],
    ) == got


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            ("tools = 1\n", LOCK, "config", "tools is not an object"), id="tools = 1\n"
        ),
        pytest.param((CONFIG, "tools = 1\n", "lock", "tools is not an object"), id="1"),
    ],
)
def test_each_unreadable_file_is_refused_by_name(
    row: tuple[str, str, object, object],
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Read config first, then lock: the refused file, and only it, is named."""
    config, lock, which, said = row
    config_path, lock_path = documents(tmp_path, config, lock)
    path = config_path if which == "config" else lock_path
    with pytest.raises(findings.RefusedError) as refused:
        lock_platforms.covered(config_path, lock_path, {})
    assert (
        str(refused.value),
        refused.value.detail,
        refused.value.subject,
        refused.value.status,
    ) == (
        f"cannot be read — {said}",
        ("a file this cannot read is not one it may pass",),
        str(path),
        2,
    )
    assert capfd.readouterr() == ("", "")


@pytest.fixture
def located(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env: support.Env
) -> Callable[[dict[str, str]], None]:
    """Plant a tree for the helper to find its files in, as the body does.

    Returns:
        A function that plants `files` and steps in.

    """
    made = itertools.count()

    def lay_out(files: dict[str, str]) -> None:
        root = tmp_path / f"tree{next(made)}"
        root.mkdir()
        plant(root, files, {}, env=env)
        monkeypatch.chdir(root)

    return lay_out


OK_LOCK = entry("node", "26.5.1", FOUR)


# The helper finds the tree's config and the lock beside it (#1911).
def assert_skip(
    files: dict[str, str],
    line: str,
    *,
    capfd: pytest.CaptureFixture[str],
    located: Callable[[dict[str, str]], None],
) -> None:
    """Assert a skip, said on stdout, with nothing on stderr."""
    located(files)
    status = lock_platforms.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == f"{NAME}: {line}\n"
    assert not err


def test_no_config_skips(
    capfd: pytest.CaptureFixture[str], located: Callable[[dict[str, str]], None]
) -> None:
    """None of the three configs: a skip, the stub never read."""
    assert_skip(
        {STUB_PATH: RUST_BINARY},
        "no mise config, skipped",
        capfd=capfd,
        located=located,
    )


def test_no_lock_beside_the_config_skips(
    capfd: pytest.CaptureFixture[str], located: Callable[[dict[str, str]], None]
) -> None:
    """A lock beside another config is not this config's lock."""
    files = {STUB_PATH: RUST_BINARY, "mise/config.toml": CONFIG, "mise.lock": LOCK}
    assert_skip(files, "no mise/mise.lock, skipped", capfd=capfd, located=located)


def test_each_config_is_found_in_order(
    capfd: pytest.CaptureFixture[str], located: Callable[[dict[str, str]], None]
) -> None:
    """mise/config.toml, then mise.toml, then .mise.toml; its lock beside."""
    ok = (
        "1 configured entries with platform tables in {} cover"
        " linux-arm64,linux-x64,macos-arm64,macos-x64"
    )
    rows = {
        "nested first": (
            {"mise/config.toml": CONFIG, "mise/mise.lock": OK_LOCK},
            {"mise.toml": CONFIG, "mise.lock": LOCK},
            ok.format("mise/mise.lock"),
        ),
        "mise.toml second": (
            {"mise.toml": CONFIG, "mise.lock": OK_LOCK},
            {".mise.toml": "[tools]\n"},
            ok.format("mise.lock"),
        ),
        "dotted last": (
            {".mise.toml": CONFIG, "mise.lock": OK_LOCK},
            {},
            ok.format("mise.lock"),
        ),
    }
    for found, beside, line in rows.values():
        assert_skip(
            {STUB_PATH: RUST_BINARY} | found | beside,
            line,
            capfd=capfd,
            located=located,
        )


def test_a_found_lock_is_named_in_the_red(
    capfd: pytest.CaptureFixture[str], located: Callable[[dict[str, str]], None]
) -> None:
    """The nested lock short of a platform: red, the lock named."""
    files = {
        STUB_PATH: RUST_BINARY,
        "mise/config.toml": CONFIG,
        "mise/mise.lock": LOCK,
    }
    located(files)
    status = lock_platforms.main([])
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == RED.replace("mise.lock", "mise/mise.lock", 1)
    assert not out


# The readers in process: what each call holds, and what is refused.
def workflow(tmp_path: Path, text: str) -> Path:
    """Write a workflow to read.

    Returns:
        Its path.

    """
    path = tmp_path / "release.yml"
    path.write_text(text)
    return path


def test_a_publish_call_after_another_job_is_read(tmp_path: Path) -> None:
    """Every job is read: one that calls something else ends nothing."""
    text = (
        "jobs:\n"
        "  lint:\n"
        "    runs-on: ubuntu-latest\n"
        "  build:\n"
        "    uses: ./.github/workflows/build.yml\n"
        "  publish:\n"
        f"    uses: '{REMOTE}'\n"
        "    with:\n"
        "      classes: rust-binary\n"
    )
    calls = lock_platforms.publish_calls(workflow(tmp_path, text))
    assert calls == [{"classes": "rust-binary"}]


@pytest.mark.parametrize(
    "after",
    [
        pytest.param("    classes: rust-binary\n    secrets: inherit\n", id="two"),
        pytest.param("    secrets: inherit\n", id="the last"),
    ],
)
def test_an_empty_with_takes_none_of_its_siblings_keys(
    after: str, tmp_path: Path
) -> None:
    """A key's body ends at its next sibling, whatever follows."""
    text = (
        "jobs:\n"
        "  publish:\n"
        "    uses: ./.github/workflows/publish.yml\n"
        "    with:\n"
        f"{after}"
    )
    assert lock_platforms.publish_calls(workflow(tmp_path, text)) == [{}]


def test_a_call_is_read_whole_inside_its_quotes(tmp_path: Path) -> None:
    """Spaces and quotes are stripped from the call, and nothing else.

    A ref of one letter is still a ref: stripping its letter too would
    leave a call pinned at nothing, which is no call of publish.yml.
    """
    text = (
        "jobs:\n"
        "  publish:\n"
        '    uses: "./.github/workflows/publish.yml@X" # the branch\n'
        "    with:\n"
        "      classes: rust-binary\n"
    )
    calls = lock_platforms.publish_calls(workflow(tmp_path, text))
    assert calls == [{"classes": "rust-binary"}]


def test_a_workflow_with_crlf_lines_reads_as_lf(tmp_path: Path) -> None:
    """A workflow written with CRLF line ends is read the same."""
    text = (
        "jobs:\r\n"
        "  publish:\r\n"
        "    uses: ./.github/workflows/publish.yml\r\n"
        "    with:\r\n"
        "      classes: rust-binary\r\n"
    )
    path = tmp_path / "release.yml"
    path.write_bytes(text.encode())
    assert lock_platforms.publish_calls(path) == [{"classes": "rust-binary"}]


def test_a_workflow_yq_cannot_parse_is_the_parsers_refusal(tmp_path: Path) -> None:
    """Never read as a workflow that calls nothing, and named."""
    path = workflow(tmp_path, "jobs: [\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        lock_platforms.publish_calls(path)
    assert refused.value.subject == str(path)


def test_a_comment_at_the_margin_closes_no_mapping(tmp_path: Path) -> None:
    """A comment is no content, wherever it starts."""
    text = (
        "jobs:\n"
        "# the release\n"
        "  publish:\n"
        "# its call\n"
        "    uses: ./.github/workflows/publish.yml\n"
        "    with:\n"
        "      classes: go-binary\n"
    )
    calls = lock_platforms.publish_calls(workflow(tmp_path, text))
    assert calls == [{"classes": "go-binary"}]


def publish(tmp_path: Path, inputs: str) -> Path:
    """Write a canon publish.yml whose `workflow_call` declares `inputs`.

    Returns:
        Its path.

    """
    path = tmp_path / "publish.yml"
    path.write_text(f'"on":\n  workflow_call:\n{inputs}')
    return path


TARGET_INPUTS = (
    "    inputs:\n"
    "      binary-targets:\n"
    "        default: x86_64-apple-darwin # the one\n"
    "      go-targets:\n"
    "        type: string\n"
    "        default: 'darwin-arm64'\n"
)


def test_the_canon_defaults_are_read(tmp_path: Path) -> None:
    """Each target input's default, comment and quotes stripped."""
    got = lock_platforms.canon_defaults(publish(tmp_path, TARGET_INPUTS))
    assert got == {
        "binary-targets": ["x86_64-apple-darwin"],
        "go-targets": ["darwin-arm64"],
    }


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('"on":\n  push:\n', id="no workflow_call"),
        pytest.param('"on":\n  workflow_call:\n', id="no inputs"),
        pytest.param("name: publish\n", id="no on"),
        pytest.param(
            '"on":\n  workflow_call:\n  workflow_dispatch:\n' + TARGET_INPUTS,
            id="inputs of another trigger",
        ),
        pytest.param(
            '"on":\n  workflow_call:\n    inputs:\n      binary-targets:\n'
            "      go-targets:\n        default: linux-amd64\n",
            id="no default of its own",
        ),
    ],
)
def test_an_input_with_no_default_is_refused(tmp_path: Path, text: str) -> None:
    """No default for binary-targets: refused, the input named."""
    path = tmp_path / "publish.yml"
    path.write_text(text)
    with pytest.raises(findings.RefusedError) as refused:
        lock_platforms.canon_defaults(path)
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        f"{TARGETS} — {path}: no default declared for input binary-targets",
        DECLARE,
        2,
    )


def test_a_default_that_is_no_string_is_refused(tmp_path: Path) -> None:
    """The default named, with what it holds."""
    path = publish(
        tmp_path, TARGET_INPUTS.replace("x86_64-apple-darwin # the one", "true")
    )
    with pytest.raises(findings.RefusedError) as refused:
        lock_platforms.canon_defaults(path)
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        (
            f"{TARGETS} — {path} binary-targets default: True is not a"
            " comma-separated string"
        ),
        DECLARE,
        2,
    )


@pytest.mark.parametrize(
    "value", ["a", "a,b", "a, b", " a,b,", "a,,b", ",a", ",", "a\nb", "a,b\nc,d"]
)
def test_the_check_and_the_build_split_one_value_alike(value: str) -> None:
    """What the build would refuse or leave out is judged as it reads it."""
    assert lock_platforms.fields(value, "w") == matrix.split(value)


@pytest.mark.parametrize(
    "value", ["", "  ", "\na", "${{ x }}", "a,${{ x }}", None, True, 18, ["a"]]
)
def test_what_names_no_list_is_refused(value: object) -> None:
    """Nothing named, an expression, or no string: refused, by name."""
    with pytest.raises(findings.RefusedError) as refused:
        lock_platforms.fields(value, "w")
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        f"{TARGETS} — w: {value!r} is not a comma-separated string",
        DECLARE,
        2,
    )


@pytest.mark.parametrize(
    ("inputs", "named"),
    [
        ({"classes": "${{ x }}"}, "wf classes: '${{ x }}'"),
        (
            {"classes": "rust-binary", "binary-targets": ["a"]},
            "wf binary-targets: ['a']",
        ),
        ({"classes": None}, "wf classes: None"),
    ],
    ids=["classes", "targets", "nothing under classes"],
)
def test_a_declaration_is_refused_by_its_name(
    inputs: dict[str, object], named: str
) -> None:
    """The refusal names the input it could not read."""
    with pytest.raises(findings.RefusedError) as refused:
        lock_platforms.targets_of(Path("wf"), inputs, {})
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        f"{TARGETS} — {named} is not a comma-separated string",
        DECLARE,
        2,
    )


def test_a_field_with_nothing_in_it_is_no_target() -> None:
    """The build refuses it too, where the check once passed it over."""
    inputs: dict[str, object] = {
        "classes": "rust-binary",
        "binary-targets": "x86_64-apple-darwin,,aarch64-apple-darwin",
    }
    with pytest.raises(findings.RefusedError, match="target '' has no known"):
        lock_platforms.targets_of(Path("wf"), inputs, {})


def test_no_classes_is_no_target() -> None:
    """A publish call naming no class builds nothing on a target runner."""
    assert lock_platforms.targets_of(Path("wf"), {}, {}) == []


def test_each_configured_element_is_a_row(tmp_path: Path) -> None:
    """A version, a table, an array of both; `os` read only as a list."""
    path = tmp_path / "mise.toml"
    path.write_text(
        "[tools]\n"
        'node = "26.5.1"\n'
        'icu = { version = 78, os = ["macos", "linux/x64"] }\n'
        'go = ["1.26", { version = "1.25", os = ["linux"] }, { os = "linux" }]\n'
    )
    assert lock_platforms.configured(path) == {
        "node": [("26.5.1", None)],
        "icu": [("78", ["macos", "linux/x64"])],
        "go": [("1.26", None), ("1.25", ["linux"]), (None, None)],
    }


def test_a_config_with_no_tools_configures_nothing(tmp_path: Path) -> None:
    """No [tools]: no tool, never a refusal."""
    path = tmp_path / "mise.toml"
    path.write_text('[env]\nA = "1"\n')
    assert lock_platforms.configured(path) == {}


def test_each_locked_entry_with_tables_is_read(tmp_path: Path) -> None:
    """Flattened and nested platform tables both count; none, no entry."""
    path = tmp_path / "mise.lock"
    path.write_text(
        '[tools.node]\nversion = "26.5.1"\n'
        '"platforms.linux-x64" = { checksum = "x" }\n'
        'platforms = { macos-arm64 = { checksum = "y" } }\n'
        "[[tools.gh]]\n"
        '"platforms.macos-x64" = { checksum = "z" }\n'
        "[[tools.ruff]]\n"
        'version = "1"\n'
    )
    assert lock_platforms.lock_entries(path) == [
        ("node", "26.5.1", {"linux-x64", "macos-arm64"}),
        ("gh", "?", {"macos-x64"}),
    ]


def test_a_lock_with_no_tools_locks_nothing(tmp_path: Path) -> None:
    """No [tools]: no entry, never a refusal."""
    path = tmp_path / "mise.lock"
    path.write_text("")
    assert lock_platforms.lock_entries(path) == []


def test_an_entry_that_is_no_table_is_named(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The entry is named by its tool and its place."""
    _, lock_path = documents(tmp_path, CONFIG, '[tools]\nnode = ["1"]\n')
    with pytest.raises(findings.RefusedError) as refused:
        lock_platforms.readable(lock_path, lock_platforms.lock_entries)
    assert (refused.value.subject, str(refused.value)) == (
        str(lock_path),
        "cannot be read — tools.node[0] is not an object",
    )
    assert capfd.readouterr() == ("", "")


@pytest.mark.parametrize(
    ("rows", "version", "key", "installs"),
    [
        ([("1.0", ["linux"]), ("2.0", ["macos"])], "2.0", "linux-x64", False),
        ([("1.0", ["linux"]), ("2.0", ["macos"])], "1.0", "linux-x64", True),
        ([("1.0", ["macos"])], "9", "linux-x64", False),
        ([("1.0", ["macos"]), ("2.0", ["macos"])], "9", "linux-x64", True),
        ([("1.0", ["linux/arm64"])], "1.0", "linux-arm64", True),
        ([("1.0", ["linux-arm64"])], "1.0", "linux-x64", False),
        ([("1.0", None), ("1.0", ["macos"])], "1.0", "linux-x64", True),
    ],
    ids=[
        "the locked version's row",
        "the other row",
        "the only row",
        "no row attributable",
        "os/arch",
        "os-arch of another arch",
        "one row unrestricted",
    ],
)
def test_the_row_that_restricts_is_the_locked_ones(
    rows: lock_platforms.Rows, version: str, key: str, *, installs: bool
) -> None:
    """The element locked, else the only one; else held everywhere."""
    assert lock_platforms.installs_on(rows, version, key) is installs


def test_two_tools_missing_one_platform_share_its_line(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Each tool once in the resolve line, sorted, beside its version."""
    config = CONFIG + 'deno = "2.0"\n'
    lock = LOCK + entry("deno", "2.0", THREE)
    assert_red(
        tree(config=config, lock=lock),
        RED.replace("node@26.5.1", "node@26.5.1 deno@2.0").replace(
            "macos-x64 node", "macos-x64 deno node"
        ),
        capfd=capfd,
        checked=checked,
    )


def test_the_locked_versions_restriction_is_the_one_held(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Two icu elements: the one locked is macos-only, so linux is not owed."""
    config = (
        "[tools]\n"
        'node = "26.5.1"\n'
        '"github:unicode-org/icu" = [{ version = "78.3", os = ["macos"] },'
        ' { version = "77.1", os = ["linux"] }]\n'
    )
    lock = entry("node", "26.5.1", FOUR) + entry(
        "github:unicode-org/icu", "78.3", ("macos-arm64", "macos-x64")
    )
    assert_ok(tree(config=config, lock=lock), 2, ALL, capfd=capfd, checked=checked)


def test_a_config_it_cannot_read_ends_2_in_process(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """The refusal's status is the helper's own, ended by the launcher."""
    checked(tree(config="tools = 1\n"))
    assert launcher.ended(lambda: lock_platforms.main([])) == 2
    assert capfd.readouterr().err == (
        f"{NAME}: mise.toml: cannot be read — tools is not an object\n"
        "  a file this cannot read is not one it may pass\n"
    )


@pytest.mark.parametrize(
    "read", [lock_platforms.configured, lock_platforms.lock_entries]
)
def test_a_file_the_system_cannot_read_is_refused_by_name(
    read: Callable[[Path], object], tmp_path: Path
) -> None:
    """A config or lock missing from the disk: the system's reason, status 2."""
    gone = tmp_path / "gone"
    with pytest.raises(findings.RefusedError) as refused:
        lock_platforms.readable(gone, read)
    assert (
        str(refused.value),
        refused.value.detail,
        refused.value.subject,
        refused.value.status,
    ) == (
        f"cannot be read — [Errno 2] No such file or directory: '{gone}'",
        ("a file this cannot read is not one it may pass",),
        str(gone),
        2,
    )


def test_two_stubs_with_no_binary_class_are_both_named(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """Each stub read is named once, sorted."""
    files = tree(stub=stub("      classes: source-archive\n"))
    files[".github/workflows/again.yml"] = stub("      classes: oci-image\n")
    assert_out(
        files,
        f".github/workflows/again.yml, {STUB_PATH} declares no binary class, skipped",
        capfd=capfd,
        checked=checked,
    )


def test_a_publish_call_with_no_classes_skips(
    capfd: pytest.CaptureFixture[str], checked: Checked
) -> None:
    """No `classes:` at all: no binary class."""
    assert_out(
        tree(stub=stub("      dry-run: true\n")),
        f"{STUB_PATH} declares no binary class, skipped",
        capfd=capfd,
        checked=checked,
    )


def test_an_argument_is_a_usage_error(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--defaults: argparse's usage error; the package reads its own (#2681)."""
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        lock_platforms.main(["--defaults", "x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt lock-platforms [-h]",
        "belt lock-platforms: error: unrecognized arguments: --defaults x",
    ]


def test_the_lookup_asks_the_tree_not_the_environments_git(
    capfd: pytest.CaptureFixture[str],
    located: Callable[[dict[str, str]], None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: support.Env,
) -> None:
    """A GIT_DIR naming another repository is not the tree's answer (#2013)."""
    other = tmp_path / "other"
    other.mkdir()
    plant(other, {}, {}, env=env)
    located({STUB_PATH: RUST_BINARY, "mise.toml": CONFIG, "mise.lock": LOCK})
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    status = lock_platforms.main([])
    out, err = capfd.readouterr()
    assert (status, out, err) == (1, "", RED)
