"""Say which Postgres majors the gate's fan-out owes a leg (#1148).

Org canon: the planning half of #1148, run by ci.yml's `plan` job. It
prints the majors as one compact JSON array of strings on stdout
(`["15","16"]`), or `[]` when the tree tracks no Cargo.toml or declares
no pgrx extension. `coverage-floor planned` and `test:pgrx`'s
`ORG_PGRX_FANNED` read that array as it is (#1880), and the release's
caller pins read its strings (release-lab's gate run 44207730352).

CHEAP ON PURPOSE, AND THEREFORE NOT TRUSTED. A matrix has to exist
before its jobs do, so this runs first and alone, and installing the
pinned toolchain to answer one question would cost every pull request
a minute before any leg could start. It uses the runner's own cargo
instead (and the belt's Python, which the canon action installs for
every job, #1543), but only to PLAN. The answer is checked by the
gate's main job, where `belt pgrx-test` derives the same list from the
pinned toolchain and reds on any difference, so an unpinned tool can
make a gate fail and can never make one pass.

The derivation itself is gate_surface.py's, the one every other
consumer uses. No major is written here.
"""

import argparse
import json
import shutil
import subprocess

from belt import decoded, gate_surface, tracked
from belt import findings as writer


def planned(text: str) -> list[str] | None:
    """Collect the majors every pgrx member of a workspace declares.

    Returns:
        The majors, each once, ascending, as strings; None when cargo's
        account is not a JSON object, after writing the finding.

    """
    try:
        document = decoded.load_json(text)
    except decoded.UndecodableError as bad:
        writer.finding("", "cargo metadata did not give JSON", [str(bad)])
        return None
    if not decoded.is_object(document):
        writer.finding("", "cargo metadata is not a JSON object")
        return None
    meta = gate_surface.metadata(document)
    found = {
        major
        for pkg in gate_surface.members(meta)
        for major in gate_surface.majors(pkg)
    }
    return [str(major) for major in sorted(found)]


def main(argv: list[str]) -> int:
    """Print the majors the fan-out plans, as a JSON array.

    Returns:
        A process exit status: cargo's own when it fails.

    """
    parser = argparse.ArgumentParser(
        prog="belt pgrx-plan",
        description="the Postgres majors the gate's fan-out owes a leg",
    )
    parser.parse_args(argv)
    try:
        if not tracked.has("Cargo.toml"):
            print("[]")
            return 0
    except tracked.GitUnanswerableError as bad:
        writer.finding("", str(bad))
        return 1
    cargo = shutil.which("cargo")
    if cargo is None:
        writer.finding(
            "", "cargo is not on this runner, so the fan-out cannot be planned"
        )
        return 1
    done = subprocess.run(
        [cargo, "metadata", "--no-deps", "--format-version", "1", "--locked"],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if done.returncode:
        return done.returncode
    majors = planned(done.stdout)
    if majors is None:
        return 1
    print(json.dumps(majors, separators=(",", ":")))
    return 0
