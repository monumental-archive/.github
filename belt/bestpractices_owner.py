"""Say whether a Best Practices entry belongs to the repository wearing it.

Org canon (#1197). `audit:badges` asked bestpractices.dev whether a
project passes and never whether the project is the repository's own.
monumental-archive-db wore project 13998, which passes, and whose
`repo_url` names `github.com/CarlAllenn/monumental-archive-db`: a shield
bound to another repository's entry is a claim about that repository.

`verdict` takes the project JSON as bestpractices.dev serves it and the
repository wearing the shield; `audit:badges` (belt/audit_badges.py)
asks it in process. The comparison ignores case, one trailing slash and
one trailing `.git`, and nothing else: a redirect from an old owner is
still a mismatch, because the entry still names the old owner.

It answers None when the entry is the wearer's, and one line naming
both URLs when it is not, or when the entry names no repository at all.
"""

from dataclasses import dataclass
from typing import Self

from belt import decoded


def normalised(url: str) -> str:
    """Fold the differences the comparison ignores.

    Returns:
        The URL lowercased, with one trailing slash and then one trailing
        `.git` removed.

    """
    url = url.strip().lower()
    url = url.removesuffix("/")
    return url.removesuffix(".git")


@dataclass(frozen=True)
class Entry:
    """The two fields of a project entry the verdict reads."""

    project: str  # the entry's `id` as the finding writes it, or `?`
    repo_url: str | None  # None unless the entry carries a string

    @classmethod
    def of(cls, entry: dict[str, object]) -> Self:
        """Read the two fields from a decoded project object.

        Returns:
            The entry; a missing or non-string `repo_url` is None.

        """
        url = entry.get("repo_url")
        return cls(
            project=str(entry.get("id", "?")),
            repo_url=url if isinstance(url, str) else None,
        )


def finding(entry: Entry, wearer: str) -> str | None:
    """Compare an entry's repository with the wearer's.

    Returns:
        None when the entry belongs to the wearer, else the finding.

    """
    project = entry.project
    repo_url = entry.repo_url
    if repo_url is None or not repo_url.strip():
        return f"project {project} names no repo_url, so nothing binds it to {wearer}"
    if normalised(repo_url) == normalised(wearer):
        return None
    return (
        f"project {project}'s repo_url is {repo_url}, not {wearer}, "
        "the repository wearing it"
    )


def verdict(answer: bytes, wearer: str) -> str | None:
    """Judge the issuer's answer, as it came, against the wearer.

    Returns:
        None when the entry is the wearer's, else the one line saying
        why not: the answer is not JSON, not a project object, or not
        the wearer's entry.

    """
    try:
        entry = decoded.load_json(answer)
    except decoded.UndecodableError as err:
        return f"the issuer's answer is not JSON: {err}"
    if not decoded.is_object(entry):
        return "the issuer's answer is not a project object"
    return finding(Entry.of(entry), wearer)
