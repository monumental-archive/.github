"""lint:notices: what a release owes for its packages, asked before it (#3853).

An artifact carries the licence texts of what is compiled into it
(docs/release.md, "An artifact carries the licences of what is in it"),
and a build refuses the release where a package has none to give. What
decides that is tracked: the lock, the manifests, the classes and targets
the repository declares, its `THIRD-PARTY-LICENSES/` and the canon's
`mise/licence-texts/`. So the gate asks it on the pull request, by the
functions the build asks it with.

WHAT SHIPS is `declared`. The tables of `.github/canon.toml` for
`publish.yml` and `continuous.yml` hold the inputs the repository passes,
and an input left out takes the default the canon's workflow of that name
declares. Each class's own module turns its inputs into shipments, one for
each target, the ones its build fills the notices of. A repository with no
`.github/canon.toml` declares none.

WHAT IS OWED is `belt.release.notices.own` and each language's `owed`,
written to a temporary directory and thrown away. The toolchain's own
notices are the build's alone to ask: a clone does not hold the standard
library of every target.

Usage:
  belt notices-owed      (in the repository, from its root)

Exit 0 with a line for what it held, or a skip where no class compiles
code; 1 with each refusal once, however many shipments share it; else the
refusal's status, or the failing tool's.
"""

import argparse
import subprocess
import tempfile
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

from belt import (
    canon_files,
    cargo_workspace,
    decoded,
    findings,
    launcher,
    lock_platforms,
    tracked,
    workflow_command,
)
from belt.release import (
    build_go_commands,
    image_notices,
    matrix,
    notices,
    notices_go,
    notices_rust,
    pack_wasm,
    rust_build,
)
from belt.release.pgrx import cell_notices
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

type Language = Literal["rust", "go"]

# The workflows that ship, by the name of the canon's file and the table.
SHIPPING = ("publish.yml", "continuous.yml")
# Each language's own part of the notices, that of the packages.
OWED: dict[Language, Callable[[notices.Shipment, Path], None]] = {
    "rust": notices_rust.owed,
    "go": notices_go.owed,
}


class Declared(NamedTuple):
    """A shipment the repository declares, and the language it is built from."""

    language: Language
    shipment: notices.Shipment


def ships(cls: str, inputs: dict[str, object], where: str) -> list[Declared]:
    """Say what a class ships of the repository here, given its inputs.

    An input no shipment can be read from is its reader's refusal.

    Returns:
        Its shipments; none for a class that compiles nothing, or one that
        `stele derive classes` refuses as unknown.

    """

    def directory(name: str) -> str:
        # Held to be a path, and as it was written: blank says there is none.
        decoded.as_path(inputs[name], f"{where} {name}")
        return str(inputs[name])

    match cls:
        case "go-binary":
            targets = lock_platforms.targets(cls, inputs["go-targets"], where)
            return [Declared("go", s) for s in build_go_commands.shipments(targets)]
        case "rust-binary":
            targets = lock_platforms.targets(cls, inputs["binary-targets"], where)
            found = rust_build.shipments(cargo_workspace.workspace(), None, targets)
        case "oci-image":
            found = image_notices.shipments(directory("binary-crate"))
        case "wasm-npm":
            found = pack_wasm.shipments(directory("crate-dir"))
        case "pgrx-extension":
            # One major is a whole number to TOML, and a string to the workflow.
            majors = matrix.requested_majors(str(inputs["pg-majors"]))
            crate = Path(directory("extension-crate-dir"))
            found = cell_notices.shipments(crate, majors)
        case _:
            found = []
    return [Declared("rust", shipment) for shipment in found]


def declared() -> list[Declared]:
    """Read every shipment the repository's `.github/canon.toml` declares.

    A file that cannot be read is `canon_files.values`'s refusal.

    Returns:
        Each once, in the order declared: a stream and a release may ship
        one image.

    """
    if not tracked.has(canon_files.VALUES):
        return []
    tables = canon_files.values().workflows
    found: list[Declared] = []
    for name in SHIPPING:
        if name not in tables:
            continue
        workflow = lock_platforms.PUBLISH.with_name(name)
        inputs = lock_platforms.canon_defaults(workflow) | tables[name]
        where = f"{canon_files.VALUES} {name}"
        # continuous.yml takes no classes: it is the image's own.
        classes = inputs.get("classes", "oci-image")
        for cls in lock_platforms.fields(classes, f"{where} classes"):
            found += [s for s in ships(cls, inputs, where) if s not in found]
    return found


def refusals(shipments: Iterable[Declared]) -> list[findings.RefusedError]:
    """Ask what each shipment owes, by the release's own functions.

    Returns:
        Each refusal once, in the order raised: a package that every target
        compiles in has one.

    """
    refused: dict[tuple[str, str, tuple[str, ...]], findings.RefusedError] = {}

    def ask(write: Callable[[], None]) -> None:
        try:
            write()
        except* findings.RefusedError as group:
            for refusal in launcher.leaves(group):
                key = (refusal.subject, str(refusal), refusal.detail)
                refused.setdefault(key, refusal)

    with tempfile.TemporaryDirectory() as scratch:
        stage = Path(scratch)
        ask(lambda: notices.own(stage))
        for language, shipment in shipments:
            ask(partial(OWED[language], shipment, stage / notices.THIRD_PARTY))
    return list(refused.values())


def main(argv: list[str]) -> int:
    """Ask what the repository's next release owes for its packages.

    Returns:
        The exit status: 0 held or skipped, else the failing tool's.

    Raises:
        ExceptionGroup: each `findings.RefusedError` of `refusals`.

    """
    argparse.ArgumentParser(
        prog="belt notices-owed", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has(canon_files.VALUES):
        return skipped(f"no {canon_files.VALUES}")
    try:
        shipments = declared()
        if not shipments:
            return skipped(f"no class in {canon_files.VALUES} compiles code")
        refused = refusals(shipments)
    except subprocess.CalledProcessError as failed:
        return failed.returncode
    if refused:
        raise ExceptionGroup("licence texts a release owes", refused)
    workflow_command.say(
        f"{findings.task_name()}: {len(shipments)} shipment(s) hold the licence"
        " texts their packages owe"
    )
    return 0
