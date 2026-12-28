"""Each release job installs every tool it calls, and names the list (#1333).

The release, publish and continuous paths run uncached on purpose (cache
poisoning), so a job that installs the caller's whole mise config pays for
every tool in it, every release: edtf's v1.3.5 publish spent 4,484 runner
seconds installing, most of it compiling tools no job called. So every
uncached `jdx/mise-action` step on those paths installs a named list
(`install_args`): the belt's tools by the belt's own keys, the caller's
build inputs by `belt/release/caller_pins.py`, which reads their versions from
the caller's config.

The cost of a list is that a tool a job starts calling is missing on the
runner, and the release fails "command not found" at its most expensive
moment. These rows move that failure into the canon's gate: for every job
in scope, each tool its `run:` steps call — directly, through the canon
scripts and belt tasks they run, and through the tools stele execs — must
be on the job's list. This generalises the tag job's own rows (#1322),
which it replaces.

A call is a tool's command name as a whole word on a line that is not a
comment. Where a job carries no belt (`MISE_GLOBAL_CONFIG_FILE` unset, the
binary build legs), a belt tool's name is the runner's copy and is not
counted; a caller build input always is.

The gate's own jobs are held the same way where they run one thing
(#1408): the `pgrx` legs run one major's suite, and installed the
caller's whole config to do it. They are cached, so the uncached scope
above never reached them; GATE_LISTS names them, and GATE_WHOLE the job
that keeps everything. The coverage upload installs nothing at all
(#1528): it uploads the reports the gate's coverage:check wrote, and
GATE_NONE holds it to measuring nothing.

The image smoke hook is the caller's code, so no list can be held to its
calls. Its one promise, the caller's pinned Rust, is the install step of
`.github/actions/image-smoke` (#2970): both jobs that run the hook run it
through that action, and the action's step is held as a job's is.
"""

import copy
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, typed_std, workflow_yaml
from belt.python_runs import python_code
from belt.release import caller_pins
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.support import shared as support

# The credentials a step's GH_TOKEN names: the job's own, and the one the
# token step mints.
JOBS_OWN = "${{ github.token }}"
MINTED = "${{ steps.token.outputs.token }}"

# Lower bounds that keep a law from passing vacuously: the tree's helper
# starts, its population reads on the job token, and its claims.
MANY_STARTS = 40
JOB_TOKEN_READS = 4
CLAIMS_FOUND = 10

# A job and a step, as workflow_yaml reads them.
Job = dict[str, object]
Step = dict[str, object]

CANON = repo_support.CANON
WORKFLOWS = CANON / ".github" / "workflows"


# Item 4 of #1333: the scheduled audits and the level checks keep their
# installs. Everything else uncached is on the release, publish or
# continuous path and is held here.
OUT_OF_SCOPE = {
    "badges.yml",
    "org-settings.yml",
    "pins-and-belt.yml",
    "slsa.yml",
    "repo-deep-tests.yml",
    "repo-dependencies.yml",
    "repo-own-audits.yml",
    "repo-public-api.yml",
    "repo-records.yml",
    "repo-mutants.yml",
    "self-records.yml",
    "level.yml",
    "level-assert.yml",
}

# The jobs #1333 names, as the tree holds them. A new uncached mise-action
# job anywhere else fails the coverage row until it is listed here and
# installs a list of its own.
IN_SCOPE = [
    ("assemble-oci-index.yml", "manifest"),
    # Not on the release path: the scheduled base approvals, which judge
    # each pinned base with `stele verify base` (#1377). It installs
    # stele and the jq its predicate step calls, and this row holds the
    # list to its calls.
    ("base-attest.yml", "attest"),
    ("attach-release.yml", "attach"),
    ("build-go-binary.yml", "build"),
    # The collect jobs call `stele derive subjects` (#1364): stele alone,
    # and jq beside it where the images job still writes `images`.
    ("build-go-binary.yml", "collect"),
    # The base check ahead of the build legs (#1377): stele alone.
    ("build-oci-image.yml", "bases"),
    ("build-oci-image.yml", "build"),
    # The build legs install cargo-auditable and mount it into the
    # container (#2710), and rust for the notices (#3448); the
    # container's own rust and cargo-pgrx are read for it by
    # `caller-pins env`, a span `code()` leaves out.
    ("build-pgrx-extension.yml", "build"),
    ("build-pgrx-extension.yml", "collect"),
    ("build-pgrx-images.yml", "collect"),
    ("build-pgrx-images.yml", "image"),
    ("build-rust-binary.yml", "build"),
    ("build-rust-binary.yml", "collect"),
    ("build-rust-crate.yml", "build"),
    ("build-wasm-npm.yml", "build"),
    # The gate's release triage (#2727): the `sbom` job's two triage
    # tasks, on a release commit in the merge queue, installed as that
    # job installs them.
    ("ci.yml", "release-triage"),
    ("continuous.yml", "commit-point"),
    ("continuous.yml", "facts"),
    ("continuous.yml", "sbom"),
    ("publish-rust-crate.yml", "publish"),
    ("publish-wasm-npm.yml", "publish"),
    ("publish.yml", "commit-point"),
    ("publish.yml", "facts"),
    # The class derivation, `stele derive classes` (#1378).
    ("publish.yml", "guard"),
    # The pre-release comparison, `stele verify repro` (#1376).
    ("publish.yml", "repro-gate"),
    ("publish.yml", "sbom"),
    # Not on the release path: the signer-identity watch, scheduled and
    # in sequential legs while a backlog lasts (#1339). It installs stele
    # alone, and this row holds the list to its calls.
    ("rekor-monitor.yml", "watch"),
    ("release.yml", "release-pr"),
    ("release.yml", "tag"),
    ("repro-check.yml", "compare"),
    ("security-release.yml", "assess"),
    ("verify-release.yml", "verify"),
    ("vex-attest.yml", "plan"),
]

# The one job in scope that installs the whole config, and why (ruled on
# #1333): the Release PR re-derives the coverage floor, which runs the
# CALLER's test suite on the runner (`cargo llvm-cov --workspace`, a pgrx
# crate's Postgres majors). Those calls are the caller's code, so no list
# could be held to them here, and a wrong list would red a consumer's
# Release PR instead of this gate.
WHOLE_CONFIG = {
    ("release.yml", "release-pr"): "it runs the caller's own test suite",
}

# The gate's jobs, ci.yml's and the called test-platform.yml's (#3384), that
# install a named list (#1408), and those that install the whole config, with
# why. Every mise-action job in the two is one or the other.
GATE = ("ci.yml", "test-platform.yml")
GATE_LISTS = [("ci.yml", "pgrx"), ("ci.yml", "release-triage")]
GATE_WHOLE = {
    ("ci.yml", "coverage"): (
        "it runs coverage:check over a sharded test leg's data with the"
        " gate's tools, under the gate's tool cache (#2049)"
    ),
    ("ci.yml", "gate"): (
        "it runs every lint, so it needs the whole belt and every tool the"
        " caller's config pins"
    ),
    ("test-platform.yml", "build"): (
        "it builds the caller's own tests, whose build scripts call what they"
        " like, under the gate's tool cache (#3384)"
    ),
    ("test-platform.yml", "shards"): (
        "it runs the caller's own tests, which call what they like, under the"
        " gate's tool cache (#3384)"
    ),
    ("ci.yml", "go-mutants"): (
        "gomu runs the caller's own test suite, under the gate's tool cache (#3115)"
    ),
    ("ci.yml", "go-mutants-listing"): (
        "gomu lists what its runners would mutate, reading the caller's packages"
        " by the caller's own go, under the gate's tool cache (#3176)"
    ),
    ("ci.yml", "go-mutants-verdict"): (
        "gomu joins what its runners kept, and the caller's own go names the"
        " packages, under the gate's tool cache (#3237)"
    ),
    ("ci.yml", "python-mutants"): (
        "mutmut runs the caller's own test suite, under the gate's tool cache (#3115)"
    ),
    ("ci.yml", "typescript-mutants"): (
        "StrykerJS runs the caller's own test suite, under the gate's tool cache"
        " (#3115)"
    ),
    ("ci.yml", "typescript-mutants-listing"): (
        "StrykerJS, the caller's own, lists what its runners would mutate, under"
        " the gate's tool cache (#3115)"
    ),
    ("ci.yml", "rust-mutants-listing"): (
        "cargo-mutants lists what the runners would mutate with the caller's own"
        " cargo, from the gate's tool cache (#3175)"
    ),
    ("ci.yml", "rust-mutants"): (
        "cargo-mutants runs the caller's own test suite, so no list could be"
        " held to its calls (#2977)"
    ),
    ("ci.yml", "rust-mutants-build"): (
        "it builds the caller's own crates with every feature on, whose build"
        " scripts call what they like, under the gate's tool cache (#3370)"
    ),
}

# The gate's jobs that install no tool and run none (#1528), with why.
# The coverage upload re-measured every leg with a list of its own, five
# tools where the gate has the belt, and hung on main in a test the gate
# passes; it now uploads the gate's own reports.
GATE_NONE = {
    ("ci.yml", "coverage-upload"): (
        "it uploads the reports the gate's coverage:check wrote, and measures nothing"
    ),
}

# The caller's build inputs, by the commands that run them: the tool name
# is what `belt/release/caller_pins.py` is asked for.
CALLER_COMMANDS = {
    "cargo": "rust",
    "rustup": "rust",
    "rustc": "rust",
    "node": "node",
    "npm": "node",
    "npx": "node",
    "go": "go",
    "wasm-pack": "wasm-pack",
    "cargo-auditable": "cargo-auditable",
    "cargo-pgrx": "cargo-pgrx",
    "cargo-fuzz": "cargo-fuzz",
    "govulncheck": "govulncheck",
    "postgresql-binaries": "postgresql-binaries",
}

# Calls a tool's name never appears in, keyed by the belt module that
# makes them: the Postgres a pgrx task runs is located by
# belt/pgrx_postgres.py from `mise ls`, called in process (#2191), and
# handed to pgrx as a clone's pg_config (#1940), both by path. A job
# that follows the module needs the install.
MODULE_PROVISIONS = {
    "belt/pgrx_postgres.py": ["postgresql-binaries"],
}

# What stele execs, read from its source (internal/cargo, internal/osv,
# internal/cli/emit.go): a call that never appears in a workflow's text.
STELE_EXECS = {
    r"stele\s+derive\s+sbom": ["cargo"],
    r"stele\s+derive\s+vex(?:-subjects)?": ["osv-scanner"],
    r"stele\s+assert\s+blast-radius": ["osv-scanner"],
    r"stele\s+emit\s+chain": ["cosign"],
    # The source verdict signs through the same signer seam (stele#468).
    r"stele\s+emit\s+source-vsa": ["cosign"],
}

# A cargo subcommand runs the `cargo-<sub>` binary.
CARGO_SUB = re.compile(r"(?<![\w./-])cargo\s+([a-z][\w-]*)")

# Scripts that run before any tool is installed, so call nothing a list
# could carry (the reader prints tool names in its own prose).
PRE_INSTALL = {"caller_pins.py"}


def belt() -> dict[str, object]:
    """Read the belt's config.

    Returns:
        mise/config.toml, decoded.

    """
    return decoded.load_toml((CANON / "mise" / "config.toml").read_bytes())


def belt_table(name: str) -> dict[str, object]:
    """Read one table of the belt's config.

    Returns:
        mise/config.toml's `[name]`, or an empty table when there is none.

    """
    return decoded.as_object(belt().get(name, {}), f"[{name}]")


def belt_tools() -> dict[str, str]:
    """Map each belt tool's command name to its `[tools]` key.

    Returns:
        Command name to the key as mise/config.toml writes it.

    """
    return {caller_pins.tool_name(key): key for key in belt_table("tools")}


def scalar(value: object, where: str) -> str:
    """Spell a decoded scalar as the YAML text a law compares.

    Returns:
        The string; a bool as YAML writes it; "" where it is absent.

    Raises:
        UndecodableError: the value is a mapping or a list.

    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    raise decoded.UndecodableError(f"{where} is not a scalar")


def field(mapping: dict[str, object], key: str) -> str:
    """Read one scalar of a job or a step.

    Returns:
        Its text, "" where it is absent.

    """
    return scalar(mapping.get(key), key)


def started(run: str, command: str) -> list[str]:
    """Read what follows each start of a belt command, by the launch line.

    Returns:
        For each start of `command` in `run`, the text after its name to
        the end of `run`.

    """
    return [
        run[launch.end() :]
        for launch in repo_support.LAUNCHED.finditer(run)
        if launch.group(1) == command
    ]


def table(mapping: dict[str, object], key: str) -> dict[str, str]:
    """Read one mapping of scalars of a job or a step: `with` or `env`.

    Returns:
        Each key to its text; empty where the mapping is absent.

    """
    found = decoded.as_object(mapping.get(key) or {}, key)
    return {k: scalar(v, f"{key}.{k}") for k, v in found.items()}


def scalars(node: object) -> Iterator[str]:
    """Walk every scalar value under a node, keys left out.

    Yields:
        Each value's text.

    """
    if isinstance(node, dict):
        for value in node.values():
            yield from scalars(value)
    elif isinstance(node, list):
        for value in node:
            yield from scalars(value)
    else:
        yield scalar(node, "a value")


def inputs(step: Step) -> dict[str, str]:
    """Read a step's `with:` inputs.

    Returns:
        Each input to its text.

    """
    return table(step, "with")


def whole(path: Path) -> dict[str, object]:
    """Read a workflow, once per file for the run.

    Returns:
        The document, as workflow_yaml reads it; a copy, so a planted
        change never reaches another row.

    """
    key = str(path)
    if key not in READ:
        READ[key] = workflow_yaml.document(path)
    return copy.deepcopy(READ[key])


def documents(path: Path) -> dict[str, Job]:
    """Read a workflow's jobs, once per file for the run.

    Returns:
        Job id to the job.

    """
    return workflow_yaml.jobs(whole(path))


def parsed(text: str) -> dict[str, object]:
    """Read YAML text through workflow_yaml, by a scratch file, once per text.

    Returns:
        The document; a copy, as `whole()` returns one.

    """
    if text not in PARSED:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "planted.yml"
            path.write_text(text)
            PARSED[text] = workflow_yaml.document(path)
    return copy.deepcopy(PARSED[text])


def appended(job: Job, *added: Step) -> Job:
    """Plant steps after a job's own.

    Returns:
        A copy of the job with the steps added.

    """
    return {**job, "steps": [*workflow_yaml.steps(job), *added]}


def mise_steps(job: Job) -> list[Step]:
    """Name a job's mise-action steps.

    Returns:
        Each step whose `uses:` is jdx/mise-action.

    """
    return [
        s for s in workflow_yaml.steps(job) if "jdx/mise-action" in field(s, "uses")
    ]


def uncached(step: Step) -> bool:
    """Say whether a mise-action step runs without the tool cache.

    Returns:
        True unless the step sets `cache: true`.

    """
    return inputs(step).get("cache", "true") != "true"


def tool_cache_restored(job: Job) -> bool:
    """Say whether a job restores its tool cache before the install (#1406).

    The gate's jobs install with `cache: false` because an `actions/cache`
    step restores the tool cache instead: cached, so not a release install,
    and held by tests/repo/release/test_gate_caches.py.

    Returns:
        True when a step restores the mise dir.

    """
    return any(
        "actions/cache/restore@" in field(s, "uses")
        and "tool-key.outputs.dir" in inputs(s).get("path", "")
        for s in workflow_yaml.steps(job)
    )


def installs(job: Job) -> tuple[list[str], list[str], list[str]]:
    """Read what a job installs.

    Returns:
        The belt keys its install step names, the caller tools its pins
        step needs, and the caller tools it takes where pinned.

    Raises:
        ValueError: no install list, or a list naming a pins step that
            does not exist, so a row would judge nothing.

    """
    (step,) = mise_steps(job)
    args = inputs(step).get("install_args", "")
    if not args:
        raise ValueError("the job's mise-action step names no install_args")
    keys = re.sub(r"\$\{\{.*?\}\}", " ", args).split()
    ref = re.search(r"steps\.([\w-]+)\.outputs\.install", args)
    needed: list[str] = []
    optional: list[str] = []
    if ref:
        (pins,) = [
            s for s in workflow_yaml.steps(job) if field(s, "id") == ref.group(1)
        ]
        call = started(field(pins, "run").replace("\\\n", " "), "caller-pins")[0]
        words = shlex.split(call.split(">", 1)[0])
        it = iter(words[1:])
        for word in it:
            if word == "--input-of":
                next(it)
            elif word == "--if-pinned":
                optional.append(next(it))
            elif word == "--major":
                needed.append(next(it).partition("=")[0])
            else:
                needed.append(word)
    return keys, needed, optional


# The commands whose arguments the shell prints (#1785): and the
# finding writers, whose arguments are a finding's text (#1934).
PRINTS = frozenset({"echo", "printf", "org_finding", "org_finding_annotated"})
# The expansion operators whose word is a message the shell prints.
UNSET_OPS = frozenset({":?", "?"})
# The nodes inside a printed span the shell still runs.
RUNS = frozenset({"CmdSubst", "ProcSubst"})
# One parse per distinct text: `code()` is cached on its argument. A
# dict, not functools.cache, whose signature is `Callable[..., _T]`,
# an Any expression the belt's mypy refuses.
REDUCED: dict[str, str] = {}
# One read per workflow file, for the same reason: `documents()`.
READ: dict[str, dict[str, object]] = {}
PARSED: dict[str, dict[str, object]] = {}


def code(text: str, *, env: support.Env) -> str:
    """Reduce shell to the text that can call a tool (#1785).

    What is prose is read from shfmt's syntax tree, never guessed by
    line: a print's arguments (`echo`, `printf`), a value assigned
    only quoted parts (the `emsg+=` remedy lines), and the message of
    a `${NAME:?message}` or `${NAME?message}` expansion (#1782) go to
    spaces, every newline kept. A command or process substitution
    inside any of them stays: the shell runs it. Comment lines go too.

    Returns:
        The text that remains.

    Raises:
        ValueError: shfmt cannot parse the text; its message, never
            a fallback guess.

    """
    if text in REDUCED:
        return REDUCED[text]
    source = text.encode()
    parsed = subprocess.run(
        ["shfmt", "--to-json"],
        input=source,
        capture_output=True,
        env=env(),
    )
    if parsed.returncode:
        why = parsed.stderr.decode(errors="replace").strip()
        raise ValueError(f"shfmt cannot parse the text: {why}")
    out = bytearray(source)
    for start, end in prose(decoded.load_json(parsed.stdout)):
        for at in range(start, end):
            if out[at] != ord("\n"):
                out[at] = ord(" ")
    REDUCED[text] = uncommented(out.decode())
    return REDUCED[text]


def uncommented(text: str) -> str:
    """Drop the comment lines of a text, shell or a whole job's YAML.

    Returns:
        Every line that does not open with `#`.

    """
    return "\n".join(ln for ln in text.splitlines() if not re.match(r"\s*#", ln))


def offsets(node: object, where: str) -> tuple[int, int]:
    """Read one shfmt node's byte span.

    Returns:
        Its start and end offsets.

    """
    found = decoded.as_object(node, where)
    start = decoded.as_object(found.get("Pos"), f"{where}.Pos")
    end = decoded.as_object(found.get("End"), f"{where}.End")
    return (
        decoded.as_int(start.get("Offset"), f"{where}.Pos.Offset"),
        decoded.as_int(end.get("Offset"), f"{where}.End.Offset"),
    )


def literal(word: object) -> str | None:
    """Read a word made of one literal part.

    Returns:
        The literal, or None for any other word.

    """
    if not decoded.is_object(word):
        return None
    parts = word.get("Parts")
    if not decoded.is_array(parts) or len(parts) != 1:
        return None
    part = parts[0]
    if not decoded.is_object(part) or part.get("Type") != "Lit":
        return None
    value = part.get("Value")
    return value if isinstance(value, str) else None


def quoted(word: object) -> bool:
    """Say whether a word is made only of quoted parts.

    Returns:
        True for a word of `"..."` and `'...'` parts and nothing else.

    """
    if not decoded.is_object(word):
        return False
    parts = word.get("Parts")
    return (
        decoded.is_array(parts)
        and bool(parts)
        and all(
            decoded.is_object(p) and p.get("Type") in {"DblQuoted", "SglQuoted"}
            for p in parts
        )
    )


def env_keys(args: list[object]) -> list[object]:
    """Name the words a `caller-pins env` call reads for a container.

    Returns:
        Every word after `caller-pins env`; none for any other call.

    """
    heads = [literal(a) for a in args]
    for at in range(len(heads) - 1):
        if heads[at : at + 2] == ["caller-pins", "env"]:
            return args[at + 2 :]
    return []


def printed(node: dict[str, object]) -> list[object]:
    """Name the words of one node the shell prints or reads and never runs.

    Returns:
        A print's arguments, the keys a `caller-pins env` call reads
        for a build that installs in its own container (#2710), an
        assignment's all-quoted value, an unset expansion's message;
        none for any other node.

    """
    kind = node.get("Type")
    words: list[object] = []
    if kind == "CallExpr":
        args = node.get("Args")
        if decoded.is_array(args) and args and literal(args[0]) in PRINTS:
            words += args[1:]
        if decoded.is_array(args):
            words += env_keys(args)
    assigns = node.get("Assigns") if kind == "CallExpr" else None
    if kind == "DeclClause":
        assigns = node.get("Args")
    if decoded.is_array(assigns):
        for assign in assigns:
            if decoded.is_object(assign) and quoted(assign.get("Value")):
                words.append(assign.get("Value"))
    exp = node.get("Exp") if kind == "ParamExp" else None
    if decoded.is_object(exp) and exp.get("Op") in UNSET_OPS and "Word" in exp:
        words.append(exp.get("Word"))
    return words


def runs(node: object) -> Iterator[tuple[int, int]]:
    """Find the span of each outermost substitution under a node.

    Yields:
        The spans, in the tree's order.

    """
    if decoded.is_array(node):
        for item in node:
            yield from runs(item)
    elif decoded.is_object(node):
        if node.get("Type") in RUNS:
            yield offsets(node, str(node.get("Type")))
            return
        for value in node.values():
            yield from runs(value)


def prose(node: object) -> Iterator[tuple[int, int]]:
    """Find every byte span of a shfmt tree the shell prints, not runs.

    Yields:
        The spans to blank, each printed word less its substitutions.

    """
    if decoded.is_array(node):
        for item in node:
            yield from prose(item)
        return
    if not decoded.is_object(node):
        return
    for word in printed(node):
        start, end = offsets(word, "a printed word")
        for left, right in runs(word):
            yield start, left
            start = right
        yield start, end
    for value in node.values():
        yield from prose(value)


def followed(module: Path, seen: set[str], *, env: support.Env) -> str:
    """Follow a belt module: what it runs, and the belt modules it imports.

    A helper's own text is never scanned (#1903): each command, as one
    bare word per line, is judged exactly as a word in a shell body is
    (#1499), and the `;` keeps CARGO_SUB from pairing two. Only the
    strings its subprocess calls run are followed (#2037), and the
    modules it imports, whose code it runs in its own process (#2177). A
    module that provisions a tool by path (MODULE_PROVISIONS) adds that
    tool's name.

    Returns:
        The commands and followed code of the module and its imports,
        each module once.

    """
    rel = str(module.relative_to(CANON))
    if rel in seen:
        return ""
    seen.add(rel)
    source = module.read_text()
    runs = python_code(source, rel)
    out = [f"{c};" for c in sorted(runs.commands)]
    out += [f"{c};" for c in MODULE_PROVISIONS.get(rel, [])]
    out.append(scripts("\n".join(runs.tasks), seen, env=env))
    out += [
        followed(imported, seen, env=env)
        for imported in repo_support.belt_modules(source, CANON / "belt")
    ]
    return "\n".join(out)


def scripts(text: str, seen: set[str], *, env: support.Env) -> str:
    """Follow the canon scripts, belt commands and belt tasks a body runs.

    Returns:
        The code of every canon script, belt command and belt task the
        text reaches, transitively, each once.

    """
    out = []
    tasks = belt_table("tasks")
    for command in repo_support.launched(text):
        module = repo_support.command_module(command, CANON / "belt")
        if module is not None:
            out.append(followed(module, seen, env=env))
    for name in [m.group() for m in re.finditer(r"[\w-]+\.sh\b", text)]:
        if name in seen or name in PRE_INSTALL:
            continue
        for home in ("release", "mise"):
            path = CANON / home / name
            if path.is_file():
                seen.add(name)
                body = code(path.read_text(), env=env)
                out += [body, scripts(body, seen, env=env)]
    # A task is reached by name, however it is run: `mise run audit:deny`
    # and `for task in audit:deny audit:go-vulns; do mise run "${task}"`.
    for task in [t for t in tasks if ":" in t and word(t, text)]:
        if task in seen:
            continue
        seen.add(task)
        body = code(task_text(tasks, task), env=env)
        out += [body, scripts(body, seen, env=env)]
    return "\n".join(out)


def task_text(tasks: dict[str, object], task: str) -> str:
    """Read what one belt task runs (#2189).

    A file task is its file. A `run` holds task references only: each
    is named on a line of its own, so the walk follows it by name.

    Returns:
        The task's text; a `run` holding anything but task references
        is refused by the decoder.

    """
    table = decoded.as_object(tasks[task], f"[tasks.{task}]")
    run = table.get("run")
    if run is None:
        return repo_support.task_file(task).read_text()
    steps = decoded.as_array(run, f"[tasks.{task}] run")
    refs = [decoded.as_object(s, f"[tasks.{task}] run step") for s in steps]
    return "\n".join(decoded.as_str(r["task"], f"[tasks.{task}] task") for r in refs)


def word(name: str, text: str) -> bool:
    """Say whether a command name is called in the text.

    A name opening a quoted string is a word in a message or a jq
    program (`"npm " + .key`), not a command: nothing here quotes a
    literal command name to run it.

    Returns:
        True when `name` stands as a whole word, not a path or a suffix.

    """
    return bool(re.search(rf"(?<![\w./$'\"-]){re.escape(name)}(?![\w./-])", text))


def envs(job: Job) -> dict[str, str]:
    """Read every `env:` a job sets, its own and its steps'.

    Returns:
        Each variable to its value; a step's wins over the job's.

    """
    found = table(job, "env")
    for step in workflow_yaml.steps(job):
        found.update(table(step, "env"))
    return found


def bodies(job: Job) -> str:
    """Read a job's `run:` values, comment lines dropped.

    Returns:
        Every step's run, joined.

    """
    return uncommented("\n".join(field(s, "run") for s in workflow_yaml.steps(job)))


def carries_belt(workflow: str, job: Job) -> bool:
    """Say whether a job has the belt in scope.

    Returns:
        True where the job sets `MISE_GLOBAL_CONFIG_FILE`, or where the
        workflow runs only in the canon (no `workflow_call`), whose own
        `mise/config.toml` IS the belt.

    """
    on = whole(WORKFLOWS / workflow).get("on")
    called = isinstance(on, dict) and "workflow_call" in on
    return "MISE_GLOBAL_CONFIG_FILE" in envs(job) or not called


def calls(job: Job, *, carries: bool, env: support.Env) -> tuple[set[str], set[str]]:
    """Name every tool a job's run steps call.

    Returns:
        The belt keys called (none where the job carries no belt: a belt
        tool's name is then the runner's copy) and the caller tools.

    """
    body = "\n".join(code(field(s, "run"), env=env) for s in workflow_yaml.steps(job))
    body += "\n" + scripts(body, set(), env=env)
    commands = {m.group(1) for m in CARGO_SUB.finditer(body)}
    commands = {f"cargo-{c}" for c in commands}
    for pattern, execs in STELE_EXECS.items():
        if re.search(pattern, body):
            commands.update(execs)
    names = set(belt_tools()) | set(CALLER_COMMANDS)
    commands |= {n for n in names if word(n, body)}
    caller = {CALLER_COMMANDS[c] for c in commands if c in CALLER_COMMANDS}
    tools = belt_tools()
    keys = {tools[c] for c in commands if c in tools} if carries else set()
    return keys, caller


def uninstalled(workflow: str, job_id: str, job: Job, *, env: support.Env) -> list[str]:
    """Name each tool a job calls and does not install.

    Returns:
        One line per missing tool, sorted.

    """
    keys, needed, optional = installs(job)
    called_keys, called_caller = calls(
        job, carries=carries_belt(workflow, job), env=env
    )
    missing = sorted(called_keys - set(keys)) + sorted(
        called_caller - set(needed) - set(optional)
    )
    return [f"{workflow} {job_id}: calls {t} and does not install it" for t in missing]


def auto_installs(workflow: str, job_id: str, job: Job) -> list[str]:
    """Name a listed job whose `mise run` would install the rest anyway.

    Measured on mise 2026.11.6 (#1408): `mise run` installs every tool
    the config pins and the data directory lacks before it runs the
    task, so a list is only a list where the job turns that off.

    Returns:
        One line when the job runs `mise run` and does not set
        MISE_TASK_RUN_AUTO_INSTALL to "false"; none otherwise.

    """
    if not re.search(r"(?<![\w-])mise\s+run\b", bodies(job)):
        return []
    if envs(job).get("MISE_TASK_RUN_AUTO_INSTALL") == "false":
        return []
    return [
        (
            f"{workflow} {job_id}: runs `mise run`, which installs every tool"
            ' the config pins unless MISE_TASK_RUN_AUTO_INSTALL is "false"'
        )
    ]


def load(workflow: str) -> dict[str, Job]:
    """Read one workflow's jobs.

    Returns:
        Job id to the job.

    """
    return documents(WORKFLOWS / workflow)


def planted_job(workflow: str, job_id: str, old: str, new: str = "") -> Job:
    """Plant a change in a real workflow's text and read one job of it.

    Returns:
        The job, read from the changed text.

    Raises:
        AssertionError: `old` is not in the file, so the plant proves
            nothing.

    """
    source = (WORKFLOWS / workflow).read_text()
    if old not in source:
        raise AssertionError(old)
    return workflow_yaml.jobs(parsed(source.replace(old, new)))[job_id]


def whole_config(workflow: str, job_id: str, job: Job) -> list[str]:
    """Name a job in scope that installs the whole config unexempted.

    Returns:
        One line when the job's mise-action step names no install_args
        and the job is not in WHOLE_CONFIG; none otherwise.

    """
    (step,) = mise_steps(job)
    if inputs(step).get("install_args") or (workflow, job_id) in WHOLE_CONFIG:
        return []
    return [
        (
            f"{workflow} {job_id}: installs the whole mise config; name its"
            " tools in install_args (#1333)"
        )
    ]


def readers(path: Path, text: str, root: Path = CANON) -> list[str]:
    """Name a reader of a caller's mise config other than the one reader.

    Returns:
        One line when `text` looks a tool up in a parsed `[tools]` table.

    """
    if path.name == "caller_pins.py" or path.name.startswith("test_"):
        return []
    if not re.search(r'tools\.get\(|\.get\("tools"|\["tools"\]', text):
        return []
    return [
        (
            f"{path.relative_to(root)}: reads a caller's mise config itself;"
            " read it through belt/release/caller_pins.py (#1333)"
        )
    ]


# The rows hold the real surface, not a remembered list.
def test_every_uncached_install_in_scope_is_held() -> None:
    """Every uncached mise-action job outside item 4 is a row."""
    found = sorted(
        (path.name, job_id)
        for path in (CANON / ".github" / "workflows").glob("*.yml")
        if path.name not in OUT_OF_SCOPE
        for job_id, job in documents(path).items()
        if any(uncached(s) for s in mise_steps(job)) and not tool_cache_restored(job)
    )
    assert sorted(IN_SCOPE) == found


def test_every_job_names_its_list() -> None:
    """No job installs the whole config, and none can be empty."""
    for workflow, job_id in IN_SCOPE:
        job = load(workflow)[job_id]
        assert whole_config(workflow, job_id, job) == []
        if (workflow, job_id) not in WHOLE_CONFIG:
            keys, needed, _ = installs(job)
            assert keys or needed, "an empty list installs all"


@pytest.mark.parametrize(("workflow", "job_id"), WHOLE_CONFIG)
def test_the_exemption_is_still_true(workflow: str, job_id: str) -> None:
    """The exempt job really installs the whole config, and is in scope."""
    assert (workflow, job_id) in IN_SCOPE
    (step,) = mise_steps(load(workflow)[job_id])
    assert "install_args" not in inputs(step)


def test_a_second_whole_config_job_is_named() -> None:
    """Planted: a job loses its list and is not the exempt one."""
    job = load("attach-release.yml")["attach"]
    (step,) = mise_steps(job)
    decoded.as_object(step["with"], "with").pop("install_args")
    assert whole_config("attach-release.yml", "attach", job) == [
        (
            "attach-release.yml attach: installs the whole mise config;"
            " name its tools in install_args (#1333)"
        )
    ]


def test_every_gate_install_is_held() -> None:
    """Every mise-action job of the gate names a list or is the exemption."""
    found = sorted(
        (workflow, job_id)
        for workflow in GATE
        for job_id, job in load(workflow).items()
        if mise_steps(job)
    )
    assert sorted([*GATE_LISTS, *GATE_WHOLE]) == found


def test_the_gate_lists_are_lists() -> None:
    """The legs name their tools; the gate does not."""
    for workflow, job_id in GATE_LISTS:
        job = load(workflow)[job_id]
        keys, needed, optional = installs(job)
        assert keys
        assert needed or optional
    for workflow, job_id in GATE_WHOLE:
        (step,) = mise_steps(load(workflow)[job_id])
        assert "install_args" not in inputs(step)


def test_every_belt_key_is_a_belt_key() -> None:
    """A misspelt key would install nothing and say nothing."""
    known = set(belt_table("tools"))
    listed = [j for j in IN_SCOPE if j not in WHOLE_CONFIG]
    for workflow, job_id in [*listed, *GATE_LISTS]:
        keys, _, _ = installs(load(workflow)[job_id])
        assert [k for k in keys if k not in known] == []


# Each job installs what it calls.
@pytest.mark.parametrize(
    ("workflow", "job_id"), [j for j in IN_SCOPE if j not in WHOLE_CONFIG]
)
def test_every_job_installs_what_it_calls(
    workflow: str, job_id: str, env: support.Env
) -> None:
    """The real jobs against their real steps and scripts."""
    assert uninstalled(workflow, job_id, load(workflow)[job_id], env=env) == []


def test_the_tag_job_installs_three_belt_tools() -> None:
    """The tag job's list (#1322): stele, gitsign and gh, nothing else."""
    assert installs(load("release.yml")["tag"]) == (
        ["github:monumental-archive/stele", "aqua:sigstore/gitsign", "gh"],
        [],
        [],
    )


def test_a_dropped_install_is_named(env: support.Env) -> None:
    """Planted: the tag job without gitsign, which signs the tag."""
    job = planted_job("release.yml", "tag", " aqua:sigstore/gitsign")
    assert uninstalled("release.yml", "tag", job, env=env) == [
        "release.yml tag: calls aqua:sigstore/gitsign and does not install it"
    ]


def test_a_dropped_caller_input_is_named(env: support.Env) -> None:
    """Planted: the binary build without cargo-auditable."""
    job = planted_job(
        "build-rust-binary.yml", "build", "rust cargo-auditable >>", "rust >>"
    )
    assert uninstalled("build-rust-binary.yml", "build", job, env=env) == [
        "build-rust-binary.yml build: calls cargo-auditable and does not install it"
    ]


def test_a_new_call_is_named(env: support.Env) -> None:
    """Planted: a step starts calling a belt tool the job lacks."""
    job = appended(
        load("attach-release.yml")["attach"],
        {"name": "Planted", "run": "cosign verify-blob dist/checksums.txt"},
    )
    assert uninstalled("attach-release.yml", "attach", job, env=env) == [
        "attach-release.yml attach: calls aqua:sigstore/cosign and does not install it"
    ]


def test_a_new_indirect_call_is_named(env: support.Env) -> None:
    """Planted: stele's VEX derivation execs osv-scanner."""
    job = appended(
        load("attach-release.yml")["attach"],
        {"name": "Planted", "run": "stele derive vex --out dist/x.json"},
    )
    assert uninstalled("attach-release.yml", "attach", job, env=env) == [
        (
            "attach-release.yml attach: calls aqua:google/osv-scanner and does"
            " not install it"
        )
    ]


def test_a_tool_named_only_in_caller_pins_env_is_not_a_call(
    env: support.Env,
) -> None:
    """A key `caller-pins env` reads is installed in a container, not here."""
    job = appended(
        load("attach-release.yml")["attach"],
        {
            "name": "Planted",
            "run": (
                '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" caller-pins env \\\n'
                '  --input-of "x" PGRX_VERSION=cargo:cargo-pgrx >> "${GITHUB_ENV}"\n'
            ),
        },
    )
    assert uninstalled("attach-release.yml", "attach", job, env=env) == []


def test_a_tool_named_only_in_a_comment_is_not_a_call(env: support.Env) -> None:
    """Prose about a tool installs nothing and needs nothing."""
    job = appended(
        load("attach-release.yml")["attach"],
        {"name": "Planted", "run": "# cosign could verify this one day\ntrue\n"},
    )
    assert uninstalled("attach-release.yml", "attach", job, env=env) == []


# The gate's pgrx legs install what they call (#1408).
@pytest.mark.parametrize(("workflow", "job_id"), GATE_LISTS)
def test_every_gate_list_installs_what_it_calls(
    workflow: str, job_id: str, env: support.Env
) -> None:
    """The real jobs against belt/pgrx_test.py and belt/pgrx_env.py."""
    assert uninstalled(workflow, job_id, load(workflow)[job_id], env=env) == []


@pytest.mark.parametrize(("workflow", "job_id"), GATE_LISTS)
def test_no_gate_list_is_undone_by_mise_run(workflow: str, job_id: str) -> None:
    """Each listed job that runs a task keeps `mise run` to the list."""
    assert auto_installs(workflow, job_id, load(workflow)[job_id]) == []


def test_a_leg_that_lets_mise_run_install_is_named() -> None:
    """Planted: the setting gone, `mise run test:pgrx` installs it all."""
    job = load("ci.yml")["pgrx"]
    decoded.as_object(job["env"], "env").pop("MISE_TASK_RUN_AUTO_INSTALL")
    assert auto_installs("ci.yml", "pgrx", job) == [
        (
            "ci.yml pgrx: runs `mise run`, which installs every tool the"
            ' config pins unless MISE_TASK_RUN_AUTO_INSTALL is "false"'
        )
    ]


def test_a_task_named_in_a_followed_scripts_comment_is_not_reached(
    tmp_path: Path,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reader follows a script's code, never its comments (#1408).

    `scripts()` once reassigned the text it searched for task names to
    each followed file's whole source, comments included, so a step
    sourcing a script whose comments name `coverage:check` (pgrx-env.sh,
    until #2191) seemed to reach coverage-measure.sh and call Go. The
    script is planted, so the row outlives the canon's own shell.
    """
    planted = "# Named, never run: coverage:check.\nplanted() { :; }\n"
    root = canon(tmp_path, stubs={"mise/planted-comment.sh": planted})
    monkeypatch.setattr(f"{__name__}.CANON", root)
    assert (set(), set()) == calls(
        {
            "steps": [
                {"name": "Planted", "run": '. "${ORG_BELT_DIR}/planted-comment.sh"'}
            ]
        },
        carries=True,
        env=env,
    )


def test_a_leg_installs_rust_cargo_pgrx_and_its_postgres() -> None:
    """The leg's list as derived: no linter, node, fuzz or MSRV."""
    assert installs(load("ci.yml")["pgrx"]) == (
        ["jq", "aqua:taiki-e/cargo-llvm-cov"],
        ["postgresql-binaries", "rust", "cargo-pgrx"],
        [],
    )


def test_a_leg_that_drops_cargo_pgrx_is_named(env: support.Env) -> None:
    """Planted: cargo-pgrx gone from the leg, which runs `cargo pgrx`."""
    job = planted_job("ci.yml", "pgrx", "rust cargo-pgrx >>", "rust >>")
    assert uninstalled("ci.yml", "pgrx", job, env=env) == [
        "ci.yml pgrx: calls cargo-pgrx and does not install it"
    ]


def test_a_leg_that_drops_its_postgres_is_named(env: support.Env) -> None:
    """Planted: no `--major`, so no Postgres for pgrx_postgres.py."""
    job = planted_job(
        "ci.yml",
        "pgrx",
        '            --major "postgresql-binaries=${ORG_PGRX_MAJOR}" \\\n',
    )
    assert uninstalled("ci.yml", "pgrx", job, env=env) == [
        "ci.yml pgrx: calls postgresql-binaries and does not install it"
    ]


def test_a_new_call_in_a_leg_is_named(env: support.Env) -> None:
    """Planted: a leg starts building the fuzz targets."""
    job = appended(
        load("ci.yml")["pgrx"],
        {"name": "Planted", "run": "cargo fuzz build --sanitizer none"},
    )
    assert uninstalled("ci.yml", "pgrx", job, env=env) == [
        "ci.yml pgrx: calls cargo-fuzz and does not install it"
    ]


def test_a_new_belt_call_in_a_leg_is_named(env: support.Env) -> None:
    """Planted: a leg starts running a belt linter."""
    job = appended(
        load("ci.yml")["pgrx"], {"name": "Planted", "run": "typos --format brief"}
    )
    assert uninstalled("ci.yml", "pgrx", job, env=env) == [
        "ci.yml pgrx: calls typos and does not install it"
    ]


def measures(workflow: str, job_id: str, job: Job, *, env: support.Env) -> list[str]:
    """Name every way a job that must measure nothing installs or runs a tool.

    Returns:
        One line per mise-action step, caller-pins install, `mise run`,
        and tool the job's steps call; none for a job that only moves
        files.

    """
    found = [
        f"{workflow} {job_id}: installs tools with jdx/mise-action"
        for _ in mise_steps(job)
    ]
    body = bodies(job)
    if "caller_pins.py" in body:
        found.append(f"{workflow} {job_id}: installs the caller's build inputs")
    if re.search(r"(?<![\w-])mise\s+run\b", body):
        found.append(f"{workflow} {job_id}: runs a mise task")
    keys, caller = calls(job, carries=True, env=env)
    found += [f"{workflow} {job_id}: calls {t}" for t in sorted(keys | caller)]
    return found


def step(job: Job, name: str) -> Step:
    """Read one step of a job by its name.

    Returns:
        The step; empty when the job has no such step.

    """
    found = [s for s in workflow_yaml.steps(job) if field(s, "name") == name]
    return found[0] if found else {}


def names(job: Job) -> list[str]:
    """Name a job's steps, in order.

    Returns:
        Each step's `name`, "" where it has none.

    """
    return [field(s, "name") for s in workflow_yaml.steps(job)]


# The gate keeps its figures; the release job reads them (#1622).
def test_the_gate_keeps_the_figures_for_the_commit_that_lands() -> None:
    """Merge group and default-branch push only, named for the commit."""
    kept = step(load("ci.yml")["gate"], "Keep the coverage figures for the release")
    when = flat(field(kept, "if"))
    assert "github.event_name == 'merge_group'" in when
    assert "github.event_name == 'push'" in when
    assert (
        "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
    ) in when
    assert "refs/heads/main" not in when
    assert "pull_request" not in when
    assert inputs(kept)["name"] == "coverage-figures-${{ github.sha }}"
    assert (
        inputs(kept)["path"]
        == "${{ runner.temp }}/coverage-reports/coverage-figures.txt"
    )


def test_the_release_job_reads_with_a_token_that_can() -> None:
    """The floor step has a token, and its job may read artifacts."""
    job = load("release.yml")["release-pr"]
    floor = step(job, "Re-derive the coverage floor")
    assert floor["run"] == (
        '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" derive-coverage-floor'
    )
    assert table(floor, "env")["GH_TOKEN"] == JOBS_OWN
    assert table(job, "permissions").get("actions") == "read"


@pytest.mark.parametrize(
    "path",
    [
        CANON / "workflow-templates" / "release.yml",
        WORKFLOWS / "self-release.yml",
    ],
)
def test_every_caller_grants_the_read(path: Path) -> None:
    """The template and the canon's own caller grant `actions: read`."""
    assert re.search(r"\n {6}actions: read\b", path.read_text())


def test_each_pgrx_job_keeps_its_figure() -> None:
    """The pgrx job: the two events, the name with major and commit (#1692)."""
    job = load("ci.yml")["pgrx"]
    kept = step(job, "Keep the leg's coverage figure for the release")
    when = flat(field(kept, "if"))
    assert "github.event_name == 'merge_group'" in when
    assert "github.event_name == 'push'" in when
    assert (
        "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
    ) in when
    assert "pull_request" not in when
    assert (
        inputs(kept)["name"]
        == "coverage-figures-pgrx-pg${{ matrix.major }}-${{ github.sha }}"
    )
    assert (
        inputs(kept)["path"]
        == "${{ runner.temp }}/coverage-reports/coverage-figures.txt"
    )
    order = names(job)
    assert order.index("Run the extension's suite at this major") < order.index(
        "Keep the leg's coverage figure for the release"
    )


def test_the_figures_step_follows_the_gate() -> None:
    """Kept only after `mise run ci` passed: a red gate keeps nothing."""
    order = names(load("ci.yml")["gate"])
    assert order.index("Run the gate") < order.index(
        "Keep the coverage figures for the release"
    )


# The coverage upload installs no measurement tool (#1528).
def test_the_upload_installs_and_runs_nothing(env: support.Env) -> None:
    """The real job: download, list, hand to Codecov."""
    for workflow, job_id in GATE_NONE:
        assert measures(workflow, job_id, load(workflow)[job_id], env=env) == []


def test_the_upload_that_hung_on_main_is_named(env: support.Env) -> None:
    """Planted: the job as it was, re-measuring with five tools."""
    job = appended(
        load("ci.yml")["coverage-upload"],
        {
            "name": "Install mise and the report's tools",
            "uses": "jdx/mise-action@b44d12e7d0d8ee7461bb893e1b1993500433185b",
            "with": {
                "install_args": (
                    "jq aqua:taiki-e/cargo-llvm-cov python aqua:astral-sh/uv"
                )
            },
        },
        {"name": "Generate the report", "run": "report=$(mise run coverage:check)"},
    )
    found = measures("ci.yml", "coverage-upload", job, env=env)
    assert found[:2] == [
        "ci.yml coverage-upload: installs tools with jdx/mise-action",
        "ci.yml coverage-upload: runs a mise task",
    ]
    # Followed into coverage:check and the measurement it runs.
    for tool in ("aqua:taiki-e/cargo-llvm-cov", "aqua:astral-sh/uv", "go"):
        assert f"ci.yml coverage-upload: calls {tool}" in found


def test_a_measuring_call_in_the_upload_is_named(env: support.Env) -> None:
    """Planted: the upload starts rendering a report itself."""
    job = appended(
        load("ci.yml")["coverage-upload"],
        {
            "name": "Planted",
            "run": "cargo llvm-cov --workspace --lcov --output-path lcov.info",
        },
    )
    assert measures("ci.yml", "coverage-upload", job, env=env) == [
        "ci.yml coverage-upload: calls aqua:taiki-e/cargo-llvm-cov",
        "ci.yml coverage-upload: calls rust",
    ]


def test_no_gate_job_is_both_listed_and_measureless() -> None:
    """A job is a list, the whole config, or nothing: one of them."""
    assert set() == set(GATE_NONE) & {*GATE_LISTS, *GATE_WHOLE}


# The variable a named-list job sets "false" in its own env (#1412).
# mise's task_run_auto_install is on by default, so without it `mise run`
# installs every other tool in scope before the task starts, and the
# list saves nothing in the jobs that run a task.
NO_TASK_INSTALL = "MISE_TASK_RUN_AUTO_INSTALL"


def task_auto_install(workflow: str, job_id: str, job: Job) -> list[str]:
    """Name a named-list job that leaves mise's task auto-install on.

    Returns:
        One line when the job's mise-action step names install_args and
        the job's own env does not turn task auto-install off.

    """
    (step,) = mise_steps(job)
    if not inputs(step).get("install_args"):
        return []
    if table(job, "env").get(NO_TASK_INSTALL) == "false":
        return []
    return [
        (
            f"{workflow} {job_id}: installs a named list but leaves mise's task"
            ' auto-install on; set MISE_TASK_RUN_AUTO_INSTALL: "false" in the'
            " job's env (#1412)"
        )
    ]


# A named list stays the whole install when a task runs (#1412).
@pytest.mark.parametrize(("workflow", "job_id"), IN_SCOPE)
def test_every_named_list_job_turns_task_auto_install_off(
    workflow: str, job_id: str
) -> None:
    """Every job in scope that installs a list, the exempt one aside."""
    job = load(workflow)[job_id]
    assert task_auto_install(workflow, job_id, job) == []


# The jobs that run the release's dependency triage: after the tag, and
# in the merge queue (#2727).
TRIAGES = [("publish.yml", "sbom"), ("ci.yml", "release-triage")]


@pytest.mark.parametrize(("workflow", "job_id"), TRIAGES)
def test_a_job_without_the_setting_is_named(workflow: str, job_id: str) -> None:
    """Planted: a job that runs audit:deny loses the line."""
    job = load(workflow)[job_id]
    decoded.as_object(job["env"], "env").pop(NO_TASK_INSTALL)
    assert [
        (
            f"{workflow} {job_id}: installs a named list but leaves mise's task"
            ' auto-install on; set MISE_TASK_RUN_AUTO_INSTALL: "false" in'
            " the job's env (#1412)"
        )
    ] == task_auto_install(workflow, job_id, job)


@pytest.mark.parametrize(("workflow", "job_id"), TRIAGES)
def test_a_tool_only_a_task_calls_must_be_listed(
    workflow: str, job_id: str, env: support.Env
) -> None:
    """Planted: cargo-deny is reached only through `mise run audit:deny`."""
    job = planted_job(workflow, job_id, " aqua:EmbarkStudios/cargo-deny")
    assert [
        (
            f"{workflow} {job_id}: calls aqua:EmbarkStudios/cargo-deny and does not"
            " install it"
        )
    ] == uninstalled(workflow, job_id, job, env=env)


# A Python helper is read through its syntax tree alone (#1903).
#
# A tool named in a comment, a message, a variable or a function runs
# nothing; a subprocess argv and an import are what the tree says
# runs. Each planted row adds a step running the helper to the attach
# job, which installs no ruff; the reader's own rows are
# tests/unit/release/test_job_installs.py's.
def test_a_tool_in_a_string_is_not_a_call(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measured on #1895: a message naming a belt tool. Red on main."""
    helper = (
        "import subprocess\n"
        'print("a ruff check must name it")\n'
        'subprocess.run(["git", "status"], check=True)\n'
    )
    assert (
        planted_uninstalled(helper, canon=canon, env=env, monkeypatch=monkeypatch) == []
    )


def test_a_function_or_variable_name_is_not_a_call(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`def ruff()` and `coverage = 1` read code. Red on main."""
    helper = (
        "import subprocess\n\n\n"
        "def ruff():\n    return 1\n\n\n"
        "coverage = 1\n"
        'subprocess.run(["git", "status"], check=True)\n'
    )
    assert (
        planted_uninstalled(helper, canon=canon, env=env, monkeypatch=monkeypatch) == []
    )


@pytest.mark.parametrize("line", ["import ruff.api", "from ruff import api"])
def test_an_imported_tool_module_is_a_call(
    line: str,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A helper that imports a belt tool's module needs it installed."""
    assert (
        planted_uninstalled(f"{line}\n", canon=canon, env=env, monkeypatch=monkeypatch)
        == PLANTED_RED
    )


def test_a_script_a_subprocess_call_names_is_followed(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A subprocess call reaches a script; a string or a docstring does not (#2037).

    A file name in a constant, a message or a table runs nothing.
    """
    nxt = "ruff check .\n"
    started = 'import subprocess\nsubprocess.run(["bash", "planted-next.sh"])\n'
    for helper, red in (
        (started, PLANTED_RED),
        ('import sys\nNEXT = "planted-next.sh"\n', []),
        ('"""Runs planted-next.sh, once."""\n', []),
    ):
        assert red == planted_uninstalled(
            helper,
            {"release/planted-next.sh": nxt},
            canon=canon,
            env=env,
            monkeypatch=monkeypatch,
        )


def test_a_task_in_an_argv_is_followed(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A task a subprocess call runs is reached; one a message names is not."""
    git = 'subprocess.run(["git", "status"], check=True)\n'
    for helper, red in (
        ('subprocess.run(["mise", "run", "audit:deny"], check=True)\n', DENY_RED),
        (f'print("run mise run audit:deny by hand")\n{git}', []),
    ):
        assert red == planted_uninstalled(
            f"import subprocess\n{helper}",
            canon=canon,
            env=env,
            monkeypatch=monkeypatch,
        )


DENY_RED = [
    (
        "attach-release.yml attach: calls aqua:EmbarkStudios/cargo-deny"
        " and does not install it"
    ),
    "attach-release.yml attach: calls rust and does not install it",
]


PLANTED_RED = ["attach-release.yml attach: calls ruff and does not install it"]


def planted_uninstalled(
    helper: str,
    also: dict[str, str] | None = None,
    *,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> list[str]:
    """Plant `helper` as `belt planted-call` and read the attach job (#1499).

    `also` plants further helpers beside it (#1903).

    Returns:
        What `uninstalled` says about the attach job running it.

    """
    with tempfile.TemporaryDirectory() as tmp:
        stubs = {"belt/release/planted_call.py": helper, **(also or {})}
        root = canon(tmp, stubs=stubs)
        job = appended(
            load("attach-release.yml")["attach"],
            {
                "name": "Planted",
                "run": '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" planted-call',
            },
        )
        monkeypatch.setattr(f"{__name__}.CANON", root)
        return uninstalled("attach-release.yml", "attach", job, env=env)


UNSET_RED = ["attach-release.yml attach: calls lefthook and does not install it"]


def planted_shell(
    helper: str,
    *,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> list[str]:
    """Plant `helper` as release/planted-call.sh and read the attach job (#1782).

    Returns:
        What `uninstalled` says about the attach job running it.

    """
    with tempfile.TemporaryDirectory() as tmp:
        root = canon(tmp, stubs={"release/planted-call.sh": helper})
        job = appended(
            load("attach-release.yml")["attach"],
            {
                "name": "Planted",
                "run": 'bash "${GITHUB_WORKSPACE}/release/planted-call.sh"',
            },
        )
        monkeypatch.setattr(f"{__name__}.CANON", root)
        return uninstalled("attach-release.yml", "attach", job, env=env)


# A `${NAME:?message}` message is prose, not a call (#1782).
#
# Each planted shell helper names lefthook, which the attach job does
# not install, in the message of an unset expansion. The shell prints
# that message and exits; it runs nothing in it.
def test_a_local_assignment_message_is_not_a_call(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`local x="${V:?…}"`, the shape of a sourced library's guard."""
    helper = 'f() {\n  local x="${V:?run: lefthook run post-checkout}"\n}\n'
    assert planted_shell(helper, canon=canon, env=env, monkeypatch=monkeypatch) == []


def test_a_colon_command_message_is_not_a_call(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`: "${V:?…}"`, a stated-variable guard's shape."""
    helper = ': "${V:?run: lefthook run post-checkout}"\n'
    assert planted_shell(helper, canon=canon, env=env, monkeypatch=monkeypatch) == []


@pytest.mark.parametrize("op", [":?", "?"])
def test_a_sourced_path_message_is_not_a_call(
    op: str,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`. "${V:?…}/f.sh"`, a sourced helper's shape; `?` alone too."""
    helper = f'. "${{V{op}run: lefthook run post-checkout}}/f.sh"\n'
    assert planted_shell(helper, canon=canon, env=env, monkeypatch=monkeypatch) == []


@pytest.mark.parametrize("sub", ["$(lefthook version)", "`lefthook version`"])
def test_a_substitution_in_a_message_is_a_call(
    sub: str,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`${V:?$(lefthook …)}`: the shell runs it, so it stays code."""
    helper = f': "${{V:?{sub}}}"\n'
    assert (
        planted_shell(helper, canon=canon, env=env, monkeypatch=monkeypatch)
        == UNSET_RED
    )


# What is prose in shell is read from shfmt's tree (#1785).
#
# The call rows are the shapes the line regex dropped whole; the
# prose rows are the remedy lines it existed to drop.
@pytest.mark.parametrize(
    "helper",
    [
        'x="$(lefthook version)"\n',
        'x="`lefthook version`"\n',
        'echo "$(lefthook version)"\n',
        "echo ok | lefthook version\n",
    ],
)
def test_a_call_beside_prose_is_named(
    helper: str,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A quoted substitution and a pipe out of a print are calls."""
    assert (
        planted_shell(helper, canon=canon, env=env, monkeypatch=monkeypatch)
        == UNSET_RED
    )


@pytest.mark.parametrize(
    "helper",
    [
        'emsg+="run lefthook install"\n',
        'echo "run lefthook install"\n',
    ],
)
def test_a_remedy_line_names_nothing(
    helper: str,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A quoted literal assigned or printed is prose."""
    assert planted_shell(helper, canon=canon, env=env, monkeypatch=monkeypatch) == []


def test_the_jq_calls_on_assignment_lines_are_read(env: support.Env) -> None:
    """The two `jq` calls the line regex dropped are seen.

    One stood in release/inventory-digests.sh, a substitution inside a
    word; the other in mise/roster-reconcile.sh, a quoted assignment.
    Both are gone to the belt (#2191), and each is planted as it was.
    """
    text = (
        'subjects="${subjects}${subjects:+,}$(jq -r \'.name\' "dist/${arch}.spdx.json")'
        '=dist/${arch}.spdx.json"\n'
    )
    assert word("jq", code(text, env=env))
    quoted = """named="$(jq -r '.population.repositories[].repo' "${roster}")" || {
  exit 2
}
"""
    assert word("jq", code(quoted, env=env))


def test_each_span_is_blanked_or_kept(env: support.Env) -> None:
    """One row per branch: what goes to spaces, what stays."""
    rows = [
        # A print's arguments go; its command word stays.
        ('echo "run: typos --fix"', "echo" + " " * 19),
        ("printf '%s' x", "printf" + " " * 7),
        # A substitution inside a blanked span stays: the shell runs it.
        ('echo "a $(taplo fmt) b"', "echo    $(taplo fmt)   "),
        ('printf "%s" <(taplo fmt)', "printf      <(taplo fmt)"),
        # A command after a print's pipe is its own call.
        ("echo x | sed s/x/y/", "echo   | sed s/x/y/"),
        # Not a print: the first word is not the literal.
        ('"echo" lefthook', '"echo" lefthook'),
        # A value made only of quoted parts goes, double or single.
        ('emsg+="run lefthook install"', "emsg+=                      "),
        ("x='lefthook'", "x=          "),
        ("x=\"a\"'b'", "x=      "),
        ('local y="lefthook"', "local y=          "),
        # ... keeping its substitution, backquoted or not.
        ('x="$(jq -r .x)" || exit 1', "x= $(jq -r .x)  || exit 1"),
        ('x="`jq`"', "x= `jq` "),
        # A value with an unquoted part stays whole.
        ('x=a"lefthook"', 'x=a"lefthook"'),
        ("x=$(jq)", "x=$(jq)"),
        # An unset expansion's message goes, `:?` or `?`.
        (': "${V:?run: lefthook}"', ': "${V:?             }"'),
        (': "${V?run: lefthook}"', ': "${V?             }"'),
        ('x="${V:?$(taplo fmt)}"', "x=      $(taplo fmt)  "),
        # Any other operator's word is code.
        (': "${V:-lefthook}"', ': "${V:-lefthook}"'),
        # A comment line goes; a heredoc body stays.
        ("# lefthook\nls", "ls"),
        ("cat <<EOF\nlefthook\nEOF", "cat <<EOF\nlefthook\nEOF"),
        # Every newline a span holds is kept.
        ('echo "a\nb" x', "echo   \n    "),
        # The keys a `caller-pins env` call reads go; the call stays.
        (
            "belt caller-pins env --input-of x A=cargo:cargo-pgrx > f",
            "belt caller-pins env"
            + " " * len(" --input-of x A=cargo:cargo-pgrx")
            + " > f",
        ),
        # `env` elsewhere in a call is not the mode.
        ("caller-pins install env cargo-pgrx", "caller-pins install env cargo-pgrx"),
    ]
    for text, want in rows:
        assert want == code(text, env=env)


def test_text_shfmt_refuses_is_named(env: support.Env) -> None:
    """No fallback: a parse error is a ValueError naming shfmt's message."""
    with pytest.raises(
        ValueError,
        match=r"^shfmt cannot parse the text: 1:1: `if` must be followed",
    ):
        code("if then\n", env=env)


def test_a_job_is_only_uncommented() -> None:
    """A whole job's YAML loses its comment lines and nothing else."""
    job = '  # lefthook\n  run: echo "x"\n  x: ${{ y }}'
    assert uncommented(job) == '  run: echo "x"\n  x: ${{ y }}'


# A command a Python helper runs is a call (#1499).
#
# Each planted helper sits beside the real release scripts in a scratch
# canon root whose mise/ is the real belt, and the attach job gains a
# step that runs it. The job installs no ruff.
def test_a_list_argv_is_a_call(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`subprocess.run(["ruff", "check"])`: red on main, which saw nothing."""
    helper = 'import subprocess\nsubprocess.run(["ruff", "check"], check=True)\n'
    assert (
        planted_uninstalled(helper, canon=canon, env=env, monkeypatch=monkeypatch)
        == PLANTED_RED
    )


def test_a_string_command_is_a_call(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first word of a string argv is the command."""
    helper = 'import subprocess\nsubprocess.run("ruff check .", shell=True)\n'
    assert (
        planted_uninstalled(helper, canon=canon, env=env, monkeypatch=monkeypatch)
        == PLANTED_RED
    )


def test_a_module_constant_argv_is_a_call(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A module name bound to the command reads as the command."""
    helper = (
        'import subprocess\nRUFF = "ruff"\nsubprocess.check_output([RUFF, "check"])\n'
    )
    assert (
        planted_uninstalled(helper, canon=canon, env=env, monkeypatch=monkeypatch)
        == PLANTED_RED
    )


def test_a_name_in_a_message_is_not_a_call(
    canon: repo_support.Canon, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool named in a message string runs nothing (#1903)."""
    helper = (
        "import subprocess\n"
        'print("ruff: not run here")\n'
        'subprocess.run(["git", "status"], check=True)\n'
    )
    assert (
        planted_uninstalled(helper, canon=canon, env=env, monkeypatch=monkeypatch) == []
    )


@pytest.mark.parametrize(
    "helper",
    [
        (
            'import subprocess\nRUFF = ["ruff", "check"]\n'
            'subprocess.run([*RUFF, "."], check=True)\n'
        ),
        'import rust_task\nrust_task.run(["ruff", "check"])\n',
        'import shutil\nRUFF = shutil.which("ruff")\n',
    ],
)
def test_a_tool_headed_list_is_a_call_wherever_it_stands(
    helper: str,
    canon: repo_support.Canon,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An argv literal is a call in a constant or a wrapper's list (#2037).

    embedded_shell.py splats `SHFMT`, and rust_lint.py hands its argvs
    to rust_task.run: the list is the call, not the subprocess line.
    """
    assert (
        planted_uninstalled(helper, canon=canon, env=env, monkeypatch=monkeypatch)
        == PLANTED_RED
    )


# The image smoke hook runs one way, with one promise (#2970): the
# caller's pinned Rust where the caller pins one. The class gives one
# hook to two jobs, and each job's own list left the hook a different
# toolchain, so both jobs hand it to one action, which installs the pin.
SMOKE_ACTION = "$/.github/actions/image-smoke"
SMOKE_JOBS = [
    ("build-oci-image.yml", "build"),
    ("assemble-oci-index.yml", "manifest"),
]
# The hook by its input, or by the variable a step's shell reads it from.
SMOKE_HOOK = re.compile(r"inputs\.smoke-test\b|\bUNTRUSTED_SMOKE\b")
# A list that is one step's `install` output and nothing else.
READ_LIST = re.compile(r"\$\{\{ (steps\.[\w-]+\.outputs\.install) \}\}")


def smoke_action() -> Job:
    """Read the image-smoke action's `runs`, whose steps read as a job's.

    Returns:
        The mapping `workflow_yaml.steps` takes.

    """
    path = CANON / ".github" / "actions" / "image-smoke" / "action.yml"
    return decoded.as_object(whole(path)["runs"], "runs")


def own_smokes(workflow: str, job_id: str, job: Job) -> list[str]:
    """Name each way a job runs the image smoke hook outside the action.

    A step's `if:` may ask whether there is a hook; any other field that
    names it hands it to that step.

    Returns:
        One line per step given the hook that is not the action's call,
        and one when no step calls the action.

    """
    steps = workflow_yaml.steps(job)
    found = [
        (
            f"{workflow} {job_id}: step '{field(s, 'name') or '?'}' is given the"
            f" image smoke hook; run it through {SMOKE_ACTION} (#2970)"
        )
        for s in steps
        if field(s, "uses") != SMOKE_ACTION
        and any(
            SMOKE_HOOK.search(value)
            for key, held in s.items()
            if key != "if"
            for value in scalars(held)
        )
    ]
    if SMOKE_ACTION not in [field(s, "uses") for s in steps]:
        found.append(f"{workflow} {job_id}: never calls {SMOKE_ACTION} (#2970)")
    return found


def smoke_install(runs: Job) -> list[str]:
    """Hold the action's install step to the laws of a release job's.

    Returns:
        One line when its list is not its reader's output, one when it
        restores a tool cache, and one when an empty list would run it,
        which installs the caller's whole config.

    """
    (install,) = mise_steps(runs)
    found = []
    if inputs(install).get("cache") != "false":
        found.append("image-smoke: its install does not set cache: false")
    listed = READ_LIST.fullmatch(inputs(install).get("install_args", ""))
    if listed is None:
        found.append("image-smoke: its install_args is not its reader's output")
    elif field(install, "if") != f"{listed.group(1)} != ''":
        found.append(
            "image-smoke: its install runs on an empty list, which installs"
            " the caller's whole config"
        )
    return found


@pytest.mark.parametrize(("workflow", "job_id"), SMOKE_JOBS)
def test_the_image_smoke_hook_runs_only_through_the_action(
    workflow: str, job_id: str
) -> None:
    """Both jobs that run the hook hand it to the one action."""
    assert own_smokes(workflow, job_id, load(workflow)[job_id]) == []


def test_a_hook_run_in_a_step_of_its_own_is_named() -> None:
    """Planted: the second job as it was, beside the action's call."""
    job = appended(
        load("assemble-oci-index.yml")["manifest"],
        {
            "name": "Planted",
            "env": {"UNTRUSTED_SMOKE": "${{ inputs.smoke-test }}"},
            "run": '"${UNTRUSTED_SMOKE}" "${IMAGE}@${INDEX}"',
        },
    )
    assert own_smokes("assemble-oci-index.yml", "manifest", job) == [
        (
            "assemble-oci-index.yml manifest: step 'Planted' is given the image"
            f" smoke hook; run it through {SMOKE_ACTION} (#2970)"
        )
    ]


def test_a_job_that_drops_the_action_is_named() -> None:
    """Planted: the hook's `if:` is left, and nothing runs it."""
    job = planted_job(
        "build-oci-image.yml", "build", f"uses: {SMOKE_ACTION}", "uses: ./x"
    )
    for step in workflow_yaml.steps(job):
        if field(step, "uses") == "./x":
            del step["with"]
    assert own_smokes("build-oci-image.yml", "build", job) == [
        f"build-oci-image.yml build: never calls {SMOKE_ACTION} (#2970)"
    ]


def test_the_action_installs_the_callers_rust_where_pinned() -> None:
    """The promise: Rust, optional, and no tool of the belt's."""
    assert installs(smoke_action()) == ([], [], ["rust"])
    assert smoke_install(smoke_action()) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"if": None},
            (
                "image-smoke: its install runs on an empty list, which installs"
                " the caller's whole config"
            ),
        ),
        (
            {"with": {"cache": False, "install_args": "rust"}},
            "image-smoke: its install_args is not its reader's output",
        ),
        (
            {"with": {"install_args": "${{ steps.pins.outputs.install }}"}},
            "image-smoke: its install does not set cache: false",
        ),
    ],
)
def test_a_planted_action_install_is_named(
    change: dict[str, object], message: str
) -> None:
    """Planted: the action's install step with each law broken once."""
    runs = smoke_action()
    (install,) = mise_steps(runs)
    install.update(change)
    assert smoke_install(runs) == [message]


def smoked(tmp_path: Path, mode: int, *, env: support.Env) -> tuple[int, str, str]:
    """Run the action's last step on a hook that prints its arguments.

    Returns:
        The status, stdout and stderr.

    """
    hook = tmp_path / "smoke.sh"
    hook.write_text("#!/usr/bin/env bash\nprintf '<%s>' \"$@\"\n")
    hook.chmod(mode)
    last = workflow_yaml.steps(smoke_action())[-1]
    done = subprocess.run(
        ["bash", "-c", field(last, "run"), "image-smoke"],
        cwd=tmp_path,
        env=env(
            GITHUB_ACTION_PATH=str(CANON / ".github" / "actions" / "image-smoke"),
            IMAGE="ghcr.io/o/r@sha256:1",
            UNTRUSTED_SMOKE="./smoke.sh",
        ),
        capture_output=True,
        text=True,
    )
    return done.returncode, done.stdout, done.stderr


def test_the_action_hands_the_hook_the_image(tmp_path: Path, env: support.Env) -> None:
    """The hook receives the image reference as its one argument."""
    assert smoked(tmp_path, 0o755, env=env) == (0, "<ghcr.io/o/r@sha256:1>", "")


def test_the_action_refuses_a_hook_that_is_not_executable(
    tmp_path: Path, env: support.Env
) -> None:
    """Refused by name, and never run."""
    assert smoked(tmp_path, 0o644, env=env) == (
        1,
        "",
        "::error::image-smoke: smoke-test ./smoke.sh is not executable\n",
    )


# belt/release/caller_pins.py is the canon's one reader of a caller's pins.
def test_no_other_reader_in_release_or_the_workflows() -> None:
    """Every script under release/ and every workflow, read whole."""
    root = CANON
    paths = [
        *sorted((root / "release").glob("*.sh")),
        *sorted((root / "release").glob("*.py")),
        *sorted((root / ".github" / "workflows").glob("*.yml")),
    ]
    found = [ln for p in paths for ln in readers(p, p.read_text(), root)]
    assert found == []


def test_a_planted_reader_is_named() -> None:
    """Planted: the inline reader the pgrx build carried before #1333."""
    path = WORKFLOWS / "build-pgrx-extension.yml"
    text = path.read_text() + (
        '          tools = t.get("tools", {})\n'
        '          pgrx = tools.get("cargo:cargo-pgrx", "")\n'
    )
    assert readers(path, text) == [
        (
            ".github/workflows/build-pgrx-extension.yml: reads a caller's"
            " mise config itself; read it through belt/release/caller_pins.py"
            " (#1333)"
        )
    ]


def test_the_pgrx_build_calls_the_reader() -> None:
    """The pgrx build's reader moved onto the helper, not merely deleted.

    The Release PR's derivation calls it in process (#2191), and
    test_generate_pgrx_upgrade.py's unpinned row reads its refusal.
    """
    text = (WORKFLOWS / "build-pgrx-extension.yml").read_text()
    assert "caller-pins" in repo_support.launched(text)


# The canon's helpers run under the belt's Python (#1543). The runner's
# python3 is pinned by nothing, and on 2026-11-18 it refused the belt's
# own 3.14 spelling in the registry helper and broke every image publish
# in the org. So a `run:` step starts a belt command one way only,
# `"${ORG_PYTHON}" -I <canon> <command>` (#2177), any other tracked
# helper as `"${ORG_PYTHON}" <helper.py>`, and the job has run the canon
# action, which installs that interpreter and exports it, before any
# step uses the name.
ACTIONS = CANON / ".github" / "actions"
ORG_PYTHON_START = re.compile(r'"\$\{ORG_PYTHON\}"\s+$')
INTERPRETER = re.compile(r"(?<![\w./$-])(python[\d.]*)\s+$")
COMMAND_POSITION = re.compile(r"(?:^|[;&|(]|\$\()\s*$")


def tracked_helpers() -> set[str]:
    """Name every tracked Python file by its file name.

    Returns:
        The names of the canon's tracked `*.py`.

    """
    return {Path(p).name for p in repo_support.tracked(CANON, "*.py")}


def spelled(name: str) -> str:
    """Spell a tracked helper the way a step runs it.

    Returns:
        `belt <command>` for a module of the belt package, else the
        file's own name.

    """
    command = name.removesuffix(".py").replace("_", "-")
    return f"belt {command}" if repo_support.command_module(command) else name


def started_how(before: str) -> str | None:
    """Say how a step starts what follows `before`, unless under ORG_PYTHON.

    Returns:
        With the runner's interpreter, or by its own first line; None
        under ORG_PYTHON, or where it is an argument.

    """
    if ORG_PYTHON_START.search(before):
        return None
    interpreter = INTERPRETER.search(before)
    if interpreter:
        return f"with the runner's {interpreter.group(1)}"
    if COMMAND_POSITION.search(before):
        return "by its own first line"
    return None


def line_starts(line: str, tracked: set[str]) -> list[tuple[str, str]]:
    """Find each tracked helper one line starts other than under ORG_PYTHON.

    A launcher start is the tree after `-I`, held to the
    interpreter before it. A helper path is a start where it stands in a
    command's place (a line's first word, or after `;`, `|`, `&`, `(`
    or `$(`), or after an interpreter's name. Anywhere else it is an
    argument.

    Returns:
        The helper, spelled as a step runs it, and how it is started.

    """
    found: list[tuple[str, str]] = []
    for launch in repo_support.LAUNCHED.finditer(line):
        command = typed_std.group(launch, 1) or ""
        if f"{command.replace('-', '_')}.py" not in tracked:
            continue
        how = started_how(line[: launch.start()].lstrip("'"))
        if how and "first line" not in how:
            found.append((f"belt {command}", how))
    for token in re.finditer(r"\S*\.py\b[\"']?", line):
        name = token.group(0).rstrip("\"')").rsplit("/", 1)[-1]
        if name not in tracked:
            continue
        how = started_how(line[: token.start()].lstrip("'"))
        if how:
            found.append((spelled(name), how))
    return found


def helper_starts(
    rel: str, job_id: str, job: Job, tracked: set[str], *, env: support.Env
) -> list[str]:
    """Name each step that starts a tracked helper but not under ORG_PYTHON.

    Returns:
        One line per such start, naming the file, job, step and helper.

    """
    out = []
    for step in workflow_yaml.steps(job):
        body = re.sub(r"\$\{\{.*?\}\}", "${{expr}}", field(step, "run"))
        body = code(body.replace("\\\n", " "), env=env)
        for line in body.splitlines():
            for name, how in line_starts(line, tracked):
                out.append(
                    f"{rel} {job_id}: step '{field(step, 'name') or '?'}' starts"
                    f' {name} {how}; run it as "${{ORG_PYTHON}}" {name} (#1543)'
                )
    return out


def uncanoned(rel: str, job_id: str, job: Job) -> list[str]:
    """Name a job that uses ORG_PYTHON before the canon action exports it.

    Returns:
        One line when a step names ORG_PYTHON and no earlier step runs
        `$/.github/actions/canon`; none otherwise.

    """
    canon = False
    for step in workflow_yaml.steps(job):
        if field(step, "uses") == "$/.github/actions/canon":
            canon = True
        elif any("ORG_PYTHON" in v for v in scalars(step)) and not canon:
            return [
                (
                    f"{rel} {job_id}: step '{field(step, 'name') or '?'}' uses"
                    " ORG_PYTHON and no step before it runs"
                    " $/.github/actions/canon, which exports it (#1543)"
                )
            ]
    return []


def interpreter_findings(
    texts: dict[str, str], tracked: set[str], *, env: support.Env
) -> list[str]:
    """Hold every workflow and action file to the one way to start a helper.

    Returns:
        Every red line, file by file.

    """
    out = []
    for rel, source in texts.items():
        document = parsed(source)
        if rel.startswith(".github/actions/"):
            runs = decoded.as_object(document["runs"], f"{rel} runs")
            out += helper_starts(rel, "runs", runs, tracked, env=env)
            continue
        for job_id, job in workflow_yaml.jobs(document).items():
            out += helper_starts(rel, job_id, job, tracked, env=env)
            out += uncanoned(rel, job_id, job)
    return out


def workflow_and_action_texts() -> dict[str, str]:
    """Read every workflow and action file the canon carries.

    Returns:
        Path relative to the canon -> text.

    """
    root = CANON
    workflows, actions = root / ".github" / "workflows", root / ".github" / "actions"
    paths = [*sorted(workflows.glob("*.yml")), *sorted(actions.glob("*/action.yml"))]
    return {str(p.relative_to(root)): p.read_text() for p in paths}


PLANTED_JOB = """jobs:
  build:
    runs-on: ubuntu-26.04
    steps:
      - name: Resolve the canon tree
        uses: $/.github/actions/canon
"""


# Every helper a workflow or action starts runs under ORG_PYTHON (#1543).
def test_every_helper_start_names_org_python(env: support.Env) -> None:
    """The tree: no step starts a tracked helper any other way."""
    assert (
        interpreter_findings(workflow_and_action_texts(), tracked_helpers(), env=env)
        == []
    )


def test_the_scan_reaches_the_helper_starts() -> None:
    """Not vacuous: the tree starts helpers under ORG_PYTHON, many times."""
    assert {"registry.py", "caller_pins.py", "verdict.py"} <= tracked_helpers()
    starts = sum(
        text.count('"${ORG_PYTHON}" ') for text in workflow_and_action_texts().values()
    )
    assert starts > MANY_STARTS


def test_the_runners_python3_is_named(env: support.Env) -> None:
    """Planted: the image publish's call before #1543."""
    text = PLANTED_JOB + (
        "      - name: Push the image\n"
        "        run: |\n"
        '          python3 -I "${ORG_CANON_DIR:?}" registry push'
        ' --image "${IMAGE}"\n'
    )
    assert interpreter_findings(
        {".github/workflows/x.yml": text}, {"registry.py"}, env=env
    ) == [
        (
            ".github/workflows/x.yml build: step 'Push the image' starts"
            " belt registry with the runner's python3; run it as"
            ' "${ORG_PYTHON}" belt registry (#1543)'
        )
    ]


def test_a_start_by_first_line_is_named(env: support.Env) -> None:
    """Planted: a helper executed by its own `#!` line, in both shapes."""
    text = PLANTED_JOB + (
        "      - name: Attach\n"
        "        run: .org-canon/belt/release/attach_publish.py\n"
        "      - name: Fetch\n"
        "        run: |\n"
        "          prev=$(.org-canon/belt/release/pgrx/previous_release.py fetch \\\n"
        '            --tag "${TAG}")\n'
    )
    assert interpreter_findings(
        {".github/workflows/x.yml": text},
        {"attach_publish.py", "previous_release.py"},
        env=env,
    ) == [
        (
            ".github/workflows/x.yml build: step 'Attach' starts"
            " belt attach-publish by its own first line; run it as"
            ' "${ORG_PYTHON}" belt attach-publish (#1543)'
        ),
        (
            ".github/workflows/x.yml build: step 'Fetch' starts"
            " belt previous-release by its own first line; run it as"
            ' "${ORG_PYTHON}" belt previous-release (#1543)'
        ),
    ]


def test_a_start_in_an_action_is_named(env: support.Env) -> None:
    """Planted: an action file is held as a workflow is."""
    text = (
        "name: x\nruns:\n  using: composite\n  steps:\n"
        "    - name: Derive\n      shell: bash\n"
        '      run: python3 "${GITHUB_ACTION_PATH}/derive.py"\n'
    )
    assert interpreter_findings(
        {".github/actions/x/action.yml": text}, {"derive.py"}, env=env
    ) == [
        (
            ".github/actions/x/action.yml runs: step 'Derive' starts"
            " derive.py with the runner's python3; run it as"
            ' "${ORG_PYTHON}" derive.py (#1543)'
        )
    ]


def test_org_python_before_the_canon_action_is_named(env: support.Env) -> None:
    """Planted: the name used where nothing has exported it yet."""
    text = (
        "jobs:\n  plan:\n    runs-on: ubuntu-26.04\n    steps:\n"
        "      - name: Plan\n"
        "        run: '\"${ORG_PYTHON}\" belt/release/matrix.py base-images'\n"
        "      - name: Resolve the canon tree\n"
        "        uses: $/.github/actions/canon\n"
    )
    assert interpreter_findings(
        {".github/workflows/x.yml": text}, {"matrix.py"}, env=env
    ) == [
        (
            ".github/workflows/x.yml plan: step 'Plan' uses ORG_PYTHON and no"
            " step before it runs $/.github/actions/canon, which exports it"
            " (#1543)"
        )
    ]


def test_an_argument_an_untracked_file_and_inline_code_are_not_starts(
    env: support.Env,
) -> None:
    """Only a tracked helper in a command's place is a start."""
    text = PLANTED_JOB + (
        "      - name: Others\n"
        "        run: |\n"
        "          git ls-files '*.py' | wc -l\n"
        "          ./caller-build.py --release\n"
        "          python3 -c 'print(1)'\n"
        '          "${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" gate-shard'
        " --helper registry.py\n"
        '          # python3 -I "${ORG_CANON_DIR:?}" registry tag\n'
    )
    assert (
        interpreter_findings(
            {".github/workflows/x.yml": text}, {"registry.py", "gate_shard.py"}, env=env
        )
        == []
    )


JOB_TOKENS = ("github.token", "secrets.GITHUB_TOKEN")
STELE_VERB = re.compile(r"(?<![\w/.:-])stele\s+[a-z]")
ORG_FLAG = re.compile(r"(?<![\w-])--org\b")


# A commented block header hides no body from these laws (#1837).
#
# Each header form is read by workflow_yaml, whose own rows hold them;
# this holds a start beneath one, and
# tests/unit/release/test_job_installs.py a commented header of its own.
def test_a_start_under_a_commented_header_is_named(env: support.Env) -> None:
    """Planted: a helper started in a commented-header body is red."""
    text = (
        "name: x\nruns:\n  using: composite\n  steps:\n"
        "    - name: Derive\n      shell: bash\n"
        "      run: | # zizmor: ignore[github-env]\n"
        '        python3 "${GITHUB_ACTION_PATH}/derive.py"\n'
    )
    assert interpreter_findings(
        {".github/actions/x/action.yml": text}, {"derive.py"}, env=env
    ) == [
        (
            ".github/actions/x/action.yml runs: step 'Derive' starts"
            " derive.py with the runner's python3; run it as"
            ' "${ORG_PYTHON}" derive.py (#1543)'
        )
    ]


def population_reads_on_job_token(texts: dict[str, str]) -> list[str]:
    """Name each stele `--org` step whose GH_TOKEN is the job token (#1602).

    A population read reconciles the declared population against the org
    listing; a job token lists only what its own repository sees, so the
    private member is never in it and the read refuses. The token a step
    holds is its own `env`, else its job's, else the workflow's.

    Returns:
        `workflow: job / step` per finding.

    """
    found = []
    for rel, source in sorted(texts.items()):
        document = parsed(source)
        for job_id, job in workflow_yaml.jobs(document).items():
            for step in workflow_yaml.steps(job):
                body = field(step, "run").splitlines()
                run = "\n".join(ln for ln in body if not ln.startswith("#"))
                if not (STELE_VERB.search(run) and ORG_FLAG.search(run)):
                    continue
                token = (
                    table(step, "env").get("GH_TOKEN")
                    or table(job, "env").get("GH_TOKEN")
                    or table(document, "env").get("GH_TOKEN")
                )
                if token and any(t in token for t in JOB_TOKENS):
                    found.append(f"{rel}: {job_id} / {field(step, 'name') or '?'}")
    return found


# A population read holds a token that sees the population (#1602).
def test_no_stele_org_step_reads_on_the_job_token() -> None:
    """The tree: every `stele ... --org` step holds a minted token."""
    root = CANON
    texts = {
        str(p.relative_to(root)): p.read_text()
        for p in sorted((root / ".github" / "workflows").glob("*.yml"))
    }
    assert population_reads_on_job_token(texts) == []


def test_the_scan_reaches_the_population_reads() -> None:
    """Not vacuous: the tree's population reads are all in view."""
    root = CANON
    texts = {
        str(p.relative_to(root)): p.read_text()
        for p in sorted((root / ".github" / "workflows").glob("*.yml"))
    }
    planted = {
        rel: text.replace("steps.token.outputs.token", "github.token")
        for rel, text in texts.items()
    }
    reads = population_reads_on_job_token(planted)
    assert (
        ".github/workflows/vex-attest.yml: plan / "
        "Resolve subjects from the products the statements name"
    ) in reads
    assert len(reads) >= JOB_TOKEN_READS


def test_the_job_token_is_named_at_every_level() -> None:
    """Planted: step, job and workflow env, and the secrets spelling."""
    run = (
        "        run: |\n"
        '          args=(--org "${OWNER}")\n'
        '          stele derive vex-subjects "${args[@]}"\n'
    )
    step = "    steps:\n      - name: Read\n"
    texts = {
        "a.yml": "jobs:\n  a:\n"
        + step
        + "        env:\n          GH_TOKEN: ${{ github.token }}\n"
        + run,
        "b.yml": "jobs:\n  b:\n    env:\n      GH_TOKEN: "
        "${{ secrets.GITHUB_TOKEN }}\n" + step + run,
        "c.yml": "env:\n  GH_TOKEN: ${{ github.token }}\njobs:\n  c:\n" + step + run,
        "d.yml": "env:\n  GH_TOKEN: ${{ github.token }}\njobs:\n  d:\n"
        + step
        + "        env:\n          GH_TOKEN: ${{ steps.token.outputs.token }}\n"
        + run,
        "e.yml": "jobs:\n  e:\n"
        + step
        + "        env:\n          GH_TOKEN: ${{ github.token }}\n"
        "        run: |\n          # stele level --org x\n"
        "          gh release list --org-less\n",
    }
    assert population_reads_on_job_token(texts) == [
        "a.yml: a / Read",
        "b.yml: b / Read",
        "c.yml: c / Read",
    ]


def mint_step(workflow: str, job_id: str) -> tuple[int, Step]:
    """Find a job's audit App mint step.

    Returns:
        The step's index in the job and the step.

    """
    found = [
        (i, s)
        for i, s in enumerate(workflow_yaml.steps(load(workflow)[job_id]))
        if "actions/create-github-app-token" in field(s, "uses")
    ]
    return found[0] if found else (-1, {})


VEX_GRANTS = {
    "permission-contents": "read",
    "permission-metadata": "read",
    "permission-attestations": "read",
}


# vex-attest's population read is granted three reads, no more (#1602).
def test_the_vex_attest_mint_names_three_reads() -> None:
    """Contents, metadata and attestations: no review history."""
    _, mint = mint_step("vex-attest.yml", "plan")
    assert {k: v for k, v in inputs(mint).items() if k.startswith("perm")} == VEX_GRANTS


# vex-attest's plan job mints the audit App's read token (#1602).
def test_the_plan_mints_before_the_step_that_reads() -> None:
    """The mint precedes the derivation, which holds its output."""
    at, mint = mint_step("vex-attest.yml", "plan")
    plan = workflow_yaml.steps(load("vex-attest.yml")["plan"])
    reads = [i for i, s in enumerate(plan) if field(s, "id") == "collect"]
    assert len(reads) == 1
    assert field(mint, "id") == "token"
    assert at < reads[0]
    assert table(plan[reads[0]], "env")["GH_TOKEN"] == MINTED


def test_the_mint_mirrors_the_audit_walks() -> None:
    """Same pin, same client and key, owner scope as the audit's mint."""
    _, mint = mint_step("vex-attest.yml", "plan")
    _, audit = mint_step("slsa.yml", "blast-radius")
    assert field(audit, "uses") == field(mint, "uses")
    keys = ("client-id", "private-key", "owner")
    assert {k: inputs(audit).get(k) for k in keys} == {
        k: inputs(mint).get(k) for k in keys
    }


def test_the_signing_jobs_never_see_the_token() -> None:
    """Only the plan job names the App or its token."""
    for job_id, job in load("vex-attest.yml").items():
        if job_id == "plan":
            continue
        values = "\n".join(scalars(job))
        assert "AUDIT_APP" not in values, job_id
        assert "steps.token" not in values, job_id


# Each environment's secrets, as the forge issues them (measured
# 2026-11-20: the repository and the organisation hold none of these).
ENVIRONMENT_SECRETS = {
    "audit": ("AUDIT_APP_PRIVATE_KEY", "AUDIT_TOKEN", "PACKAGES_TOKEN"),
    "source-attest": ("SOURCE_RULES_TOKEN",),
}


def environment(job: Job) -> str | None:
    """Read a job's `environment:`, in either of its two forms.

    Returns:
        The environment's name, or None where the job declares none.

    """
    declared = job.get("environment")
    if isinstance(declared, dict):
        return field(decoded.as_object(declared, "environment"), "name") or None
    return field(job, "environment") or None


def secrets_outside_environment(texts: dict[str, str]) -> list[str]:
    """Name each job that reads an environment's secret outside it (#1602).

    A secret that lives only in an environment is issued to a job that
    declares that environment, and to any other job as an empty string.

    Returns:
        `workflow: job reads SECRET outside environment ENV` per finding.

    """
    found: list[str] = []
    for rel, source in sorted(texts.items()):
        for job_id, job in workflow_yaml.jobs(parsed(source)).items():
            body = uncommented("\n".join(scalars(job)))
            has = environment(job)
            found.extend(
                f"{rel}: {job_id} reads {name} outside environment {env}"
                for env, names in ENVIRONMENT_SECRETS.items()
                for name in names
                if f"secrets.{name}" in body and has != env
            )
    return found


# A job reading an environment's secret declares it (#1602).
def test_every_job_declares_its_secrets_environment() -> None:
    """The tree: no tracked workflow reads a key it is not issued."""
    root = CANON
    texts = {
        rel: (root / rel).read_text()
        for rel in repo_support.tracked(root, ".github/workflows/*.yml")
    }
    assert secrets_outside_environment(texts) == []


def test_the_scan_reaches_the_environment_jobs() -> None:
    """Not vacuous: stripping every declaration names each reader."""
    root = CANON
    texts = {
        rel: re.sub(
            r"^    environment: .*\n",
            "",
            (root / rel).read_text(),
            flags=re.MULTILINE,
        )
        for rel in repo_support.tracked(root, ".github/workflows/*.yml")
    }
    found = secrets_outside_environment(texts)
    assert (
        ".github/workflows/vex-attest.yml: plan reads AUDIT_APP_PRIVATE_KEY"
        " outside environment audit"
    ) in found
    assert (
        ".github/workflows/source-attest.yml: claims reads"
        " SOURCE_RULES_TOKEN outside environment source-attest"
    ) in found
    assert len(found) >= CLAIMS_FOUND


def test_each_form_and_a_wrong_environment_are_read() -> None:
    """Planted: none, the wrong one, both forms, a comment."""
    step = "    steps:\n      - run: x\n        env:\n"
    key = "          K: ${{ secrets.AUDIT_TOKEN }}\n"
    texts = {
        "a.yml": "jobs:\n  a:\n" + step + key,
        "b.yml": "jobs:\n  b:\n    environment: publish\n" + step + key,
        "c.yml": "jobs:\n  c:\n    environment: audit # why\n" + step + key,
        "d.yml": "jobs:\n  d:\n    environment:\n      name: audit\n" + step + key,
        "e.yml": "jobs:\n  e:\n" + step + "        # secrets.AUDIT_TOKEN\n",
    }
    assert secrets_outside_environment(texts) == [
        "a.yml: a reads AUDIT_TOKEN outside environment audit",
        "b.yml: b reads AUDIT_TOKEN outside environment audit",
    ]


# The gate keeps coverage:check's reports from outside the tree (#1628).
#
# The reports were written into the checkout, where nothing ignores
# them and one `git add -A` commits them. The gate names a directory
# under the runner's temporary directory, and keeps that directory.
REPORTS = "${{ runner.temp }}/coverage-reports"


def test_the_gate_names_the_directory_its_artifact_keeps() -> None:
    """The run step's variable is the artifact step's path."""
    gate = workflow_yaml.steps(load("ci.yml")["gate"])
    runs = [s for s in gate if field(s, "run").strip() == RUN_LEG]
    keeps = [s for s in gate if inputs(s).get("name") == "coverage-reports"]
    assert len(runs) == 1
    assert len(keeps) == 1
    assert table(runs[0], "env").get("ORG_COVERAGE_REPORTS") == REPORTS
    assert inputs(keeps[0]).get("path") == REPORTS


def test_each_pgrx_leg_names_the_directory_its_artifact_keeps() -> None:
    """The leg's suite writes where its artifact step reads (#1656)."""
    leg = workflow_yaml.steps(load("ci.yml")["pgrx"])
    runs = [s for s in leg if field(s, "run").strip() == "mise run test:pgrx"]
    # The badge's report upload; the figures the release reads are
    # kept by a step of their own (#1692), held in CoverageFigures.
    keeps = [
        s
        for s in leg
        if "upload-artifact" in field(s, "uses")
        and inputs(s).get("name", "").startswith("coverage-reports")
    ]
    assert len(runs) == 1
    assert len(keeps) == 1
    assert table(runs[0], "env").get("ORG_COVERAGE_REPORTS") == REPORTS
    assert inputs(keeps[0]).get("path") == REPORTS
    assert inputs(keeps[0]).get("name") == "coverage-reports-pgrx-pg${{ matrix.major }}"


def test_the_badge_job_downloads_beside_the_checkout() -> None:
    """Every report artifact lands in the workspace, where the list reads it.

    The gate's and each pgrx leg's (#1656), merged: their file names
    never collide.
    """
    upload = workflow_yaml.steps(load("ci.yml")["coverage-upload"])
    fetch = [s for s in upload if "download-artifact" in field(s, "uses")]
    assert len(fetch) == 1
    assert inputs(fetch[0]).get("pattern") == "coverage-reports*"
    assert inputs(fetch[0]).get("merge-multiple") == "true"
    assert "path" not in inputs(fetch[0])


# THE GATE'S THREE LEGS (#1740). One job, a matrix over the legs, its
# setup written once; each leg runs its own belt task, and a step that
# belongs to one leg says so in its `if:`. The cache steps' legs are held
# in test_gate_caches.py beside the caches. The lint leg is several
# shards (#2049), each run by gate_shard.py; a once-per-gate lint step
# runs on the first. A split leg is a row per task and shard (#2160).
GATE_LEGS = ("lint", "test", "properties")
RUN_LEG = (
    '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" gate-shard run'
    ' "${LEG}" "${TASK}" "${SHARD}" "${OF}" "${FIRST}"'
)
# The row's name is the plan's (#2160): its leg, task and shard.
GATE_NAME = "gate (${{ matrix.label }})"
MATRIX = "${{ fromJSON(needs.plan.outputs.legs) }}"
LINT_ONLY = "matrix.task == 'ci:lint' && matrix.shard == 1"
TEST_ONLY = "matrix.leg == 'test' && matrix.task == 'ci:test'"
LEG_BOUND = {
    "A merge group is the pull request's current head": LINT_ONLY,
    "The title declares what the change breaks": LINT_ONLY,
    "The squash message is the PR title and body — hold it to the commit canon": (
        LINT_ONLY
    ),
    "Keep the coverage reports for the badge (default branch only)": TEST_ONLY,
    "Keep the coverage figures for the release": TEST_ONLY,
}


def flat(value: str) -> str:
    """Collapse a value's whitespace, as a folded scalar does.

    Returns:
        The value on one line.

    """
    return " ".join(value.split())


def matrix_findings(strategy: dict[str, object]) -> list[str]:
    """Hold the gate's matrix to the plan's (#2049).

    The rows are the plan job's, laid out by belt/gate_shard.py plan and
    held there by tests/unit/test_gate_shard.py: lint shards, then a row per
    test or properties task and per shard of one.

    Returns:
        One line when the matrix is anything but the plan's output.

    """
    if strategy.get("matrix") != MATRIX:
        return [f"gate: the matrix is not the plan's, {MATRIX}"]
    return []


def leg_findings(text: str) -> list[str]:
    """Hold ci.yml's gate to its three legs, and its readers to the matrix.

    Returns:
        One line per breach: the gate not a matrix of the three legs, its
        legs cancelling one another, its run step not this leg's task, a
        one-leg step run on every leg, a job output a matrix cannot keep,
        `ci` not needing the gate, and the badge job reading its output.

    """
    found = workflow_yaml.jobs(parsed(text))
    gate = found["gate"]
    strategy = decoded.as_object(gate.get("strategy") or {}, "strategy")
    out = matrix_findings(strategy)
    if strategy.get("fail-fast") is not False:
        out.append("gate: fail-fast is not false, so one red leg cancels the others")
    if field(gate, "name") != GATE_NAME:
        out.append("gate: its name does not carry the leg")
    if "outputs" in gate:
        out.append("gate: declares a job output, which one leg's result overwrites")
    gate_steps = workflow_yaml.steps(gate)
    runs = [s for s in gate_steps if field(s, "run").strip() == RUN_LEG]
    run_env = table(runs[0], "env") if len(runs) == 1 else {}
    if any(
        run_env.get(k) != f"${{{{ matrix.{k.lower()} }}}}"
        for k in ("LEG", "TASK", "SHARD", "OF")
    ):
        out.append(f"gate: no step runs `{RUN_LEG}` with LEG from the matrix")
    by_name = {field(s, "name"): s for s in gate_steps}
    for name, leg in LEG_BOUND.items():
        if leg not in flat(field(by_name.get(name, {}), "if")):
            out.append(f"gate: '{name}' runs on every leg, not only where {leg}")
    needs = found["ci"].get("needs")
    if not (needs == "gate" or (isinstance(needs, list) and "gate" in needs)):
        out.append("ci: does not need gate, so a red leg would not red ci / ci")
    if any("needs.gate." in v for v in scalars(found["coverage-upload"])):
        out.append("coverage-upload: reads a gate output, which a matrix cannot keep")
    return out


def ci_text() -> str:
    """Read ci.yml.

    Returns:
        The workflow as the tree holds it.

    """
    return (WORKFLOWS / "ci.yml").read_text()


def planted(old: str, new: str) -> str:
    """Replace, in the real ci.yml, text that must be there.

    Returns:
        The workflow with the first `old` replaced.

    Raises:
        AssertionError: `old` is not in the file, so the plant proves
            nothing.

    """
    text = ci_text()
    if old not in text:
        raise AssertionError(old)
    return text.replace(old, new, 1)


# The gate is three legs side by side (#1740).
def test_the_real_gate_conforms() -> None:
    """A matrix of the three, each one-leg step carrying its leg."""
    assert leg_findings(ci_text()) == []


def test_one_job_and_no_copies() -> None:
    """One matrix job, not three copied ones."""
    found = workflow_yaml.jobs(parsed(ci_text()))
    assert [j for j in found if j.startswith("gate-")] == []


def test_planted_breaches_are_named() -> None:
    """Each property broken once on the real file, by its message."""
    rows = [
        (
            "a static matrix",
            (f"      matrix: {MATRIX}\n", "      matrix:\n        leg: [lint]\n"),
            f"gate: the matrix is not the plan's, {MATRIX}",
        ),
        (
            "fail-fast on",
            (
                "      fail-fast: false\n      matrix:",
                "      fail-fast: true\n      matrix:",
            ),
            "gate: fail-fast is not false, so one red leg cancels the others",
        ),
        (
            "the plain name",
            (f"    name: {GATE_NAME}", "    name: gate"),
            "gate: its name does not carry the leg",
        ),
        (
            "the whole gate on every leg",
            (RUN_LEG, "mise run ci"),
            f"gate: no step runs `{RUN_LEG}` with LEG from the matrix",
        ),
        (
            "the title's check on every leg",
            (
                (
                    "${{ matrix.task == 'ci:lint' && matrix.shard == 1"
                    " && github.event_name == 'pull_request' }}"
                ),
                "${{ matrix.leg == 'lint' && github.event_name == 'pull_request' }}",
            ),
            (
                "gate: 'The title declares what the change breaks' runs on every"
                " leg, not only where matrix.task == 'ci:lint' && matrix.shard == 1"
            ),
        ),
        (
            "the squash check on every leg",
            (
                (
                    "${{ matrix.task == 'ci:lint' && matrix.shard == 1"
                    " && github.event_name == 'pull_request'\n"
                ),
                "${{ matrix.leg == 'lint' && github.event_name == 'pull_request'\n",
            ),
            (
                "gate: 'The squash message is the PR title and body — hold it to"
                " the commit canon' runs on every leg, not only where"
                " matrix.task == 'ci:lint' && matrix.shard == 1"
            ),
        ),
        (
            "the merge-group check on every leg",
            (
                (
                    "${{ matrix.task == 'ci:lint' && matrix.shard == 1"
                    " && github.event_name == 'merge_group' }}"
                ),
                "${{ matrix.leg == 'lint' && github.event_name == 'merge_group' }}",
            ),
            (
                "gate: 'A merge group is the pull request's current head' runs on"
                " every leg, not only where"
                " matrix.task == 'ci:lint' && matrix.shard == 1"
            ),
        ),
        (
            "the badge reports from every leg",
            (
                (
                    "${{ matrix.leg == 'test' && matrix.task == 'ci:test'"
                    " && github.event_name == 'push'"
                ),
                "${{ matrix.leg == 'test' && github.event_name == 'push'",
            ),
            (
                "gate: 'Keep the coverage reports for the badge (default branch"
                " only)' runs on every leg, not only where"
                " matrix.leg == 'test' && matrix.task == 'ci:test'"
            ),
        ),
        (
            "the release figures from every leg",
            (
                (
                    "${{ matrix.leg == 'test' && matrix.task == 'ci:test'"
                    " && (github.event_name == 'merge_group'"
                ),
                "${{ matrix.leg == 'test' && (github.event_name == 'merge_group'",
            ),
            (
                "gate: 'Keep the coverage figures for the release' runs on every"
                " leg, not only where matrix.leg == 'test'"
                " && matrix.task == 'ci:test'"
            ),
        ),
        (
            "a job output",
            (
                "    timeout-minutes: 30\n    env:\n      # Both checkouts",
                (
                    "    timeout-minutes: 30\n    outputs:\n      x: y\n"
                    "    env:\n      # Both checkouts"
                ),
            ),
            "gate: declares a job output, which one leg's result overwrites",
        ),
        (
            "ci without the gate",
            (
                "      - gate\n      - test-platform\n      - pgrx\n",
                "      - test-platform\n      - pgrx\n",
            ),
            "ci: does not need gate, so a red leg would not red ci / ci",
        ),
        (
            "the badge reading an output",
            (
                "      ${{ !cancelled() && needs.ci.result == 'success'\n",
                (
                    "      ${{ !cancelled() && needs.ci.result == 'success'\n"
                    "      && needs.gate.outputs.coverage-reports != ''\n"
                ),
            ),
            "coverage-upload: reads a gate output, which a matrix cannot keep",
        ),
    ]
    for _label, (old, new), message in rows:
        assert [message] == leg_findings(planted(old, new))


# A default-branch test compares the ref with the event's own name for
# it, `format('refs/heads/{0}', github.event.repository.default_branch)`,
# never with a literal: a repository whose default branch is not `main`
# would run the gate and silently skip what those steps keep (#1693).
# A literal tag or pull ref is not a branch and is not matched.
REF = r"github\.ref(?:_name)?"
LITERAL_BRANCH = re.compile(
    rf"(?P<ref>{REF})\s*[!=]=\s*'(?P<a>[^']*)'"
    rf"|'(?P<b>[^']*)'\s*[!=]=\s*(?P<fer>{REF})"
)
IF_KEY = re.compile(r"^(?P<lead>\s*(?:-\s+)?)if:")


def is_branch(ref: str, literal: str) -> bool:
    """Say whether a literal compared with a ref names a branch.

    Returns:
        True for `refs/heads/...` against github.ref, or any literal
        against github.ref_name.

    """
    if ref == "github.ref_name":
        return True
    return literal.startswith("refs/heads/")


def literal_branches(label: str, text: str) -> list[str]:
    """Name each `if:` line comparing the ref with a literal branch name.

    An `if:` runs on from its key through every following line indented
    deeper than the key, so a folded condition is read whole and the
    line named is the one carrying the literal.

    Returns:
        One `<label>:<line>` entry per offending line, in file order.

    """
    found: list[str] = []
    depth = -1
    for number, line in enumerate(text.splitlines(), start=1):
        indent = len(line) - len(line.lstrip())
        key = IF_KEY.match(line)
        if key:
            depth = len(key["lead"])
        elif line.strip() and indent <= depth:
            depth = -1
        if depth < 0:
            continue
        for match in LITERAL_BRANCH.finditer(line):
            ref = match["ref"] or match["fer"]
            literal = match["a"] if match["ref"] else match["b"]
            if is_branch(ref, literal):
                found.append(f"{label}:{number}")
                break
    return found


# No `if:` tests for the default branch by a literal name (#1693).
PUSH = "      - name: x\n        if: ${{ github.event_name == 'push' && %s }}\n"


def test_no_workflow_or_template_names_the_branch() -> None:
    """Every workflow and workflow template, read whole."""
    root = CANON
    paths = sorted(
        path
        for home in (root / ".github" / "workflows", root / "workflow-templates")
        for pattern in ("*.yml", "*.yaml")
        for path in home.glob(pattern)
    )
    found = [
        hit
        for path in paths
        for hit in literal_branches(str(path.relative_to(root)), path.read_text())
    ]
    assert found == []


def test_a_literal_ref_is_refused_by_line() -> None:
    """The form ci.yml carried at three sites before #1693."""
    text = "jobs:\n" + PUSH % "github.ref == 'refs/heads/main'"
    assert literal_branches("x.yml", text) == ["x.yml:3"]


def test_a_literal_ref_name_is_refused() -> None:
    """The short name is the same test."""
    text = "jobs:\n" + PUSH % "github.ref_name == 'main'"
    assert literal_branches("x.yml", text) == ["x.yml:3"]


def test_the_literal_first_and_not_equal_are_refused() -> None:
    """Operand order and the operator do not change what is named."""
    text = "jobs:\n" + PUSH % "'refs/heads/trunk' != github.ref"
    assert literal_branches("x.yml", text) == ["x.yml:3"]


def test_a_folded_condition_names_the_literal_line() -> None:
    """The coverage-upload job's shape: the literal three lines down."""
    text = (
        "jobs:\n  up:\n    if: >-\n      ${{ !cancelled()\n"
        "      && github.event_name == 'push'\n"
        "      && github.ref == 'refs/heads/main' }}\n"
        "    runs-on: ubuntu-26.04\n"
    )
    assert literal_branches("x.yml", text) == ["x.yml:6"]


def test_the_default_branch_form_is_allowed() -> None:
    """The event's own name for the branch."""
    text = "jobs:\n" + PUSH % (
        "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
    )
    assert literal_branches("x.yml", text) == []


def test_a_tag_literal_is_not_a_branch() -> None:
    """A tag ref is not a default-branch test."""
    text = "jobs:\n" + PUSH % "github.ref != 'refs/tags/v1'"
    assert literal_branches("x.yml", text) == []


def test_an_identity_string_outside_an_if_is_not_matched() -> None:
    """The source-attest identity is a signed name, not a condition."""
    text = (
        "env:\n  ID: x.yml@refs/heads/main\n"
        "  REF: ${{ github.ref == 'refs/heads/main' }}\n"
        "jobs:\n" + PUSH % "true"
    )
    assert literal_branches("x.yml", text) == []
