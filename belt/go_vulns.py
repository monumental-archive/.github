"""The body of `audit:go-vulns`: each Go module's advisories, judged (#2191).

Usage:
  belt go-vulns                       (in the repository, from its root)

The task's file has the reasons (#392, #615,
#640). No go.mod tracked is the skip; the modules and the unpinned-go
red are belt/go_modules.py's. Each module runs
`govulncheck -json ./...` in its own directory, and stele judges the
scan against the canon's VEX through belt/stele_findings.py, in this
process: the exit is a written decision, never an override, and the
judgment is stele's alone.

In order:

  no go pinned is red (belt/pinned.py);
  govulncheck is had through belt/lazy_tools.py, which has mise build it
  where it is not there, and is red where it cannot (#3611);
  a go.mod that go cannot read ends the run, refused on its directory with
  go's own words;
  a module's scan exiting non-zero is refused on its directory, with
  that status, and the walk goes on: `-json` exits 0 whatever it
  finds, so non-zero is a scan that did not complete, and its partial
  stream never reaches the judge;
  otherwise stele's verdict on the scan, the subject the module's path
  as `go mod edit -json` reads it from the go.mod, before the scan. A
  module stele cannot judge (belt/stele_findings.py's refusals) is
  said, and the walk goes on. Every module is judged and every red one
  said, then the run is red once.

Exit 0 every module judged clean, else the first red module's status.
"""

import argparse
import subprocess
import tempfile
from pathlib import Path

from belt import (
    decoded,
    deny_audit,
    findings,
    go_modules,
    lazy_tools,
    pinned,
    stele_findings,
)
from belt.skipped import Skip, skipped


def module_path(directory: str) -> str:
    """Read the module path the directory's go.mod declares, by go.

    Returns:
        The module's path.

    Raises:
        findings.RefusedError: go could not read the go.mod, on the
            module's directory, in go's own words.

    """
    ran = subprocess.run(
        [pinned.toolchain("go"), "mod", "edit", "-json"],
        cwd=directory,
        capture_output=True,
    )
    if ran.returncode:
        raise findings.RefusedError(
            f"go mod edit -json exited {ran.returncode}",
            decoded.lines(decoded.shown_text(ran.stderr)),
            subject=directory,
        )
    doc = decoded.as_object(decoded.load_json(ran.stdout), "go mod edit -json")
    module = decoded.as_object(doc.get("Module"), "Module")
    return decoded.as_str(module.get("Path"), "Module.Path")


def scanned(scanner: str, directory: str, scan: Path) -> None:
    """Scan one module into `scan`.

    Raises:
        findings.RefusedError: the scan did not complete, on the
            module's directory, with govulncheck's status.

    """
    with scan.open("wb") as out:
        ran = subprocess.run([scanner, "-json", "./..."], cwd=directory, stdout=out)
    if ran.returncode:
        raise findings.RefusedError(
            f"govulncheck exited {ran.returncode} — the scan did not complete",
            subject=directory,
            status=ran.returncode,
        )


def judged(scanner: str, directory: str, scan: Path, vex: Path) -> int:
    """Scan one module and have stele judge the scan.

    A scan that did not complete, or that stele could not judge, is
    said, and the walk goes on. A go.mod that go cannot read ends it.

    Returns:
        stele's status; the refusal's own when there is no verdict,
        govulncheck's for a scan that did not complete.

    """
    module = module_path(directory)
    try:
        scanned(scanner, directory, scan)
        return stele_findings.main([
            "assert",
            "advisories",
            "--",
            "--scan",
            str(scan),
            "--vex",
            str(vex),
            "--subject",
            module,
        ])
    except findings.RefusedError as refused:
        refused.write()
        return refused.status


def main(argv: list[str]) -> int:
    """Judge every tracked Go module's reachable advisories.

    Returns:
        0 every module clean or no module tracked; else the first red
        module's status.

    """
    argparse.ArgumentParser(
        prog="belt go-vulns",
        description="Judge each Go module's advisories against the canon's VEX",
    ).parse_args(argv)
    directories = go_modules.found()
    if isinstance(directories, Skip):
        return skipped(directories.why)
    scanner = lazy_tools.tool("govulncheck")
    vex = deny_audit.vex_dir()
    with tempfile.TemporaryDirectory() as scratch:
        scan = Path(
            scratch,
            "scan.json",  # pragma: no mutate -- a scratch file's name; only stele reads it, by the path handed it
        )
        statuses = [judged(scanner, directory, scan, vex) for directory in directories]
    return next((status for status in statuses if status), 0)
