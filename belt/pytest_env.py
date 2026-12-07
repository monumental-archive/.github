"""Build the belt's pytest environment and name its interpreter (#2498).

pytest, pytest-xdist, coverage, Hypothesis and mutmut are one
environment, not five tools: coverage and mutmut run pytest in their
own process, and pytest imports the workers and Hypothesis. So they
are one uv project in the belt, `mise/pytest/`: pinned exact in its
`pyproject.toml`, locked by hash in its `uv.lock`, both delivered like
every belt config. Renovate's pep621 manager reads the pins and
re-locks.

`python(label)` builds the environment, uv's default `.venv` beside
the project, and names its interpreter. `--locked` refuses a lock
that does not match the pins, and `--python` names `python3` on PATH,
the belt's pin, so uv rebuilds a venv that sits on another
interpreter: the environment the suite runs in is the lock's, on the
suite's Python, or it is not built. A repeat sync of a built
environment only checks it.

Imported, never run; stdlib only.
"""

import shutil
import subprocess

from belt import findings, rust_task

# The project's directory in the belt, and its venv's interpreter.
PROJECT = "pytest"
INTERPRETER = (".venv", "bin", "python")


def leg(label: str) -> str:
    """Name what a caller's label adds to its task's name, as a subject.

    `audit:mutants: python` under `audit:mutants` is the python leg. A
    label that is the task's own name, or a helper's own name (`measured`),
    adds nothing: the finding begins with the task's name (#1934).

    Returns:
        The rest of the label after the task's name, or "".

    """
    task = findings.task_name()
    head, colon, rest = label.partition(": ")
    return rest if colon and head == task else ""


def python(label: str) -> str | None:
    """Build the pytest environment from its lock and name its interpreter.

    Returns:
        The environment's interpreter; None with one finding recorded,
        labelled for the caller, carrying uv's own words.

    """
    suite = shutil.which("python3")
    if suite is None:
        findings.finding(
            leg(label),
            "python3 missing — the pytest environment is built on the belt's"
            " python pin; run: mise install",
        )
        return None
    project = rust_task.belt() / PROJECT
    try:
        done = subprocess.run(
            [
                "uv",
                "sync",
                "--quiet",
                "--locked",
                "--project",
                str(project),
                "--python",
                suite,
            ],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        findings.finding(
            leg(label),
            "uv missing — the belt pins aqua:astral-sh/uv; run: mise install",
        )
        return None
    if done.returncode:
        findings.finding(
            leg(label),
            f"the pytest environment ({project}) cannot be built from its lock:",
            done.stderr.splitlines(),
        )
        return None
    return str(project.joinpath(*INTERPRETER))
