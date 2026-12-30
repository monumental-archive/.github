"""Read the targets a repository's releases build for, and hold their tables.

What a repository ships is stated in tracked files (#3853): the tables of
`.github/canon.toml` for `publish.yml` and `continuous.yml` hold the inputs
it passes, and an input left out takes the default the canon's workflow of
that name declares. `stated` reads each class they name with its inputs,
and `declared` gives each class's targets. Each table of targets the canon
builds for is here too, once.

Who reads it: each release class's own module, the matrix its jobs run by
(belt/release/matrix.py), `lint:lock-platforms`, `lint:notices`, and
cargo-deny's `[graph] targets` (#3861). The last builds nothing, so this
module starts no toolchain and imports none that does: a job installs what
the modules it reaches start (tests/repo/release/test_job_installs.py).

Imported, never run; stdlib plus git and yq, through the modules it reads by.
"""

from typing import TYPE_CHECKING, Literal, NamedTuple

from belt import canon_files, findings, tracked, workflow_yaml
from belt.publish_stub import inner
from belt.tree import ROOT

if TYPE_CHECKING:
    from pathlib import Path

type Language = Literal["rust", "go"]

# The canon's targets, one table per class that builds per target, each
# to the platform that builds it, with the hint the refusal of an unknown
# target carries. The musl targets build on glibc ubuntu, so theirs is
# the plain `linux-*` platform mise resolves there.
TARGETS = {
    "go-binary": (
        {
            "linux-amd64": "linux-x64",
            "linux-arm64": "linux-arm64",
            "darwin-amd64": "macos-x64",
            "darwin-arm64": "macos-arm64",
        },
        "canon targets only (<goos>-<goarch>)",
    ),
    "rust-binary": (
        {
            "x86_64-unknown-linux-musl": "linux-x64",
            "aarch64-unknown-linux-musl": "linux-arm64",
            "x86_64-apple-darwin": "macos-x64",
            "aarch64-apple-darwin": "macos-arm64",
            "x86_64-pc-windows-msvc": "windows-x64",
        },
        "canon targets only",
    ),
}

# The rust-binary target an image of each arch ships its binary for: the
# image is built where that target is.
IMAGE_TARGETS = {
    "amd64": "x86_64-unknown-linux-musl",
    "arm64": "aarch64-unknown-linux-musl",
}


class Arch(NamedTuple):
    """The platform that builds an arch, and the target it compiles for."""

    platform: str
    target: str


# Every major of a pgrx extension builds on both arches, amd64 first, each
# in a container that compiles for its own target, on Debian.
PGRX_ARCHES = {
    "amd64": Arch("linux-x64", "x86_64-unknown-linux-gnu"),
    "arm64": Arch("linux-arm64", "aarch64-unknown-linux-gnu"),
}

# What `wasm-pack build` compiles a crate for.
WASM_TARGET = "wasm32-unknown-unknown"

# Each class that compiles code, and the language it compiles.
LANGUAGE: dict[str, Language] = {
    "rust-binary": "rust",
    "oci-image": "rust",
    "wasm-npm": "rust",
    "pgrx-extension": "rust",
    "go-binary": "go",
}

# The binary classes, and the publish input that declares each one's
# targets. Other classes build on linux in containers or on the gate's
# own platforms; these two fan out to one runner per target.
CLASS_INPUT: dict[str, str] = {
    "rust-binary": "binary-targets",
    "go-binary": "go-targets",
}

# The canon's workflows that ship, by their file, and by the name of the
# table that holds what a repository passes them.
WORKFLOWS = ROOT / ".github" / "workflows"
SHIPPING = ("publish.yml", "continuous.yml")

# A refusal's status: a target list or a file this cannot read.
EXIT_UNREADABLE = 2
# What a target declaration this cannot read is refused with, and its remedy.
UNREADABLE = "cannot read the declared release targets"
DECLARE = (
    "declare them as a comma-separated string, e.g. binary-targets: a,b — a target",
    "list this cannot read is not one it may pass",
)


class Stated(NamedTuple):
    """A class a repository ships, its inputs, and the table that states them."""

    cls: str
    inputs: dict[str, object]
    where: str


def split(request: str) -> list[str]:
    """Split a request the way `IFS=',' read -ra` split it, spaces removed.

    Returns:
        The requested fields, in order.

    """
    line = request.replace(" ", "").partition("\n")[0]
    if not line:
        return []
    named = line.split(",")
    if not named[-1]:
        named.pop()
    return named


def fields(value: object, where: str) -> list[str]:
    """Split a declared list as the build splits it.

    Returns:
        The fields, in order.

    Raises:
        findings.RefusedError: the value is no string, holds an
            expression, or names nothing.

    """
    listed = split(value) if isinstance(value, str) else []
    if not listed or "${{" in str(value):
        raise findings.RefusedError(
            f"{UNREADABLE} — {where}: {value!r} is not a comma-separated string",
            DECLARE,
            status=EXIT_UNREADABLE,
        )
    return listed


def canon_defaults(path: Path) -> dict[str, object]:
    """Read the default of each input a workflow of the canon's declares.

    Returns:
        input name -> its default, as YAML holds it; no key for an input
        that declares none.

    """
    trigger = inner(workflow_yaml.document(path), "on")
    inputs = inner(inner(trigger, "workflow_call"), "inputs")
    return {
        name: spec["default"]
        for name in inputs
        if "default" in (spec := inner(inputs, name))
    }


def binary(cls: str, value: object, where: str) -> dict[str, str]:
    """Read the targets declared for a binary class.

    Returns:
        target -> the platform key of the runner that builds it.

    Raises:
        findings.RefusedError: a declaration `fields` cannot read, or one
            that names a target no runner platform is known for.

    """
    platforms, _ = TARGETS[cls]
    listed = fields(value, f"{where} {CLASS_INPUT[cls]}")
    for target in listed:
        if target not in platforms:
            raise findings.RefusedError(
                f"{UNREADABLE} — {where}: {cls} target {target!r} has no known"
                " runner platform",
                DECLARE,
                status=EXIT_UNREADABLE,
            )
    return {target: platforms[target] for target in listed}


def stated() -> list[Stated]:
    """Read each class the repository's `.github/canon.toml` ships.

    A file that cannot be read is `canon_files.values`'s refusal, and a
    list of classes that cannot is `fields`'s.

    Returns:
        Each, its inputs whole, in the order stated; none where the
        repository tracks no such file.

    """
    if not tracked.has(canon_files.VALUES):
        return []
    tables = canon_files.values().workflows
    found: list[Stated] = []
    for name in SHIPPING:
        if name not in tables:
            continue
        inputs = canon_defaults(WORKFLOWS / name) | tables[name]
        where = f"{canon_files.VALUES} {name}"
        # continuous.yml takes no classes: it ships the image alone.
        classes = fields(inputs.get("classes", "oci-image"), f"{where} classes")
        found += [Stated(cls, inputs, where) for cls in classes]
    return found


def of_class(one: Stated) -> list[str]:
    """Say which targets a class builds for, given its inputs.

    Returns:
        Its targets, in order; none for a class that compiles nothing, as
        an image with no crate of its own.

    """
    match one.cls:
        case "rust-binary" | "go-binary":
            value = one.inputs[CLASS_INPUT[one.cls]]
            return list(binary(one.cls, value, one.where))
        case "oci-image" if one.inputs["binary-crate"]:
            return list(IMAGE_TARGETS.values())
        case "wasm-npm":
            return [WASM_TARGET]
        case "pgrx-extension":
            return [arch.target for arch in PGRX_ARCHES.values()]
        case _:
            return []


def declared(language: Language) -> list[str]:
    """Read every target the repository's classes of a language build for.

    Returns:
        Each once, in the order declared.

    """
    return list(
        dict.fromkeys(
            target
            for one in stated()
            if LANGUAGE.get(one.cls) == language
            for target in of_class(one)
        )
    )
