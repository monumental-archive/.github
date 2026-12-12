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

`key(label)` names the environment by what decides it, the lock and
the suite Python's version, so a cache of what it ran (the mutation
gate's `mutants/`, #2698) misses on a bump of mutmut, pytest or
Python by construction.

Imported, never run; stdlib only.
"""

import hashlib
import shutil
import subprocess

from belt import findings
from belt.tree import MISE

# The project's directory in the belt, and its venv's interpreter.
PROJECT = "pytest"
INTERPRETER = (".venv", "bin", "python")


def suite_python(label: str) -> str:
    """Name the suite's Python, the belt's pin on PATH.

    Returns:
        Its path.

    Raises:
        findings.RefusedError: python3 is missing, labelled for the caller.

    """
    suite = shutil.which("python3")
    if suite is None:
        msg = (
            "python3 missing — the pytest environment is built on the belt's"
            " python pin; run: mise install"
        )
        raise findings.RefusedError(msg, subject=findings.leg(label))
    return suite


def key(label: str) -> str:
    """Name the environment by what decides it: its lock and its Python.

    Returns:
        A digest of the lock's bytes and the suite Python's version.

    Raises:
        findings.RefusedError: python3 is missing, or cannot say its
            version, labelled for the caller and carrying its own words.

    """
    suite = suite_python(label)
    done = subprocess.run([suite, "--version"], capture_output=True, text=True)
    if done.returncode:
        msg = f"{suite} cannot say its version, so the environment has no key:"
        raise findings.RefusedError(
            msg, done.stderr.splitlines(), subject=findings.leg(label)
        )
    version = done.stdout
    digest = hashlib.sha256((MISE / PROJECT / "uv.lock").read_bytes())
    digest.update(version.encode())
    return digest.hexdigest()


def python(label: str) -> str:
    """Build the pytest environment from its lock and name its interpreter.

    Returns:
        The environment's interpreter.

    Raises:
        findings.RefusedError: python3 or uv is missing, or uv cannot
            build the environment, labelled for the caller and carrying
            uv's own words (#2675).

    """
    suite = suite_python(label)
    if shutil.which("uv") is None:
        msg = "uv missing — the belt pins aqua:astral-sh/uv; run: mise install"
        raise findings.RefusedError(msg, subject=findings.leg(label))
    project = MISE / PROJECT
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
    if done.returncode:
        msg = f"the pytest environment ({project}) cannot be built from its lock:"
        raise findings.RefusedError(
            msg, done.stderr.splitlines(), subject=findings.leg(label)
        )
    return str(project.joinpath(*INTERPRETER))
