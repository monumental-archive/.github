"""A stand-in for a tool whose report a command reads.

It logs its arguments, says a line on stderr, prints the row's document and
exits with the row's status, each read from its environment: a program's
text holds no row's answers (tests/support/standins.py).

    stele = StubTool(tmp_path, "stele", "stub stele: walking", store)
    environ |= stele.answer(json.dumps(PASS), 0)
"""

import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

PROGRAM = f"""\
#!{sys.executable}
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write("\\t".join(sys.argv[1:]) + "\\n")
print(os.environ["STUB_SAYS"], file=sys.stderr)
with open(os.environ["STUB_DOC"]) as doc:
    sys.stdout.write(doc.read())
sys.exit(int(os.environ["STUB_RC"]))
"""


class StubTool:
    """One tool's stand-in, in a directory to put first on PATH."""

    def __init__(
        self, directory: Path, name: str, says: str, store: standins.Store
    ) -> None:
        """Plant it in `directory/bin`, its log and its document beside that."""
        self.says = says
        self.bin = directory / "bin"
        self.log = directory / f"{name}.log"
        self.doc = directory / "doc.json"
        store.plant(self.bin / name, PROGRAM)

    def answer(self, document: str, status: int) -> dict[str, str]:
        """Have it print `document` and exit `status`.

        Returns:
            The variables it is started with.

        """
        self.doc.write_text(document)
        return {
            "STUB_LOG": str(self.log),
            "STUB_SAYS": self.says,
            "STUB_DOC": str(self.doc),
            "STUB_RC": str(status),
        }

    def logged(self) -> list[str]:
        """Read its argument log.

        Returns:
            One line per call, its arguments tab-joined.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()
