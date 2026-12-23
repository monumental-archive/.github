"""The canon's own security records, judged as audit:security-config does (#1213).

The two records and the roster are the tree's, read by the command
where the task runs it, so the gate holds that the files the audit
reads are there, are in the shape it reads, and state what the org's
recorded answers state (tests/support/security_config.py). Whether the
live org still answers so is the weekly audit's own question. The rows
on what the command does are tests/unit/test_security_config.py's.
"""

from typing import TYPE_CHECKING

from belt import decoded, launcher
from belt import security_config as sc
from tests.repo import support as repo_support
from tests.support.security_config import Live

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest


def test_the_trees_records_and_roster_agree_with_the_recorded_answers(
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The command over the canon's own files ends 0 and refuses nothing."""
    as_task("audit:security-config")
    monkeypatch.chdir(repo_support.CANON)
    record = decoded.load_json((repo_support.CANON / sc.PRIVATE_RECORD).read_bytes())
    live = Live(decoded.as_object(record, sc.PRIVATE_RECORD))
    assert (launcher.ended(lambda: sc.main([], live)), capfd.readouterr().err) == (
        0,
        "",
    )
