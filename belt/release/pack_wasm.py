"""Pack and hash the exact bytes a wasm-npm release publishes.

The wasm-npm class's pack step (#1384 moved it here from the workflow's
shell, refusals unchanged). `npm pack` here, `npm publish <tarball>` in
the publisher: the bytes hashed, signed and verified are the bytes that
ship, with no re-pack in between to drift.

Run from the workspace root after `wasm-pack build`, with
UNTRUSTED_CRATE_DIR (the crate whose pkg/ wasm-pack wrote),
UNTRUSTED_VERSION (the tag's version), REPRO (`true` on the rebuild leg
of the repro gate), GITHUB_REPOSITORY and GITHUB_OUTPUT. Writes
dist/<tarball> and the step's outputs: `subjects` (the sha256 manifest),
`package` (name@version) and `registry-subjects` (one tarball, one leg,
`package`).

THE REPOSITORY IS THE CALLER'S. npm's provenance validation (E422)
requires package.json's repository to match the caller repository, and
wasm-pack copies it from Cargo.toml's `repository`, so its absence fails
here, with the remedy, not at the registry after everything else
succeeded (found by the v0.14.1 run).

THE LICENCE TEXTS SHIP IN THE TARBALL (#3450). `belt/release/notices.py`
fills pkg/ with the repository's own and those of every crate compiled
in. npm packs what package.json's `files` names, and wasm-pack names
there only the files it wrote, so both directories are added to the
list before the pack. What is judged is the tarball, since it
is what ships: a licence file of pkg/ that it lacks is refused by its
path.

THE PACKAGE IS RUN (#3962). `belt/release/wasm_smoke.py` installs the
tarball and runs the crate's smoke file on it, and a file that ends
non-zero ends the step before any output names the tarball. The rebuild
leg runs nothing: it proves bytes, and the first build has proved what
they do.

Exit status: 0 packed, 1 refused, else the failing tool's own status.
"""

import argparse
import hashlib
import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from belt import archives, decoded, findings, inputs, pinned, workflow_command
from belt.release import (
    notices,
    notices_rust,
    targets,
    wasm_inventory_plan,
    wasm_smoke,
)

# The directories of licence texts the package carries beside its code.
NOTICES = (notices.OWN, notices.THIRD_PARTY)


def npm(cwd: Path, *args: str) -> str:
    """Run npm in a directory; npm exiting non-zero raises, having said why.

    Returns:
        Its standard output, its line's newline removed.

    """
    done = subprocess.run(
        [pinned.toolchain("npm"), *args],
        cwd=cwd,
        stdout=subprocess.PIPE,
        check=True,
    )
    return decoded.load_text(done.stdout).removesuffix("\n")


def raw(value: object) -> str:
    """Render a JSON value as `jq -r` prints it.

    Returns:
        A string as itself, null as `null`, anything else as JSON.

    """
    if isinstance(value, str):
        return value
    return json.dumps(value)


@dataclass(frozen=True)
class Manifest:
    """What the pack step reads of package.json, each as `jq -r` prints it."""

    name: str
    version: str
    repository: str


def repository(manifest: dict[str, object]) -> str:
    """Read package.json's repository, URL form or string form.

    Returns:
        `.repository.url`, else `.repository`, else "".

    """
    repo = manifest.get("repository")
    if decoded.is_object(repo):
        url = repo.get("url")
        if url is not None and url is not False:
            return raw(url)
    if repo is None or repo is False:
        return ""
    return raw(repo)


def check(manifest: Manifest, version: str, caller: str) -> None:
    """Refuse a package that names another repository or another version.

    Raises:
        findings.RefusedError: the repository or the version is not the release's.

    """
    repo_url = manifest.repository
    want = f"https://github.com/{caller}"
    norm = repo_url.removeprefix("git+").removesuffix(".git")
    if norm != want:
        raise findings.RefusedError(
            f"package.json repository is '{repo_url}', npm provenance requires"
            f" '{want}' — set repository = \"{want}\" in the crate's Cargo.toml"
            " (canon: [workspace.package] repository with repository.workspace ="
            " true)",
            annotate=True,
        )
    said = manifest.version
    if said != version:
        raise findings.RefusedError(
            f"package.json says {said}, tag says {version}", annotate=True
        )


def read_document(path: Path) -> dict[str, object]:
    """Read package.json, which must be a JSON object.

    `0`, `[]` or text that is not JSON died here with a traceback
    (#1556); each is refused by name.

    Returns:
        The object.

    Raises:
        findings.RefusedError: it is not JSON, or not a JSON object.

    """
    try:
        document = decoded.json_file(path)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            str(err), subject=err.subject, annotate=True
        ) from err
    if not decoded.is_object(document):
        raise findings.RefusedError(f"{path} is not a JSON object", annotate=True)
    return document


def read_manifest(document: dict[str, object]) -> Manifest:
    """Read what the checks and the outputs need of package.json.

    Returns:
        Its name, version and repository, rendered as `jq -r` prints them.

    """
    return Manifest(
        name=raw(document.get("name")),
        version=raw(document.get("version")),
        repository=repository(document),
    )


def declare(document: dict[str, object]) -> dict[str, object]:
    """Name the licence directories in package.json's `files`.

    Returns:
        The document, its `files` holding each of `NOTICES` once.

    Raises:
        findings.RefusedError: `files` is not a list, which wasm-pack always
            writes: a list of the directories alone would leave the code out.

    """
    files = document.get("files")
    if not decoded.is_array(files):
        raise findings.RefusedError("package.json files is not a list", annotate=True)
    return document | {"files": [*files, *(d for d in NOTICES if d not in files)]}


def check_notices(pkg: Path, packed: Path) -> None:
    """Refuse a tarball that lacks a licence file the package holds.

    Raises:
        findings.RefusedError: npm left some out, each named by its path.

    """
    held = [
        file.relative_to(pkg)
        for directory in NOTICES
        for file in (pkg / directory).rglob("*")
        if file.is_file()
    ]
    with tempfile.TemporaryDirectory() as unpacked:
        archives.extract(packed, Path(unpacked) / "tarball")
        # npm packs every file under `package/`.
        shipped = Path(unpacked) / "tarball" / "package"
        lacking = sorted(str(file) for file in held if not (shipped / file).is_file())
    if lacking:
        raise findings.RefusedError(
            f"{packed.name} lacks licence files of the package:",
            lacking,
            annotate=True,
        )


def shipments(crate_dir: str) -> list[notices.Shipment]:
    """Say what the package of a crate directory compiles in.

    A directory that is not one package is `the_package`'s refusal.

    Returns:
        Its one shipment, the crate for wasm-pack's target.

    """
    crate = wasm_inventory_plan.the_package(wasm_inventory_plan.packages(crate_dir))
    return [notices.Shipment([crate], targets.WASM_TARGET)]


def pack() -> dict[str, str]:
    """Check the package, fill in its licence texts, pack it, run it and hash it.

    An input not set is the reader's refusal, and a licence text that
    cannot be given is `notices.fill`'s. A smoke file that ends non-zero
    raises, having said why.

    Returns:
        The step's outputs.

    Raises:
        findings.RefusedError: package.json is not one wasm-pack writes, a check
            failed, npm packed nothing, or the tarball lacks a licence file.

    """
    dist = Path("dist")
    dist.mkdir(exist_ok=True)
    crate_dir = inputs.required("UNTRUSTED_CRATE_DIR")
    pkg = Path(crate_dir) / "pkg"
    package_json = pkg / "package.json"
    document = read_document(package_json)
    manifest = read_manifest(document)
    version = inputs.required("UNTRUSTED_VERSION")
    repro = inputs.required("REPRO")
    check(manifest, version, inputs.required("GITHUB_REPOSITORY"))
    (shipment,) = shipments(crate_dir)
    notices.fill(notices_rust.rust, shipment, pkg)
    package_json.write_text(json.dumps(declare(document), indent=2) + "\n")
    tarball = npm(dist, "pack", str(pkg.resolve()), "--silent")
    packed = dist / tarball
    if not packed.is_file() or packed.stat().st_size == 0:
        raise findings.RefusedError("npm pack produced nothing", annotate=True)
    check_notices(pkg, packed)
    if repro != "true":
        wasm_smoke.run(packed, manifest.name, crate_dir)
    line = f"{hashlib.sha256(packed.read_bytes()).hexdigest()}  {tarball}"
    workflow_command.say(line)
    # registry-subjects: one tarball, one leg, the same digest the signer
    # is handed, carrying the publisher's name for a class that varies
    # nothing.
    return {
        "subjects": line,
        "package": f"{manifest.name}@{manifest.version}",
        "registry-subjects": f"package {line}",
    }


def main(argv: list[str]) -> int:
    """Run the pack step.

    Returns:
        The exit status: 0 packed, 1 refused, else the failing tool's.

    """
    argparse.ArgumentParser(
        prog="belt pack-wasm", description="Run the pack step"
    ).parse_args(argv)
    try:
        outputs = pack()
    except subprocess.CalledProcessError as e:
        return e.returncode
    workflow_command.assign(Path(inputs.required("GITHUB_OUTPUT")), outputs)
    return 0
