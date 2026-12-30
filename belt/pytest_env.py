"""Build the belt's pytest environment and name its interpreter (#2498).

pytest, pytest-xdist, coverage, Hypothesis and mutmut are one
environment, not five tools: coverage and mutmut run pytest in their
own process, and pytest imports the workers and Hypothesis. So they
are one uv project in the belt, `mise/pytest/`: pinned exact in its
`pyproject.toml`, locked by hash, and mutmut by its commit (#3310), in
its `uv.lock`, both delivered like every belt config. Renovate's pep621
manager reads the pins and re-locks.

`python()` builds the environment, uv's default `.venv` beside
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

from belt import decoded, findings
from belt.tree import MISE

# The project's directory in the belt, and its venv's interpreter.
PROJECT = "pytest"
INTERPRETER = (".venv", "bin", "python")


def python(*, subject: str = "") -> str:
    """Build the pytest environment from its lock and name its interpreter.

    `subject` is what a refusal of its own concerns, where the caller
    names one.

    Returns:
        The environment's interpreter.

    Raises:
        findings.RefusedError: python3 or uv is missing, or uv cannot
            build the environment, carrying uv's own words (#2675).

    """
    suite = shutil.which("python3")
    if suite is None:
        msg = (
            "python3 missing — the pytest environment is built on the belt's"
            " python pin; run: mise install"
        )
        raise findings.RefusedError(msg, subject=subject)
    if shutil.which("uv") is None:
        msg = "uv missing — the belt pins aqua:astral-sh/uv; run: mise install"
        raise findings.RefusedError(msg, subject=subject)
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
    )
    if done.returncode:
        msg = f"the pytest environment ({project}) cannot be built from its lock:"
        said = decoded.lines(decoded.shown_text(done.stderr))
        raise findings.RefusedError(msg, said, subject=subject)
    return str(project.joinpath(*INTERPRETER))
