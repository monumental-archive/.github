"""The files a repository takes from the canon, written and held (#3344, #3442).

A file GitHub, an editor or a git hook reads has to be in the
repository, and the canon masters it. This writes each one from its
master and the repository's own values, and holds the two equal: `fix`
is fix:canon-files, `lint` is lint:canon-files. Nobody edits the canon's
part of a file in a repository.

The values are one tracked file, `.github/canon.toml`: the default
branch's name; the file of its contributor agreement, where it takes
contributions under one (#3906), which lint:agreement reads and no master
does; and a table for each workflow the repository runs, named for its
master and holding the inputs the workflow passes. One that does
not decode, names a workflow with no master, gives a workflow an input
the shared workflow it calls does not declare, or lacks one that it
requires, is refused by name. The shared workflow is the canon's, read
from the package's own tree, which is the pin's: the gate's arbitre is
offline, and reads no workflow of another repository's.

A WORKFLOW is its master in `workflow-templates/`, its first comment
saying it is generated: `$default-branch` replaced; the calling job's
`with:` the table's inputs, as belt/workflow_yaml.py writes them, or
none; and every canon pin the tree's own, which is the text after the
`@` of its gate stub's `uses:` line, version comment and all, the line
the org hooks read (#1686). A tree with no gate stub has no pin, and the
master's stands.

THE OTHER FILES are RENDERED's, each from its master in `scaffold/`. The
canon's part is the master's, and what each keeps of the file the
repository holds is its function's to say. Any other file of `scaffold/`
is the repository's own once copied, never written or read here.

THE SECURITY STATEMENT, `SECURITY-INSIGHTS.yml`, is a repository's whose
`REUSE.toml` declares a licence (#3341). Its master, in `scaffold/` too,
holds two placeholders, the repository's name and its licence, and a
`repository.release` that only a repository with a table for
`release.yml` keeps.

THE MISE CONFIGS that include the belt (#3860) are `mise.toml`, and a
`mise.<env>.toml` where the repository tracks one that has a master. The
canon's part of each is what its master has above MARKER, root keys alone,
so that nothing the repository writes below falls into a table of the
canon's. What the master has below MARKER is guidance for a new
repository, written only where the file is empty or not there.

THE PIN of the belt's includes, commit and version, is the gate stub's too:
the one the tree holds, or the one this writes there. With neither, the
master's stands.

THE RENOVATE CONFIG, `renovate.json`, is the repository's file (#3884). The
canon holds one thing in it, that it extends the canon's preset, at whatever
version it names, and writes the master where there is no file.

CLAUDE CODE'S SETTINGS, ATTRIBUTION, take away the line it adds below a pull
request's body (#4022): the body is the squash commit's, and its last line is
the author's. What one person sets is in files of their own beside it.

THE SETTINGS, SETTINGS, are what the canon decides of a repository's mise
config, a file of mise's own beside the repository's `mise.toml` (#3598).
mise gives every other config of the tree rank over it and says nothing, so
`lint` is red on one that sets a setting the master sets. A setting the
master does not set is the repository's own.

`lint` is red, file by file, on one that is not its rendering, one that
is not tracked, and a workflow that is a master's with no table for it:
one of a master's name, or one of any name with a job that calls a
shared workflow a master calls. Any other is the repository's own.

THE CANON'S OWN TREE takes CANONS as a repository does, and no other of
these files. There `lint` holds the masters too (#3579): one that passes an
input or a secret the shared workflow beside it does not declare, or lacks
one that it requires, is a finding each, and so is an input of a step that
uses a canon action. A job that says `secrets: inherit` passes every secret.
What a master uses of another repository's is audit:actions' to hold.

Usage:
  belt canon-files {fix,lint}      (in the repository, from its root)

A file whose rendering cannot be derived from what the repository holds
is that file's own outcome (#2496): `fix` writes the others, says why
and leaves it, and `lint` is red on it beside every other. Its entry
raises `project_licence.UnderivedError`, and `outcome` keeps it.

`fix` exits 0, having named each file it wrote and each it left; `lint` 0
with a line for what it held, 1 with a finding for each file. Either ends 1
where the values, or a file it reads, cannot be read, 2 on a usage error.
Stdlib plus git and yq.
"""

from __future__ import annotations

import argparse
import difflib
import re
import textwrap
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Literal, NamedTuple

from belt import (
    citation,
    decoded,
    findings,
    identity,
    mise_config,
    project_licence,
    selections,
    tracked,
    workflow_command,
    workflow_yaml,
)
from belt.project_licence import UnderivedError
from belt.publish_stub import inner
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping

EXIT_RED = 1
VALUES = ".github/canon.toml"
WORKFLOWS = ".github/workflows/"
TEMPLATES = ROOT / "workflow-templates"
SCAFFOLD = ROOT / "scaffold"
STATEMENT = "SECURITY-INSIGHTS.yml"
# The fragment of mise's config that holds the settings the canon decides.
SETTINGS = ".config/mise/conf.d/canon.toml"
# Claude Code's settings for everyone who runs it in the repository.
ATTRIBUTION = ".claude/settings.json"
# The security statement's `repository.release`, to the next key.
RELEASE = re.compile(r"^  release:\n(?:    .*\n)+", re.MULTILINE)
FIX = "mise run fix:canon-files"

# GitHub reads a workflow's number as a double (actions/runner's NumberToken),
# which holds every whole number up to this one and not every one past it.
EXACT = 2**53 - 1

# A master's calling job: its `uses:` line, the shared workflow it names,
# and the `with:` block under it. A master is the canon's own text, two
# spaces to a level, so only a job's `uses:` is four in.
CALL = re.compile(
    r"^(    uses: (\S+)@.*\n)(?:    with:\n(?:      .*\n)+)?", re.MULTILINE
)
# A canon version, as lefthook.yml's remote and renovate.json's preset name it.
VERSIONED = r"v[\w.+-]+"
VERSION = re.compile(rf"ref: {VERSIONED}")
# The line the canon's part of a file ends at, where the rest is the
# repository's.
MARKER = (
    "# The canon writes what is above this line; what is below is this repository's."
)
# A gate stub's pin: the commit, and the version its comment opens with.
PINNED = re.compile(r"(\S+) +# *(v\S+)")
# How a master of a mise config ends a line that includes the belt.
UNPINNED = '?ref=<sha>", # vX.Y.Z'
# CLAUDE.md's section, to the next heading of its level or above.
SECTION = re.compile(r"^## Code standard$(?:\n(?!##? ).*)*\n?", re.MULTILINE)


@dataclass(frozen=True)
class Values:
    """What the repository tells the canon."""

    branch: str
    # The contributor agreement's file; None where the sign-off is all it asks.
    agreement: Path | None
    # A master's file name to the inputs its workflow passes.
    workflows: dict[str, dict[str, object]]


def masters() -> dict[str, str]:
    """Read the workflow masters.

    Returns:
        Each one's text by its file name, in name order.

    """
    return {path.name: path.read_text() for path in sorted(TEMPLATES.glob("*.yml"))}


def values() -> Values:
    """Read the repository's values.

    Returns:
        The branch and the tables.

    Raises:
        findings.RefusedError: the file is not in the repository; the
            subject is the file.
        decoded.UndecodableError: it does not decode, or holds what is no
            value; the subject is the file.

    """
    path = Path(VALUES)
    if not (tracked.has(VALUES) and path.is_file()):
        raise findings.RefusedError(
            "not tracked: the canon's files are written from it",
            [f"copy scaffold/{VALUES} from {identity.repository()} and git add it"],
            subject=VALUES,
        )
    try:
        return _values(decoded.toml_file(path))
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=VALUES) from None


def agreement(document: bytes) -> Path | None:
    """Read the one value lint:agreement asks for, from any commit's values file.

    The rest is left unread: an older commit's tables are held to the
    masters of its own pin, and not to these.

    Returns:
        The contributor agreement's file; None where it names none.

    Raises:
        decoded.UndecodableError: it does not decode, or the value is no
            path; the subject is the file.

    """
    try:
        return _agreement(decoded.load_toml(document))
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=VALUES) from None


def _agreement(table: dict[str, object]) -> Path | None:
    """Narrow the contributor agreement's key.

    Returns:
        The path it names; None where there is no such key.

    """
    if "agreement" not in table:
        return None
    return decoded.as_path(table["agreement"], "agreement")


def _values(table: dict[str, object]) -> Values:
    """Narrow the values file's table.

    Returns:
        The values it holds.

    Raises:
        decoded.UndecodableError: a key that is not one of its three, or a
            value that is none of its key's.

    """
    for key in table:
        if key not in {"default-branch", "agreement", "workflows"}:
            raise decoded.UndecodableError(
                f"{key} is no key of it: it holds default-branch, agreement and"
                " workflows"
            )
    known = masters()
    tables = decoded.as_object(table.get("workflows"), "workflows")
    return Values(
        branch=decoded.as_str(table.get("default-branch"), "default-branch"),
        agreement=_agreement(table),
        workflows={name: _inputs(name, tables[name], known) for name in tables},
    )


def _inputs(name: str, table: object, known: dict[str, str]) -> dict[str, object]:
    """Narrow one workflow's table to its inputs.

    Returns:
        Each input's value by its name.

    Raises:
        decoded.UndecodableError: the workflow has no master, a key is no
            input it takes, a value is none GitHub passes, or an input it
            requires is not there.

    """
    where = f'workflows."{name}"'
    if name not in known:
        raise decoded.UndecodableError(
            f"{where} names no workflow of the canon's: {', '.join(known)}"
        )
    inputs = decoded.as_object(table, where)
    call = CALL.search(known[name])
    takes = {} if call is None else declared(str(call[2]), "inputs")
    for key, value in inputs.items():
        if key not in takes:
            raise decoded.UndecodableError(
                f"{where}.{key} is no input of the workflow, which takes"
                f" {', '.join(takes) or 'none'}"
            )
        if not isinstance(value, str | int):
            raise decoded.UndecodableError(
                f"{where}.{key} is not a string, a whole number or a boolean"
            )
        if isinstance(value, int) and abs(value) > EXACT:
            raise decoded.UndecodableError(
                f"{where}.{key} is past {EXACT}, the last whole number GitHub"
                " passes exactly; write it as a string"
            )
    for key, required in takes.items():
        if required and key not in inputs:
            raise decoded.UndecodableError(
                f"{where} lacks {key}, which the workflow requires"
            )
    return inputs


def declared(uses: str, kind: Literal["inputs", "secrets"]) -> dict[str, bool]:
    """Read the inputs, or the secrets, of a workflow or an action of the canon's.

    `uses` is what a master's job or step names, its pin left off. An
    action is a directory, and declares its inputs at the top of its file.

    Returns:
        Whether each is required, by its name; none where none is
        declared.

    """
    path = ROOT / uses.split("/", 2)[2]
    if path.is_dir():
        interface = workflow_yaml.document(path / "action.yml")
    else:
        interface = inner(inner(workflow_yaml.document(path), "on"), "workflow_call")
    takes = inner(interface, kind)
    return {name: inner(takes, name).get("required") is True for name in takes}


def held(path: str) -> str:
    """Read a file as the repository holds it on disk, tracked or not.

    Returns:
        Its text; empty where there is none.

    """
    try:
        return decoded.text_file(Path(path))
    except decoded.AbsentError:
        return ""


class Held(NamedTuple):
    """A file as the repository holds it."""

    path: str
    text: str  # empty where there is none


def whole(master: str, _held: Held) -> str:
    """Render a file that is its master.

    Returns:
        The master.

    """
    return master


def versioned(master: str, held: Held) -> str:
    """Render lefthook.yml, its master at the canon version it names.

    Renovate moves that version a release after the gate stub's pin, so
    the file's own is kept.

    Returns:
        The master, naming the version the held file names, or its own
        where that names none.

    """
    found = VERSION.search(held.text)
    return master if found is None else VERSION.sub(found[0], master)


def marked(master: str, held: Held) -> str:
    """Render a file that is the canon's down to MARKER, then the repository's.

    Returns:
        What the master has above the marker, or all of it where it has
        none; the marker; and what the held file has below its own, or the
        master's where there is no file.

    Raises:
        UnderivedError: the held file has no marker, so nothing says
            which of its lines are the repository's.

    """
    # The marker may be the file's last line, with no line break after it.
    _, marker, own = f"{held.text}\n".partition(f"{MARKER}\n")
    if held.text and not marker:
        raise UnderivedError(
            "has no line that says where the repository's own part starts",
            ["put this one above it, or at the end where it has none:", MARKER],
            subject=held.path,
        )
    canons, _, guidance = master.partition(f"\n{MARKER}\n")
    kept = own.removesuffix("\n") if held.text else guidance
    return f"{canons}\n{MARKER}\n{kept}"


def sectioned(master: str, held: Held) -> str:
    """Render CLAUDE.md, whose one section is the canon's.

    Returns:
        The held file with that section the master's, at its end where
        it had none; the master where there is no file.

    """
    text = held.text
    if not text:
        return master
    # The master is a title and the section.
    _, _, section = master.partition("\n\n")
    found = SECTION.search(text)
    if found is None:
        return f"{text}\n{section}"
    rest = text[found.end() :]
    return text[: found.start()] + section + ("\n" + rest if rest else "")


def extending(master: str, held: Held) -> str:
    """Render renovate.json, the repository's own where it extends the preset.

    Renovate moves the preset's version a release after the gate stub's
    pin, so whichever the file names is kept, as every other key is.

    Returns:
        The held file as it is; the master where there is no file.

    Raises:
        decoded.UndecodableError: the held file does not decode, or its
            `extends` is no list; the subject is the file.
        UnderivedError: it does not extend the canon's preset.

    """
    if not held.text:
        return master
    try:
        config = decoded.as_object(
            decoded.load_json(held.text.encode()), "the document"
        )
        extends = decoded.as_array(config.get("extends", []), "extends")
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=held.path) from None
    preset = re.compile(rf"github>{re.escape(identity.repository())}#{VERSIONED}")
    if any(isinstance(each, str) and preset.fullmatch(each) for each in extends):
        return held.text
    raise UnderivedError(
        "does not extend the canon's preset",
        [
            "add this to its `extends`:",
            *(f'"{found[0]}"' for found in preset.finditer(master)),
        ],
        subject=held.path,
    )


# Each file that is not a workflow, and how it is rendered from its master
# and what the repository holds. An environment's mise config is one more
# where the repository tracks it (`environments`).
RENDERED: dict[str, Callable[[str, Held], str]] = {
    ATTRIBUTION: whole,
    SETTINGS: whole,
    ".editorconfig": marked,
    ".github/CODEOWNERS": whole,
    ".miserc.toml": whole,
    "CLAUDE.md": sectioned,
    "lefthook.yml": versioned,
    "mise.linux.toml": whole,
    "mise.toml": marked,
    "renovate.json": extending,
}
# Those the canon's own tree takes too: what the canon decides of a tree's
# mise config (#3598) and of Claude Code (#4022), since each runs the canon as
# it runs any repository. The canon's other files of these names are its own.
CANONS = (ATTRIBUTION, SETTINGS, ".miserc.toml", "mise.linux.toml")


def named(workflow: str, canon: str) -> str | None:
    """Read the canon pin of a workflow that is a gate stub.

    Returns:
        What follows the `@`: the sha and its version comment; None for any
        other workflow.

    """
    found = re.search(
        rf"^ *uses: {re.escape(canon)}/\.github/workflows/ci\.ya?ml@(.+)$",
        workflow,
        re.MULTILINE,
    )
    return None if found is None else found[1]


def pin(workflows: Iterable[str], canon: str) -> str | None:
    """Read the pin of the first gate stub among some workflows' texts.

    Returns:
        Its pin; None where none of them is one.

    """
    return next(filter(None, (named(text, canon) for text in workflows)), None)


def at(master: str, pinned: str | None) -> str:
    """Write the tree's pin where a master includes the belt.

    Returns:
        The master, each include at the pin's commit and version; as it is
        where there is no pin, or one with no version, which
        lint:canon-pins refuses on the gate stub.

    """
    found = None if pinned is None else PINNED.match(pinned)
    if found is None:
        return master
    return master.replace(UNPINNED, f'?ref={found[1]}", # {found[2]}')


def environments() -> list[str]:
    """List the environments' mise configs that the canon writes here.

    Returns:
        Each the repository tracks and the canon has a master for.

    """
    return [
        path
        for path in mise_config.tree_configs()
        if path not in RENDERED and (SCAFFOLD / path).is_file()
    ]


def stub(name: str, master: str, values: Values, canon: str, pinned: str | None) -> str:
    """Render one workflow from its master and the repository's table.

    Returns:
        The workflow's text.

    """
    # The master's own holes first: an input is the repository's text, and
    # what it holds is no hole.
    text = master.replace("$default-branch", values.branch)
    if pinned is not None:
        for uses in re.finditer(rf"uses: {re.escape(canon)}/\S+@(.+)", text):
            text = text.replace(f"@{uses[1]}", f"@{pinned}")
    call = CALL.search(text)
    if call is not None:
        inputs = values.workflows[name]
        block = workflow_yaml.block({"with": inputs}) if inputs else ""
        text = text[: call.end(1)] + textwrap.indent(block, "    ") + text[call.end() :]
    body = text.removeprefix("---\n")
    return (
        "---\n# Generated by `mise run fix` from the canon's"
        f" workflow-templates/{name}; edit {VALUES} instead.\n#\n{body}"
    )


def outcome(render: Callable[[], str]) -> str | UnderivedError:
    """Render one file, a refusal to derive it kept as that file's own.

    Returns:
        The file's text, or why there is none.

    """
    try:
        return render()
    except UnderivedError as err:
        return err


def statement(values: Values) -> str:
    """Render the security statement, where the repository has one.

    Returns:
        The master, naming the repository and its licence, without
        `repository.release` where the repository releases nothing; ""
        where no tracked REUSE.toml declares a licence.

    Raises:
        UnderivedError: REUSE.toml leaves the licence or the name
            undecided, in its reader's words.

    """
    if not tracked.has("REUSE.toml"):
        return ""
    config = project_licence.reuse()
    try:
        licence = project_licence.licence(config)
        if licence in {"", citation.PLACEHOLDER}:
            return ""
        name = citation.name(config)
    except UnderivedError as err:
        raise UnderivedError(
            f"cannot be rendered: {err}", err.detail, subject=STATEMENT
        ) from err
    text = (
        (SCAFFOLD / STATEMENT)
        .read_text()
        .replace("<repo>", name)
        .replace(citation.PLACEHOLDER, licence)
    )
    return text if "release.yml" in values.workflows else RELEASE.sub("", text)


def rendered(
    renders: Mapping[str, Callable[[str, Held], str]], pinned: str | None
) -> dict[str, str | UnderivedError]:
    """Render files that are not a workflow, each by its function.

    Returns:
        Each file's outcome by its path.

    """
    return {
        path: outcome(
            partial(
                render,
                at((SCAFFOLD / path).read_text(), pinned),
                Held(path, held(path)),
            )
        )
        for path, render in renders.items()
    }


def renderings(values: Values) -> dict[str, str | UnderivedError]:
    """Render every file the canon writes in this repository.

    Returns:
        Each file's outcome by its path.

    """
    canon = identity.repository()
    pinned = pin(map(held, selections.files("workflows")), canon)
    known = masters()
    stubs = {
        f"{WORKFLOWS}{name}": stub(name, known[name], values, canon, pinned)
        for name in values.workflows
    }
    stated = outcome(partial(statement, values))
    others = {**RENDERED, **dict.fromkeys(environments(), marked)}
    return {
        # In a tree with no gate stub yet, the pin of the one written here.
        **rendered(others, pinned or pin(stubs.values(), canon)),
        **({STATEMENT: stated} if stated else {}),
        **stubs,
    }


def wanted() -> dict[str, str | UnderivedError]:
    """Render every file the canon writes in this tree.

    Returns:
        Each file's outcome by its path: in the canon's own tree, CANONS
        alone.

    """
    if identity.is_canon():
        canons = {path: RENDERED[path] for path in CANONS}
        return rendered(canons, None)
    return renderings(values())


def master_of(path: str, known: dict[str, str]) -> str | None:
    """Name the master a workflow of the repository's is a copy of.

    Returns:
        The master of its name; else the one that calls a shared workflow
        one of its jobs calls; None for a workflow that is the
        repository's own.

    Raises:
        decoded.UndecodableError: it cannot be read as a workflow; the
            subject is the file.

    """
    name = PurePath(path).name
    if name in known:
        return name
    calls = {found[2]: name for name in known if (found := CALL.search(known[name]))}
    try:
        jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=path) from None
    for job in jobs.values():
        called, _, _ = str(job.get("uses")).partition("@")
        if called in calls:
            return calls[called]
    return None


def fix() -> int:
    """Write every file that is not its rendering.

    Returns:
        0, each file it wrote named, and each it left with why.

    """
    derived = 0
    for path, text in wanted().items():
        if isinstance(text, UnderivedError):
            workflow_command.say_lines(text.said())
            continue
        derived += 1
        if held(path) != text:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text)
            workflow_command.say(f"fix:canon-files: wrote {path}")
    workflow_command.say(
        f"fix:canon-files: {derived} file(s) are the canon's rendering"
    )
    return 0


def drifted(files: dict[str, str | UnderivedError]) -> None:
    """Write a finding for each file that is not its rendering."""
    index = tracked.tracked()
    for path, text in files.items():
        if isinstance(text, UnderivedError):
            text.write()
        elif path not in index:
            findings.finding(path, "not tracked", [f"run {FIX}, then git add it"])
        elif not Path(path).exists():
            findings.finding(path, f"tracked, and gone from disk: run {FIX}")
        elif (now := held(path)) != text:
            changes = difflib.unified_diff(
                decoded.lines(now),
                decoded.lines(text),
                "held",
                "rendered",
                lineterm="",
                n=0,
            )
            findings.finding(
                path, f"is not the canon's rendering of it: run {FIX}", changes
            )


def keys(table: dict[str, object]) -> Iterator[str]:
    """Name the settings a `[settings]` table sets.

    Yields:
        Each one's dotted key, as `cargo.binstall`.

    """
    for key, value in table.items():
        if decoded.is_object(value):
            yield from (f"{key}.{inside}" for inside in keys(value))
        else:
            yield key


def settings(path: str) -> set[str]:
    """Read which settings a mise config sets.

    Returns:
        Each one's dotted key; none for a file gone from disk.

    Raises:
        decoded.UndecodableError: it does not decode, or its `settings` is
            no table; the subject is the file.

    """
    try:
        config = decoded.load_toml(held(path).encode())
        return {*keys(decoded.as_object(config.get("settings", {}), "settings"))}
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=path) from None


def overriding() -> None:
    """Write a finding for each mise config that sets what the canon decides.

    The configs are every other one mise reads at the root, tracked.
    """
    decided = settings(str(SCAFFOLD / SETTINGS))
    for path in tracked.tracked(*mise_config.MISE_TOML, f":!{SETTINGS}"):
        both = decided & settings(path)
        if both:
            findings.finding(
                path,
                f"[settings] sets {', '.join(sorted(both))}, which the canon decides",
                [
                    f"mise takes this file's value over that of {SETTINGS}:",
                    f"run {FIX}, then delete it here",
                ],
            )


def untabled(files: dict[str, str | UnderivedError]) -> None:
    """Write a finding for each copy of a master's that no table writes."""
    known = masters()
    for path in selections.files("workflows"):
        if path in files:
            continue
        name = master_of(path, known)
        if name is None:
            continue
        if f"{WORKFLOWS}{name}" in files:
            findings.finding(path, f"is a second copy of the canon's {name}: delete it")
        else:
            findings.finding(
                path,
                f"is the canon's {name}, and {VALUES} has no table for it",
                [
                    f'add [workflows."{name}"], holding the inputs it passes,',
                    f"and run {FIX}",
                ],
            )


def lint() -> int:
    """Hold every file to its rendering, and every copy to a table.

    The canon's own tree has no table, and holds the masters.

    Returns:
        0 when all hold; EXIT_RED with a finding for each that does not.

    """
    files = wanted()
    before = findings.written()
    drifted(files)
    overriding()
    said = [f"{len(files)} file(s) are the canon's rendering"]
    if identity.is_canon():
        misfitting()
        said.append(f"{len(masters())} master(s) pass what they use takes")
    else:
        untabled(files)
    if findings.written() > before:
        return EXIT_RED
    for line in said:
        workflow_command.say(f"lint:canon-files: {line}")
    return 0


def mismatched(call: dict[str, object]) -> Iterator[str]:
    """Compare what a master's job or step passes with what it uses takes.

    Yields:
        What is wrong with each input and each secret, in words.

    """
    uses, _, _ = str(call["uses"]).partition("@")
    if call.get("secrets") != "inherit":
        yield from _mismatched(uses, "secrets", inner(call, "secrets"))
    yield from _mismatched(uses, "inputs", inner(call, "with"))


def _mismatched(
    uses: str, kind: Literal["inputs", "secrets"], passed: dict[str, object]
) -> Iterator[str]:
    """Compare the inputs, or the secrets, a call passes with those declared.

    Yields:
        What is wrong with each, in words.

    """
    takes = declared(uses, kind)
    one = kind.removesuffix("s")
    for name in passed:
        if name not in takes:
            yield f"passes the {one} {name}, which {uses} does not declare"
    for name, required in takes.items():
        if required and name not in passed:
            yield f"lacks the {one} {name}, which {uses} requires"


def misfitting() -> None:
    """Write a finding for each input or secret a master and its callee differ on.

    A master is held to the canon's workflows and actions it uses (#3579).
    """
    canon = f"{identity.repository()}/"
    for name in masters():
        path = TEMPLATES / name
        for job in workflow_yaml.jobs(workflow_yaml.document(path)).values():
            for call in (job, *workflow_yaml.steps(job)):
                if str(call.get("uses")).startswith(canon):
                    for wrong in mismatched(call):
                        findings.finding(f"{TEMPLATES.name}/{name}", wrong)


class Args(argparse.Namespace):
    """The command's argument, typed as parsed."""

    half: str


def main(argv: list[str]) -> int:
    """Write the canon's files in this repository, or hold them.

    Returns:
        The half's status; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt canon-files",
        description="Write the files the canon masters, or hold them to it",
    )
    parser.add_argument("half", choices=("fix", "lint"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    return lint() if args.half == "lint" else fix()
