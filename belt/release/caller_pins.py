"""Read a caller's build-input pins: the canon's one reader of them (#1333).

A release job installs a named list of tools, never the caller's whole
mise config: the canon decides which tools a job installs, the caller's
config decides their versions, and a repository keeps no list. The belt's
tools are named in the workflow with the belt's own keys. The caller's
build inputs (Rust, cargo-auditable, wasm-pack, node, go, ...) are named
here by TOOL, and this reader answers with the caller's own `key@version`.

WHY `key@version` AND NEVER A BARE NAME. Measured with mise 2026.11.4:
`mise install rust` installs every configured version, and where the
caller's config was not read the bare name resolved to the newest release
— a silent wrong toolchain. An explicit version installs one thing, and
mise still applies the config entry's options to it (measured on
2026.11.5: `github:microsoft/typescript-go@7.0.2` installs through the
config's `version_prefix`, and 404s without the config), so a pinned
toolchain keeps its components.

INSTALL READS BY TOOL, UNDER ANY BACKEND KEY. `cargo:cargo-pgrx` and
`github:pgcentralfoundation/cargo-pgrx` are the same tool, as are both
forms of cargo-auditable (#1334), and `install` reads either without
being told which; the key the caller wrote is the key emitted, so mise
and the lockfile see exactly the caller's pin.
A job that holds a signing identity passes `--plain` (#3459): there a
tool is read only under its own name, `node` or `rust`, whose download
is its publisher's, and only at an exact X.Y.Z; any other key or version
is refused by name. A backend key names whose release is fetched, a
`path:` version a directory of the checkout to run the tool from, and a
caller never chooses the code that runs beside an identity.
The same tool under two keys is refused: mise would install both and put
one of them on PATH, and nothing here would say which.

ENV READS BY KEY (#2710). `env` hands a bare value to an installer
other than mise, and a value means what its key says it is: a
`github:` pin is a release tag (`v0.7.8`), a `cargo:` pin a crate
version. So `env` names the exact `[tools]` key, and a repository
that pins the tool under another key is refused as missing that key,
never answered with a value of another kind.

THE VERSION. A list of versions is a repository declaring a second
toolchain beside the first (a dated nightly for audit:fuzz, an MSRV pin):
mise puts the first on PATH, and the first is the one a build uses
(.github#445), so a list yields its first entry. An inline table yields
its `version`, and the rustup `profile` it names, which lint:rust holds
every `rust` entry to (#2982).

A MAJOR, WHERE THE JOB RUNS ONE (#1408). A list can also be one tool at
several majors — a pgrx crate pins one Postgres per major it declares —
and a job that runs some of them names them with `--major TOOL=SPEC`:
SPEC is the JSON the gate's plan emits, one major (`18`) or a list
(`[14,15]`). Each major yields the one entry whose version begins with
it, so a leg installs its own Postgres and not the other four. A major
the pin has no entry for is refused by name, and so is a major with two
entries, which mise would install side by side for a job to take
either. An empty list asks for nothing: no major planned, no Postgres.

A NEEDED INPUT THE CONFIG DOES NOT PIN IS REFUSED BY NAME and never falls
back: no default, no newest, no belt copy. An input named with
`--if-pinned` is one a job needs only where the repository has it (a
Cargo.lock, a go.mod), so it is installed when pinned and skipped when
not; the task that uses it keeps its own guard and remedy.

Two outputs, one reader:

    belt caller-pins install --input-of TEXT [--plain]
            [--if-pinned TOOL]... [--major TOOL=SPEC]... TOOL...
        prints `install=<key@version ...>` for $GITHUB_OUTPUT, the job's
        `install_args`.
    belt caller-pins env --input-of TEXT VAR=KEY...
        prints `VAR=<version>` lines for $GITHUB_ENV, each KEY's own,
        for a build that installs inside its own container (the
        pgrx-extension class).

The config is the first of `mise.toml`, `.mise.toml` and
`mise/config.toml` in the working directory, the rule the pgrx build
applied before this reader replaced its own.
"""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

from belt import decoded, findings

CANDIDATES = ("mise.toml", ".mise.toml", "mise/config.toml")
# The one form of a version that names a release and nothing else.
EXACT = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


def tool_name(key: str) -> str:
    """Name the tool a `[tools]` key pins.

    Returns:
        The key's last `:`- or `/`-separated segment, any `[options]`
        suffix dropped: `cargo:cargo-pgrx` and
        `github:pgcentralfoundation/cargo-pgrx` both name `cargo-pgrx`;
        `rust` names `rust`.

    """
    return key.partition("[")[0].replace(":", "/").rpartition("/")[2]


def parse_majors(spec: str) -> list[int] | None:
    """Read a `--major` SPEC: the plan's JSON, one major or a list of them.

    The plan (`belt pgrx-plan`) prints its majors as strings,
    `["14","18"]`, and a leg's matrix value arrives bare, `18`: both
    are the same majors, so a string of digits reads as its number.

    Returns:
        The majors, or None for anything that is not a whole number, a
        string of digits, or a list of them.

    """
    try:
        value = decoded.load_json(spec.encode())
    except decoded.UndecodableError:
        return None
    majors: list[int] = []
    for m in value if decoded.is_array(value) else [value]:
        if isinstance(m, int) and not isinstance(m, bool):
            majors.append(m)
        elif isinstance(m, str) and m.isascii() and m.isdecimal():
            majors.append(int(m))
        else:
            return None
    return majors


def select_majors(
    name: str, config: str, versions: list[str], majors: list[int], input_of: str
) -> tuple[list[str], list[str]]:
    """Select the entry pinned at each major.

    Returns:
        The selected versions in the order the majors were named, and
        one refusal per major with no entry or with two.

    """
    chosen: list[str] = []
    errors: list[str] = []
    pinned = ", ".join(v for v in versions if v) or "none"
    for major in majors:
        hits = [v for v in versions if v.partition(".")[0] == str(major)]
        if not hits:
            errors.append(
                f"{name} pins no {major}.x in {config} (pinned: {pinned}); this"
                f" job runs major {major} — pin it beside the others; it is a"
                f" build input of {input_of}"
            )
        elif len(hits) > 1:
            errors.append(
                f"{name} pins major {major} {len(hits)} times in {config}"
                f" ({', '.join(hits)}); mise would install each and the job"
                " could take either, so pin one"
            )
        else:
            chosen.append(hits[0])
    return chosen, errors


def find_config(root: Path) -> Path | None:
    """Find the caller's mise config.

    Returns:
        The first candidate that exists, or None.

    """
    for name in CANDIDATES:
        path = root / name
        if path.is_file():
            return path
    return None


@dataclass(frozen=True)
class Entry:
    """One entry of a `[tools]` value; "" for each field it does not name."""

    version: str
    # rustup's profile, which only a `rust` entry names (#2982).
    profile: str


@dataclass(frozen=True)
class Pin:
    """What one `[tools]` value pins, read once where the config is read."""

    # In the config's order; none for an empty list.
    entries: list[Entry]

    @property
    def first(self) -> str:
        """The version it puts on PATH; "" where it pins none."""
        return self.entries[0].version if self.entries else ""


def entry(value: object) -> Entry:
    """Read one entry: a bare version, or a table of a version and options.

    Returns:
        The entry, "" for a field that is absent or no string.

    """
    table = value if decoded.is_object(value) else {"version": value}
    version, profile = table.get("version"), table.get("profile")
    return Entry(
        version=version if isinstance(version, str) else "",
        profile=profile if isinstance(profile, str) else "",
    )


def tools_of(path: Path) -> dict[str, Pin] | None:
    """Read a config's `[tools]` table.

    `tools` is a table in every config mise accepts; TOML also lets a
    file say `tools = 1` or `tools = ["rust"]`, and those pin nothing
    (#1556: both died here as a TypeError).

    Returns:
        Each key's pin, empty where the file has no table, or None where
        `tools` is some other value.

    """
    tools = decoded.toml_file(path).get("tools", {})
    if not decoded.is_object(tools):
        return None
    return {
        key: Pin([entry(v) for v in (value if decoded.is_array(value) else [value])])
        for key, value in tools.items()
    }


def entries_of(path: Path, name: str) -> list[Entry]:
    """Read every entry a config pins one tool at, under any backend key.

    Returns:
        The entries, in the config's order; none where the config does
        not pin the tool.

    """
    return [
        each
        for key, pin in (tools_of(path) or {}).items()
        if tool_name(key) == name
        for each in pin.entries
    ]


def caller_tools(
    root: Path, names: list[str], input_of: str
) -> tuple[str, dict[str, Pin]]:
    """Read the caller's config's `[tools]` table, for `names`.

    Returns:
        The config's file name and each key's pin.

    Raises:
        findings.RefusedError: no config, naming `names`, or a `tools`
            that is not a table.

    """
    config = find_config(root)
    if config is None:
        raise findings.RefusedError(
            f"no mise config in this repository ({', '.join(CANDIDATES)}),"
            f" so {', '.join(names)} cannot be read; pin them in this"
            f" repository's mise config: they are build inputs of {input_of}",
            annotate=True,
        )
    tools = tools_of(config)
    if tools is None:
        raise findings.RefusedError(
            f"tools in {config.name} is not a table, so no tool is pinned"
            f" there; pin the build inputs of {input_of} under [tools]",
            annotate=True,
        )
    return config.name, tools


def missing(name: str, input_of: str) -> str:
    """Spell the refusal of a needed tool or key the config does not pin.

    Returns:
        The refusal, naming its remedy and the class it is an input of.

    """
    return (
        f"{name} missing — pin {name} in this repository's mise"
        f" config; it is a build input of {input_of}"
    )


def read_keys(root: Path, keys: list[str], input_of: str) -> dict[str, str]:
    """Read the version each exact `[tools]` key puts on PATH.

    Returns:
        Key to its own version, for every key named.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per key the config
            does not pin. A config that cannot be read is
            `caller_tools`'s one refusal.

    """
    _, tools = caller_tools(root, keys, input_of)
    unpinned = [key for key in keys if key not in tools or not tools[key].first]
    if unpinned:
        raise ExceptionGroup(
            "keys the caller does not pin",
            [
                findings.RefusedError(missing(key, input_of), annotate=True)
                for key in unpinned
            ],
        )
    return {key: tools[key].first for key in keys}


def read_pins(
    root: Path,
    needed: list[str],
    optional: list[str],
    input_of: str,
    majors: dict[str, list[int]] | None = None,
) -> dict[str, tuple[str, list[str]]]:
    """Resolve each named tool to the caller's own key and versions.

    Returns:
        Tool name to (key, versions) for every needed tool and every
        optional one that is pinned, in the order named, then each tool
        named by major. A tool has one version; a tool named by major
        has one per major, in the order the majors were named.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per needed tool
            unpinned, tool pinned under two keys, or major with no entry
            or two. A config that cannot be read is `caller_tools`'s one
            refusal.

    """
    majors = {name: wanted for name, wanted in (majors or {}).items() if wanted}
    config, tools = caller_tools(root, [*needed, *majors], input_of)
    keys: dict[str, list[str]] = {}
    for key in tools:
        keys.setdefault(tool_name(key), []).append(key)
    errors: list[str] = []
    pins: dict[str, tuple[str, list[str]]] = {}
    for name in [*needed, *optional, *majors]:
        found = keys.get(name, [])
        if len(found) > 1:
            errors.append(
                f"{name} is pinned under {len(found)} keys in {config}"
                f" ({', '.join(found)}); mise would install each and put one"
                " on PATH, so pin it under one key"
            )
            continue
        if found and name in majors:
            versions = [each.version for each in tools[found[0]].entries]
            chosen, refused = select_majors(
                name, config, versions, majors[name], input_of
            )
            errors += refused
            pins[name] = (found[0], chosen)
            continue
        version = tools[found[0]].first if found else ""
        if version:
            pins[name] = (found[0], [version])
        elif name in needed or name in majors:
            errors.append(missing(name, input_of))
    if errors:
        raise ExceptionGroup(
            "tools the caller does not pin as needed",
            [findings.RefusedError(error, annotate=True) for error in errors],
        )
    return pins


class Args(argparse.Namespace):
    """The flags both modes' parsers may set, typed as parsed."""

    mode: str
    input_of: str
    if_pinned: list[str]
    major: list[str]
    plain: bool
    tools: list[str]
    pairs: list[str]


def refuse_unplain(pins: dict[str, tuple[str, list[str]]], input_of: str) -> None:
    """Refuse each pin that names more than its publisher's release (#3459).

    Raises:
        ExceptionGroup: one `findings.RefusedError` per key that is not
            the tool's own name, and per version that is not exact.

    """
    wrong: list[tuple[str, str, str]] = []
    for name, (key, versions) in pins.items():
        if key != name:
            wrong.append((name, f"as {key}", "under that name"))
        wrong += [
            (name, f"at {version!r}", "at an exact X.Y.Z")
            for version in versions
            if not EXACT.fullmatch(version)
        ]
    if wrong:
        raise ExceptionGroup(
            input_of,
            [
                findings.RefusedError(
                    f"{name} is pinned {pinned}; {input_of} holds a signing"
                    f" identity, so it installs {name} {held} alone",
                    annotate=True,
                )
                for name, pinned, held in wrong
            ],
        )


def install(parser: argparse.ArgumentParser, args: Args) -> list[str]:
    """Read the pins an install names.

    Returns:
        The `install=` line.

    """
    majors: dict[str, list[int]] = {}
    for pair in args.major:
        name, _, spec = pair.partition("=")
        wanted = parse_majors(spec)
        if not name or wanted is None:
            parser.error(f"--major takes TOOL=SPEC, one major or a list: {pair}")
        majors[name] = wanted
    if not args.tools and not args.if_pinned and not majors:
        parser.error("install names at least one tool")
    pins = read_pins(Path.cwd(), args.tools, args.if_pinned, args.input_of, majors)
    if args.plain:
        refuse_unplain(pins, args.input_of)
    return ["install=" + " ".join(f"{k}@{v}" for k, vs in pins.values() for v in vs)]


def env(parser: argparse.ArgumentParser, args: Args) -> list[str]:
    """Read the pin each VAR=KEY pair names, by its exact key.

    Returns:
        One `VAR=<version>` line per pair.

    """
    pairs = [p.partition("=") for p in args.pairs]
    if any(not var or not key for var, _, key in pairs):
        parser.error("env takes VAR=KEY pairs")
    versions = read_keys(Path.cwd(), [key for _, _, key in pairs], args.input_of)
    return [f"{var}={versions[key]}" for var, _, key in pairs]


def main(argv: list[str]) -> int:
    """Print the requested pins, or refuse with one error line per tool.

    Each refusal, one per pin, is the launcher's to write.

    Returns:
        0 when every needed pin was read, 2 on bad usage.

    """
    parser = argparse.ArgumentParser(
        prog="belt caller-pins", description=__doc__.splitlines()[0]
    )
    sub = parser.add_subparsers(dest="mode", required=True)
    installing = sub.add_parser("install")
    installing.add_argument("--input-of", required=True)
    installing.add_argument("--if-pinned", action="append", default=list[str]())
    installing.add_argument("--major", action="append", default=list[str]())
    installing.add_argument("--plain", action="store_true")
    installing.add_argument("tools", nargs="*")
    naming = sub.add_parser("env")
    naming.add_argument("--input-of", required=True)
    naming.add_argument("pairs", nargs="+")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    lines = (env if args.mode == "env" else install)(parser, args)
    print(*lines, sep="\n")
    return 0
