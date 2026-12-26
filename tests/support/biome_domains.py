"""biome_domains's helpers, shared by both suites (#2706).

tests/unit/test_biome_domains.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

import json
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins


TASK = "lint:biome-domains"
VERSION = "2.5.7"
DOMAINS = "mise/biome-domains.tsv"
NURSERY = "mise/biome-nursery-domains.tsv"
CONFIG = "mise/biome-org.json"
DOMAIN_TABLE = """\
# a comment naming nothing
react\tidentity\tuseHook\treact,preact

project\torg\tnoCycles
"""
NURSERY_TABLE = "# rule, domain\nnoA\treact\nnoB\t-\n"
STUB = """\
import json, pathlib, sys
said = json.loads(pathlib.Path(__file__).with_name("answers.json").read_text())
if sys.argv[1:] == ["--version"]:
    sys.stdout.write(said["version"])
    sys.exit(said["status"])
if sys.argv[1] != "explain":
    sys.exit(2)
text = said["explain"].get(sys.argv[2])
if text is None:
    sys.stderr.write("no such rule\\n")
    sys.exit(1)
sys.stdout.write(text)
"""


def explanation(domain: str = "", triggers: tuple[str, ...] = ()) -> str:
    """Write what `biome explain` prints, as far as this reads it.

    A `- Name:` line under Summary comes first, which is not a domain,
    and a second domain with its own triggers follows, which is not read.

    Returns:
        The text.

    """
    text = "Summary\n\n- Name: decoy\n- No fix available.\n\n"
    if domain:
        text += f"Domains\n\n- Name: {domain}\n- The rule is recommended\n"
        if triggers:
            text += "- The rule is enabled when one of these dependencies"
            text += " are detected:\n"
            text += "".join(f"  - {t}\n" for t in triggers)
        text += "\n- Name: second\n- The rule is enabled when one of these"
        text += " dependencies are detected:\n  - second@>=1.0.0\n"
    return f"{text}\nDescription\n\n- Name: prose\n"


AGREED = {
    "useHook": explanation("react", ("react@>=16.0.0", "preact@>=10.0.0")),
    "noCycles": explanation("project"),
    "noA": explanation("react"),
    "noB": explanation(),
}


class Planted:
    """A tracked tree with both tables and the config, and a stub biome."""

    def __init__(self, root: Path, stubs: Path, store: standins.Store) -> None:
        """Plant tables and answers that agree, and track the tree."""
        self.root = root
        self.stubs = stubs
        self.answers: dict[str, str] = dict(AGREED)
        self.version = f"Version: {VERSION}\n"
        self.status = 0
        self.write(DOMAINS, DOMAIN_TABLE)
        self.write(NURSERY, NURSERY_TABLE)
        self.name(["noA", "noB"])
        store.plant(stubs / "biome", f"#!{sys.executable}\n{STUB}")
        self.answer()

    def write(self, name: str, text: str) -> None:
        """Write one file of the tree."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def name(self, rules: list[str]) -> None:
        """Write the org config, naming these nursery rules."""
        doc = {"linter": {"rules": {"nursery": dict.fromkeys(rules, "error")}}}
        self.write(CONFIG, json.dumps(doc))

    def answer(self) -> None:
        """Write what the stub biome answers."""
        said = {"version": self.version, "status": self.status}
        said["explain"] = self.answers
        (self.stubs / "answers.json").write_text(json.dumps(said))
