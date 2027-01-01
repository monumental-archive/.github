"""Run a repository's smoke file against the wasm-npm package it publishes.

What a JavaScript caller imports is wasm-bindgen's output, the exported
names and the glue, which the crate's Rust tests never load. So a crate
of the class holds `tests/smoke.mjs`: a file that takes the package's
entry as its one argument, imports it and ends non-zero on the first
thing wrong (#3962). The repository's gate runs it against the package
built from source, and the release against the bytes that will publish.
The canon says nothing of any package's exports.

TWO CALLERS. As a command, before the build and with UNTRUSTED_CRATE_DIR,
it refuses a crate that tracks no such file, by its path. `run` is
pack_wasm.py's, after the pack: npm installs the tarball in a new
directory, node names the installed package's entry, as it does for an
import, and runs the file on it. So a file the tarball lacks is missing
here too.

THE INSTALL takes the tarball alone. `--offline` keeps npm from the
registry, so a dependency the package names ends it, and
`--ignore-scripts` runs no lifecycle script (#117).

Exit status: 0 the file is there, 1 refused.
"""

import argparse
import subprocess
import tempfile
from pathlib import Path

from belt import decoded, findings, inputs, pinned, tracked

# The module that prints the path an import of its argument loads.
ENTRY = (
    'import { fileURLToPath } from "node:url";'
    " process.stdout.write(fileURLToPath(import.meta.resolve(process.argv[1])));"
)


def smoke_file(crate_dir: str) -> Path:
    """Name the smoke file of a crate directory.

    Returns:
        Its path, from where the crate directory's starts.

    """
    return Path(crate_dir, "tests", "smoke.mjs")


def entry(package: str, installed: Path) -> str:
    """Ask node which file an import of an installed package loads.

    Returns:
        Its absolute path.

    """
    done = subprocess.run(
        [pinned.toolchain("node"), "--input-type=module", "--eval", ENTRY, package],
        cwd=installed,
        stdout=subprocess.PIPE,
        check=True,
    )
    return decoded.load_text(done.stdout)


def run(packed: Path, package: str, crate_dir: str) -> None:
    """Install a packed tarball and run the crate's smoke file on its entry.

    npm, node and the file each say why they end non-zero, which raises.
    npm starts where the caller's pins are read, since it finds its node
    on PATH.
    """
    with tempfile.TemporaryDirectory() as installed:
        npm = [pinned.toolchain("npm"), "install", "--prefix", installed]
        tarball = str(packed.resolve())
        subprocess.run([*npm, "--offline", "--ignore-scripts", tarball], check=True)
        loaded = entry(package, Path(installed))
        smoke = str(smoke_file(crate_dir))
        subprocess.run([pinned.toolchain("node"), smoke, loaded], check=True)


def main(argv: list[str]) -> int:
    """Refuse a crate that tracks no smoke file.

    Returns:
        The exit status: 0 it tracks one.

    Raises:
        findings.RefusedError: it tracks none.

    """
    argparse.ArgumentParser(
        prog="belt wasm-smoke",
        description="Require the smoke file a wasm-npm release runs",
    ).parse_args(argv)
    smoke = str(smoke_file(inputs.required("UNTRUSTED_CRATE_DIR")))
    if not tracked.has(smoke):
        raise findings.RefusedError(
            "not tracked: the wasm-npm class runs this file on the packed"
            " package before it publishes",
            subject=smoke,
            annotate=True,
        )
    return 0
