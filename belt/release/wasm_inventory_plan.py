"""Emit the wasm-npm inventory plan: which package this artifact ships.

Moved out of build-wasm-npm.yml when routing its notices through the
canon's writer grew the block past its ceiling (#1660, #1352), and from
shell into the belt (#2191).

The document is sbom-npm-<package>: the prefix names what the artifact
IS (the wasm-npm class's owed assetPrefixes), the closure inside stays
cargo, what it is MADE OF (#544).

Run from the caller's checkout, with UNTRUSTED_CRATE_DIR and
PLAN_DOC_PREFIX, which the step states where the producer join
(belt/plan_producers.py) reads it. Writes plan/plan.json and one notice
per planned inventory.

Exit status: 0 planned, 1 refused, else cargo's own failing status.
"""

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, typed_std, workflow_command

if TYPE_CHECKING:
    from collections.abc import Mapping

UNSET = "PLAN_DOC_PREFIX is unset — the step states the planned prefix of the class"


class RefusedError(Exception):
    """The plan is refused; the message says why."""


def packages(crate_dir: str) -> list[str] | int:
    """Name the packages whose manifest is the crate directory's.

    Returns:
        Their names, from `cargo metadata`, or cargo's failing status.

    Raises:
        RefusedError: cargo's metadata is not the shape it documents.

    """
    manifest = Path(crate_dir) / "Cargo.toml"
    done = subprocess.run(
        [
            typed_std.on_path("cargo"),
            "metadata",
            "--no-deps",
            "--format-version",
            "1",
            "--manifest-path",
            str(manifest),
        ],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        return done.returncode
    want = str(manifest.resolve())
    try:
        meta = decoded.as_object(decoded.load_json(done.stdout), "cargo metadata")
        found = [
            decoded.as_object(p, "cargo metadata .packages[]")
            for p in decoded.as_array(meta.get("packages"), "cargo metadata .packages")
        ]
        return [
            decoded.as_str(p.get("name"), "cargo metadata .packages[].name")
            for p in found
            if p.get("manifest_path") == want
        ]
    except decoded.UndecodableError as e:
        raise RefusedError(str(e)) from e


def the_package(names: list[str]) -> str:
    """Take the crate directory's one package.

    Returns:
        Its name.

    Raises:
        RefusedError: the crate directory is not exactly one package.

    """
    if len(names) != 1:
        msg = f"crate-dir resolves to {len(names)} packages"
        raise RefusedError(msg)
    return names[0]


def main(argv: list[str], *, env: Mapping[str, str] | None = None) -> int:
    """Run the plan step.

    Returns:
        The exit status: 0 planned, 1 refused, else cargo's.

    """
    argparse.ArgumentParser(
        prog="belt wasm-inventory-plan",
        description="Emit the wasm-npm inventory plan",
    ).parse_args(argv)
    env = os.environ if env is None else env
    prefix = env.get("PLAN_DOC_PREFIX", "")
    if not prefix:
        findings.finding("", UNSET)
        return 1
    try:
        names = packages(env["UNTRUSTED_CRATE_DIR"])
        if isinstance(names, int):
            return names
        name = the_package(names)
    except RefusedError as e:
        findings.finding("", str(e))
        return 1
    doc = prefix + name
    entries = [{"class": "wasm-npm", "doc": doc, "params": {"cargoPackage": name}}]
    Path("plan").mkdir(parents=True, exist_ok=True)
    text = json.dumps(entries, indent=2, ensure_ascii=False)
    Path("plan/plan.json").write_text(f"{text}\n", "utf-8")
    workflow_command.notice(f"plans inventory {doc} for package {name}")
    return 0
