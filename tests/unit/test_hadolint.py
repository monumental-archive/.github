"""lint:hadolint refuses a repository's escape (#2415).

hadolint reads an escape from the Dockerfile it lints, a `# hadolint
ignore=` comment. The command refuses it with the tool's own switch,
`--disable-ignore-pragma`. The row plants the escape over the one
finding it names and calls belt/hadolint.py's `main` in this process
with the belt's real hadolint: the finding is read, and the command is
red. The table of every branch is tests/unit/test_tool_commands.py's;
this file runs under the belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

from belt import hadolint, launcher
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

# Pinned by tag and asked for a package with no version: DL3018 and no
# other finding (measured on hadolint 2.15.1), with the comment that
# would have silenced it.
IGNORED = """\
FROM alpine:3.20
# hadolint ignore=DL3018
RUN apk add --no-cache curl
USER 65534
"""


def test_the_escape_is_not_honoured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """The finding the planted escape names is read, and the command is red."""
    support.tool("hadolint")
    as_task("lint:hadolint")
    (tmp_path / "Dockerfile").write_text(IGNORED)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: hadolint.main([]))
    out, err = capfd.readouterr()
    assert status != 0, out + err
    assert "DL3018" in out, out + err
