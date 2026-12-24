"""The Python mutation leg: would the suite fail? (#1354, #2177, #2698).

mutmut mutates a copy of the repository's package in `mutants/`, keeps
its own map of which tests reach which function from one baseline run,
and judges each mutant by those tests alone. A mutant the tests still
pass is a SURVIVOR, and a survivor is a named function to fix. The
measure is no unexplained survivor, never a score (#1336): delete code
it proves redundant, kill it with an assertion, or (the code must stay
and no input can tell) exclude its line with a reason at the site.

ADOPTION IS MUTMUT'S OWN CONFIGURATION, tracked at the repository's
root: a `[mutmut]` section in `setup.cfg`. Without one the leg skips
clean, by name; `adoption` is the one test of it, and
`lint:test-adoption` and repo-mutants.yml ask it (#2895).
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
kill (`suspicious`, `segfault`, `not checked`). A timeout is counted
among the killed.

A SURVIVOR'S CHANGE IS SHOWN (#3067): under the finding that names it,
what `mutmut show` prints, the mutant's diff, on the finding's own
stream so nothing comes between them. A survivor alone: a `no tests`
mutant's remedy is a row that reaches the function, whatever the
mutant changed. A `mutmut show` that fails is a finding naming the
mutant, and the rest of the verdict is still written.

TWO USES, ONE VERDICT. `audit:mutants` is mutmut's one run over the
package, weekly: every mutant it lists is judged, and a list that names
none is red. The gate (`gate`, `test:python-mutants`, #2698) judges what
a change touches, BY FILE AND NOT BY LINE: mutmut takes patterns of
mutants' names, which hold a module and a function and no line, so every
mutant of a file the change touches is judged, and a survivor anywhere
in it is red whoever wrote it. The files are the adopted ones
belt/mutation_diff.py's `changed` names. The gate's plan asks `runners`
first, and starts none for a change that touches none of them (#3059).
Neither use is sharded: every share would build its own copy and pay the
baseline run again.

A TOUCHED MODULE MAY HOLD NO MUTANT (#2405): one with no function has
none, and mutmut refuses a run whose patterns match none, exit 1. Its
list (`mutmut results --all true`) still names every mutant it
generated, and it has no command that lists them before a run. So the
gate reads the list whatever the run's exit: one that names mutants,
none of them a touched module's, is green, by name. Any other is judged
by the run's exit and then the verdict.

mutmut's own limit on a mutant stands in the gate too: it is CPU time,
so it does not depend on how loaded the runner is.

    belt mutants-python      judge every mutant
    belt mutants-python gate judge the files a change touches
"""

from __future__ import annotations

import argparse
import configparser
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from belt import (
    decoded,
    findings,
    mutation_diff,
    mutation_pragmas,
    pytest_env,
    pytest_run,
    typed_std,
)
from belt.mutation_diff import label
from belt.skipped import Skip, skipped
from belt.tracked import has, tracked

# The leg's language: the subject of its findings, as its label names it.
LANGUAGE = "python"
SETUP = "setup.cfg"
COPY = "mutants"
KILLED = frozenset({"killed", "timeout"})
SURVIVED = "survived"
EXIT_RED = 1
# One result line of `mutmut results --all true`.
RESULT = re.compile(r"\s*(\S+): (.+)")
# A mutant's name: its module, then mutmut's key for its function
# (`x_<function>`, or `xǁ<class>ǁ<method>`), then its number.
MUTANT = re.compile(r"(?P<module>.+)\.x[_ǁ](?P<function>[^.]+)__mutmut_[0-9]+")


def configuration() -> dict[str, str] | Skip:
    """Read the repository's tracked `setup.cfg` [mutmut] section.

    Returns:
        Its keys (each value as text), or the skip where the repository
        tracks no section.

    Raises:
        findings.RefusedError: the file does not parse.

    """
    parser = configparser.ConfigParser()
    if has(SETUP):
        try:
            parser.read_string(decoded.load_text(Path(SETUP).read_bytes()))
        except (OSError, configparser.Error) as bad:
            raise findings.RefusedError(
                f"{SETUP} does not parse: {bad}", subject=LANGUAGE
            ) from bad
    if not parser.has_section("mutmut"):
        return Skip(f"no mutmut configuration tracked ({SETUP} [mutmut])")
    return dict(parser.items("mutmut"))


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


def patterns(modules: list[str]) -> list[str]:
    """Name each module's mutants as mutmut matches them.

    A mutant is `<module>.x<mangled function>__mutmut_<n>`, so the
    pattern reaches one module's functions and none of a submodule's.

    Returns:
        One pattern per module.

    """
    return [f"{m}.x*" for m in modules]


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


def results(every: dict[str, str], modules: list[str]) -> dict[str, str]:
    """Keep the mutants of some modules, each for its exact module.

    Returns:
        Each of the modules' mutants' status, by name.

    """
    mine = set(modules)
    return {n: s for n, s in every.items() if function_of(n)[0] in mine}


def verdict(judged: dict[str, str]) -> list[tuple[str, str, list[str]]]:
    """Judge each mutant by its status.

    Returns:
        One finding per refused outcome: its subject, message and the
        mutants it names, survivors by module and function.

    """
    survivors: dict[str, list[str]] = defaultdict(list)
    others: dict[str, list[str]] = defaultdict(list)
    for name, status in sorted(judged.items()):
        if status in KILLED:
            continue
        if status == SURVIVED:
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


def environment() -> dict[str, str]:
    """Put every pytest run mutmut makes under the belt's configuration.

    Returns:
        The environment mutmut is started in.

    """
    given = shlex.split(os.environ.get("PYTEST_ADDOPTS", ""))
    added = shlex.join([*given, "-c", str(pytest_run.CONFIG)])
    return os.environ | {"PYTEST_ADDOPTS": added}


def mutate(venv: str, modules: list[str]) -> int:
    """Run mutmut on these modules' mutants, its output the job's log.

    No module named is every mutant, as mutmut reads a run with no
    pattern.

    Returns:
        The run's exit status.

    """
    argv = [venv, "-m", "mutmut", "run", *patterns(modules)]
    sys.stdout.flush()
    return subprocess.run(argv, env=environment()).returncode


def listing(venv: str) -> str:
    """Ask mutmut for its list, every mutant it generated.

    Returns:
        What `mutmut results --all true` prints.

    """
    argv = [venv, "-m", "mutmut", "results", "--all", "true"]
    return subprocess.run(argv, capture_output=True, text=True).stdout


def show(venv: str, name: str) -> None:
    """Print one mutant's diff as mutmut prints it, where findings go.

    Raises:
        findings.RefusedError: mutmut cannot show the mutant, its own
            words above.

    """
    argv = [venv, "-m", "mutmut", "show", name]
    status = subprocess.run(argv, stdout=sys.stderr).returncode
    if status != 0:
        raise findings.RefusedError(
            f"mutmut show {name} exited {status}; see above", subject=LANGUAGE
        )


def report(venv: str, judged: dict[str, str]) -> bool:
    """Write the verdict's findings, each survivor's diff under its own.

    A diff mutmut cannot show is refused where it stands, and the walk
    goes on: it hides no other finding.

    Returns:
        Whether a mutant is refused.

    """
    red = verdict(judged)
    for subject, message, names in red:
        findings.finding(subject, message, names)
        for name in names:
            if judged[name] == SURVIVED:
                try:
                    show(venv, name)
                except findings.RefusedError as refused:
                    refused.write()
    return bool(red)


def adoption() -> list[str] | Skip:
    """Read what the repository adopts: the leg's first step (#2895).

    Returns:
        The tracked Python files under the source paths, or the skip
        where the repository adopts nothing.

    Raises:
        findings.RefusedError: the configuration does not parse, or
            names nothing to mutate.

    """
    keys = configuration()
    if isinstance(keys, Skip):
        return keys
    sources = source_paths(keys)
    if not sources:
        raise findings.RefusedError(
            f"{SETUP} [mutmut] names no source_paths", subject=LANGUAGE
        )
    return tracked(*(str(Path(s) / "*.py") for s in sources))


def prepare() -> list[str] | Skip:
    """Read the adoption and hold it to the leg's rules, before anything runs.

    A refused tree still says the tool it lacks (#2500): every refusal
    is said at once, the pytest environment's last.

    Returns:
        The tracked Python files under the source paths, or the skip
        where the repository adopts nothing.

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
        if isinstance(files, Skip):
            return files
        if mutation_pragmas.main(files) != 0:
            refused.append(
                findings.RefusedError(
                    "a pragma above is refused; nothing was mutated", subject=LANGUAGE
                )
            )
        if tracked(f"{COPY}/"):
            refused.append(
                findings.RefusedError(
                    f"{COPY}/ is tracked; mutmut writes its copy there",
                    subject=LANGUAGE,
                )
            )
        if not refused:
            return files
    try:
        pytest_env.python(subject=LANGUAGE)
    except findings.RefusedError as missing:
        refused.append(missing)
    raise ExceptionGroup(label(LANGUAGE), refused)


def touched(files: list[str], base: str) -> list[str]:
    """Name the modules a change touches.

    Returns:
        The module of each adopted file that differs from the base,
        sorted.

    """
    changed = set(mutation_diff.changed(base))
    return sorted({module_of(f) for f in files if f in changed})


def runners(base: str, count: int) -> int:
    """Say how many of the leg's runners a change needs (#3059).

    Returns:
        `count`, or 0 where the leg would skip or no adopted file
        changed.

    """
    files = adoption()
    if isinstance(files, Skip):
        return 0
    return count if touched(files, base) else 0


def generate(venv: str, modules: list[str]) -> tuple[int, dict[str, str]]:
    """Run mutmut on these modules in a fresh copy, and read its list.

    A copy left by an earlier run is removed first, so the list read is
    this run's alone.

    Returns:
        The run's exit status, and the status of every mutant mutmut
        generated, by name.

    """
    shutil.rmtree(COPY, ignore_errors=True)
    status = mutate(venv, modules)
    return status, listed(listing(venv))


def judge(venv: str, status: int, judged: dict[str, str]) -> int:
    """Judge a finished run by its exit, and then by its mutants.

    Returns:
        0 when every mutant was killed, 1 otherwise.

    Raises:
        findings.RefusedError: mutmut's run failed, or it generated no
            mutant.

    """
    if status != 0:
        raise findings.RefusedError(
            f"mutmut run exited {status}; see above", subject=LANGUAGE
        )
    if not judged:
        raise findings.RefusedError("mutmut generated no mutant", subject=LANGUAGE)
    killed = sum(1 for s in judged.values() if s in KILLED)
    red = report(venv, judged)
    print(f"{label(LANGUAGE)}: {len(judged)} mutant(s), {killed} killed")
    return EXIT_RED if red else 0


def judge_every() -> int:
    """Judge every mutant of the package, as the weekly run does.

    Returns:
        The verdict's status.

    """
    venv = pytest_env.python(subject=LANGUAGE)
    return judge(venv, *generate(venv, []))


def judge_touched(files: list[str]) -> int:
    """Judge every mutant of the modules a change touches, as the gate does.

    Returns:
        The verdict's status, or 0 where the change touches no adopted
        file or those it touches hold no mutant.

    """
    modules = touched(files, mutation_diff.measured(LANGUAGE))
    if not modules:
        print(f"{label(LANGUAGE)}: the change touches no mutated file")
        return 0
    named = ", ".join(modules)
    print(f"{label(LANGUAGE)}: mutating {named}")
    venv = pytest_env.python(subject=LANGUAGE)
    status, every = generate(venv, modules)
    judged = results(every, modules)
    if every and not judged:
        print(f"{label(LANGUAGE)}: none of the {len(every)} mutant(s) is in {named}")
        return 0
    return judge(venv, status, judged)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None


def main(argv: list[str]) -> int:
    """Run the leg, whole or in the gate.

    Returns:
        0 when every mutant judged was killed or the leg skips, 1
        otherwise.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-python", description="Run the Python mutants"
    )
    parser.add_subparsers(dest="mode").add_parser(
        "gate", help="judge the files the change touches"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    files = prepare()
    if isinstance(files, Skip):
        return skipped(files.why, subject=LANGUAGE)
    return judge_touched(files) if args.mode == "gate" else judge_every()
