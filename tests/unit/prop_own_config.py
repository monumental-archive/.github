"""own_config.py, in any environment and for any command (#3681).

- Own (O): a held job's environment is given without the variables that
  hold it, and every other variable as it was; one that is not held is
  given whole.
- Run (N): the command is started once, its words as they were given, in
  that environment, and its status is the command's; none is a usage error.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import own_config
from tests.support.answering import Answer, answering
from tests.support.ended import ended

HOLDING = (own_config.DIRECTORY, *own_config.CHECKOUTS)
# What the system takes in a command or an environment: no NUL, and no `=` in
# a variable's name.
WORD = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=8)
NAME = st.sampled_from(HOLDING) | st.text(
    st.characters(codec="utf-8", exclude_characters="\0="), min_size=1, max_size=8
)
ENV = st.dictionaries(NAME, WORD, max_size=6)
# A command opens with a program: a dash first is an option of own-config's.
COMMAND: st.SearchStrategy[list[str]] = st.builds(
    lambda program, words: [program, *words],
    WORD.filter(lambda word: not word.startswith("-")),
    st.lists(WORD | st.sampled_from(["--", "-h"]), max_size=3),
) | st.just([])


def expected(env: dict[str, str]) -> dict[str, str]:
    """Say what a command is to be started in.

    Returns:
        The environment.

    """
    if "ORG_GATE_CHECKOUT" not in env:
        return env
    return {name: value for name, value in env.items() if name not in HOLDING}


@given(ENV)
@example({"MISE_CONFIG_DIR": "/home/me/mise"})
@example({"MISE_CONFIG_DIR": "/gate", "ORG_GATE_CHECKOUT": ""})
def test_only_a_held_job_loses_what_holds_it(env: dict[str, str]) -> None:
    """O."""
    assert own_config.own(env) == expected(env)


@given(COMMAND, ENV, st.integers(-64, 255))
def test_a_command_is_started_as_it_was_given(
    command: list[str], env: dict[str, str], status: int
) -> None:
    """N; a signal is counted as the shell counts it."""
    with answering(lambda _: Answer(status)) as tools:
        os.environ.update(env)
        named = {**os.environ, "MISE_TASK_NAME": "gate", "ORG_FINDINGS": ""}
        if not command:
            with pytest.raises(SystemExit) as usage:
                own_config.main(command)
            assert (usage.value.code, tools.calls) == (2, [])
            return
        said = ended("gate", lambda: own_config.main(command))
    [call] = tools.calls
    assert (call.argv, call.env) == (command, expected(named))
    assert said == (status if status >= 0 else 128 - status, "", "")
