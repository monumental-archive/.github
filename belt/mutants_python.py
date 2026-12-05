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
(`pytest_add_cli_args_test_selection`); mutmut 3.8.1's defaults are
its maximum (`mutate_only_covered_lines` false, `max_stack_depth` -1,
nothing excluded, no `type_check_command`). The org writes every
repository's section, so the leg does not police it.

The belt adds what is not the repository's: pytest reads the belt's
own `mise/pytest.toml` (`-c`), and the copy holds every tracked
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

`mutants/` IS WHERE THE REWRITTEN PACKAGE IS IMPORTED FROM, never a
checkout (#2199): it holds no `.git`. The suite names the repository
by asking git (tests/support.py `CANON`), so a child a test starts
runs the tracked belt under the belt's own Python, a planted tree links
tracked files, and a source file a test reads as data is the tracked
one. Only what a test imports in process comes from the copy, which is
all mutmut can judge.

EVERY EXCLUSION CARRIES ITS REASON, the line form only
(belt/mutation_pragmas.py): a pragma with no reason, or a region form
(`block`, `start`, `end`), is red before anything runs.

THE VERDICT. A survivor is red by its module and function; a mutant no
test reaches in process (`no tests`) is red by name, since belt logic
is tested in process and a child the suite starts runs the tracked
belt, which mutmut never sees (#2177, #2199); a timeout is red; so is
every other outcome that is not a kill (`suspicious`, `segfault`, `not
checked`). The counts are written for the totals job.

SHARDS: MUTANTS_SHARD=k/n, 1 <= k <= n (belt/shard.py, the one reader,
#2199) takes every n-th of the population's modules, sorted, from the
k-th, and runs mutmut on those modules' mutants; each shard pays the
baseline run once. Unset is 1/1, every module, and so is the canon's
default count (mise/gate-shards.toml, #2405). It is not ORG_SHARD: the
repository's tests, which mutmut runs, read that for their own share.

A SHARD'S POPULATION IS ITS MUTANTS, read from mutmut's own list
(`mutmut results --all true`) whatever the run's exit (#2405). A module
with no function has no mutant, and mutmut refuses a run that holds
none; its list still names every mutant it generated, and it has no
command that lists them before a run. So a list that names mutants,
none of them this shard's, is a shard that holds none: green, as a
shard that holds no module is. A list naming one of this shard's is
judged by the run's exit and then the verdict; a list naming no mutant
at all is red. The totals job holds that the population is not empty.

    belt mutants-python adopted      `adopted=true|false`, for GITHUB_OUTPUT
    belt mutants-python              run the leg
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
    findings,
    mutation_pragmas,
    pytest_run,
    shard,
    tool_python,
    typed_std,
)
from belt.tracked import has, tracked
from belt.tree import ROOT

LABEL = "audit:mutants: python"
SHARD = "MUTANTS_SHARD"
SETUP = "setup.cfg"
COPY = "mutants"
KILLED = "killed"
EXIT_RED = 1
EXIT_USAGE = 2
# One result line of `mutmut results --all true`.
RESULT = re.compile(r"\s*(\S+): (.+)")
# A mutant's name: its module, its mangled function, its number.
MUTANT = re.compile(r"(?P<module>.+)\.x(?P<function>[^.]+)__mutmut_(?P<n>[0-9]+)")

# Run in mutmut's own process: the belt's policy added to the
# repository's configuration, the tree the belt package sits in at the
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
    pytest_add_cli_args=["-c", sys.argv[1], "-p", "no:cacheprovider"],
    also_copy=[*loaded.also_copy, *(Path(p) for p in json.loads(sys.argv[3]))],
)
sys.path.append(sys.argv[2])
from mutmut.__main__ import cli

sys.argv = ["mutmut", *sys.argv[4:]]
cli()
"""


class AdoptionError(ValueError):
    """The repository's mutmut configuration cannot be read as the leg needs."""


def configuration(root: Path) -> tuple[str, dict[str, str]] | None:
    """Read the repository's tracked `setup.cfg` [mutmut] section.

    Returns:
        The file and its keys (each value as text), or None when the
        repository tracks no section.

    Raises:
        AdoptionError: the file does not parse.

    """
    if not has(SETUP, root=root):
        return None
    parser = configparser.ConfigParser()
    try:
        parser.read_string((root / SETUP).read_text(encoding="utf-8"))
    except (OSError, configparser.Error) as bad:
        msg = f"{SETUP} does not parse: {bad}"
        raise AdoptionError(msg) from bad
    if not parser.has_section("mutmut"):
        return None
    return SETUP, dict(parser.items("mutmut"))


def source_paths(keys: dict[str, str]) -> list[str]:
    """Read what the repository mutates.

    Returns:
        Each source path, as mutmut reads the list (one per line).

    """
    raw = keys.get("source_paths", "")
    words = raw.strip("[]").replace(",", "\n").split("\n")
    return [w.strip().strip("'\"") for w in words if w.strip().strip("'\"")]


def module_of(path: str) -> str:
    """Name the module a file under a source path is.

    Returns:
        Its dotted name; a package's `__init__` is the package.

    """
    parts = list(Path(path).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def population(root: Path, sources: list[str]) -> list[str]:
    """List the modules mutmut mutates, sorted.

    Returns:
        The dotted name of every tracked `.py` under the source paths.

    """
    files = tracked(*(f"{s.rstrip('/')}/*.py" for s in sources), root=root)
    return sorted({module_of(f) for f in files})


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
    module = typed_std.group(found, "module") if found else None
    function = typed_std.group(found, "function") if found else None
    if module is None or function is None:
        return name, ""
    return module, function.lstrip("_ǁ").replace("ǁ", ".")


def listed(text: str) -> dict[str, str]:
    """Read `mutmut results --all true`: every mutant mutmut generated.

    Returns:
        Each mutant's status, by name.

    """
    out: dict[str, str] = {}
    for line in text.splitlines():
        found = RESULT.fullmatch(line)
        name = typed_std.group(found, 1) if found else None
        status = typed_std.group(found, 2) if found else None
        if name is not None and status is not None:
            out[name] = status.strip()
    return out


def results(every: dict[str, str], modules: list[str]) -> dict[str, str]:
    """Keep the mutants of this shard's modules, each for its exact module.

    Returns:
        Each of this shard's mutants' status, by name.

    """
    mine = set(modules)
    return {n: s for n, s in every.items() if function_of(n)[0] in mine}


def verdict(judged: dict[str, str]) -> list[tuple[str, str, list[str]]]:
    """Judge the shard's mutants.

    Returns:
        One finding per refused outcome: its subject, message and the
        mutants it names, survivors by module and function.

    """
    out: list[tuple[str, str, list[str]]] = []
    survivors: dict[str, list[str]] = defaultdict(list)
    others: dict[str, list[str]] = defaultdict(list)
    for name, status in sorted(judged.items()):
        if status == KILLED:
            continue
        if status == "survived":
            module, function = function_of(name)
            survivors[f"{module}.{function}"].append(name)
        else:
            others[status].append(name)
    out += [
        (where, f"{len(names)} mutant(s) survived", names)
        for where, names in sorted(survivors.items())
    ]
    why = {
        "no tests": "no test reaches them in process",
        "timeout": "their tests ran past the time limit",
    }
    for status, names in sorted(others.items()):
        reason = why.get(status, "an outcome that is not a kill")
        out.append(("", f"{len(names)} mutant(s) {status}: {reason}", names))
    return out


def summary(where: str, row: str) -> None:
    """Write the shard's counts for the totals job, where it reads them."""
    folder = os.environ.get("MUTANTS_SUMMARY_DIR", "")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "python.tsv").write_text(f"{where}\t{row}\n", encoding="utf-8")


def adopted(root: Path) -> int:
    """Print whether the repository adopts the leg, for GITHUB_OUTPUT.

    Returns:
        0, or 1 when its configuration cannot be read.

    """
    try:
        found = configuration(root)
    except AdoptionError as bad:
        findings.finding("python", str(bad))
        return EXIT_RED
    print(f"adopted={'true' if found else 'false'}")
    return 0


def mutmut(venv: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run mutmut, with the belt's policy, in a process of its own.

    Returns:
        The finished process; `results` is read from its output.

    """
    copied = sorted({p.split("/", 1)[0] for p in tracked(root=Path.cwd())} - {COPY})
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
        check=False,
    )


class RefusedError(Exception):
    """The leg cannot run: its finding's message and detail."""

    def __init__(self, message: str, detail: list[str] | None = None) -> None:
        """Hold the finding."""
        super().__init__(message)
        self.message = message
        self.detail = detail or []


def prepare(root: Path) -> list[str] | None:
    """Read the adoption and hold it to the leg's rules, before anything runs.

    Returns:
        The source paths, or None when the repository adopts nothing.

    Raises:
        RefusedError: a configuration, a pragma or the tree the leg refuses.

    """
    try:
        found = configuration(root)
    except AdoptionError as bad:
        raise RefusedError(str(bad)) from bad
    if found is None:
        return None
    name, keys = found
    sources = source_paths(keys)
    if not sources:
        msg = f"{name} [mutmut] names no source_paths"
        raise RefusedError(msg)
    files = tracked(*(f"{s.rstrip('/')}/*.py" for s in sources), root=root)
    if mutation_pragmas.main(files) != 0:
        msg = "a pragma above is refused; nothing was mutated"
        raise RefusedError(msg)
    if tracked(f"{COPY}/", root=root):
        msg = f"{COPY}/ is tracked; mutmut writes its copy there"
        raise RefusedError(msg)
    return sources


def judge(root: Path, venv: str, mine: list[str], where: str) -> int:
    """Run mutmut on this shard's modules and judge what it found.

    mutmut's list is read whatever the run's exit: the one place the
    leg looks past mutmut's status, and only to tell a shard with no
    mutant from a run that failed (#2405).

    Returns:
        0 when every mutant was killed or the shard holds none, 1
        otherwise.

    """
    shutil.rmtree(root / COPY, ignore_errors=True)
    cores = str(os.cpu_count() or 1)
    done = mutmut(venv, "run", "--max-children", cores, *patterns(mine))
    every = listed(mutmut(venv, "results", "--all", "true").stdout)
    judged = results(every, mine)
    if every and not judged:
        print(f"{LABEL}: shard {where} holds none of the {len(every)} mutant(s)")
        summary(where, "0\t0\t0\t0\tshard")
        return 0
    if done.returncode != 0:
        findings.finding("python", f"mutmut run exited {done.returncode}; see above")
        return EXIT_RED
    if not every:
        findings.finding("python", "mutmut generated no mutant")
        return EXIT_RED
    killed = sum(1 for s in judged.values() if s == KILLED)
    summary(where, f"{len(judged)}\t{killed}\t{len(judged) - killed}\t0\tshard")
    red = verdict(judged)
    for subject, message, names in red:
        findings.finding(subject, message, names)
    print(f"{LABEL}: {len(judged)} mutant(s), {killed} killed, shard {where}")
    return EXIT_RED if red else 0


def run(root: Path, where: str) -> int:
    """Run the leg on this shard.

    Returns:
        0 when every mutant of the shard was killed or the leg skips, 1
        otherwise.

    """
    try:
        sources = prepare(root)
    except RefusedError as bad:
        findings.finding("python", bad.message, bad.detail)
        return EXIT_RED
    if sources is None:
        print(f"{LABEL}: no mutmut configuration tracked ({SETUP} [mutmut]), skipped")
        summary(where, "skipped")
        return 0
    venv = tool_python.check(LABEL, "pytest")
    if venv is None:
        return EXIT_RED
    every = population(root, sources)
    k, n = (int(x) for x in where.split("/"))
    mine = every[k - 1 :: n]
    if not mine:
        print(f"{LABEL}: shard {where} holds none of the {len(every)} module(s)")
        summary(where, "0\t0\t0\t0\tshard")
        return 0
    return judge(root, venv, mine, where)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None


def main(argv: list[str]) -> int:
    """Run the leg, or say whether the repository adopts it.

    Returns:
        The leg's status; 2 for a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-python", description="Run this shard's Python mutants"
    )
    modes = parser.add_subparsers(dest="mode")
    modes.add_parser("adopted", help="print whether the tree adopted mutation")
    args = parser.parse_args(argv, namespace=Args())
    root = Path.cwd()
    if args.mode == "adopted":
        return adopted(root)
    try:
        named = shard.parse(os.environ.get(SHARD, ""), SHARD)
    except shard.ShardError as bad:
        findings.finding("python", str(bad))
        return EXIT_USAGE
    k, n = named or (1, 1)
    return run(root, f"{k}/{n}")
