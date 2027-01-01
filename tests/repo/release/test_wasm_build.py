"""The wasm-npm build starts only programs its caller pins (#3963).

wasm-pack starts two programs of its own, wasm-bindgen and wasm-opt, and by
default fetches the one it does not find. These rows read
build-wasm-npm.yml's own steps: the pins the caller is asked for, the
programs held on PATH before the build, and the mode in which wasm-pack
fetches nothing. A pin and a program are two lists: node brings npm, and
binaryen brings wasm-opt.
"""

import shlex

from belt import workflow_yaml
from tests.repo import support as repo_support

BUILD = repo_support.CANON / ".github" / "workflows" / "build-wasm-npm.yml"


def commands(program: str) -> list[list[str]]:
    """Read every command line of the build job that starts a program.

    Returns:
        Each line's words, in the job's order.

    """
    job = workflow_yaml.jobs(workflow_yaml.document(BUILD))["build"]
    lines = [
        line.strip()
        for step in workflow_yaml.steps(job)
        for line in str(step.get("run", "")).replace("\\\n", " ").splitlines()
    ]
    return [shlex.split(line) for line in lines if line.startswith(f"{program} ")]


def test_the_caller_is_asked_for_every_pin() -> None:
    """The reader is asked for the three the steps call and the two they do not."""
    (call,) = [c for c in commands("python") if "caller-pins" in c]
    assert call[call.index("--input-of") + 2 :] == [
        "rust",
        "wasm-pack",
        "node",
        "wasm-bindgen",
        "binaryen",
    ]


def test_every_program_is_held_on_the_path() -> None:
    """wasm-pack skips an absent wasm-opt, so the job refuses it first."""
    (loop,) = commands("for")
    assert loop == [
        "for",
        "tool",
        "in",
        "wasm-pack",
        "node",
        "npm",
        "wasm-bindgen",
        "wasm-opt;",
        "do",
    ]


def test_wasm_pack_builds_in_the_mode_that_fetches_nothing() -> None:
    """The one wasm-pack call names `--mode no-install`."""
    (call,) = commands("wasm-pack")
    assert call[call.index("--mode") + 1] == "no-install"
