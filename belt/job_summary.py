"""A line on the run's own page, the one way a belt command adds one (#3296).

A runner names the page it shows for a job in GITHUB_STEP_SUMMARY. Off a
runner nothing names one, and nothing is written.

- `say(line)`: the line in the log, under the task's name as a finding or a
  skip is (`findings.task_name`), flushed as it is printed, and on the page.
- `item(line)`: the line on the page alone, for a command whose log says it
  in other words.

A line is one item of a list. A command whose page is a document of its own,
or that refuses to run with no page, writes it itself.
"""

import os
from pathlib import Path

from belt import findings, workflow_command


def item(line: str) -> None:
    """Add a line to the run's page, where the runner names one."""
    page = os.environ.get("GITHUB_STEP_SUMMARY")
    if page:
        with Path(page).open("a") as out:
            out.write(f"- {line}\n")


def say(line: str) -> None:
    """Print a line under the task's name, and add it to the run's page."""
    workflow_command.say(f"{findings.task_name()}: {line}")
    item(line)
