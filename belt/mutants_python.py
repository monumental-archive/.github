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
A repository's section holds only what is
mutated (`source_paths`) and the tests that judge it
(`pytest_add_cli_args_test_selection`); mutmut's defaults are its
maximum (`mutate_only_covered_lines` false, `max_stack_depth` -1,
nothing excluded, no `type_check_command`). The org writes every
repository's section, so the leg does not police it.

The belt adds what is not the repository's: pytest reads the belt's
own `mise/pytest.toml` (`-c`), a row marked `belt_child` is left out
(`-m`), and the copy holds every tracked
top-level path (`also_copy`), since the package reads the files that
travel beside it (`mise/`, `release/`, …) from where it sits. mutmut
runs in a process of its own, which imports nothing of the package
before the mutated copy is on its path.

THE TREE THE BELT PACKAGE SITS IN IS APPENDED TO THE END of that
process's path (#2401), and its forked children inherit it, so a
repository's tests import the belt's typed helpers
(`from belt.testing.typed_pytest import fixture`) as every other belt
pytest run lets them. Not pytest's `pythonpath`, which every other run
takes (belt/pytest_run.py): that goes to the HEAD of the path, ahead of
`mutants/`, and where the package mutated is the belt (the canon) the
tests would import the unmutated one and every mutant would live. At
the end, `mutants/` wins wherever the package is the one mutated; and
in the canon mutmut drops the entry anyway, as it drops every entry
that is the working directory.

`mutants/` IS THE ONE TREE THE SUITE RUNS IN (#2696). Before mutmut
starts, the leg writes `mutants/.git`, one line naming the
repository's git directory (`git rev-parse --absolute-git-dir`), so
git answers in the copy: a suite that names its tree by asking git
(tests/support.py `CANON`) names the copy, the directory the package
sits in. The copy shares the repository's index, which the suite only
reads. A row that starts the belt's Python as a child carries the
`belt_child` marker and is left out of the run: that Python is bare,
so it cannot import mutmut's rewritten module, and mutmut links a row
to a mutant only through calls made in the row's own process.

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
diff of base to head under the source paths), so a touched module's
standing survivors come with it; and every mutant whose status after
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
import json
import os
import re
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
from belt.tree import ROOT

# The leg, as every finding of it names it.
SUBJECT = "python"
SETUP = "setup.cfg"
COPY = "mutants"
KILLED = frozenset({"killed", "timeout"})
EXIT_RED = 1
# One result line of `mutmut results --all true`.
RESULT = re.compile(r"\s*(\S+): (.+)")
# A mutant's name: its module, then mutmut's key for its function
# (`x_<function>`, or `xǁ<class>ǁ<method>`), then its number.
MUTANT = re.compile(r"(?P<module>.+)\.x[_ǁ](?P<function>[^.]+)__mutmut_[0-9]+")

# Run in mutmut's own process: the belt's policy (its pytest
# configuration, and no row that starts the belt as a child) added to
# the repository's configuration, the tree the belt package sits in at the
# end of the path, then mutmut's command line.
BOOTSTRAP = """\
import json
import sys
from dataclasses import replace
from pathlib import Path

from mutmut import configuration

loaded = configuration._load_config()
configuration._config = replace(
    loaded,
    pytest_add_cli_args=[
        "-c",
        sys.argv[1],
        "-p",
        "no:cacheprovider",
        "-m",
        "not belt_child",
    ],
    also_copy=[*loaded.also_copy, *(Path(p) for p in json.loads(sys.argv[3]))],
)
sys.path.append(sys.argv[2])
from mutmut.__main__ import cli

sys.argv = ["mutmut", *sys.argv[4:]]
cli()
"""


class AdoptionError(ValueError):
    """The repository's mutmut configuration cannot be read as the leg needs."""


class TreeRefusedError(Exception):
    """The tree's adoption is refused before anything runs: every refusal at once.

    Several at once, each its own finding, and the pytest environment's
    refusal said beside them (#2500), so `leg` writes them. Everything
    after that is a `findings.RefusedError`, written by the launcher.
    """

    def __init__(self, *messages: str) -> None:
        """Hold the refusals, said in order."""
        super().__init__(*messages)
        self.messages = messages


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
        AdoptionError: the file does not parse.

    """
    if not has(SETUP):
        return None
    parser = configparser.ConfigParser()
    try:
        parser.read_string(decoded.load_text(Path(SETUP).read_bytes()))
    except (OSError, configparser.Error) as bad:
        msg = f"{SETUP} does not parse: {bad}"
        raise AdoptionError(msg) from bad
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
        findings.RefusedError: there is no origin/main to leave.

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
        raise findings.RefusedError(msg, subject=SUBJECT)
    return done.stdout.strip()


def base() -> str:
    """Name the commit the change is measured from, whole.

    Returns:
        The base's full commit id.

    Raises:
        findings.RefusedError: the event names no base, the base is not
            in the checkout, or there is no origin/main to leave.

    """
    try:
        named = named_base()
    except queue_head.StepError as bad:
        raise findings.RefusedError(str(bad), subject=SUBJECT) from bad
    done = git("rev-parse", "--verify", "--quiet", f"{named}^{{commit}}")
    if done.returncode:
        msg = f"the base commit {named} is not in the checkout"
        raise findings.RefusedError(msg, subject=SUBJECT)
    return done.stdout.strip()


def adopted() -> int:
    """Print whether the repository adopts the leg, for GITHUB_OUTPUT.

    Returns:
        0, or 1 when its configuration cannot be read.

    """
    try:
        found = configuration()
    except AdoptionError as bad:
        findings.finding(SUBJECT, str(bad))
        return EXIT_RED
    print(f"adopted={'true' if found else 'false'}")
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
    """Run mutmut, with the belt's policy, in a process of its own.

    Returns:
        The finished process; `results` is read from its output.

    """
    copied = sorted({Path(p).parts[0] for p in tracked()} - {COPY})
    return subprocess.run(
        [
            venv,
            "-c",
            BOOTSTRAP,
            str(pytest_run.CONFIG),
            str(ROOT),
            json.dumps(copied),
            *args,
        ],
        capture_output=args[0] == "results",
        text=True,
    )


def prepare() -> list[str] | None:
    """Read the adoption and hold it to the leg's rules, before anything runs.

    Returns:
        The source paths, or None when the repository adopts nothing.

    Raises:
        TreeRefusedError: a configuration the leg refuses, or every
            refusal of the pragmas and the tree at once.

    """
    try:
        found = configuration()
    except AdoptionError as bad:
        raise TreeRefusedError(str(bad)) from bad
    if found is None:
        return None
    name, keys = found
    sources = source_paths(keys)
    if not sources:
        msg = f"{name} [mutmut] names no source_paths"
        raise TreeRefusedError(msg)
    refusals: list[str] = []
    files = tracked(*(str(Path(s) / "*.py") for s in sources))
    if mutation_pragmas.main(files) != 0:
        refusals.append("a pragma above is refused; nothing was mutated")
    if tracked(f"{COPY}/"):
        refusals.append(f"{COPY}/ is tracked; mutmut writes its copy there")
    if refusals:
        raise TreeRefusedError(*refusals)
    return sources


def run(venv: str) -> dict[str, str]:
    """Run mutmut in the copy, and list every mutant it holds.

    The copy is a directory whose `.git` names the repository's git
    directory, written before mutmut writes into it.

    Returns:
        Each mutant's status, by name.

    Raises:
        findings.RefusedError: mutmut's run failed, or it lists no mutant.

    """
    Path(COPY).mkdir(exist_ok=True)
    git_dir = git("rev-parse", "--absolute-git-dir").stdout.removesuffix("\n")
    (Path(COPY) / ".git").write_text(f"gitdir: {git_dir}\n")
    done = mutmut(venv, "run")
    if done.returncode != 0:
        msg = f"mutmut run exited {done.returncode}; see above"
        raise findings.RefusedError(msg, subject=SUBJECT)
    every = statuses(venv)
    if not every:
        msg = "mutmut generated no mutant"
        raise findings.RefusedError(msg, subject=SUBJECT)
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
    print(f"{label()}: no state kept; building it on the base {measured}", flush=True)
    away = git("checkout", "--quiet", "--detach", measured)
    if away.returncode:
        msg = f"the base {measured} cannot be checked out: {away.stderr.strip()}"
        raise findings.RefusedError(msg, subject=SUBJECT)
    try:
        run(venv)
    finally:
        back = git("checkout", "--quiet", "-")
    if back.returncode:
        msg = f"the head cannot be checked out again: {back.stderr.strip()}"
        raise findings.RefusedError(msg, subject=SUBJECT)


def gate(venv: str, sources: list[str]) -> dict[str, str]:
    """Judge what the change did, from the base's state.

    Returns:
        The mutants the change answers for, with their status.

    """
    measured = base()
    if not Path(COPY).is_dir():
        built(venv, measured)
    before = statuses(venv)
    after = run(venv)
    diff = git("diff", "--name-only", "-z", measured, "HEAD", "--", *sources)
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
        otherwise; a refusal after the tree's is the launcher's to write.

    """
    try:
        sources = prepare()
    except TreeRefusedError as bad:
        for message in bad.messages:
            findings.finding(SUBJECT, message)
        try:
            pytest_env.python(label())
        except findings.RefusedError as missing:
            missing.write()
        return EXIT_RED
    if sources is None:
        print(f"{label()}: no mutmut configuration tracked ({SETUP} [mutmut]), skipped")
        return 0
    venv = pytest_env.python(label())
    judged = gate(venv, sources) if judging == "gate" else weekly(venv)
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
