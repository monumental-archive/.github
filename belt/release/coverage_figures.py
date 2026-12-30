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

`choose` names every artifact of this commit, each with the run that
kept it, `judge` a run's address, and `figures` the leg lines, for
coverage_floor's writer. A commit that merged through the queue has two
artifacts of each name, its merge-group run's and its push run's, and
only a run's end says whether its figures may be read, so `choose` picks
none and the caller judges each (#3640). The forge is read by that
caller, `belt derive-coverage-floor`
(belt/release/derive_coverage_floor.py), with its GH_TOKEN: this file
decides and starts nothing. A figure is taken only when everything
about it is this commit's: an unexpired artifact of that name, kept by
a run of THIS commit (`head_sha`), on a merge-group or push event (a
pull request's run judges a commit that never lands), that completed
successfully, holding one well-formed leg line or more. Anything else
is refused by name, a `findings.RefusedError`, and the caller
measures as it always did:
a slower release, never a floor derived from another commit's figure.
The ratchet law is not here; `coverage_floor.py` judges the figure
whichever way it arrived.

stdlib and the belt's decoded.py only.
"""

import io
import lzma
import re
import zipfile
import zlib
from compression import zstd
from dataclasses import dataclass

from belt import decoded, findings

LABEL = "release:coverage-floor"
FILE = "coverage-figures.txt"
# The runs that judge the tree that lands.
EVENTS = frozenset({"merge_group", "push"})
# What `zipfile` raises on a zip it cannot read, by its documentation and
# its decompressors': not a zip, no such member, encrypted or packed in a
# way it does not know, a directory that points outside the file, and data
# each of its codecs refuses (#3651). The bytes are in memory, so an
# OSError is bz2's.
UNREADABLE = (
    zipfile.BadZipFile,
    KeyError,
    RuntimeError,
    ValueError,
    EOFError,
    OSError,
    lzma.LZMAError,
    zlib.error,
    zstd.ZstdError,
)
# One leg line as `belt coverage-measure` prints it: a percentage.
LEG = re.compile(r"[a-z][a-z0-9-]*\s+[0-9]+(\.[0-9]+)?")


@dataclass(frozen=True, order=True)
class Candidate:
    """An artifact that may be read, ordered by the run that kept it."""

    run: int
    artifact: int


def name(sha: str, leg: str = "") -> str:
    """Name the gate's artifact for one commit, and one leg's if named.

    Returns:
        `coverage-figures-<sha>` for the gate job's figures, or
        `coverage-figures-<leg>-<sha>` for one pgrx job's (#1692).

    """
    return f"coverage-figures-{leg}-{sha}" if leg else f"coverage-figures-{sha}"


def choose(listing: object, sha: str, leg: str = "") -> list[Candidate]:
    """Name this commit's artifacts in an artifacts listing.

    An entry not in GitHub's shape, or another name's, is passed over;
    one of the commit's name whose run, ids or run head do not decode
    is refused, with the reader's reason (#1676).

    Returns:
        Every unexpired artifact of the commit's name (and the leg's,
        when one is named) kept by a run of that commit, one or more, in
        the order of their run ids.

    Raises:
        findings.RefusedError: no such artifact, only ones for another commit, or
            one whose run, ids or run head do not decode.

    """
    entries = listing.get("artifacts") if decoded.is_object(listing) else None
    if not decoded.is_array(entries):
        raise findings.RefusedError("the artifacts listing is not one GitHub writes")
    wanted = name(sha, leg)
    named: list[tuple[str, Candidate]] = []
    for entry in entries:
        if (
            not decoded.is_object(entry)
            or entry.get("name") != wanted
            or entry.get("expired") is not False
        ):
            continue
        kept = decoded.as_object(
            entry.get("workflow_run"), f"the artifact {wanted}'s run"
        )
        artifact = decoded.as_int(entry.get("id"), f"the artifact {wanted}'s id")
        run = decoded.as_int(kept.get("id"), f"the artifact {wanted}'s run id")
        head = decoded.as_str(kept.get("head_sha"), f"the artifact {wanted}'s run head")
        named.append((head, Candidate(run, artifact)))
    if not named:
        raise findings.RefusedError(f"no unexpired gate artifact {wanted}")
    ours = sorted(candidate for head, candidate in named if head == sha)
    if not ours:
        others = ", ".join(sorted({head for head, _ in named}))
        raise findings.RefusedError(
            f"the artifact {wanted} was kept by a run of {others}, not {sha}"
        )
    return ours


def judge(run: object, sha: str) -> str:
    """Hold the run that kept the artifact to this commit and a green end.

    Returns:
        The run's address, for the step's log.

    Raises:
        findings.RefusedError: the run is for another commit or event, or did not
            complete successfully.

    """
    if not decoded.is_object(run):
        raise findings.RefusedError("the run is not one GitHub writes")
    number = run.get("id")
    head, event = run.get("head_sha"), run.get("event")
    status, conclusion = run.get("status"), run.get("conclusion")
    if head != sha:
        raise findings.RefusedError(f"run {number} is for {head}, not {sha}")
    if event not in EVENTS:
        raise findings.RefusedError(
            f"run {number} is a {event} run, not merge_group or push"
        )
    if status != "completed" or conclusion != "success":
        raise findings.RefusedError(
            f"run {number} is {status}/{conclusion}, not completed/success"
        )
    url = run.get("html_url")
    return url if isinstance(url, str) else f"run {number}"


def figures(text: str, leg: str = "") -> str:
    """Check the figures file: one `<leg> <percent>` line or more.

    With a leg named, the file is one pgrx job's (#1692), and holds that
    leg's line and nothing else.

    Returns:
        The lines, newline-terminated.

    Raises:
        findings.RefusedError: an empty file, a line that is not a leg, or not
            exactly the named leg.

    """
    lines = [line.strip() for line in decoded.lines(text) if line.strip()]
    if not lines:
        raise findings.RefusedError(f"{FILE} holds no leg")
    for line in lines:
        if not LEG.fullmatch(line):
            raise findings.RefusedError(
                f"{FILE} holds a line that is not a leg: {line!r}"
            )
    held = [line.split()[0] for line in lines]
    if leg and held != [leg]:
        raise findings.RefusedError(f"{FILE} holds {' '.join(held)}, not exactly {leg}")
    return "".join(f"{line}\n" for line in lines)


def unpack(data: bytes) -> str:
    """Read the figures file out of the artifact's zip.

    Returns:
        Its text.

    Raises:
        findings.RefusedError: not a zip, or no figures file that reads in it.

    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return decoded.load_text(archive.read(FILE))
    except UNREADABLE as error:
        raise findings.RefusedError(
            f"the artifact holds no readable {FILE} ({error})"
        ) from error


def parse(data: bytes) -> object:
    """Decode a JSON response through the canon's one loader.

    Returns:
        The document, to be narrowed by the decision that reads it.

    Raises:
        findings.RefusedError: the response is not strict JSON; decoded.py says
            why.

    """
    try:
        return decoded.load_json(data)
    except decoded.UndecodableError as error:
        raise findings.RefusedError(
            f"the forge answered with something that is not JSON ({error})"
        ) from None
