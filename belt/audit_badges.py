r"""Re-check every README shield in the org against its issuer.

    belt audit-badges

The walk of `audit:badges` (#1633, under #1544; a package command since
#2191), and its canon-only guard (#2706): a tree that tracks no
security/identity.toml is not the canon and skips. It runs in the
canon's checkout with GITHUB_REPOSITORY_OWNER and the belt's env.

A badge is a fact computed by somebody else's service, earned once and
then trusted forever, exactly the claim shape this org refuses
everywhere else (#215; audit:attestations is the pattern). This walks
every org repo's README and, for every shield found, asks the issuer
whether it still agrees. Loud by construction: an unrecognised shield
fails (a badge nobody can check is a badge nobody is checking), an
issuer returning nothing fails (a check that reads nothing must never
report clean), and a Scorecard shield with no floor line fails. The
Scorecard leg is a per-repo ratcheted floor
(security/scorecard-floors.txt): regression is the signal, never the
absolute.

Presence is asserted through the derivation, not re-derived here (#316
finding 5): each repo's badge block must be fix:badges' render (the
markers prove it; lint:badges in that repo's own gate proves the render
matches its tree), so a shield this walk does not see is one the
derivation said does not apply, never one nobody looked for.
.badge-states' declared lines (pending a human step, or exemplary with
no data by construction) are reported by name, so a Monday summary
reads as state, not as expected-red noise (dependency-track.md:46).

ONE way to ask an issuer (#1161): `ask`. Every leg that used
`curl -sf` folded three different answers into one: the issuer said no,
the issuer refused to talk, the issuer was down. crates.io refuses an
unidentified client with a 403 before it looks anything up (#907), so
edtf-core, published since July, was reported "not on crates.io" on the
first run that reached the leg. `ask` identifies the client and keeps
the status, so a leg says "absent" only on a 404, and `unanswered`
names everything else as a question nobody answered: still red, never
an accusation. GitHub is asked through `gh`, each question with its
own `--jq`.

A cached answer past its own lifetime (#1649). The Scorecard API served
stele a 404 that had sat in its cache for twelve hours against
`max-age=600` while the API held stele's result. So `ask` keeps the
headers and reads `stale`, the seconds a response is past its lifetime
(`Age` minus `s-maxage`, else `max-age`, when both are numbers and the
difference is positive). A header block per attempt or hop starts at its
status line, so the last block is the one read. An ABSENCE (a 404, or a
200 with nothing a leg can read) has to be the issuer's current word:
stale, it is a question unanswered. A PRESENCE carries its own evidence
and is judged on it whatever its cache age. One bound holds for both:
an answer older than this audit's own week (badges.yml runs it each
Monday), or whose age cannot be read, is not this audit's answer.
`Answer.heard` is the one reading of that rule.
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from itertools import accumulate, pairwise
from pathlib import Path
from typing import TYPE_CHECKING, override

from belt import bestpractices_owner, decoded, findings, identity, pinned, tracked
from belt.job_summary import say
from belt.skipped import skipped
from belt.typed_std import required

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "audit:badges"
FLOORS = "security/scorecard-floors.txt"
AUDIT_WEEK = 604800
# An hour's grace covers a Codecov upload still in flight.
IN_FLIGHT = 3600
RATCHET = 0.3
# bestpractices.dev's percentage for a passing badge.
PASSING = 100
EMPTY_DOT = "%E2%97%8B"
FULL_DOT = "%E2%97%8F"
MARKER = "<!-- badges:begin -->"
SHIELD = re.compile(r"!\[[^\]]*\]\([^)]+\)")
SHIELD_URL = re.compile(r"!\[[^\]]*\]\(([^) ]+).*\)")
AGE = re.compile(r"age: *([0-9]+) *")
SHARED_LIFE = re.compile(r"s-maxage=([0-9]+)")
LIFE = re.compile(r"(?:^|[ ,:])max-age=([0-9]+)")
REGISTRY = re.compile(r"img\.shields\.io/(crates|npm)/|img\.shields\.io/badge/ghcr")


def gh(*args: str) -> str | None:
    """Ask GitHub one question, its error output dropped.

    Returns:
        What gh printed, or None when it failed, or when a NUL a README
        holds is in the question, which no process can be started with.

    Raises:
        UndecodableError: what gh printed is not UTF-8, naming the question.

    """
    try:
        done = subprocess.run([pinned.tool("gh"), *args], capture_output=True)
    except ValueError:
        return None
    if done.returncode != 0:
        return None
    try:
        return decoded.load_text(done.stdout)
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(f"gh {' '.join(args[:2])}: {err}") from None


def exists(path: str) -> bool:
    """Say whether GitHub answers a path at all.

    Returns:
        True when `gh api <path>` succeeds.

    """
    return gh("api", path) is not None


def unbase64(text: str | None) -> str:
    """Decode GitHub's base64 file content, as `base64 -d` would.

    Returns:
        The text, empty for none or for what does not decode.

    """
    if not text:
        return ""
    try:
        return base64.b64decode(text).decode(errors="replace")
    except ValueError:
        return ""


def seconds(digits: str, name: str) -> int:
    """Read the seconds a header states.

    Returns:
        The number.

    Raises:
        UndecodableError: it has more digits than Python reads, naming the
            header.

    """
    try:
        return int(digits)
    except ValueError:
        raise decoded.UndecodableError(
            f"the {name} header states a number of {len(digits)} digits"
        ) from None


def cache_age(headers: str) -> tuple[int | None, int | None]:
    """Read the last header block's cache age and lifetime.

    A number of seconds that cannot be read is `seconds`' refusal.

    Returns:
        (seconds past its lifetime, its age): each None when the block
        makes no claim; the first None too unless it is positive.

    """
    age: int | None = None
    life: int | None = None
    for raw in headers.splitlines():
        line = raw.lower()
        if line.startswith("http/"):
            age, life = None, None
        found = AGE.fullmatch(line)
        if found is not None:
            age = seconds(required(found, 1), "Age")
        if line.startswith("cache-control:"):
            stated = SHARED_LIFE.search(line) or LIFE.search(line)
            life = (
                seconds(required(stated, 1), "Cache-Control")
                if stated is not None
                else None
            )
    stale = None
    if age is not None and life is not None and age - life > 0:
        stale = age - life
    return stale, age


@dataclass(frozen=True)
class Answer:
    """One issuer's answer: its status, its body and its cache age.

    `unread` is why its cache age could not be read, empty when it was.
    """

    code: str
    body: bytes
    stale: int | None = None
    old: int | None = None
    unread: str = ""

    def heard(self, read: str | bytes) -> str:
        """Read the answer under the cache rule.

        `read` is what the leg read from the answer; a leg whose
        evidence is the status itself passes the status.

        Returns:
            `unanswered`, `absent` (a 404, or a 200 with nothing read),
            or the HTTP status.

        """
        heard = self.code
        if self.code == "404" or (self.code == "200" and not read):
            heard = "absent"
        if heard == "absent" and self.stale is not None:
            heard = "unanswered"
        if self.old is not None or self.unread:
            heard = "unanswered"
        return heard

    def json(self) -> dict[str, object]:
        """Decode the body as a JSON object.

        Returns:
            The object. A body that is no JSON object propagates the
            loader's UndecodableError, which says why.

        """
        return decoded.as_object(decoded.load_json(self.body), "the answer")


def ask(agent: str, *args: str) -> Answer:
    """Ask an issuer, identified, retried, keeping the status and headers.

    Retried, because a single dropped connection is not an answer
    either: doi.org reset two of three lookups in one run and served all
    three a second later (measured 2026-11-14).

    Returns:
        The answer; its code is curl's `000`, or empty, when nothing came
        or curl ended early, or could not be started: it is not there, or
        the question holds a NUL. An answer whose cache age cannot be read says so.

    """
    command = [
        "curl",
        "-s",
        "--retry",
        "3",
        "--retry-all-errors",
        "--retry-delay",
        "2",
        "--max-time",
        "30",
        "-H",
        f"User-Agent: {agent}",
    ]
    with tempfile.NamedTemporaryFile(suffix=".headers") as dump:
        try:
            done = subprocess.run(
                [*command, "-D", dump.name, "-w", "\n%{http_code}", *args],
                capture_output=True,
            )
        except OSError, ValueError:
            return Answer(code="", body=b"")
        # A header field may hold any byte (RFC 9110, 5.5), each a character.
        headers = Path(dump.name).read_bytes().decode("latin-1")
    body, _, status = done.stdout.rpartition(b"\n")
    try:
        code = decoded.load_text(status)
    except decoded.UndecodableError:
        # curl writes the status last: it ended inside the body.
        return Answer(code="", body=b"")
    try:
        stale, age = cache_age(headers)
    except decoded.UndecodableError as err:
        return Answer(code=code, body=body, unread=str(err))
    old = age if age is not None and age > AUDIT_WEEK else None
    return Answer(code=code, body=body, stale=stale, old=old)


def scalar(value: object) -> str:
    """Write a JSON value as `jq -r` prints it, empty for null or false.

    Returns:
        The text.

    """
    if value is None or value is False:
        return ""
    if value is True:
        return "true"
    return str(value)


def truthy(value: object) -> bool:
    """Say whether jq reads a value as true: anything but null and false.

    Returns:
        The truth.

    """
    return value is not None and value is not False


def path_of(document: dict[str, object], *keys: str) -> object:
    """Follow keys into nested objects.

    Returns:
        The value, or None where a key or an object is missing.

    """
    value: object = document
    for key in keys:
        if not decoded.is_object(value):
            return None
        value = value.get(key)
    return value


def number(text: str) -> float:
    """Read a number as awk reads one: its leading numeric part, else 0.

    Returns:
        The number.

    """
    found = re.match(r"\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", text)
    return float(found.group(0)) if found else 0.0


class Parts(HTMLParser):
    """Where each part of a README starts, and whether it is a comment.

    html.parser decides where a comment ends, as a browser and GitHub's
    renderer do: `-->`, `--!>`, and the abrupt `<!-->` and `<!--->`
    (#2191; a hand-written strip knew only the first). It hands over a
    part's meaning and not its text, so a part is kept by its place.
    """

    def __init__(self) -> None:
        """Start with no part read."""
        super().__init__()
        # Each part's line and column, as `getpos` counts them.
        self.starts: list[tuple[tuple[int, int], bool]] = []

    def part(self, *, comment: bool = False) -> None:
        """Keep the place of the part being read."""
        self.starts.append((self.getpos(), comment))

    @override
    def handle_comment(self, data: str) -> None:
        """Read a comment."""
        self.part(comment=True)

    @override
    def handle_data(self, data: str) -> None:
        """Read text, its character references among it."""
        self.part()

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Read a start tag, or a self-closing one."""
        self.part()

    @override
    def handle_endtag(self, tag: str) -> None:
        """Read an end tag."""
        self.part()

    @override
    def handle_decl(self, decl: str) -> None:
        """Read a declaration."""
        self.part()

    @override
    def handle_pi(self, data: str) -> None:
        """Read a processing instruction."""
        self.part()

    @override
    def unknown_decl(self, data: str) -> None:
        """Read a CDATA section, the one marked section html.parser hands here."""
        self.part()


def uncommented(body: str) -> str:
    """Read a README with its HTML comments left out.

    Returns:
        The text as written, every comment gone; an unterminated one
        runs to the end, as a browser reads it.

    """
    reader = Parts()
    reader.feed(body)
    reader.close()
    lines = [0, *accumulate(len(line) + 1 for line in body.split("\n"))]
    starts = [lines[line - 1] + column for (line, column), _ in reader.starts]
    return "".join(
        body[start:end]
        for (start, end), (_, comment) in zip(
            pairwise([*starts, len(body)]), reader.starts, strict=True
        )
        if not comment
    )


def shields(body: str) -> list[str]:
    """List the URLs of the live markdown images in a README.

    Comments are left out first, so a deferred (commented-out) badge
    line is not audited as live. Where a comment ends is html.parser's
    to say: a strip that could not end a comment on the line it opened
    once swallowed every shield down to the next `-->`, so the walk read
    25 live shields org-wide as zero and reported clean (#316).

    Returns:
        Each shield's URL, in order.

    """
    urls: list[str] = []
    for line in uncommented(body).split("\n"):
        for image in SHIELD.finditer(line):
            whole = image.group(0)
            found = SHIELD_URL.fullmatch(whole)
            urls.append(required(found, 1) if found else whole)
    return urls


def link_target(body: str, url: str) -> str:
    """Find the file a static shield links, as the README writes it.

    The shield is a live one, as `shields` lists it, and may have a title
    after its URL.

    Returns:
        The link's target, without its fragment or a leading `./`;
        empty when the shield links nothing.

    """
    linked = re.search(
        rf"\]\({re.escape(url)}(?: [^)\n]*)?\)\]\(([^)\n]*)", uncommented(body)
    )
    if linked is None:
        return ""
    return required(linked, 1).partition("#")[0].removeprefix("./")


def floors() -> dict[str, str]:
    """Read each repository's Scorecard floor.

    Returns:
        The floor by the repository, as its first line in the file writes
        it; empty where that line names none.

    """
    held: dict[str, str] = {}
    for line in decoded.text_file(Path(FLOORS)).splitlines():
        match line.split():
            case [repo, floor, *_]:
                held.setdefault(repo, floor)
            case [repo]:
                held.setdefault(repo, "")
            case _:  # pragma: no mutate -- mypy's exhaustive-match needs the arm; a blank line is passed over either way
                pass
    return held


@dataclass
class Walk:
    """One run of the walk: the org, the identity and what was found."""

    owner: str
    floors: dict[str, str]
    scorecard: str
    actions: str
    ghcr: str
    codecov: str
    codecov_api: str
    agent: str
    fresh: str
    failed: list[str] = field(default_factory=list)
    checked: int = 0

    def fail(self, repo: str, text: str) -> None:
        """Record one repository's defect."""
        self.failed.append(f"{repo}({text})")

    def unanswered(self, repo: str, leg: str, who: str, answer: Answer) -> None:
        """Record an issuer that did not answer, never as an absence."""
        why = (
            f", answered from a cache {answer.stale} seconds past its lifetime"
            if answer.stale is not None
            else ""
        )
        if answer.old is not None:
            why = (
                f", answered from a cache {answer.old} seconds old, older than"
                " the audit's week"
            )
        if answer.unread:
            why = f", its cache age could not be read: {answer.unread}"
        self.fail(
            repo,
            f"{leg}: {who} did not answer — HTTP {answer.code or 'none'}{why}, a"
            " question unanswered, not an absence",
        )

    def document(self, repo: str, leg: str, answer: Answer) -> dict[str, object] | None:
        """Read an issuer's JSON object, or say why the issuer's answer is none.

        An answer that is no JSON object is the issuer's only when it
        heard 200 with a body: an error page or an expired cache says
        nothing to read, and the leg judges it by its status.

        Returns:
            The object; empty when the answer is not the issuer's; None
            after a finding naming the loader's reason.

        """
        try:
            return answer.json()
        except decoded.UndecodableError as err:
            if answer.heard(answer.body) != "200":
                return {}
            self.fail(repo, f"{leg}: the issuer's answer could not be read: {err}")
            return None

    def ask(self, *args: str) -> Answer:
        """Ask an issuer as this walk's identified client.

        Returns:
            The answer.

        """
        return ask(self.agent, *args)

    def repo(self, repo: str) -> None:
        """Walk one repository's README, an answer gh garbled its defect."""
        try:
            self._readme(repo)
        except decoded.UndecodableError as err:
            self.fail(repo, str(err))

    def _readme(self, repo: str) -> None:
        """Judge what one repository's README shows."""
        content = gh("api", f"repos/{self.owner}/{repo}/readme", "--jq", ".content")
        if not (content or "").strip():
            say(f"{repo}: no README, nothing asserted")
            return
        readme = unbase64(content)
        # Adoption is asserted, not assumed (#316 finding 5): the block
        # must be fix:badges' render, so a missing shield means "the
        # derivation said not applicable" rather than "nobody looked".
        if MARKER not in readme:
            self.fail(
                repo,
                "badge block not machine-rendered — no badges:begin marker;"
                " presence-blindness is only closed where fix:badges owns the"
                " block",
            )
            return
        self._states(repo)
        urls = shields(readme)
        if not urls:
            # fix:badges renders the three SLSA shields unconditionally,
            # so a rendered block can never be shield-free.
            self.fail(
                repo,
                "badge block rendered no shields — the derivation always emits"
                " the SLSA row, so this block is truncated or unparsable",
            )
            return
        for url in urls:
            self.checked += 1
            self._shield(repo, url, urls, readme)

    def _states(self, repo: str) -> None:
        """Report the declared states: the debt lines the render could not derive."""
        text = unbase64(
            gh(
                "api",
                f"repos/{self.owner}/{repo}/contents/.badge-states",
                "--jq",
                ".content",
            )
        )
        for line in text.splitlines():
            if line.startswith("#"):
                continue
            match line.split():
                case [name, "pending"]:
                    say(f"{repo}: {name} pending a human step (declared)")
                case [name, "exemplary"]:
                    say(f"{repo}: {name} exemplary, no data by construction (declared)")
                case _:  # pragma: no mutate -- mypy's exhaustive-match needs the arm; a line no case fits is passed over either way
                    pass

    def _shield(self, repo: str, url: str, urls: list[str], readme: str) -> None:
        """Judge one shield by its issuer."""
        for pattern, leg in self._legs():
            if pattern.fullmatch(url):
                leg(repo, url, urls, readme)
                return
        # Not silently skipped, by design: silently skipping reproduces
        # the exact gap this audit closes.
        self.fail(repo, f"unrecognised shield — nobody is checking it: {url}")

    def _legs(self) -> list[tuple[re.Pattern[str], Leg]]:
        """Match each shield to the leg that asks its issuer, in order.

        Returns:
            (pattern, leg) pairs; the first whose pattern matches wins.

        """
        bp = r"https://(?:www\.)?bestpractices\.dev/projects/.*"
        return [
            (
                re.compile(re.escape(self.scorecard) + r"/.*/badge"),
                self._score,
            ),
            (re.compile(bp + r"/badge"), self._best_practices),
            (re.compile(bp + r"/baseline"), self._baseline),
            (
                re.compile(r"https://api\.reuse\.software/badge/.*"),
                self._reuse,
            ),
            (
                re.compile(r"https://img\.shields\.io/endpoint\?url=.*"),
                self._level,
            ),
            (
                re.compile(
                    re.escape(self.actions) + r"/.*/actions/workflows/.*/badge\.svg",
                ),
                self._workflow,
            ),
            (
                re.compile(r"https://img\.shields\.io/badge/fair--software\.eu-.*"),
                self._fair,
            ),
            (re.compile(r"https://zenodo\.org/badge/DOI/.*"), self._doi),
            (
                re.compile(
                    r"https://img\.shields\.io/(?:crates/v|docsrs)/.*",
                ),
                self._crate,
            ),
            (re.compile(r"https://img\.shields\.io/npm/v/.*"), self._npm),
            (re.compile(re.escape(self.ghcr) + r".*"), self._package),
            (
                re.compile(
                    re.escape(self.codecov) + r"/.*/graph/badge\.svg",
                ),
                self._coverage,
            ),
            (
                re.compile(r"https://img\.shields\.io/github/v/release/.*"),
                self._release,
            ),
            (
                re.compile(r"https://img\.shields\.io/badge/licen.e-.*"),
                self._licence,
            ),
            (re.compile(r"https://img\.shields\.io/badge/.*"), self._static),
        ]

    def _score(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Judge a Scorecard shield against the repository's floor.

        The shield is the project's own API path with `/badge` added.
        """
        answer = self.ask(url.removesuffix("/badge"))
        document = self.document(repo, "scorecard", answer)
        if document is None:
            return
        score = scalar(document.get("score"))
        # The result dates itself; printed, never judged here (#1649).
        dated = scalar(document.get("date")).partition("T")[0]
        date = f"result of {dated}" if dated else ""
        floor = self.floors.get(repo)
        heard = answer.heard(score)
        if heard == "absent":
            self.fail(
                repo, "scorecard: issuer returned no score — a shield over nothing"
            )
        elif heard != "200":
            self.unanswered(
                repo, "scorecard", f"api.scorecard.dev, about {repo},", answer
            )
        elif not floor:
            self.fail(
                repo,
                f"scorecard: no floor in {FLOORS} — an unfloored badge is unwatched",
            )
        elif number(score) < number(floor):
            self.fail(repo, f"scorecard: {score} below floor {floor} — regression")
        elif number(score) >= number(floor) + RATCHET:
            said = f" ({date})" if date else ""
            say(
                f"{repo}: scorecard {score} well above floor {floor} — ratchet:"
                f" raise the floor{said}"
            )
        else:
            said = f", {date}" if date else ""
            say(f"{repo}: scorecard {score} (floor {floor}{said})")

    def _entry(
        self, repo: str, url: str, leg: str, shield: str
    ) -> tuple[str, dict[str, object]] | None:
        """Ask bestpractices.dev for the entry a shield names, bound to its wearer.

        Asked past the issuer's shared cache (#2084): bestpractices.dev
        sends `Cache-Control: no-store`, yet the varnish in front of it
        served entries a week old. A query the cache has never seen is
        the issuer's own answer; one value per run.

        Returns:
            (project id, entry) to judge, or None when a defect is
            already recorded.

        """
        ident = url.rsplit("/projects/", 1)[1].removesuffix(f"/{shield}")
        answer = self.ask(
            f"https://www.bestpractices.dev/projects/{ident}.json?{self.fresh}"
        )
        heard = answer.heard(answer.body)
        if heard == "absent":
            self.fail(repo, f"{leg}: issuer returned nothing for project {ident}")
            return None
        if heard != "200":
            self.unanswered(
                repo, leg, f"bestpractices.dev, about project {ident},", answer
            )
            return None
        wearer = f"https://github.com/{self.owner}/{repo}"
        owned = bestpractices_owner.verdict(answer.body, wearer)
        if owned is not None:
            self.fail(repo, f"{leg}: {owned}")
            return None
        # The verdict read the body as a project object: it decodes.
        return ident, answer.json()

    def _best_practices(
        self, repo: str, url: str, _urls: list[str], _readme: str
    ) -> None:
        """Judge the Best Practices passing badge."""
        found = self._entry(repo, url, "bestpractices", "badge")
        if found is None:
            return
        ident, document = found
        percentage = document.get("badge_percentage_0")
        passing = isinstance(percentage, (int, float)) and percentage >= PASSING
        if not passing:
            self.fail(repo, "bestpractices: passing percentage below 100")
        elif lost(document):
            self.fail(repo, "bestpractices: issuer records a LOST baseline")
        else:
            say(f"{repo}: bestpractices {ident} passing")

    def _baseline(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Judge the OSPS Baseline shield on the same entry.

        Its own truth is the achieved/lost pair, not the metal
        percentage: a shield claiming a level the issuer never recorded,
        or one it has since withdrawn, is the drift #168 watches for.
        """
        found = self._entry(repo, url, "baseline", "baseline")
        if found is None:
            return
        _ident, document = found
        achieved = [
            document.get(f"achieved_baseline_{n}_at") is not None for n in (3, 2, 1)
        ]
        if not any(achieved):
            self.fail(
                repo, "baseline: shield worn but the issuer records no achieved level"
            )
        elif lost(document):
            self.fail(repo, "baseline: issuer records a LOST level")
        else:
            say(f"{repo}: OSPS Baseline level {3 - achieved.index(True)} achieved")

    def _reuse(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Judge a REUSE shield by the project's registered status."""
        project = url.removeprefix("https://api.reuse.software/badge/")
        answer = self.ask(f"https://api.reuse.software/status/{project}")
        document = self.document(repo, "reuse", answer)
        if document is None:
            return
        status = scalar(document.get("status"))
        heard = answer.heard(answer.code)
        if heard == "200":
            if status != "compliant":
                self.fail(repo, f"reuse: status '{status or 'none'}' is not compliant")
            else:
                say(f"{repo}: reuse compliant")
        elif heard == "absent":
            self.fail(repo, f"reuse: {project} is not registered at api.reuse.software")
        else:
            self.unanswered(repo, "reuse", "api.reuse.software", answer)

    def _level(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Judge a measured-level shield: is its published document live.

        The badge renders the judgment `stele level` published (#540), so
        there is no value here to cross-check. Level truth belongs to the
        repository's own `level` stub and to the canon's
        `level-assert.yml` (#554); a stale or missing document is the
        finding here, never a number disagreeing with a table.
        """
        doc = url.removeprefix("https://img.shields.io/endpoint?url=")
        doc = doc.replace("%3A", ":").replace("%2F", "/")
        answer = self.ask(doc)
        heard = answer.heard(answer.body)
        document = self.document(repo, "level-shield", answer)
        if document is None:
            return
        if heard == "absent":
            self.fail(
                repo,
                f"level-shield: published judgment {doc} unreadable — the badge"
                " renders nothing",
            )
        elif heard != "200":
            self.unanswered(repo, "level-shield", doc, answer)
        elif not (
            document.get("schemaVersion") == 1
            and truthy(document.get("label"))
            and truthy(document.get("message"))
        ):
            self.fail(repo, f"level-shield: {doc} is not a shields endpoint document")
        else:
            shield = (
                f"{scalar(document.get('label'))} {scalar(document.get('message'))}"
            )
            say(f"{repo}: level shield {shield} published and live")

    def _workflow(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Judge a workflow status shield by its default branch's last run.

        A badge.svg with no ?branch= renders the DEFAULT branch's status,
        so the question is the same: an unfiltered run query answers
        "newest run on any branch", which made a red PR-branch run read
        as a lying shield (observed on signer during #354). The default
        branch is read from the API, never assumed main.
        """
        rest = url.removeprefix(f"{self.actions}/")
        target = rest.partition("/")[0]
        name = rest.rsplit("/workflows/", 1)[1].removesuffix("/badge.svg")
        branch = (
            gh(
                "api",
                f"repos/{self.owner}/{target}",
                "--jq",
                ".default_branch // empty",
            )
            or ""
        ).strip()
        if not branch:
            self.fail(
                repo, f"workflow-shield: could not read {target}'s default branch"
            )
            return
        runs = (
            f"repos/{self.owner}/{target}/actions/workflows/{name}/runs"
            f"?per_page=1&status=completed&branch={branch}"
        )
        conclusion = (
            gh("api", runs, "--jq", ".workflow_runs[0].conclusion // empty") or ""
        ).strip()
        if not conclusion:
            self.fail(
                repo,
                f"workflow-shield: {name} has no completed runs on {branch} — a"
                " status badge over nothing",
            )
        elif conclusion != "success":
            self.fail(
                repo,
                f"workflow-shield: {name} latest completed run on {branch} is"
                f" {conclusion}",
            )
        else:
            say(f"{repo}: workflow {name} green on {branch}")

    def _fair(self, repo: str, url: str, urls: list[str], _readme: str) -> None:
        """Re-check the three contingent fair-software dots.

        fix:badges computes them dot by dot; this leg re-checks them
        against what the same README shows: registry (dot 3: any
        registry shield), citation (dot 4: CITATION.cff), checklist
        (dot 5: a live bestpractices shield). A static 5/5 image fails
        here (#316 addendum E).
        """
        dots = url.split("fair--software.eu-", 1)[1].rsplit("-", 1)[0]
        registry = FULL_DOT if any(REGISTRY.search(url) for url in urls) else EMPTY_DOT
        citation = (
            FULL_DOT
            if exists(f"repos/{self.owner}/{repo}/contents/CITATION.cff")
            else EMPTY_DOT
        )
        checklist = (
            FULL_DOT
            if any("bestpractices.dev/projects/" in url for url in urls)
            else EMPTY_DOT
        )
        expect = f"{FULL_DOT}%20{FULL_DOT}%20{registry}%20{citation}%20{checklist}"
        if dots != expect:
            self.fail(
                repo,
                f"fair-software: dots {dots} disagree with the repo's own evidence"
                f" {expect}",
            )
        else:
            say(f"{repo}: fair-software dots agree with the evidence")

    def _doi(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Ask doi.org whether it knows the name.

        HEAD, and no redirect followed: the question is whether doi.org
        knows the name, not whether the landing page is up.
        """
        name = url.removeprefix("https://zenodo.org/badge/DOI/").removesuffix(".svg")
        answer = self.ask("-I", f"https://doi.org/{name}")
        heard = answer.heard(answer.code)
        if re.fullmatch(r"[23]..", heard):
            say(f"{repo}: DOI resolves")
        elif heard == "absent":
            self.fail(repo, f"doi: {name} does not resolve")
        else:
            self.unanswered(repo, "doi", f"doi.org, about {name},", answer)

    def _crate(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Ask crates.io whether the crate exists."""
        name = url.rpartition("/")[2].removesuffix(".svg")
        answer = self.ask(f"https://crates.io/api/v1/crates/{name}")
        heard = answer.heard(answer.code)
        if heard == "200":
            say(f"{repo}: crate {name} exists")
        elif heard == "absent":
            self.fail(repo, f"crates: {name} not on crates.io")
        else:
            self.unanswered(repo, "crates", f"crates.io, about {name},", answer)

    def _npm(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Ask the npm registry whether the package exists."""
        name = url.removeprefix("https://img.shields.io/npm/v/").removesuffix(".svg")
        answer = self.ask(f"https://registry.npmjs.org/{name.replace('%2F', '/')}")
        heard = answer.heard(answer.code)
        if heard == "200":
            say(f"{repo}: npm package exists")
        elif heard == "absent":
            self.fail(repo, "npm: package not on the registry")
        else:
            self.unanswered(repo, "npm", "the npm registry", answer)

    def _package(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Ask GitHub whether the image the shield names exists.

        The old leg asked the org packages page, which answers 200 for
        ANY org that exists (#316 addendum C). The anonymous REST
        endpoint 401s even for public containers, so this goes through
        gh; the cron token carries packages: read for it.
        """
        image = url.removeprefix(self.ghcr).partition("-blue")[0].replace("--", "-")
        if not exists(f"orgs/{self.owner}/packages/container/{image}"):
            self.fail(
                repo, f"ghcr: package '{image}' does not exist in the org registry"
            )
        else:
            say(f"{repo}: ghcr package {image} exists")

    def _coverage(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Ask Codecov what it holds for the head of the branch.

        Knowing the repository is not having its coverage (#1161): edtf
        and iiif-server wore a shield reading "unknown" and were reported
        live. The question is the one the image answers: what Codecov
        holds for the HEAD of the branch, and that head must be the head
        GitHub has. ONE request, the branch route (#1668): the
        repository-detail route answers 404 for `.github` while the
        branch route answers with main's head. A badge URL that names a
        branch names it; otherwise the branch is the forge's default.
        """
        rest = url.removeprefix(f"{self.codecov}/")
        branch = rest.partition("/branch/")[2].partition("/")[0]
        name = rest.partition("/")[0]
        if not branch:
            branch = (
                gh(
                    "api",
                    f"repos/{self.owner}/{name}",
                    "--jq",
                    ".default_branch // empty",
                )
                or ""
            ).strip()
        if not branch:
            self.fail(
                repo, f"codecov: could not read {name}'s default branch from GitHub"
            )
            return
        head = (
            gh(
                "api",
                f"repos/{self.owner}/{name}/commits/{branch}",
                "--jq",
                "[.sha, (.commit.committer.date | fromdate)] | @tsv",
            )
            or ""
        ).strip()
        sha = head.partition("\t")[0]
        at = head.rpartition("\t")[2]
        now = int(time.time())
        answer = self.ask(f"{self.codecov_api}/{name}/branches/{branch}")
        document = self.document(repo, "codecov", answer)
        if document is None:
            return
        covered = scalar(path_of(document, "head_commit", "totals", "coverage"))
        commit = scalar(path_of(document, "head_commit", "commitid"))
        heard = answer.heard(covered)
        if heard == "absent" and answer.code == "404":
            self.fail(repo, f"codecov: issuer has no record of {name}")
        elif heard == "absent":
            self.fail(
                repo,
                f"codecov: no coverage report for {name}'s {branch} — the shield"
                " reads unknown; the gate stub must pass codecov-token",
            )
        elif heard != "200":
            self.unanswered(
                repo, "codecov", f"Codecov, about {name}'s {branch},", answer
            )
        elif not sha:
            self.fail(
                repo, f"codecov: could not read {name}'s {branch} head from GitHub"
            )
        elif commit != sha and now - number(at) > IN_FLIGHT:
            self.fail(
                repo,
                f"codecov: stale — Codecov last heard about {commit[:7]}, {branch}"
                f" is at {sha[:7]}; the upload job is not running",
            )
        else:
            say(f"{repo}: codecov holds {covered}% for {name} at {commit[:7]}")

    def _release(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Ask whether a published release stands behind the release shield.

        The shields fix:badges renders from the tree alone (#1161) have
        no issuer, so each is asked the one question that can come back
        no.
        """
        named = url.removeprefix("https://img.shields.io/github/v/release/")
        named = named.partition("?")[0]
        if named != f"{self.owner}/{repo}":
            self.fail(repo, f"release: the shield names {named}, not this repository")
        elif not exists(f"repos/{named}/releases/latest"):
            self.fail(repo, "release: shield worn, no published release")
        else:
            say(f"{repo}: a published release stands behind the release shield")

    def _licence(self, repo: str, url: str, _urls: list[str], _readme: str) -> None:
        """Hold the licence shield to the tree's LICENSES/ texts.

        The message is an SPDX expression in shields' escaping (`--` is
        a hyphen, the last `-<colour>` is not part of it). Every
        identifier in it must be a text under LICENSES/, the REUSE
        layout lint:licence already holds each repository to, so the
        shield is checked against the tree and not against GitHub's
        licence guess (which reads AGPL-3.0-only as AGPL-3.0).
        """
        expr = re.sub(r"^https://img\.shields\.io/badge/licen.e-", "", url)
        expr = expr.rsplit("-", 1)[0].replace("--", "-")
        # A bare `)` would have ended the README's image, so only `(` comes bare.
        for escaped in ("%20", "%28", "%29", "("):
            expr = expr.replace(escaped, " ")
        named = [ident for ident in expr.split() if ident not in {"OR", "AND", "WITH"}]
        missing = [
            ident
            for ident in named
            if not exists(f"repos/{self.owner}/{repo}/contents/LICENSES/{ident}.txt")
        ]
        if not named:
            self.fail(repo, "licence: the shield names no SPDX identifier")
        elif missing:
            self.fail(
                repo,
                f"licence: shield names {' '.join(missing)}, and the tree carries"
                " no LICENSES/ text for it",
            )
        else:
            say(f"{repo}: licence shield agrees with LICENSES/")

    def _static(self, repo: str, url: str, _urls: list[str], readme: str) -> None:
        """Hold a static shield to the file that makes it true.

        Any other static shield is a sentence the repository wrote about
        itself (`static <path> <label>=<message>` in .badge-states), and
        no issuer exists to ask. What can be asked is whether it names
        its enforcer: the shield LINKS the file in the repository's own
        tree that makes the sentence true, and that file must exist on
        the default branch.
        """
        target = link_target(readme, url)
        if not target:
            self.fail(
                repo,
                "static shield links to nothing — it must link the file in this"
                f" repository that enforces it: {url}",
            )
        elif "://" in target:
            self.fail(
                repo,
                "static shield links outside the repository — it must link the"
                f" file in this tree that enforces it: {url}",
            )
        elif not exists(f"repos/{self.owner}/{repo}/contents/{target}"):
            self.fail(
                repo, f"static shield links {target}, which is not in the tree: {url}"
            )
        else:
            say(f"{repo}: static shield stands on {target}")


type Leg = Callable[[str, str, list[str], str], None]


def lost(document: dict[str, object]) -> bool:
    """Say whether the issuer records a lost Baseline level.

    Returns:
        True when any `lost_baseline_N_at` is set.

    """
    return any(document.get(f"lost_baseline_{n}_at") is not None for n in (1, 2, 3))


def walk(owner: str) -> int:
    """Walk every repository of the org.

    Returns:
        0 when every shield agrees with its issuer, else 1.

    Raises:
        findings.RefusedError: GitHub would not list the repositories
            (gh's own words on stderr above), or the listing is not UTF-8.

    """
    run = Walk(
        owner=owner,
        floors=floors(),
        scorecard=identity.field("shield-scorecard"),
        actions=identity.field("shield-actions"),
        ghcr=identity.field("shield-ghcr"),
        codecov=identity.field("shield-codecov"),
        codecov_api=identity.field("shield-codecov-api"),
        agent=f"{owner}/.github {TASK} (https://github.com/{owner}/.github)",
        fresh=f"fresh={int(time.time())}",
    )
    listing = subprocess.run(
        [
            pinned.tool("gh"),
            "api",
            f"orgs/{owner}/repos",
            "--paginate",
            "--jq",
            ".[].name",
        ],
        stdout=subprocess.PIPE,
    )
    if listing.returncode != 0:
        raise findings.RefusedError(
            "could not enumerate the org's repositories — no population, no audit",
            [f"gh api orgs/{owner}/repos exited {listing.returncode}"],
        )
    try:
        repos = decoded.load_text(listing.stdout).splitlines()
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"could not read the listing of the org's repositories: {err}"
        ) from None
    before = findings.written()
    for repo in repos:
        run.repo(repo)
    if run.failed:
        findings.finding(
            "",
            f"shield defects: {' '.join(run.failed)}",
            [
                (
                    "every shield must agree with its source of truth; fix the fact,"
                    " the floor, or the badge"
                )
            ],
        )
    # The same law the legs enforce, applied to the walk itself: the
    # canon alone renders three SLSA shields, so zero here is always a
    # broken walk, never a quiet org.
    if run.checked == 0:
        findings.finding(
            "",
            "walked the org and checked zero shields — the walk is broken, not the org",
        )
    if findings.written() > before:
        return 1
    print(
        f"{TASK}: {run.checked} shield(s) checked, all agree with their issuers",
        flush=True,
    )
    return 0


def main(argv: list[str]) -> int:
    """Run the walk in the canon's checkout.

    Returns:
        The process exit status; 0 with the skip line outside the canon.

    An identity declaration that names no shield is `identity`'s refusal.

    Raises:
        ExceptionGroup: an input is missing, one refusal for each.

    """
    parser = argparse.ArgumentParser(
        prog="belt audit-badges", description=__doc__.splitlines()[0]
    )
    parser.parse_args(argv)
    if not identity.is_canon():
        return skipped(f"no tracked {identity.DECLARATION}, not the canon")
    # The walk needs all three of its inputs, and none needs another,
    # so every one missing is said before the walk is refused (#2500).
    # The ratcheted floors are this leg's own data, and the task's guard
    # no longer stands in for them (#738).
    floors = tracked.has(FLOORS)
    no_gh = pinned.missing("gh")
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if floors and not no_gh and owner:
        return walk(owner)
    missing: list[findings.RefusedError] = []
    if not floors:
        missing.append(
            findings.RefusedError(
                f"on the canon, and the input this leg reads is missing: {FLOORS}",
                ["a canon-only audit reds on a missing input, never skips (#738)."],
            )
        )
    missing += no_gh
    if not owner:
        missing.append(
            findings.RefusedError(
                "GITHUB_REPOSITORY_OWNER: audit:badges walks an org the environment"
                " names (#579) — Actions sets it; a local run exports it"
            )
        )
    raise ExceptionGroup("the walk's inputs", missing)
