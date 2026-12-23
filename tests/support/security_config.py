"""security_config's stand-in for `gh api`, shared by both suites (#2803).

tests/unit/test_security_config.py judges recorded records against it,
and tests/repo/test_security_config.py the tree's own. The answers are
the ones under tests/testdata/security-config/ (tests/testdata/SOURCE.md
says how each was fetched), and hold only the public configuration.

The private configuration (#2223) is not in those answers: it did not
exist when they were fetched. `private_configuration` builds the
answers GitHub gives for one made from a private record and attached
to the private member, enforced, under an id no live configuration
has. It is the shape the audit expects, not evidence of the live org.
"""

import copy
from pathlib import Path

from belt import decoded

DATA = Path(__file__).resolve().parents[1] / "testdata" / "security-config"
OWNER = "monumental-archive"
CFG = f"orgs/{OWNER}/code-security/configurations"
DEFAULTS = f"{CFG}/defaults"
PUBLIC_CID = 265775
ATTACHED = f"{CFG}/{PUBLIC_CID}/repositories?per_page=100"
PRIVATE_CID = 999001
PRIVATE_ATTACHED = f"{CFG}/{PRIVATE_CID}/repositories?per_page=100"
LISTING = f"orgs/{OWNER}/repos?per_page=100"


def recorded(name: str) -> object:
    """Read one recorded document.

    Returns:
        The parsed value.

    """
    return decoded.load_json((DATA / name).read_bytes())


def private_configuration(record: dict[str, object]) -> dict[str, object]:
    """Build the defaults row for a configuration made from a private record.

    Returns:
        The row, with the server's fields GitHub adds.

    """
    return {
        "default_for_new_repos": "private_and_internal",
        "configuration": {
            "id": PRIVATE_CID,
            "target_type": "organization",
            **record,
            "url": f"https://api.github.com/{CFG}/{PRIVATE_CID}",
            "html_url": "https://github.com/organizations/monumental-archive/"
            f"settings/security_products/configurations/edit/{PRIVATE_CID}",
            "created_at": "2026-12-03T00:00:00Z",
            "updated_at": "2026-12-03T00:00:00Z",
        },
    }


class Live:
    """A fake `gh api`: the fetched answers, editable per case, and its calls."""

    def __init__(self, private: dict[str, object]) -> None:
        """Load the live answers; `private` is the private configuration's record."""
        self.calls: list[tuple[str, bool]] = []
        defaults = decoded.as_array(recorded("defaults.json"), "defaults")
        self.answers: dict[str, tuple[int, object]] = {
            LISTING: (200, recorded("listing.json")),
            DEFAULTS: (200, [*defaults, private_configuration(private)]),
            ATTACHED: (200, recorded("repositories.json")),
            PRIVATE_ATTACHED: (
                200,
                [
                    {
                        "status": "enforced",
                        "repository": {"name": "monumental-archive", "private": True},
                    }
                ],
            ),
        }

    def __call__(self, endpoint: str, *, paginate: bool) -> tuple[int, object]:
        """Answer one read, keeping the call.

        Returns:
            (status, body) as gh_fetch would.

        """
        self.calls.append((endpoint, paginate))
        return copy.deepcopy(self.answers[endpoint])

    def rows(self, endpoint: str) -> list[object]:
        """Read one answer's body as the list of rows a case edits in place.

        Returns:
            The body itself, not a copy.

        """
        _, body = self.answers[endpoint]
        return decoded.as_array(body, endpoint)
