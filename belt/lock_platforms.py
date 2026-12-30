"""Report locked tools that lack a platform the release builds on.

A binary release leg runs `mise install --locked` on its target's own
runner, so every locked tool that carries per-platform tables at all
must carry one for every runner the release declares. Nothing joined the
two: the lock records whichever platforms someone happened to resolve,
the target list is declared in the publish stub, and the gate runs on
linux and macos-arm64 only. edtf v1.3.0's `x86_64-apple-darwin` leg was
the first thing ever to ask for `macos-x64`, after the tag was minted
(#810).

Usage:

    belt lock-platforms

The configs are the root's and each environment's that git tracks in the
working directory (belt/mise_config.py's `tree_configs`, #3460), each
with the belt's files it includes (#3459), and each one's lock is the file
beside it. No config, or no lock, is a skip, said so (#1911).

The workflows are the repository's tracked ones (belt/selections.py),
read through the belt's one YAML parser (belt/workflow_yaml.py); the jobs
among them that call the canon's publish.yml are the publish stub. The
declared targets are read, never guessed: the stub's own
`binary-targets:` / `go-targets:` when it sets them, else the default the
canon's publish.yml declares for that input, PUBLISH in the package's own
tree. A value is a string however YAML writes it, plain, quoted, folded
or literal, and it is split by the build's own reader
(belt/release/matrix.py's `split`), so the targets held here are the ones
the build builds (#3431), each on the platform the build's own table
names (its `TARGETS`, #3381).

Exit 0 with one summary line on stdout when nothing is missing, or when
the stub declares no binary class (a skip, said so). Exit 1 with the
missing entries and the resolve command on stderr. Refused, ending 2,
when the declaration cannot be read as written — no string, an
expression, an unknown target — because a target list this cannot read
is not one it may pass; and so when the config or the lock cannot be.
"""

import argparse
import pathlib
from typing import TYPE_CHECKING

from belt import findings, mise_config, selections, workflow_command, workflow_yaml
from belt.decoded import (
    UndecodableError,
    as_object,
    is_array,
    is_object,
    toml_file,
)
from belt.publish_stub import inner, publish_calls
from belt.release import matrix
from belt.skipped import skipped
from belt.tracked import has
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

NAME = "lint:lock-platforms"
# The canon's publish workflow, whose inputs declare the default targets.
PUBLISH = ROOT / ".github" / "workflows" / "publish.yml"

# The binary classes, and the publish input that declares each one's
# targets. Other classes build on linux in containers or on the gate's
# own platforms; these two fan out to one runner per target.
CLASS_INPUT: dict[str, str] = {
    "rust-binary": "binary-targets",
    "go-binary": "go-targets",
}

Rows = list[tuple[str | None, list[str] | None]]
# A lock entry: its tool, its version, the platform keys it carries.
Entry = tuple[str, str, set[str]]


# A refusal's status: a target list or a file this cannot read.
EXIT_UNREADABLE = 2
# What a target declaration this cannot read is refused with, and its remedy.
TARGETS = "cannot read the declared release targets"
DECLARE = (
    "declare them as a comma-separated string, e.g. binary-targets: a,b — a target",
    "list this cannot read is not one it may pass",
)


def fields(value: object, where: str) -> list[str]:
    """Split a declared list as the build splits it.

    Returns:
        The fields, in order.

    Raises:
        findings.RefusedError: the value is no string, holds an
            expression, or names nothing.

    """
    listed = matrix.split(value) if isinstance(value, str) else []
    if not listed or "${{" in str(value):
        raise findings.RefusedError(
            f"{TARGETS} — {where}: {value!r} is not a comma-separated string",
            DECLARE,
            status=EXIT_UNREADABLE,
        )
    return listed


def canon_defaults(path: pathlib.Path) -> dict[str, list[str]]:
    """Read the declared default of each target input in the canon's publish.yml.

    Returns:
        input name -> the targets its default names.

    Raises:
        findings.RefusedError: an input is absent or declares no default.

    """
    trigger = inner(workflow_yaml.document(path), "on")
    inputs = inner(inner(trigger, "workflow_call"), "inputs")
    out: dict[str, list[str]] = {}
    for name in CLASS_INPUT.values():
        spec = inner(inputs, name)
        if "default" not in spec:
            raise findings.RefusedError(
                f"{TARGETS} — {path}: no default declared for input {name}",
                DECLARE,
                status=EXIT_UNREADABLE,
            )
        out[name] = fields(spec["default"], f"{path} {name} default")
    return out


def targets_of(
    wf: pathlib.Path, inputs: dict[str, object], defaults: dict[str, list[str]]
) -> list[tuple[str, str, str]]:
    """Resolve one publish call's declared binary targets.

    Returns:
        (platform key, target, source) for every declared target.

    Raises:
        findings.RefusedError: a declaration `fields` cannot read, or one
            that names a target no runner platform is known for.

    """
    classes = fields(inputs["classes"], f"{wf} classes") if "classes" in inputs else []
    out = []
    for cls in classes:
        name = CLASS_INPUT.get(cls)
        if name is None:
            continue
        platforms, _ = matrix.TARGETS[cls]
        if name in inputs:
            targets, origin = fields(inputs[name], f"{wf} {name}"), name
        else:
            targets, origin = defaults[name], f"{name}, the canon default"
        for target in targets:
            key = platforms.get(target)
            if key is None:
                raise findings.RefusedError(
                    f"{TARGETS} — {wf}: {cls} target {target!r} has no known"
                    " runner platform",
                    DECLARE,
                    status=EXIT_UNREADABLE,
                )
            out.append((key, target, f"{wf} ({cls}: {origin})"))
    return out


def declared(
    workflows: list[pathlib.Path], defaults: dict[str, list[str]]
) -> tuple[dict[str, list[str]], list[str]]:
    """Collect the platforms every publish call declares.

    Returns:
        platform key -> its declaring sources, and the stubs read.

    """
    platforms: dict[str, list[str]] = {}
    stubs: list[str] = []
    for wf in workflows:
        for inputs in publish_calls(wf):
            stubs.append(str(wf))
            for key, _target, source in targets_of(wf, inputs, defaults):
                sources = platforms.setdefault(key, [])
                if source not in sources:
                    sources.append(source)
    return platforms, stubs


def configured(path: pathlib.Path) -> dict[str, Rows]:
    """Read what a mise config pins as tool -> [(version, os restriction)].

    What it includes counts: mise locks an included tool in the including
    config's lock (#3459).

    A tool may be one version string, one table, or an array of either;
    a table's `os` restricts where mise installs it at all.

    Returns:
        tool -> one row per configured element. A document that is not
        TOML, or whose `tools` is not a table, is refused by `decoded`.

    """
    out: dict[str, Rows] = {}
    for tool, value in mise_config.tools(path).items():
        rows: Rows = []
        elements: list[object] = value if is_array(value) else [value]
        for element in elements:
            if not is_object(element):
                rows.append((str(element), None))
                continue
            os_list = element.get("os")
            version = str(element["version"]) if "version" in element else None
            if is_array(os_list):
                rows.append((version, [str(o) for o in os_list]))
            else:
                rows.append((version, None))
        out[tool] = rows
    return out


def installs_on(rows: Rows, version: str, key: str) -> bool:
    """Say whether the configured element locked at `version` installs on `key`.

    The element is the one whose version matches the lock's, or the only
    one there is; a fuzzy request matching neither is held to every
    platform, because a restriction this cannot attribute is not one it
    may assume.

    Returns:
        False only when an `os` restriction excludes the platform.

    """
    match = [r for r in rows if r[0] == version] or (rows if len(rows) == 1 else [])
    restrictions = [r[1] for r in match]
    if not restrictions or any(r is None for r in restrictions):
        return True
    os_name, arch = key.split("-")
    allowed = {o for r in restrictions if r for o in r}
    return bool(allowed & {os_name, f"{os_name}-{arch}", f"{os_name}/{arch}"})


def lock_entries(path: pathlib.Path) -> list[Entry]:
    """Read every lock entry that carries platform tables.

    Returns:
        (tool, version, platform keys) per entry. A document that is not
        TOML, or whose `tools` or an entry is not a table, is refused by
        `decoded`, naming which.

    """
    data = toml_file(path)
    out: list[Entry] = []
    for tool, entries in as_object(data.get("tools", {}), "tools").items():
        listed: list[object] = entries if is_array(entries) else [entries]
        for index, raw in enumerate(listed):
            entry = as_object(raw, f"tools.{tool}[{index}]")
            prefix = "platforms."
            keys = {k.removeprefix(prefix) for k in entry if k.startswith(prefix)}
            nested = entry.get("platforms")
            if is_object(nested):
                keys |= set(nested)
            if keys:
                out.append((tool, str(entry.get("version", "?")), keys))
    return out


def report(
    lock: pathlib.Path,
    platforms: dict[str, list[str]],
    missing: dict[str, list[tuple[str, str]]],
) -> None:
    """Print the missing entries, their sources and the resolve commands."""
    detail: list[str] = []
    for key in sorted(missing):
        entries = " ".join(f"{tool}@{version}" for tool, version in missing[key])
        detail.append(f"{key}: {entries}")
        detail.extend(f"  declared by {source}" for source in platforms[key])
    detail += [
        "each binary leg runs `mise install --locked` on its target's own runner",
        "and fails there, after the tag is minted (#810). Resolve them with:",
    ]
    for key in sorted(missing):
        tools = " ".join(sorted({tool for tool, _ in missing[key]}))
        detail.append(f"  mise lock --platform {key} {tools}")
    findings.finding("", f"{lock} lacks platforms the release builds on:", detail)


def readable[T](path: pathlib.Path, read: Callable[[pathlib.Path], T]) -> T:
    """Read the mise config or its lock, or refuse it by name.

    Returns:
        What `read` reads of it.

    Raises:
        findings.RefusedError: the system could not read the file, or
            `decoded` refused it, ending EXIT_UNREADABLE. It names the file
            the refusal does, which can be one a config includes.

    """
    try:
        return read(path)
    # `read` is any reader: a copy's bytes raise the system's own error.
    except (OSError, UndecodableError) as err:
        refused = err.subject if isinstance(err, UndecodableError) else ""
        raise findings.RefusedError(
            f"cannot be read — {err}",
            ["a file this cannot read is not one it may pass"],
            subject=refused or str(path),
            status=EXIT_UNREADABLE,
        ) from err


def located() -> list[tuple[pathlib.Path, pathlib.Path]]:
    """Find the tree's mise configs, each with the lock mise keeps beside it.

    Returns:
        Each config and its lock, tracked or not; none having said on
        stdout that no config, or no lock, is tracked: a skip.

    """
    # Asked of git, never the directory: an untracked config or lock is
    # not the tree's (#2013).
    here = pathlib.Path.cwd()
    configs = mise_config.tree_configs(here)
    if not configs:
        skipped("no mise config")
        return []
    pairs = [(config, mise_config.lock_of(config)) for config in configs]
    if not any(has(lock, root=here) for _, lock in pairs):
        skipped("no mise.lock")
        return []
    return [(pathlib.Path(config), pathlib.Path(lock)) for config, lock in pairs]


def installed(
    config: pathlib.Path, lock: pathlib.Path
) -> tuple[dict[str, Rows], list[Entry]]:
    """Read a config's tools, and the lock's entries for them.

    Only what an install takes: a lock entry for a tool the config no
    longer names is stale and never installed. edtf v1.3.0's lock
    carried nine such entries without macos-x64, and the leg named only
    the two configured ones.

    The config or the lock that cannot be read is refused (`readable`).

    Returns:
        The configured tools, and each configured entry that carries
        platform tables.

    """
    tools = readable(config, configured)
    locked = readable(lock, lock_entries)
    return tools, [e for e in locked if e[0] in tools]


def lacking(
    tools: dict[str, Rows], entries: list[Entry], platforms: Iterable[str]
) -> dict[str, list[tuple[str, str]]]:
    """Name each platform's entries that install there and are not locked for it.

    Returns:
        platform key -> (tool, version) of each such entry; no key for a
        platform every entry covers.

    """
    missing: dict[str, list[tuple[str, str]]] = {}
    for tool, version, keys in entries:
        for key in sorted(platforms):
            if key not in keys and installs_on(tools[tool], version, key):
                missing.setdefault(key, []).append((tool, version))
    return missing


def covered(
    pairs: list[tuple[pathlib.Path, pathlib.Path]], platforms: dict[str, list[str]]
) -> int:
    """Hold each lock's configured entries to the declared platforms.

    A config with no lock is lint:toolbelt-lock's finding.

    Returns:
        0 when every entry covers them, 1 when one does not.

    """
    here = pathlib.Path.cwd()
    red = 0
    for config, lock in pairs:
        if not has(str(lock), root=here):
            continue
        tools, entries = installed(config, lock)
        missing = lacking(tools, entries, platforms)
        if missing:
            report(lock, platforms, missing)
            red = 1
            continue
        workflow_command.say(
            f"{NAME}: {len(entries)} configured entries with platform tables"
            f" in {lock} cover {','.join(sorted(platforms))}"
        )
    return red


def main(argv: list[str]) -> int:
    """Run the check; see the module docstring for the exit contract.

    Returns:
        The exit status.

    """
    argparse.ArgumentParser(
        prog="belt lock-platforms", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    pairs = located()
    if not pairs:
        return 0
    # The workflows are the tree's too, asked of git there (#2013).
    listed = selections.selected("workflows", root=pathlib.Path.cwd())
    workflows = [pathlib.Path(path) for path in listed]
    platforms, stubs = declared(workflows, canon_defaults(PUBLISH))
    if not stubs:
        return skipped("no publish stub")
    if not platforms:
        return skipped(f"{', '.join(sorted(set(stubs)))} declares no binary class")
    return covered(pairs, platforms)
