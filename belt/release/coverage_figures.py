"""Read the gate's coverage figures for the commit being released (#1622).

The release job used to measure coverage itself, minutes after the
merge queue's gate had measured the same commit with the same script:
three minutes on the canon, a whole instrumented build on a Rust
repository, and a Release PR naming the previous commit for that long.
The gate now keeps the `<leg> <percent>` lines coverage:check judged as
an artifact named for its commit, `coverage-figures-<sha>`, on the
merge-group and default-branch push runs.

    gh api .../artifacts?name=...  -> choose(parse(...), sha)
    gh api .../runs/<run>          -> judge(parse(...), sha)
    gh api .../artifacts/<id>/zip  -> figures(unpack(...))

`choose` names the artifact and the run that kept it, `judge` the
run's address, and `figures` the leg lines, for coverage_floor's
writer. The forge is read by the caller, `belt derive-coverage-floor`
(belt/release/derive_coverage_floor.py), with its GH_TOKEN: this file
decides and starts nothing. The figure is taken only when everything
about it is this commit's: an unexpired artifact of that name, kept by
a run of THIS commit (`head_sha`), on a merge-group or push event (a
pull request's run judges a commit that never lands), that completed
successfully, holding one well-formed leg line or more. Anything else
is refused by name, exit 1, and the caller measures as it always did:
a slower release, never a floor derived from another commit's figure.
The ratchet law is not here; `coverage_floor.py` judges the figure
whichever way it arrived.

stdlib and the belt's decoded.py only.
"""

import io
import re
import zipfile
from dataclasses import dataclass

from belt import decoded

LABEL = "release:coverage-floor"
FILE = "coverage-figures.txt"
# The runs that judge the tree that lands.
EVENTS = frozenset({"merge_group", "push"})
# One leg line as `belt coverage-measure` prints it: a percentage, or
# `not-held` for a leg the run cannot measure exactly (#2163).
LEG = re.compile(r"[a-z][a-z0-9-]*\s+([0-9]+(\.[0-9]+)?|not-held)")


class RefusedError(Exception):
    """The figure cannot be used; the message says why."""


@dataclass(frozen=True)
class Choice:
    """The artifact to read, and the run that kept it."""

    artifact: int
    run: int


def name(sha: str, leg: str = "") -> str:
    """Name the gate's artifact for one commit, and one leg's if named.

    Returns:
        `coverage-figures-<sha>` for the gate job's figures, or
        `coverage-figures-<leg>-<sha>` for one pgrx job's (#1692).

    """
    return f"coverage-figures-{leg}-{sha}" if leg else f"coverage-figures-{sha}"


def choose(listing: object, sha: str, leg: str = "") -> Choice:
    """Pick this commit's artifact from an artifacts listing.

    An entry not in GitHub's shape, or another name's, is passed over;
    one of the commit's name whose run, ids or run head do not decode
    is refused, with the reader's reason (#1676).

    Returns:
        The newest unexpired artifact of the commit's name (and the leg's,
        when one is named) kept by a run of that commit.

    Raises:
        RefusedError: no such artifact, only ones for another commit, or
            one whose run, ids or run head do not decode.

    """
    entries = listing.get("artifacts") if decoded.is_object(listing) else None
    if not decoded.is_array(entries):
        msg = "the artifacts listing is not one GitHub writes"
        raise RefusedError(msg)
    wanted = name(sha, leg)
    named: list[tuple[int, int, str]] = []
    for entry in entries:
        if (
            not decoded.is_object(entry)
            or entry.get("name") != wanted
            or entry.get("expired") is not False
        ):
            continue
        try:
            kept = decoded.as_object(
                entry.get("workflow_run"), f"the artifact {wanted}'s run"
            )
            artifact = decoded.as_int(entry.get("id"), f"the artifact {wanted}'s id")
            run = decoded.as_int(kept.get("id"), f"the artifact {wanted}'s run id")
            head = decoded.as_str(
                kept.get("head_sha"), f"the artifact {wanted}'s run head"
            )
        except decoded.UndecodableError as error:
            raise RefusedError(str(error)) from error
        named.append((artifact, run, head))
    if not named:
        msg = f"no unexpired gate artifact {wanted}"
        raise RefusedError(msg)
    ours = [(artifact, run) for artifact, run, head in named if head == sha]
    if not ours:
        others = ", ".join(sorted({head for _, _, head in named}))
        msg = f"the artifact {wanted} was kept by a run of {others}, not {sha}"
        raise RefusedError(msg)
    artifact, run = max(ours)
    return Choice(artifact, run)


def judge(run: object, sha: str) -> str:
    """Hold the run that kept the artifact to this commit and a green end.

    Returns:
        The run's address, for the step's log.

    Raises:
        RefusedError: the run is for another commit or event, or did not
            complete successfully.

    """
    if not decoded.is_object(run):
        msg = "the run is not one GitHub writes"
        raise RefusedError(msg)
    number = run.get("id")
    head, event = run.get("head_sha"), run.get("event")
    status, conclusion = run.get("status"), run.get("conclusion")
    if head != sha:
        msg = f"run {number} is for {head}, not {sha}"
        raise RefusedError(msg)
    if event not in EVENTS:
        msg = f"run {number} is a {event} run, not merge_group or push"
        raise RefusedError(msg)
    if status != "completed" or conclusion != "success":
        msg = f"run {number} is {status}/{conclusion}, not completed/success"
        raise RefusedError(msg)
    url = run.get("html_url")
    return url if isinstance(url, str) else f"run {number}"


def figures(text: str, leg: str = "") -> str:
    """Check the figures file: one `<leg> <percent>` line or more.

    With a leg named, the file is one pgrx job's (#1692), and holds that
    leg's line and nothing else.

    Returns:
        The lines, newline-terminated.

    Raises:
        RefusedError: an empty file, a line that is not a leg, or not
            exactly the named leg.

    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        msg = f"{FILE} holds no leg"
        raise RefusedError(msg)
    for line in lines:
        if not LEG.fullmatch(line):
            msg = f"{FILE} holds a line that is not a leg: {line!r}"
            raise RefusedError(msg)
    held = [line.split()[0] for line in lines]
    if leg and held != [leg]:
        msg = f"{FILE} holds {' '.join(held)}, not exactly {leg}"
        raise RefusedError(msg)
    return "".join(f"{line}\n" for line in lines)


def unpack(data: bytes) -> str:
    """Read the figures file out of the artifact's zip.

    Returns:
        Its text.

    Raises:
        RefusedError: not a zip, or no figures file in it.

    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return decoded.load_text(archive.read(FILE))
    except (zipfile.BadZipFile, KeyError, decoded.UndecodableError) as error:
        msg = f"the artifact holds no readable {FILE} ({error})"
        raise RefusedError(msg) from error


def parse(data: bytes) -> object:
    """Decode a JSON response through the canon's one loader.

    Returns:
        The document, to be narrowed by the decision that reads it.

    Raises:
        RefusedError: the response is not strict JSON; decoded.py says
            why.

    """
    try:
        return decoded.load_json(data)
    except decoded.UndecodableError as error:
        msg = f"the forge answered with something that is not JSON ({error})"
        raise RefusedError(msg) from None
