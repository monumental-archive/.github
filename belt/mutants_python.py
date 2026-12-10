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
that is the working directory. Every other belt process is started as
the tree (`-I "${ORG_CANON_DIR:?}"`, #2743), which Python puts first.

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
kill (`suspicious`, `segfault`, `not checked`). The counts are
written for the totals job, a timeout among the killed.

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
    decoded,
    findings,
    mutation_pragmas,
    pytest_env,
    pytest_run,
    shard,
    typed_std,
)
from belt.tracked import has, tracked
from belt.tree import ROOT

LABEL = "audit:mutants: python"
SHARD = "MUTANTS_SHARD"
SETUP = "setup.cfg"
COPY = "mutants"
KILLED = frozenset({"killed", "timeout"})
EXIT_RED = 1
EXIT_USAGE = 2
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


def summary(where: str, row: str) -> None:
    """Write the shard's counts for the totals job, where it reads them."""
    folder = os.environ.get("MUTANTS_SUMMARY_DIR")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "python.tsv").write_text(f"{where}\t{row}\n")


def adopted() -> int:
    """Print whether the repository adopts the leg, for GITHUB_OUTPUT.

    Returns:
        0, or 1 when its configuration cannot be read.

    """
    try:
        found = configuration()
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


class RefusedError(Exception):
    """The leg cannot run: one finding's message per refusal."""

    def __init__(self, *messages: str) -> None:
        """Hold the refusals, said in order."""
        super().__init__(*messages)
        self.messages = messages


def prepare() -> list[str] | None:
    """Read the adoption and hold it to the leg's rules, before anything runs.

    Returns:
        The tracked Python files under the source paths, or None when
        the repository adopts nothing.

    Raises:
        RefusedError: a configuration the leg refuses, or every refusal
            of the pragmas and the tree at once.

    """
    try:
        found = configuration()
    except AdoptionError as bad:
        raise RefusedError(str(bad)) from bad
    if found is None:
        return None
    name, keys = found
    sources = source_paths(keys)
    if not sources:
        msg = f"{name} [mutmut] names no source_paths"
        raise RefusedError(msg)
    refused: list[str] = []
    files = tracked(*(str(Path(s) / "*.py") for s in sources))
    if mutation_pragmas.main(files) != 0:
        refused.append("a pragma above is refused; nothing was mutated")
    if tracked(f"{COPY}/"):
        refused.append(f"{COPY}/ is tracked; mutmut writes its copy there")
    if refused:
        raise RefusedError(*refused)
    return files


def judge(venv: str, mine: list[str], where: str) -> int:
    """Run mutmut on this shard's modules and judge what it found.

    The copy is made a fresh directory whose `.git` names the
    repository's git directory, before mutmut writes into it.

    mutmut's list is read whatever the run's exit: the one place the
    leg looks past mutmut's status, and only to tell a shard with no
    mutant from a run that failed (#2405).

    Returns:
        0 when every mutant was killed or the shard holds none, 1
        otherwise.

    """
    shutil.rmtree(COPY, ignore_errors=True)
    Path(COPY).mkdir()
    git_dir = subprocess.run(
        ["git", "rev-parse", "--absolute-git-dir"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.removesuffix("\n")
    (Path(COPY) / ".git").write_text(f"gitdir: {git_dir}\n")
    done = mutmut(venv, "run", *patterns(mine))
    every = listed(
        mutmut(
            venv,
            "results",
            "--all",
            "true",  # pragma: no mutate -- click reads a bool's word in any case
        ).stdout
    )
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
    killed = sum(1 for s in judged.values() if s in KILLED)
    summary(where, f"{len(judged)}\t{killed}\t{len(judged) - killed}\t0\tshard")
    red = verdict(judged)
    for subject, message, names in red:
        findings.finding(subject, message, names)
    print(f"{LABEL}: {len(judged)} mutant(s), {killed} killed, shard {where}")
    return EXIT_RED if red else 0


def run(where: str) -> int:
    """Run the leg on this shard.

    Returns:
        0 when every mutant of the shard was killed or the leg skips, 1
        otherwise.

    """
    try:
        files = prepare()
    except RefusedError as bad:
        for message in bad.messages:
            findings.finding("python", message)
        try:
            pytest_env.python(LABEL)
        except findings.RefusedError as refused:
            refused.write()
        return EXIT_RED
    if files is None:
        print(f"{LABEL}: no mutmut configuration tracked ({SETUP} [mutmut]), skipped")
        summary(where, "skipped")
        return 0
    venv = pytest_env.python(LABEL)
    every = sorted({module_of(f) for f in files})
    k, n = (int(x) for x in where.split("/"))
    mine = every[k - 1 :: n]
    if not mine:
        print(f"{LABEL}: shard {where} holds none of the {len(every)} module(s)")
        summary(where, "0\t0\t0\t0\tshard")
        return 0
    return judge(venv, mine, where)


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
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    if args.mode == "adopted":
        return adopted()
    try:
        named = shard.parse(os.environ.get(SHARD, ""), SHARD)
    except shard.ShardError as bad:
        findings.finding("python", str(bad))
        return EXIT_USAGE
    k, n = named or (1, 1)
    return run(f"{k}/{n}")
