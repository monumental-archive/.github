"""The Python leg of `audit:mutants`: would the suite fail? (#1354, #2177).

mutmut mutates a copy of the repository's package in `mutants/`, keeps
its own map of which tests reach which function from one baseline run,
and judges each mutant by those tests alone. A mutant the tests still
pass is a SURVIVOR, and a survivor is a named function to fix. The
measure is no unexplained survivor, never a score (#1336): delete code
it proves redundant, kill it with an assertion, or (the code must stay
and no input can tell) exclude its line with a reason at the site.

ADOPTION IS MUTMUT'S OWN CONFIGURATION, tracked at the repository's
root: a `[mutmut]` section in `setup.cfg`, the one file
`lint:test-adoption` names. Without one the leg skips clean, by name.
mutmut reads the section itself, and the leg reads only what is
mutated (`source_paths`). The section names the rest, each the
repository's own fact (#2706): the tests that judge the package
(`pytest_add_cli_args_test_selection`), its unit suite, never a row
that tests the repository as a tree; the tracked top-level paths those
rows read beside the package (`also_copy`); and, where it runs them
under xdist, mutmut's two whole-selection passes' arguments
(`pytest_add_cli_args_stats_run`, `pytest_add_cli_args_clean_run`).
mutmut's defaults are its maximum (`mutate_only_covered_lines` false,
`max_stack_depth` -1, nothing excluded, no `type_check_command`). The
org writes every repository's section, so the leg does not police it.

THE BELT ADDS ONE THING, its pytest configuration. mutmut runs as
`python -m mutmut` in the belt's pytest environment, with
`PYTEST_ADDOPTS`, pytest's own variable for extra arguments, holding
the caller's value, if any, then `-c` and the belt's
`mise/pytest.toml`: every pytest run mutmut makes reads it, and the
tree's place, which differs per machine, is never written in a
repository's file. Nothing is added to the import path, and nothing of
mutmut's own is reached into: its copy is `mutants/`, made and run as
mutmut makes and runs it, and a repository's unit rows, run there,
import the mutated package from it.

EVERY EXCLUSION CARRIES ITS REASON, the line form only
(belt/mutation_pragmas.py): a pragma with no reason, or a region form
(`block`, `start`, `end`), is red before anything runs.

THE VERDICT. A timeout is killed, as in the Rust and Go legs (#2672):
the suite noticed, by hanging. mutmut's limit is CPU time,
`(estimated test time + 1) * 15 * 2`, so a loaded runner cannot trip
it, and a mutant that only slows the code needs about thirty times the
tests' own time. A survivor is red by its module and function; a
mutant no test reaches in process (`no tests`) is red by name, since
belt logic is tested in process, and a call in a child is never
linked to a mutant (#2177); so is every other outcome that is not a
kill (`suspicious`, `segfault`, `not checked`). A run that lists no
mutant is red.

ONE COMMAND, ONE DIRECTORY, THREE USES (#2698). mutmut remembers what
it judged in `mutants/` and, between runs, re-tests only the mutants
of functions whose source changed, and those whose tests changed. So
the leg is mutmut's own incremental setup, `mutmut run` with no
pattern every time:

- weekly (`audit:mutants`, repo-mutants.yml): `mutants/` deleted first,
  every mutant judged. It is the run that re-judges what a kept state
  keeps on purpose: mutmut's `on_dependency_change` is left at its
  default, `warn`, so a changed data file or `conftest.py` keeps it;
- the gate (`test:python-mutants`, `gate`): ci.yml's job restores the
  base's `mutants/` and the leg runs on the head. Nothing restored, it
  first checks out the base and runs there (`mutants/` is untracked
  and survives the checkout back), so there is one path after that. The
  same job saves `mutants/` on a push to the default branch, the state
  every later change is measured from;
- `state`: the two halves of the cache key ci.yml names that state by,
  the pytest environment (belt/pytest_env.py's `key`) and the base.

THE BASE is a merge group's `base_sha` and a push's `before`, each read
from the event file by belt/queue_head.py, the reader `lint:commits`
uses; anything else, a pull request's merge commit or a clone, is
measured from where it left origin/main, its merge base.

THE GATE JUDGES WHAT THE CHANGE DID (`changed`), and nothing else in
the package: every mutant of a module whose file the change holds (the
files the tree mutmut mutates differs in from the base; a file outside
the package names no mutant's module), so a touched module's standing
survivors come with it; and every mutant whose status after
the run is not its status before, or that the state did not hold. Both
statuses are mutmut's own list, `mutmut results --all true`, read
before and after the run; the leg reads no file of mutmut's. The weekly
run judges the whole list through the same `verdict`.

    belt mutants-python adopted      `adopted=true|false`, for GITHUB_OUTPUT
    belt mutants-python state        `environment=` and `base=`, likewise
    belt mutants-python gate         judge what the change did
    belt mutants-python              judge every mutant, from nothing
"""

from __future__ import annotations

import argparse
import configparser
import os
import re
import shlex
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

from belt import (
    decoded,
    findings,
    mutation_pragmas,
    pytest_env,
    pytest_run,
    queue_head,
    typed_std,
)
from belt.tracked import has, tracked

# The subject of the leg's own findings.
LEG = "python"
SETUP = "setup.cfg"
COPY = "mutants"
KILLED = frozenset({"killed", "timeout"})
EXIT_RED = 1
# One result line of `mutmut results --all true`.
RESULT = re.compile(r"\s*(\S+): (.+)")
# A mutant's name: its module, then mutmut's key for its function
# (`x_<function>`, or `xǁ<class>ǁ<method>`), then its number.
MUTANT = re.compile(r"(?P<module>.+)\.x[_ǁ](?P<function>[^.]+)__mutmut_[0-9]+")


def label() -> str:
    """Name the leg under the task that runs it.

    Returns:
        `<task>: python`, so a finding's subject is the leg.

    """
    return f"{findings.task_name()}: python"


def configuration() -> tuple[str, dict[str, str]] | None:
    """Read the repository's tracked `setup.cfg` [mutmut] section.

    Returns:
        The file and its keys (each value as text), or None when the
        repository tracks no section.

    Raises:
        findings.RefusedError: the file does not parse.

    """
    if not has(SETUP):
        return None
    parser = configparser.ConfigParser()
    try:
        parser.read_string(decoded.load_text(Path(SETUP).read_bytes()))
    except (OSError, configparser.Error) as bad:
        raise findings.RefusedError(
            f"{SETUP} does not parse: {bad}", subject=LEG
        ) from bad
    if not parser.has_section("mutmut"):
        return None
    return SETUP, dict(parser.items("mutmut"))


def source_paths(keys: dict[str, str]) -> list[str]:
    """Read what the repository mutates, as mutmut reads it.

    The value is a list one path a line: configparser has stripped
    each line, and mutmut drops the empty ones and keeps each other
    line whole.

    Returns:
        Each source path.

    """
    return [line for line in keys.get("source_paths", "").split("\n") if line]


def module_of(path: str) -> str:
    """Name the module a file under a source path is.

    Returns:
        Its dotted name; a package's `__init__` is the package.

    """
    parts = list(Path(path).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def function_of(name: str) -> tuple[str, str]:
    """Split a mutant's name into its module and its function.

    Returns:
        The module and the function, a method as `Class.method`.

    """
    found = MUTANT.fullmatch(name)
    if found is None:
        return name, ""
    module = typed_std.required(found, "module")
    function = typed_std.required(found, "function")
    return module, function.replace("ǁ", ".")


def listed(text: str) -> dict[str, str]:
    """Read `mutmut results --all true`: every mutant mutmut generated.

    Returns:
        Each mutant's status, by name.

    """
    out: dict[str, str] = {}
    for line in text.splitlines():
        found = RESULT.fullmatch(line)
        if found:
            out[typed_std.required(found, 1)] = typed_std.required(found, 2).strip()
    return out


def changed(
    before: dict[str, str], after: dict[str, str], modules: set[str]
) -> dict[str, str]:
    """Keep the mutants a change answers for (#2698).

    Returns:
        Each mutant after the run that is in a module the change holds,
        or whose status the run changed, or that the state did not
        hold, with its status after the run.

    """
    return {
        name: status
        for name, status in after.items()
        if function_of(name)[0] in modules or before.get(name) != status
    }


def verdict(judged: dict[str, str]) -> list[tuple[str, str, list[str]]]:
    """Judge the mutants.

    Returns:
        One finding per refused outcome: its subject, message and the
        mutants it names, survivors by module and function.

    """
    survivors: dict[str, list[str]] = defaultdict(list)
    others: dict[str, list[str]] = defaultdict(list)
    for name, status in sorted(judged.items()):
        if status in KILLED:
            continue
        if status == "survived":
            module, function = function_of(name)
            survivors[f"{module}.{function}"].append(name)
        else:
            others[status].append(name)
    out = [
        (where, f"{len(names)} mutant(s) survived", names)
        for where, names in sorted(survivors.items())
    ]
    for status, names in sorted(others.items()):
        reason = (
            "no test reaches them in process"
            if status == "no tests"
            else "an outcome that is not a kill"
        )
        out.append(("", f"{len(names)} mutant(s) {status}: {reason}", names))
    return out


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run one git command in the checkout and capture it.

    Returns:
        The finished process.

    """
    return subprocess.run(["git", *args], capture_output=True, text=True)


def named_base() -> str:
    """Read the base as the run names it.

    Returns:
        A merge group's `base_sha`, a push's `before`, else where HEAD
        left origin/main.

    Raises:
        findings.RefusedError: the event file names no base, or there
            is no origin/main to leave.

    """
    event = os.environ.get("GITHUB_EVENT_NAME")
    if event == "merge_group":
        return queue_head.group().base
    if event == "push":
        return queue_head.before()
    done = git("merge-base", "origin/main", "HEAD")
    if done.returncode:
        msg = (
            "HEAD has no merge base with origin/main, so the change"
            f" has no base to be measured from: {done.stderr.strip()}"
        )
        raise findings.RefusedError(msg, subject=LEG)
    return done.stdout.strip()


def base() -> str:
    """Name the commit the change is measured from, whole.

    Returns:
        The base's full commit id.

    Raises:
        findings.RefusedError: the event names no base, the base is not
            in the checkout, or there is no origin/main to leave.

    """
    named = named_base()
    done = git("rev-parse", f"{named}^{{commit}}")
    if done.returncode:
        msg = f"the base commit {named} is not in the checkout"
        raise findings.RefusedError(msg, subject=LEG)
    return done.stdout.strip()


def adopted() -> int:
    """Print whether the repository adopts the leg, for GITHUB_OUTPUT.

    Returns:
        0.

    """
    print(f"adopted={'true' if configuration() else 'false'}")
    return 0


def state() -> int:
    """Print what ci.yml names the base's state by, for GITHUB_OUTPUT.

    Returns:
        0; a refusal is the launcher's to write.

    """
    environment = pytest_env.key(label())
    named = base()
    print(f"environment={environment}")
    print(f"base={named}")
    return 0


def mutmut(venv: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run mutmut in the pytest environment, every pytest run under the belt's config.

    Returns:
        The finished process; `results` is read from its output.

    """
    given = shlex.split(os.environ.get("PYTEST_ADDOPTS", ""))
    added = shlex.join([*given, "-c", str(pytest_run.CONFIG)])
    return subprocess.run(
        [venv, "-m", "mutmut", *args],
        env=os.environ | {"PYTEST_ADDOPTS": added},
        capture_output=args[0] == "results",
        text=True,
    )


def adoption() -> list[str] | None:
    """Read what the repository adopts, and hold it to the leg's rules.

    Returns:
        The tracked Python files under the source paths, or None when
        the repository adopts nothing.

    Raises:
        findings.RefusedError: the configuration does not parse, or
            names nothing to mutate.

    """
    found = configuration()
    if found is None:
        return None
    name, keys = found
    sources = source_paths(keys)
    if not sources:
        raise findings.RefusedError(
            f"{name} [mutmut] names no source_paths", subject=LEG
        )
    return tracked(*(str(Path(s) / "*.py") for s in sources))


def prepare() -> list[str] | None:
    """Read the adoption and hold it to the leg's rules, before anything runs.

    A refused tree still says the tool it lacks (#2500): every refusal
    is said at once, the pytest environment's last.

    Returns:
        The tracked Python files under the source paths, or None when
        the repository adopts nothing.

    Raises:
        ExceptionGroup: each refusal, a `findings.RefusedError`, in the
            order found.

    """
    refused: list[findings.RefusedError] = []
    try:
        files = adoption()
    except findings.RefusedError as refusal:
        refused.append(refusal)
    else:
        if files is None:
            return None
        if mutation_pragmas.main(files) != 0:
            refused.append(
                findings.RefusedError(
                    "a pragma above is refused; nothing was mutated", subject=LEG
                )
            )
        if tracked(f"{COPY}/"):
            refused.append(
                findings.RefusedError(
                    f"{COPY}/ is tracked; mutmut writes its copy there", subject=LEG
                )
            )
        if not refused:
            return files
    try:
        pytest_env.python(label())
    except findings.RefusedError as missing:
        refused.append(missing)
    raise ExceptionGroup(label(), refused)


def run(venv: str) -> dict[str, str]:
    """Run mutmut in the copy, and list every mutant it holds.

    Returns:
        Each mutant's status, by name.

    Raises:
        findings.RefusedError: mutmut's run failed, or it lists no mutant.

    """
    done = mutmut(venv, "run")
    if done.returncode != 0:
        msg = f"mutmut run exited {done.returncode}; see above"
        raise findings.RefusedError(msg, subject=LEG)
    every = statuses(venv)
    if not every:
        raise findings.RefusedError("mutmut generated no mutant", subject=LEG)
    return every


def statuses(venv: str) -> dict[str, str]:
    """List every mutant the copy holds, and its status.

    Returns:
        Each mutant's status, by name; empty with no copy.

    """
    return listed(
        mutmut(
            venv,
            "results",
            "--all",
            "true",  # pragma: no mutate -- click reads a bool's word in any case
        ).stdout
    )


def built(venv: str, measured: str) -> None:
    """Build the base's state: mutmut run with the base checked out.

    Raises:
        findings.RefusedError: a checkout fails, or the base's run does.

    """
    print(
        f"{label()}: no state kept; building it on the base {measured}",
        flush=True,  # pragma: no mutate -- it orders the line before mutmut's in a piped log; pytest's capture writes through, so no row can tell
    )
    away = git("checkout", measured)
    if away.returncode:
        msg = f"the base {measured} cannot be checked out: {away.stderr.strip()}"
        raise findings.RefusedError(msg, subject=LEG)
    try:
        run(venv)
    finally:
        back = git("checkout", "-")
    if back.returncode:
        msg = f"the head cannot be checked out again: {back.stderr.strip()}"
        raise findings.RefusedError(msg, subject=LEG)


def gate(venv: str) -> dict[str, str]:
    """Judge what the change did, from the base's state.

    Returns:
        The mutants the change answers for, with their status.

    """
    measured = base()
    if not Path(COPY).is_dir():
        built(venv, measured)
    before = statuses(venv)
    after = run(venv)
    diff = git("diff", "--name-only", "-z", measured)
    modules = {module_of(f) for f in diff.stdout.split("\0") if f.endswith(".py")}
    judged = changed(before, after, modules)
    print(f"{label()}: the change answers for {len(judged)} of {len(after)} mutant(s)")
    for name in sorted(judged):
        print(f"  {name}: {judged[name]}")
    return judged


def weekly(venv: str) -> dict[str, str]:
    """Judge every mutant, from nothing.

    Returns:
        Every mutant, with its status.

    """
    shutil.rmtree(COPY, ignore_errors=True)
    return run(venv)


def leg(judging: str | None) -> int:
    """Run the leg, weekly or in the gate.

    Returns:
        0 when every mutant judged was killed or the leg skips, 1
        otherwise: `belt mutants` names a red leg by it; a refusal is
        the launcher's to write.

    """
    if prepare() is None:
        print(f"{label()}: no mutmut configuration tracked ({SETUP} [mutmut]), skipped")
        return 0
    venv = pytest_env.python(label())
    judged = gate(venv) if judging == "gate" else weekly(venv)
    killed = sum(1 for s in judged.values() if s in KILLED)
    red = verdict(judged)
    for subject, message, names in red:
        findings.finding(subject, message, names)
    print(f"{label()}: {len(judged)} mutant(s), {killed} killed")
    return EXIT_RED if red else 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None


def main(argv: list[str]) -> int:
    """Run the leg, or say what the workflow needs to know.

    Returns:
        The leg's status; 2 for a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-python",
        description="Judge the Python mutants, weekly or in the gate",
    )
    modes = parser.add_subparsers(dest="mode")
    modes.add_parser("adopted", help="print whether the tree adopted mutation")
    modes.add_parser("state", help="print what the base's state is named by")
    modes.add_parser("gate", help="judge what the change did")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    if args.mode == "adopted":
        return adopted()
    if args.mode == "state":
        return state()
    return leg(args.mode)
