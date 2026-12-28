"""fix:surface-record and lint:surface-record: the canon's compatibility record.

`surface.snapshot.txt`, at the canon's root, holds one line for each
thing MAINTENANCE.md ("The versioned surface") calls breaking to remove
or rename (#3314). A tracked file whose name holds `.snapshot.` is a
compatibility record: `break:check` asks the pull request that changes
or removes a line to declare the break, and `stele derive` makes the
release that lost one a major. So the lines are derived, sorted, from
the files that define the surface, and never written by hand:

  workflow <file> input <name>, workflow <file> secret <name>
      each input and secret a `workflow_call` workflow declares;
  workflow <file> requires [<name> ...]
      those marked `required: true`, sorted, on one line that every
      such workflow has, so one more changes it, the first included;
  workflow <file> permissions [<scope>:<level> ...]
      the highest level of each scope over its jobs, sorted, on one line
      that every such workflow has, a job that states none holding the
      workflow's;
  class <name>   the artifact classes of slsa/policy.json;
  task <name>    each task a tracked file in mise/tasks/ is;
  include <name> each tracked file in mise/include/, which a repository's
      `mise.toml` names (#3459);
  tool <name>    each tool those files pin, the name alone;
  config <name>  each tracked file directly in mise/.

What the document calls a minor has no line: a hook, a tool's version,
an optional input's default.

  belt surface-record fix: writes the derivation to the record.
  belt surface-record lint: red where the tracked record is not the
  derivation, naming each line missing and each left over. A record git
  does not track holds no line.

Both run in the canon alone and skip elsewhere, by name (#738). A
source that cannot be read ends either half red, by its file, and so
does a called workflow with a job whose permissions neither the job nor
the workflow states: no line can be derived of it.

Usage:
  belt surface-record {fix,lint}

Exit 0 on a skip, a write or no difference, 1 on a finding, 2 on a
usage error. Stdlib only, and yq through belt/workflow_yaml.py.
"""

import argparse
import difflib
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    decoded,
    findings,
    identity,
    mise_config,
    selections,
    stele_findings,
    tracked,
    workflow_yaml,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Callable

RECORD = "surface.snapshot.txt"
TASKS = "mise/tasks/"
# How a line that differs is said, by the sign difflib gives it.
SAID = {"+": "missing", "-": "left over"}


def child(parent: dict[str, object], key: str) -> dict[str, object]:
    """Read a key's mapping, as GitHub reads a key with nothing under it.

    Returns:
        The mapping; empty where the key is absent or holds nothing.

    """
    value = parent.get(key)
    return {} if value is None else decoded.as_object(value, key)


def needed(document: dict[str, object]) -> list[str]:
    """Read the grants a workflow's caller must give it.

    A job that states no permissions holds the workflow's. The levels
    sort as they grant: none, read, write.

    Returns:
        `<scope>:<level>`, the highest level of each scope over the
        workflow's jobs, sorted; a scope no job is granted is none.

    Raises:
        UndecodableError: a job states none and neither does the
            workflow, so the file does not say what the job holds.

    """
    highest: dict[str, str] = {}
    for name, job in workflow_yaml.jobs(document).items():
        held = workflow_yaml.grants(job)
        if held is None:
            held = workflow_yaml.grants(document)
        if held is None:
            raise decoded.UndecodableError(
                f"jobs.{name} states no permissions, and neither does the workflow"
            )
        for scope, level in held.items():
            highest[scope] = max(level, highest.get(scope, level))
    return [
        f"{scope}:{highest[scope]}"
        for scope in sorted(highest)
        if highest[scope] != "none"
    ]


def workflow_lines(path: str) -> list[str]:
    """Derive the lines of one workflow's call contract.

    Returns:
        Its lines; none for a workflow nothing calls.

    """
    document = workflow_yaml.document(path)
    events = workflow_yaml.events(document)
    if "workflow_call" not in events:
        return []
    call = child(events, "workflow_call")
    inputs, secrets = child(call, "inputs"), child(call, "secrets")
    required = [
        name
        for declared in (inputs, secrets)
        for name in declared
        if child(declared, name).get("required") is True
    ]
    workflow = f"workflow {Path(path).name}"
    return [
        *(f"{workflow} input {name}" for name in inputs),
        *(f"{workflow} secret {name}" for name in secrets),
        " ".join([workflow, "requires", *sorted(required)]),
        " ".join([workflow, "permissions", *needed(document)]),
    ]


def policy_lines(path: str) -> list[str]:
    """Derive a line for each artifact class the policy names.

    Returns:
        The lines.

    """
    policy = decoded.as_object(decoded.json_file(Path(path)), "the document")
    evidence = decoded.as_object(policy.get("evidence"), "evidence")
    classes = decoded.as_object(evidence.get("classes"), "evidence.classes")
    return [f"class {name}" for name in classes]


def include_lines(path: str) -> list[str]:
    """Derive the lines of one file a repository includes.

    Returns:
        Its own, and one for each tool it pins.

    """
    tools = mise_config.read(Path(path)).tools
    return [f"include {Path(path).name}", *(f"tool {name}" for name in tools)]


def read(lines: Callable[[str], list[str]], path: str) -> list[str]:
    """Derive one source's lines, a refusal carrying the source.

    Returns:
        What `lines` derives of the file.

    Raises:
        UndecodableError: the file is not of the shape `lines` reads;
            the subject is the file.

    """
    try:
        return lines(path)
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=path) from None


def derived() -> str:
    """Derive the record from the tree the command stands in.

    Returns:
        Its text, one line for each promise, sorted.

    """
    lines = [
        *read(policy_lines, stele_findings.POLICY),
        *(f"task {mise_config.task_name(path)}" for path in tracked.tracked(TASKS)),
        *(f"config {Path(path).name}" for path in tracked.tracked(":(glob)mise/*")),
    ]
    for path in tracked.tracked(":(glob)mise/include/*.toml"):
        lines += read(include_lines, path)
    for workflow in selections.selected("workflows"):
        lines += read(workflow_lines, workflow)
    return "".join(f"{line}\n" for line in sorted(lines))


def fix() -> int:
    """Write the derivation to the record.

    Returns:
        0: the record is written.

    """
    Path(RECORD).write_text(derived())
    print(f"fix:surface-record: {RECORD} written")
    return 0


def lint() -> int:
    """Compare the tracked record with the derivation.

    Returns:
        0 when the record is the derivation.

    Raises:
        findings.RefusedError: it is not, each line that differs named.

    """
    held = decoded.text_file(Path(RECORD)) if tracked.has(RECORD) else ""
    want = derived()
    if held != want:
        differ = difflib.ndiff(held.split("\n"), want.split("\n"))
        raise findings.RefusedError(
            "is not what the tree defines: run `mise run fix:surface-record`"
            " and commit the file",
            [f"{SAID[each[0]]}: {each[2:]}" for each in differ if each[0] in SAID],
            subject=RECORD,
        )
    print(f"lint:surface-record: {want.count('\n')} line(s), each one derived")
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    half: str


def main(argv: list[str]) -> int:
    """Write the canon's compatibility record, or check it.

    Returns:
        The half's status; 0 when it does not apply, after its skip
        line; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt surface-record",
        description="Write the canon's compatibility record, or check it",
    )
    parser.add_argument("half", choices=("fix", "lint"), metavar="{fix,lint}")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    if not identity.is_canon():
        return skipped(f"no tracked {identity.DECLARATION}, not the canon")
    return fix() if args.half == "fix" else lint()
