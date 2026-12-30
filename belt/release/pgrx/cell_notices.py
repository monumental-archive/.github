"""Fill one pgrx-extension cell's licence notices (#3448).

Org canon: docs/release.md, "pgrx extensions build inside the Postgres
consumers run". A cell is one Postgres major on one architecture, and it
compiles one crate with `--no-default-features --features pg<major>`
(release/pgrx/build.sh). This says that to `belt.release.notices`, which
fills the stage; release/pgrx/archive.sh packs it into both of the cell's
archives.

It runs on the runner and the extension is compiled in the container,
from the same lock and at the same Rust: `caller-pins install rust` and
`caller-pins env RUST_VERSION=rust` both answer with the first version
the caller pins (belt/release/caller_pins.py).

    belt cell-notices --crate-dir DIR --pg MAJOR --arch ARCH --stage DIR

from the top of the repository being released.

Exit status: 0 filled, 1 refused, else the failing tool's.
"""

import argparse
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt.release import notices, notices_rust
from belt.release.pgrx import inventory_plan

if TYPE_CHECKING:
    from collections.abc import Iterable

# The target each arch's container compiles for: its own, on Debian.
TARGETS = {
    "amd64": "x86_64-unknown-linux-gnu",
    "arm64": "aarch64-unknown-linux-gnu",
}


def shipments(crate_dir: Path, majors: Iterable[str]) -> list[notices.Shipment]:
    """Say what each cell of an extension's majors compiles in.

    Returns:
        A shipment for each major on each arch.

    """
    crate = inventory_plan.package_name(crate_dir)
    return [
        notices.Shipment([crate], target, f"pg{major}")
        for major in majors
        for target in TARGETS.values()
    ]


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    crate_dir: Path
    pg: str
    arch: str
    stage: Path


def main(argv: list[str]) -> int:
    """Fill one cell's stage.

    Returns:
        The exit status: 0 filled, else the failing tool's.

    """
    parser = argparse.ArgumentParser(
        prog="belt cell-notices",
        description="Fill one pgrx-extension cell's licence notices",
    )
    arches: list[str] = list(TARGETS)
    parser.add_argument("--crate-dir", required=True, type=Path)
    parser.add_argument("--pg", required=True)
    parser.add_argument("--arch", required=True, choices=arches)
    parser.add_argument("--stage", required=True, type=Path)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    (shipment,) = (
        cell
        for cell in shipments(args.crate_dir, [args.pg])
        if cell.target == TARGETS[args.arch]
    )
    try:
        notices.fill(notices_rust.rust, shipment, args.stage)
    except subprocess.CalledProcessError as failed:
        return failed.returncode
    return 0
