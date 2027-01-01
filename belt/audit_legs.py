"""Decide which of a scheduled workflow's jobs apply to this tree (#1891).

A scheduled job for a language a repository does not have used to take a
runner, install the whole pinned toolchain, and only then run a task
that found nothing and skipped: twelve of edtf's 24 audit jobs, about 40
runner-minutes a run. The question "does this job apply" was asked
inside the job, after the runner and the install were spent.

THE COMMAND ANSWERS FOR ITSELF (#2885). Each audit command's first step
is one function that returns what the command works on, or a `Skip`
holding the words it would print (belt/skipped.py). `ASKS` names that
function for each job of the reusable subject workflows, and this calls
it in the tree it runs in: a job is skipped where its function returns a
`Skip`, for that reason. No condition is written twice, so the job and
its task cannot disagree. A first step starts no tool but git, so each
workflow's first job, `applies`, runs this with no toolchain installed,
and each conditional job carries
`if: ${{ needs.applies.outputs.<job> != 'false' }}`: GitHub skips it without
starting a runner, and a job nobody answered for runs. In
repo-mutants.yml that first job is `adoption`, and it answers for each
language: `rust` is the `mutants-rust` job's (#2895).

A first step that refuses (a `.coverage-floor` off its law, a README
whose shields name two entries, a lockfile that is not UTF-8, a
StrykerJS config the leg cannot read) ends this command with its
refusal: the workflow's first job is red by name.

A job that runs one runner per entry of a list read from the tree
(MATRICES) applies only where the list is not empty, and the list is an
output of its own: `repo-deep-tests`'s `fuzz` job runs one runner per
fuzz target (#1899) on each Linux platform the repository's `shards.toml`
names (#3910), from `fuzz-targets`: every `[[bin]]` of a tracked
fuzz/Cargo.toml, and every `func Fuzz…(… *testing.F)` in a tracked
`_test.go` of any tracked Go module, the root's or a nested one's. No
coverage floor holds them (#2090); the nightly search runs each. Two
targets of one leg are refused, both named: a leg names its runner's
artifacts, and one would replace the other's (#3664). So a leg's name ends
with its platform where there are several. `fuzz-builds` is the runners of
the build that Rust's targets start from, one on each of those platforms,
since a build holds one architecture's code.

    belt audit-legs WORKFLOW
        writes to $GITHUB_OUTPUT `<job>`, `true` or `false`, for each job
        of WORKFLOW (the file's stem, `repo-deep-tests`) and `<output>`, a
        JSON list, for each of its matrices, and prints the reason for each
        job on stderr.
"""

import argparse
import json
import posixpath
import re
import string
import sys
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    arbitre,
    bestpractices_drift,
    coverage_branches,
    coverage_go_branches,
    decoded,
    deny_audit,
    findings,
    gate_table,
    go_modules,
    inputs,
    lock_arch,
    lock_idempotent,
    lychee_findings,
    mutants_python,
    mutants_typescript,
    mutation_tools,
    python_properties,
    rust_properties,
    selections,
    semver_audit,
    speed,
    tracked,
    typescript_properties,
    workflow_command,
)
from belt.skipped import Skip

if TYPE_CHECKING:
    from collections.abc import Callable

FUZZ_MANIFEST = "fuzz/Cargo.toml"
# Every Go test file under no vendor/ directory, the root's or a nested one.
GO_TESTS = (selections.VENDOR, ":!*/vendor/*", "*_test.go")
# A Go function of a fuzz test's shape, its identifiers read as Go reads
# them: letters and digits of any script, and `_`. `is_fuzz` has the rest
# of go's rule.
GO_FUZZ = re.compile(r"^func (Fuzz\w*)\(\w+ \*testing\.F\)", re.MULTILINE)

ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)

# One fuzz target: `kind`, `target`, its `leg` and, for Go, `package` and
# `module` (directories from the repository root). The leg is unique per
# target, since `fuzz_targets` refuses two that share one.
Target = dict[str, str]
# One runner's entry in a job's matrix, its `image` in it: a target's, for
# the fuzz job, its leg the runner's own, which names its artifacts.
Row = dict[str, str]


def bin_names(manifest: dict[str, object]) -> list[str]:
    """Read a fuzz crate manifest's `[[bin]]` names, in order.

    A `[[bin]]` with no string name raises decoded's UndecodableError,
    naming the field.

    Returns:
        The names.

    """
    bins = decoded.as_array(manifest.get("bin", []), "[[bin]]")
    names: list[str] = []
    for i, entry in enumerate(bins, 1):
        name = decoded.as_object(entry, f"[[bin]] {i}").get("name")
        names.append(decoded.as_str(name, f"[[bin]] {i}.name"))
    return names


def is_fuzz(name: str) -> bool:
    """Say whether go runs a function of this name as a fuzz test.

    Returns:
        True unless the character after `Fuzz` is a lower-case letter, by
        Unicode's category, as go asks.

    """
    after = name.removeprefix("Fuzz")
    return not after or unicodedata.category(after[0]) != "Ll"


def told(target: Target) -> str:
    """Name a target for a refusal.

    Returns:
        Its name, and its package or its manifest.

    """
    return f"{target['target']} in {target.get('package', FUZZ_MANIFEST)}"


def fuzz_targets() -> list[Target]:
    """List the fuzz targets the nightly search runs, no two of one leg.

    Returns:
        `declared`'s entries.

    Raises:
        findings.RefusedError: two targets share a leg, both named.

    """
    legs: dict[str, Target] = {}
    for target in declared():
        other = legs.setdefault(target["leg"], target)
        if other is not target:
            raise findings.RefusedError(
                f"two fuzz targets share the leg {target['leg']}: {told(other)}, and"
                f" {told(target)}",
                ["a leg names its runner's artifacts, so rename one of the two"],
                annotate=True,
            )
    return list(legs.values())


def fuzz_legs() -> list[Row]:
    """Lay out the nightly search: each target on each Linux platform (#3910).

    Returns:
        One row per runner: the target, its leg named for the platform where
        there are several, and its image.

    """
    runners = gate_table.linux_runners()
    return [
        target | {"leg": target["leg"] + runner.where, "image": runner.image}
        for target in fuzz_targets()
        for runner in runners
    ]


def fuzz_builds() -> list[Row]:
    """Lay out the builds Rust's searches start from, one a platform (#3910).

    Returns:
        One row per runner: its image, and `where`, what the job's name ends
        with there; none where no target is Rust's.

    """
    if all(target["kind"] != "rust" for target in fuzz_targets()):
        return []
    return [
        {"image": runner.image, "where": runner.where}
        for runner in gate_table.linux_runners()
    ]


def declared() -> list[Target]:
    """List the fuzz targets the tree declares.

    Rust: each `[[bin]]` name of a tracked fuzz/Cargo.toml, in its
    order. Go: each `func Fuzz…(… *testing.F)` in a tracked `_test.go`
    under no vendor/ directory, with its file's directory as `package`
    (`.` at the root) and as `module` the deepest tracked go.mod's
    directory above it, as Go resolves a package's module. A test no
    tracked module owns is no target.

    Returns:
        One entry per target.

    Raises:
        findings.RefusedError: fuzz/Cargo.toml is not TOML, a `[[bin]]`
            has no string name, or a `_test.go` is not UTF-8; the
            subject is the file, and it is written as an error
            annotation.

    """
    found: list[Target] = []
    if tracked.has(FUZZ_MANIFEST):
        try:
            names = bin_names(decoded.toml_file(Path(FUZZ_MANIFEST)))
        except decoded.UndecodableError as err:
            raise findings.RefusedError(
                str(err), subject=FUZZ_MANIFEST, annotate=True
            ) from err
        found = [
            {"kind": "rust", "target": name, "leg": leg_name(name)} for name in names
        ]
    modules = go_modules.directories()
    if isinstance(modules, Skip):
        return found
    for path in tracked.tracked(*GO_TESTS):
        package = posixpath.dirname(path) or "."
        module = owner(package, modules)
        if module is None:
            continue
        try:
            text = decoded.text_file(Path(path))
        except decoded.UndecodableError as err:
            raise findings.RefusedError(str(err), subject=path, annotate=True) from err
        for match in GO_FUZZ.finditer(text):
            name = str(match.group(1))
            if not is_fuzz(name):
                continue
            short = name.removeprefix("Fuzz")
            found.append({
                "kind": "go",
                "target": name,
                "leg": leg_name(short if package == "." else f"{package}-{short}"),
                "package": package,
                "module": module,
            })
    return found


def leg_name(name: str) -> str:
    """Derive a fuzz target's leg name (#1896).

    `fuzz-<name>`, ASCII-lower-cased, every character but [a-z0-9]
    turned into `-`: one name per target, whatever the target is
    called. The scheduled search (belt/fuzz_search_rust.py,
    belt/fuzz_search_go.py) names a target by it, and so does the matrix,
    which adds the platform where there are several (`fuzz_legs`).

    Returns:
        The leg.

    """
    lowered = name.translate(ASCII_LOWER)
    return "fuzz-" + re.sub(r"[^a-z0-9]", "-", lowered)


def owner(package: str, modules: list[str]) -> str | None:
    """Find the module a package directory belongs to.

    Returns:
        The deepest module directory at or above it, `.` for the root;
        None when no module owns it.

    """
    owning = [m for m in modules if m == "." or f"{package}/".startswith(f"{m}/")]
    nested = [m for m in owning if m != "."]
    if nested:
        return max(
            nested,
            key=len,  # pragma: no mutate -- each owner is a path prefix of the next: the longest is the greatest
        )
    return "." if owning else None


# Workflow stem to job id (`repo-mutants`: language) to the first step of
# the job's command: what it works on, or its `Skip`.
ASKS: dict[str, dict[str, Callable[[], object]]] = {
    "repo-dependencies": {
        "deny": deny_audit.locks,
        "std-replacements": deny_audit.locks,
        "go-vulns": go_modules.directories,
        "actions": arbitre.files,
        "lock-arch": lock_arch.locks,
        "lock-idempotent": lock_idempotent.locks,
    },
    "repo-deep-tests": {
        "coverage-branches": coverage_branches.floor,
        "coverage-go-branches": coverage_go_branches.floor,
        "python-properties": python_properties.property_files,
        "typescript-properties": typescript_properties.population,
        "rust-properties": rust_properties.proptests,
        "speed": speed.adoption,
    },
    "repo-mutants": {
        "rust": mutation_tools.CARGO_MUTANTS.adoption,
        "go": mutation_tools.GOMU.adoption,
        "python": mutants_python.adoption,
        "typescript": mutants_typescript.adoption,
    },
    "repo-public-api": {
        "semver": semver_audit.manifests,
    },
    "repo-records": {
        "links": lychee_findings.markdown,
        "bestpractices": bestpractices_drift.entry,
    },
}

# Workflow stem to job id to the job's list output, how the list is
# read, and why the job is skipped when the list is empty.
MATRICES: dict[str, dict[str, tuple[str, Callable[[], list[Row]], str]]] = {
    "repo-deep-tests": {
        "fuzz-build": ("fuzz-builds", fuzz_builds, "no Rust fuzz target is declared"),
        "fuzz": ("fuzz-targets", fuzz_legs, "no fuzz target is declared"),
    },
}


def said(job: str, answer: object) -> str:
    """Say on stderr whether one job applies, and why.

    Returns:
        The job's output, `true` or `false`.

    """
    if isinstance(answer, Skip):
        why, applies = f"skipped: {answer.why}", "false"
    else:
        why, applies = "applies", "true"
    workflow_command.say(f"audit-legs: {job}: {why}", stream=sys.stderr)
    return applies


class Args(argparse.Namespace):
    """The command line, typed where argparse writes it."""

    workflow: str


def main(argv: list[str]) -> int:
    """Write one output per job of the workflow, and each matrix's list.

    Returns:
        0; a first step that refuses, or a list that cannot be read,
        ends the command at the launcher.

    """
    parser = argparse.ArgumentParser(
        prog="belt audit-legs", description=__doc__.splitlines()[0]
    )
    workflows = sorted(ASKS)
    parser.add_argument("workflow", choices=workflows)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    file = Path(inputs.required("GITHUB_OUTPUT"))
    outputs = {job: said(job, ask()) for job, ask in ASKS[args.workflow].items()}
    for job, (output, enumerate_, empty) in MATRICES.get(args.workflow, {}).items():
        entries = enumerate_()
        outputs[job] = said(job, entries or Skip(empty))
        outputs[output] = json.dumps(entries, separators=(",", ":"))
    workflow_command.assign(file, outputs)
    return 0
