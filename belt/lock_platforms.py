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

The config is the first of mise/config.toml, mise.toml and .mise.toml
tracked in the working directory, and the lock the mise.lock beside
it; neither tracked is a skip, said so (#1911).

The workflows are the repository's tracked ones, read in process
(belt/selections.py); the jobs among them that call the canon's
publish.yml are the publish stub. The declared
targets are read, never guessed: the stub's own `binary-targets:` /
`go-targets:` when it sets them, else the default the canon's
publish.yml declares for that input, PUBLISH in the package's own tree.

Exit 0 with one summary line on stdout when nothing is missing, or when
the stub declares no binary class (a skip, said so). Exit 1 with the
missing entries and the resolve command on stderr. Refused, ending 2,
when the declaration cannot be read as written — a block scalar, an
expression, an unknown target — because a target list this cannot read
is not one it may pass; and so when the config or the lock cannot be.
"""

import argparse
import pathlib
import re
from typing import TYPE_CHECKING

from belt import findings, selections
from belt.decoded import (
    UndecodableError,
    as_object,
    is_array,
    is_object,
    text_file,
    toml_file,
)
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

# Target -> the mise platform key of the runner that builds it, as
# build-rust-binary.yml and build-go-binary.yml assign them. The linux
# musl targets build on glibc ubuntu runners, so the key is the plain
# `linux-*` one mise resolves there.
TARGET_PLATFORM: dict[str, dict[str, str]] = {
    "binary-targets": {
        "x86_64-unknown-linux-musl": "linux-x64",
        "aarch64-unknown-linux-musl": "linux-arm64",
        "x86_64-apple-darwin": "macos-x64",
        "aarch64-apple-darwin": "macos-arm64",
        "x86_64-pc-windows-msvc": "windows-x64",
    },
    "go-targets": {
        "linux-amd64": "linux-x64",
        "linux-arm64": "linux-arm64",
        "darwin-amd64": "macos-x64",
        "darwin-arm64": "macos-arm64",
    },
}

PUBLISH_USES = re.compile(
    r"^(?:[\w.-]+/\.github|\.)/\.github/workflows/publish\.yml(?:@\S+)?$"
)
KEY_LINE = re.compile(r"^( *)[\"']?([A-Za-z0-9_-]+)[\"']?:(?:\s+(.*))?$")
COMMENT = re.compile(r"\s+#.*$")

Span = tuple[int, int, str]
Rows = list[tuple[str | None, list[str] | None]]
# A lock entry: its tool, its version, the platform keys it carries.
Entry = tuple[str, str, set[str]]


# Where a mise config may sit, in the order mise's own task looked.
CONFIGS = ("mise/config.toml", "mise.toml", ".mise.toml")
# A refusal's status: a target list or a file this cannot read.
EXIT_UNREADABLE = 2
# What a target declaration this cannot read is refused with, and its remedy.
TARGETS = "cannot read the declared release targets"
DECLARE = (
    "declare them as one plain line, e.g. binary-targets: a,b — a target",
    "list this cannot read is not one it may pass",
)


def scalar(raw: str, where: str) -> str:
    """Read a one-line YAML scalar, comment and quotes stripped.

    Returns:
        The bare value.

    Raises:
        findings.RefusedError: the value is a block, flow or expression
            form.

    """
    value = COMMENT.sub("", raw).strip()
    quoted = len(value) > 1 and value[0] in {"'", '"'} and value[-1] == value[0]
    if quoted:
        value = value[1:-1]
    if not value or value[0] in {">", "|", "[", "{", "&", "*"} or "${{" in value:
        raise findings.RefusedError(
            f"{TARGETS} — {where}: {raw.strip()!r} is not a plain"
            " comma-separated scalar",
            DECLARE,
            status=EXIT_UNREADABLE,
        )
    return value


def indent_of(line: str) -> int:
    """Count a line's leading spaces.

    Returns:
        The indent.

    """
    return len(line) - len(line.lstrip(" "))


def is_content(line: str) -> bool:
    """Say whether a line is neither blank nor a comment.

    Returns:
        True for a content line.

    """
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")


def blocks(lines: list[str], indent: int, start: int, end: int) -> dict[str, Span]:
    """Map each key at exactly `indent` in lines[start:end] to its span.

    The span ends at the next key at that indent, or at the first content
    line indented less, which closes the enclosing mapping.

    Returns:
        key -> (first body line, end line, inline value).

    """
    found: list[tuple[str, int, str]] = []
    for i in range(start, end):
        if not is_content(lines[i]):
            continue
        if indent_of(lines[i]) < indent:
            end = i
            break
        m = KEY_LINE.match(lines[i])
        if m and len(m.group(1)) == indent:
            found.append((m.group(2), i, m.group(3) or ""))
    out: dict[str, Span] = {}
    for n, (key, i, inline) in enumerate(found):
        stop = found[n + 1][1] if n + 1 < len(found) else end
        out[key] = (i + 1, stop, inline)
    return out


def children(lines: list[str], span: Span) -> dict[str, Span]:
    """Map the keys of the mapping that is a span's body.

    Returns:
        key -> span, empty when the body has no content.

    """
    start, end, _ = span
    first = next((i for i in range(start, end) if is_content(lines[i])), None)
    if first is None:
        return {}
    return blocks(lines, indent_of(lines[first]), start, end)


def under(lines: list[str], spans: dict[str, Span], key: str) -> dict[str, Span]:
    """Map the keys of the mapping that is `key`'s body.

    Returns:
        key -> span, empty when `spans` has no `key`.

    """
    return children(lines, spans[key]) if key in spans else {}


def publish_calls(path: pathlib.Path) -> list[dict[str, str]]:
    """Read the `with:` scalars of each job in a workflow calling publish.yml.

    Returns:
        One input map per calling job.

    """
    lines = text_file(path).splitlines()
    calls = []
    for job in under(lines, blocks(lines, 0, 0, len(lines)), "jobs").values():
        keys = children(lines, job)
        if "uses" in keys and PUBLISH_USES.match(
            COMMENT.sub("", keys["uses"][2]).strip(" '\"")
        ):
            inputs = under(lines, keys, "with")
            calls.append({key: span[2] for key, span in inputs.items()})
    return calls


def canon_defaults(path: pathlib.Path) -> dict[str, str]:
    """Read the declared default of each target input in the canon's publish.yml.

    Returns:
        input name -> its default.

    Raises:
        findings.RefusedError: an input is absent or carries no plain
            default.

    """
    lines = text_file(path).splitlines()
    trigger = under(lines, blocks(lines, 0, 0, len(lines)), "on")
    inputs = under(lines, under(lines, trigger, "workflow_call"), "inputs")
    out: dict[str, str] = {}
    for name in CLASS_INPUT.values():
        spec = under(lines, inputs, name)
        if "default" not in spec:
            raise findings.RefusedError(
                f"{TARGETS} — {path}: no default declared for input {name}",
                DECLARE,
                status=EXIT_UNREADABLE,
            )
        out[name] = scalar(spec["default"][2], f"{path} {name} default")
    return out


def targets_of(
    wf: pathlib.Path, inputs: dict[str, str], defaults: dict[str, str]
) -> list[tuple[str, str, str]]:
    """Resolve one publish call's declared binary targets.

    Returns:
        (platform key, target, source) for every declared target.

    Raises:
        findings.RefusedError: a declaration is not a plain scalar, or
            names a target no runner platform is known for.

    """
    classes = (
        scalar(inputs["classes"], f"{wf} classes").split(",")
        if "classes" in inputs
        else []
    )
    out = []
    for cls in (c.strip() for c in classes):
        name = CLASS_INPUT.get(cls)
        if name is None:
            continue
        if name in inputs:
            raw, origin = scalar(inputs[name], f"{wf} {name}"), name
        else:
            raw, origin = defaults[name], f"{name}, the canon default"
        for target in filter(None, (t.strip() for t in raw.split(","))):
            key = TARGET_PLATFORM[name].get(target)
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
    workflows: list[pathlib.Path], defaults: dict[str, str]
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
    """Read a mise config's [tools] as tool -> [(version, os restriction)].

    A tool may be one version string, one table, or an array of either;
    a table's `os` restricts where mise installs it at all.

    Returns:
        tool -> one row per configured element. A document that is not
        TOML, or whose `tools` is not a table, is refused by `decoded`.

    """
    doc = toml_file(path)
    tools = as_object(doc.get("tools", {}), "tools")
    out: dict[str, Rows] = {}
    for tool, value in tools.items():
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
            `decoded` refused it, ending EXIT_UNREADABLE.

    """
    try:
        return read(path)
    except (OSError, UndecodableError) as err:
        raise findings.RefusedError(
            f"cannot be read — {err}",
            ["a file this cannot read is not one it may pass"],
            subject=str(path),
            status=EXIT_UNREADABLE,
        ) from err


def located() -> tuple[pathlib.Path, pathlib.Path] | None:
    """Find the tree's mise config and the lock beside it.

    lint:toolbelt-lock finds the same pair, and skips the same way, under
    its own task's name.

    Returns:
        The config and its lock, or None having said on stdout which is
        absent: a skip.

    """
    # Asked of git, never the directory: an untracked config or lock is
    # not the tree's (#2013).
    here = pathlib.Path.cwd()
    config = next((c for c in CONFIGS if has(c, root=here)), None)
    if config is None:
        skipped("no mise config")
        return None
    lock = pathlib.Path(config).parent / "mise.lock"
    if not has(str(lock), root=here):
        skipped(f"no {lock}")
        return None
    return pathlib.Path(config), lock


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
    config: pathlib.Path, lock: pathlib.Path, platforms: dict[str, list[str]]
) -> int:
    """Hold the lock's configured entries to the declared platforms.

    Returns:
        0 when every entry covers them, 1 when one does not.

    """
    tools, entries = installed(config, lock)
    missing = lacking(tools, entries, platforms)
    if missing:
        report(lock, platforms, missing)
        return 1
    print(
        f"{NAME}: {len(entries)} configured entries with platform tables"
        f" in {lock} cover {','.join(sorted(platforms))}"
    )
    return 0


def main(argv: list[str]) -> int:
    """Run the check; see the module docstring for the exit contract.

    Returns:
        The exit status.

    """
    argparse.ArgumentParser(
        prog="belt lock-platforms", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    found = located()
    if found is None:
        return 0
    config, lock = found
    # The workflows are the tree's too, asked of git there (#2013).
    listed = selections.selected("workflows", root=pathlib.Path.cwd())
    workflows = [pathlib.Path(path) for path in listed]
    platforms, stubs = declared(workflows, canon_defaults(PUBLISH))
    if not stubs:
        return skipped("no publish stub")
    if not platforms:
        return skipped(f"{', '.join(sorted(set(stubs)))} declares no binary class")
    return covered(config, lock, platforms)
