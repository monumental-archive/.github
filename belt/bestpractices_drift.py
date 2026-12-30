"""Compare a published Best Practices entry with the file it is answered from.

Org canon (#1536). A repository's answers live in its own
`.bestpractices.json`, and bestpractices.dev reads that file only when
the form is re-entered. Nothing compared the two, so the published
entry sat behind the measured answers: on 2026-11-18 the canon's entry
still read Unmet on six criteria its file answered Met.

THE FILE IS THE SOURCE. A difference is fixed by re-entering the form
from the file (docs/best-practices.md), never by editing the file to
match the site, so every finding names that step.

    belt bestpractices-drift

skips by name in a tree that tracks no `.bestpractices.json`, reads
the project id from the tracked README's live bestpractices.dev shield
(skipped by name when it carries none), fetches the entry with `curl`
through audit:badges' own `ask` (identified, retried, the status kept,
#1161: a refusal or an outage is a question unanswered, red, and never
reported as drift), and exits 1 naming each criterion whose status or
justification differs from the file. The repository the findings name
is `GITHUB_REPOSITORY`, else the tree's directory.

The site renders Baseline criteria under their display names
(`OSPS-AC-01.01_status`) while the file carries the input names the
app accepts (`osps_ac_01_01_status`, #379), so a file key is looked up
under its display name. Every `_status` and `_justification` key in
the file is compared; nothing the file does not answer is. Each answer,
in the file and on the site, is a string or null: any other value is
refused by name where the document is read (#1681).
"""

import argparse
import json
import os
import re
import shutil
from pathlib import Path

from belt import audit_badges, decoded, findings, tracked, workflow_command
from belt.skipped import Skip, skipped
from belt.typed_std import required

FILE = ".bestpractices.json"
# The README a repository's page shows, in any case.
READMES = (":(icase)readme", ":(icase)readme.md", ":(icase)readme.markdown")

# A live shield on the entry: the metal badge or the Baseline one.
SHIELD = re.compile(
    r"https://(?:www\.)?bestpractices\.dev/projects/(\d+)/(?:badge|baseline)\b"
)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
BASELINE = re.compile(r"osps_([a-z]{2})_(\d{2})_(\d{2})_(status|justification)")
FIELD = re.compile(r"(.+)_(status|justification)")
STEP = (
    "re-enter the form from the file (docs/best-practices.md); the file is",
    "the source, never edit it to match the site (#1536)",
)


def project(readme: str, repo: str) -> str | None:
    """Find the entry a README's live shields name.

    Commented-out shields are not live, so comments are cut first.

    Returns:
        The entry's id, or None when no live shield names one.

    Raises:
        findings.RefusedError: the shields name more than one entry,
            the repository its subject.

    """
    live = COMMENT.sub("", readme)
    named = {required(m, 1) for m in SHIELD.finditer(live)}
    ids = sorted(sorted(named), key=len)
    if len(ids) > 1:
        raise findings.RefusedError(
            "cannot tell which entry to compare",
            [f"README shields name more than one entry: {', '.join(ids)}"],
            subject=repo,
        )
    return ids[0] if ids else None


def site_key(key: str) -> str:
    """Return the name the site's JSON carries a file key under.

    Returns:
        `OSPS-XX-NN.MM_<field>` for a Baseline key, else the key itself.

    """
    found = BASELINE.fullmatch(key)
    if found is None:
        return key
    family, control, item, field = (required(found, n) for n in range(1, 5))
    return f"OSPS-{family.upper()}-{control}.{item}_{field}"


def shown(value: str | None) -> str:
    """Render a status for a finding.

    Returns:
        The value as JSON would write it, or `absent`.

    """
    return "absent" if value is None else json.dumps(value)


def answers(document: dict[str, object], where: str) -> dict[str, str | None]:
    """Read the file's answers: its `_status` and `_justification` keys.

    Returns:
        Each answer under its file key, in the file's order.

    Raises:
        UndecodableError: an answer is not a string or null.

    """
    found: dict[str, str | None] = {}
    for key, value in document.items():
        if FIELD.fullmatch(key) is None:
            continue
        if value is not None and not isinstance(value, str):
            raise decoded.UndecodableError(f"{where}: {key} is not a string or null")
        found[key] = value
    return found


def published(entry: dict[str, object], keys: list[str]) -> dict[str, str | None]:
    """Read the site's answer to each file key, under its display name.

    Returns:
        Each answer under its file key; None where the site has none.

    Raises:
        UndecodableError: an answer is not a string or null.

    """
    found: dict[str, str | None] = {}
    for key in keys:
        value = entry.get(site_key(key))
        if value is not None and not isinstance(value, str):
            raise decoded.UndecodableError(
                f"the site's answer: {site_key(key)} is not a string or null"
            )
        found[key] = value
    return found


def drift(answers: dict[str, str | None], entry: dict[str, str | None]) -> list[str]:
    """List the criteria whose published answer differs from the file's.

    Both sides are keyed by the file's names. A justification the site
    holds as null equals an empty one.

    Returns:
        One line per criterion, in the file's order; empty when they agree.

    """
    found: dict[str, list[str]] = {}
    for key, want in answers.items():
        match = FIELD.fullmatch(key)
        if match is None:
            continue
        criterion, field = required(match, 1), required(match, 2)
        have = entry.get(key)
        if field == "justification":
            if (have or "") != (want or ""):
                found.setdefault(criterion, []).append("justification differs")
        elif have != want:
            found.setdefault(criterion, []).append(
                f"status {shown(have)} on the site, {shown(want)} in the file"
            )
    return [f"{criterion}: {'; '.join(why)}" for criterion, why in found.items()]


def an_object(data: object, what: str) -> dict[str, object]:
    """Narrow a document to a JSON object.

    Returns:
        The object.

    Raises:
        findings.RefusedError: it is not one, naming `what`.

    """
    if not decoded.is_object(data):
        raise findings.RefusedError(f"{what} is not a JSON object")
    return data


def load(source: bytes, what: str) -> dict[str, object]:
    """Parse one JSON object something answered.

    Returns:
        The object.

    Raises:
        findings.RefusedError: the bytes are not a JSON document.

    """
    try:
        data = decoded.load_json(source)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"{what} is not JSON: {err}") from err
    return an_object(data, what)


def compare(path: str, repo: str, ident: str, answer: bytes) -> int:
    """Judge the fetched entry against the file.

    Returns:
        0 when the published entry matches the file.

    Raises:
        findings.RefusedError: either side cannot be read, or they
            differ, the entry its subject; or the file does not
            decode, the file its subject.

    """
    entry_name = f"{repo} (bestpractices.dev project {ident})"
    try:
        wanted = answers(an_object(decoded.json_file(Path(path)), path), path)
        entry = load(answer, "the site's answer")
        have = published(entry, list(wanted))
    except findings.RefusedError as err:
        raise findings.RefusedError(
            str(err), subject=err.subject or entry_name
        ) from err
    lines = drift(wanted, have)
    if lines:
        raise findings.RefusedError(
            f"the published entry differs from {path}:",
            [*lines, *STEP],
            subject=entry_name,
        )
    workflow_command.say(
        f"audit:bestpractices: {entry_name}: the published entry matches {path}"
    )
    return 0


def fetch(url: str, repo: str) -> tuple[str, bytes]:
    """Ask bestpractices.dev for the entry, as audit:badges asks an issuer.

    Returns:
        (HTTP status, body); the status is empty when curl answered
        nothing at all.

    Raises:
        findings.RefusedError: curl is not on PATH.

    """
    if shutil.which("curl") is None:
        raise findings.RefusedError("curl missing")
    answer = audit_badges.ask(f"audit:bestpractices ({repo})", url)
    return answer.code, answer.body


def repository() -> str:
    """Name the repository the findings and the skip speak of.

    Returns:
        `GITHUB_REPOSITORY`, else the working directory's name.

    """
    return os.environ.get("GITHUB_REPOSITORY") or Path.cwd().name


def entry() -> str | Skip:
    """Find the entry the tree's README names: the command's first step.

    A README whose shields name two entries is `project`'s refusal.

    Returns:
        The entry's id, or the skip where no answers file is tracked or
        no live shield names an entry.

    """
    here = Path.cwd()
    if not tracked.has(FILE, root=here):
        return Skip(f"no tracked {FILE}")
    repo = repository()
    readme = next(iter(tracked.tracked(*READMES, root=here)), None)
    ident = project(decoded.text_file(Path(readme)), repo) if readme else None
    return ident or Skip(f"{repo}: README carries no bestpractices.dev shield")


def audit(path: str, repo: str, ident: str) -> int:
    """Fetch the entry, and judge it against the file.

    Returns:
        0 when the entry matches.

    Raises:
        findings.RefusedError: the entry cannot be fetched or matched.

    """
    url = f"https://www.bestpractices.dev/projects/{ident}.json"
    code, answer = fetch(url, repo)
    if code != "200":
        raise findings.RefusedError(
            f"{url} did not answer — HTTP"
            f" {code or 'none'}, a question unanswered, not a drift",
            subject=repo,
        )
    return compare(path, repo, ident, answer)


def main(argv: list[str]) -> int:
    """Run the audit over the working directory's repository.

    Returns:
        The audit's status; 0 after the skip line.

    """
    argparse.ArgumentParser(
        prog="belt bestpractices-drift", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    ident = entry()
    if isinstance(ident, Skip):
        return skipped(ident.why)
    return audit(FILE, repository(), ident)
