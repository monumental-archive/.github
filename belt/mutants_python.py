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
kill (`suspicious`, `segfault`, `not checked`). The counts are
written for the totals job, a timeout among the killed.

A SURVIVOR'S CHANGE IS SHOWN (#3067): under the finding that names it,
what `mutmut show` prints, the mutant's diff, on the finding's own
stream so nothing comes between them. A survivor alone: a `no tests`
mutant's remedy is a row that reaches the function, whatever the
mutant changed. A `mutmut show` that fails is a finding naming the
mutant, and the rest of the verdict is still written.

SHARDS: MUTANTS_SHARD=k/n, 1 <= k <= n (belt/shard.py, the one reader,
#2199) takes every n-th of the population's units, sorted, from the
k-th, and runs mutmut on those units' mutants; each shard pays the
baseline run once. A unit is a module in the weekly run and a function
in the gate, named `module` or `module:function`. Unset is 1/1, every
unit, and so is the canon's default count (mise/gate-shards.toml,
#2405), which a repository raises in its own shards.toml. It is not
ORG_SHARD: the repository's tests, which mutmut runs, read that for
their own share.

A SHARD'S POPULATION IS ITS MUTANTS, read from mutmut's own list
(`mutmut results --all true`) whatever the run's exit (#2405). A module
with no function has no mutant, and mutmut refuses a run that holds
none; its list still names every mutant it generated, and it has no
command that lists them before a run. So a list that names mutants,
none of them this shard's, is a shard that holds none: green, as a
shard that holds no module is. A list naming one of this shard's is
judged by the run's exit and then the verdict; a list naming no mutant
at all is red. The totals job holds that the population is not empty.

TWO USES, ONE VERDICT. `audit:mutants` judges every module, weekly. The
gate (`gate`, `test:python-mutants`, #2698) judges what a change touches,
BY FUNCTION AND NOT BY LINE (#3089): mutmut takes patterns of mutants'
names, which hold a module and a function and no line, so every mutant
of a function the change touches is judged, and a survivor anywhere in
it is red whoever wrote it. One in an untouched function is the weekly
run's. Only the population differs: the functions belt/mutation_diff.py's
`functions` names in the adopted files, in place of every module, so a
large module spreads over the shards. The log names the functions a
shard judges. A change can touch fewer functions than there are shards,
or none that holds a mutant: such a shard is green, as above. The gate's
plan asks `runners` first, and starts no more than there are functions
touched: none for a change to a module's constants, imports or docstring,
where mutmut makes no mutant (#3059). mutmut's limit on a mutant stands
in the gate too: it is CPU time, so it does not depend on how loaded the
runner is.

    belt mutants-python      judge every module of this shard
    belt mutants-python gate judge this shard of the functions a change touches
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
    shard,
    typed_std,
)
from belt.mutation_diff import label
from belt.skipped import Skip, skipped
from belt.tracked import has, tracked

# The leg's language: the subject of its findings, as its label names it.
LANGUAGE = "python"
SHARD = "MUTANTS_SHARD"
SETUP = "setup.cfg"
COPY = "mutants"
KILLED = frozenset({"killed", "timeout"})
SURVIVED = "survived"
EXIT_RED = 1
EXIT_USAGE = 2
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


def pattern(unit: str) -> str:
    """Name a unit's mutants as mutmut matches them.

    A mutant is `<module>.x<mangled function>__mutmut_<n>`, so a
    module's pattern reaches its functions and none of a submodule's,
    and a function's reaches that function alone.

    Returns:
        The pattern.

    """
    module, _, function = unit.partition(":")
    if not function:
        return f"{module}.x*"
    owner, _, name = function.rpartition(".")
    mangled = f"xǁ{owner}ǁ{name}" if owner else f"x_{name}"
    return f"{module}.{mangled}__mutmut_*"


def patterns(units: list[str]) -> list[str]:
    """Name each unit's mutants as mutmut matches them.

    Returns:
        One pattern per unit.

    """
    return [pattern(unit) for unit in units]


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


def results(every: dict[str, str], units: list[str]) -> dict[str, str]:
    """Keep the mutants of this shard's units, each for its exact unit.

    Returns:
        Each of this shard's mutants' status, by name.

    """
    mine = set(units)
    kept: dict[str, str] = {}
    for name, status in every.items():
        module, function = function_of(name)
        if module in mine or f"{module}:{function}" in mine:
            kept[name] = status
    return kept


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


def summary(where: str, row: str) -> None:
    """Write the shard's counts for the totals job, where it reads them."""
    folder = os.environ.get("MUTANTS_SUMMARY_DIR")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "python.tsv").write_text(f"{where}\t{row}\n")


def environment() -> dict[str, str]:
    """Put every pytest run mutmut makes under the belt's configuration.

    Returns:
        The environment mutmut is started in.

    """
    given = shlex.split(os.environ.get("PYTEST_ADDOPTS", ""))
    added = shlex.join([*given, "-c", str(pytest_run.CONFIG)])
    return os.environ | {"PYTEST_ADDOPTS": added}


def mutate(venv: str, units: list[str]) -> int:
    """Run mutmut on these units' mutants, its output the job's log.

    Returns:
        The run's exit status.

    """
    argv = [venv, "-m", "mutmut", "run", *patterns(units)]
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
        Whether the shard is red.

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


def judge(venv: str, mine: list[str], where: str) -> int:
    """Run mutmut on this shard's units and judge what it found.

    A copy left by an earlier run is removed first, so the list read
    is this run's alone.

    mutmut's list is read whatever the run's exit: the one place the
    leg looks past mutmut's status, and only to tell a shard with no
    mutant from a run that failed (#2405).

    Returns:
        0 when every mutant was killed or the shard holds none, 1
        otherwise.

    Raises:
        findings.RefusedError: mutmut's run failed, or it generated no
            mutant.

    """
    shutil.rmtree(COPY, ignore_errors=True)
    status = mutate(venv, mine)
    every = listed(listing(venv))
    judged = results(every, mine)
    if every and not judged:
        print(
            f"{label(LANGUAGE)}: shard {where} holds none of the {len(every)} mutant(s)"
        )
        summary(where, "0\t0\t0\t0\tshard")
        return 0
    if status != 0:
        raise findings.RefusedError(
            f"mutmut run exited {status}; see above", subject=LANGUAGE
        )
    if not every:
        raise findings.RefusedError("mutmut generated no mutant", subject=LANGUAGE)
    killed = sum(1 for s in judged.values() if s in KILLED)
    summary(where, f"{len(judged)}\t{killed}\t{len(judged) - killed}\t0\tshard")
    red = report(venv, judged)
    print(f"{label(LANGUAGE)}: {len(judged)} mutant(s), {killed} killed, shard {where}")
    return EXIT_RED if red else 0


def touched(files: list[str], base: str) -> list[str]:
    """Name the functions a change touches in the adopted files.

    Returns:
        Each as `module:function`, sorted by module and then by name.

    """
    changed = set(mutation_diff.changed(base))
    named = {
        (module_of(path), name)
        for path in files
        if path in changed
        for name in mutation_diff.functions(path, base)
    }
    return [f"{module}:{name}" for module, name in sorted(named)]


def runners(base: str, count: int) -> int:
    """Say how many of the leg's runners a change needs (#3059, #3089).

    Returns:
        One for each function touched, `count` at the most; 0 where the
        leg would skip or the change touches no function.

    """
    files = adoption()
    if isinstance(files, Skip):
        return 0
    return min(count, len(touched(files, base)))


def run(k: int, n: int, *, gating: bool) -> int:
    """Run the leg on shard k of n, whole or in the gate.

    Returns:
        0 when every mutant of the shard was killed or the leg skips, 1
        otherwise.

    """
    where = f"{k}/{n}"
    files = prepare()
    if isinstance(files, Skip):
        summary(where, "skipped")
        return skipped(files.why, subject=LANGUAGE)
    if gating:
        kind = "function(s)"
        every = touched(files, mutation_diff.measured(LANGUAGE))
    else:
        kind = "module(s)"
        every = sorted({module_of(f) for f in files})
    mine = every[k - 1 :: n]
    if not mine:
        print(f"{label(LANGUAGE)}: shard {where} holds none of the {len(every)} {kind}")
        summary(where, "0\t0\t0\t0\tshard")
        return 0
    if gating:
        share = f"{len(mine)} of {len(every)} {kind}"
        print(f"{label(LANGUAGE)}: shard {where} judges {share}:")
        for unit in mine:
            print(f"  {unit}")
    return judge(pytest_env.python(subject=LANGUAGE), mine, where)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None


def main(argv: list[str]) -> int:
    """Run the leg on the shard MUTANTS_SHARD names.

    Returns:
        The leg's status.

    Raises:
        findings.RefusedError: MUTANTS_SHARD names no shard, a usage
            error's status.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-python", description="Run this shard's Python mutants"
    )
    parser.add_subparsers(dest="mode").add_parser(
        "gate", help="judge the functions the change touches"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    try:
        named = shard.parse(os.environ.get(SHARD, ""), SHARD)
    except findings.RefusedError as bad:
        raise findings.RefusedError(
            str(bad), bad.detail, subject=LANGUAGE, status=EXIT_USAGE
        ) from bad
    k, n = named or (1, 1)
    return run(k, n, gating=args.mode == "gate")
