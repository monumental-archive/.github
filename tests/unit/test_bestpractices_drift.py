"""Unit rows for audit:bestpractices, belt/bestpractices_drift.py (#1536, #2706).

The leg compares a repository's published bestpractices.dev entry with
its own `.bestpractices.json`, criterion by criterion, and names the
step a red asks for: re-enter the form from the file.

Each row plants a tracked tree, a small answers file of the shapes the
real one carries (a plain criterion, a Baseline one), and a stand-in
`curl` first on PATH that serves the row's answer and logs every
argument it was given; it calls the command's `main` in this process,
ended as the launcher ends it. The skip, the README read and the
repository named are the command's own, as they were the task's
(#2706). The rows that plant the canon's own answers are
tests/repo/test_bestpractices_drift.py's.
"""

import json
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import bestpractices_drift as drift
from belt import decoded, findings, launcher
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

ANSWERS: dict[str, str | None] = {
    "name": "example",
    "test_most_status": "Met",
    "test_most_justification": "Every change adds its test.",
    "osps_ac_01_01_status": "Met",
    "osps_ac_01_01_justification": None,
}
REPO = "monumental-archive/example"
ID = "14058"
URL = f"https://www.bestpractices.dev/projects/{ID}.json"
LABEL = f"audit:bestpractices: {REPO} (bestpractices.dev project {ID})"
README = (
    "# example\n\n<!-- badges:begin -->\n"
    f"[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/{ID}/badge)]"
    f"(https://www.bestpractices.dev/projects/{ID})\n"
    "<!-- badges:end -->\n"
)
STEP = (
    "  re-enter the form from the file (docs/best-practices.md); the file is\n"
    "  the source, never edit it to match the site (#1536)\n"
)
SKIPPED = "README carries no bestpractices.dev shield, skipped"
ASKED = [
    "-s",
    *("--retry", "3", "--retry-all-errors", "--retry-delay", "2"),
    *("--max-time", "30"),
    *("-H", f"User-Agent: audit:bestpractices ({REPO})"),
    *("-D", "<headers>"),
    *("-w", "\n%{http_code}"),
    URL,
]
FETCHER = """\
import json, os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.buffer.write(os.fsencode(os.environ["STUB_OUT"]))
sys.exit(int(os.environ["STUB_RC"]))
"""


def published(
    answers: Mapping[str, object], edit: dict[str, object] | None = None
) -> dict[str, object]:
    """Return the answers as the site serves them, edited.

    Returns:
        The entry: every file key under the site's name, plus the
        fields the site carries that the file does not.

    """
    entry: dict[str, object] = {drift.site_key(k): v for k, v in answers.items()}
    entry |= {"id": int(ID), "name": "example", "badge_percentage_0": 100}
    entry |= {drift.site_key(k): v for k, v in (edit or {}).items()}
    return entry


def named_headers(logged: object) -> list[object]:
    """Stand `<headers>` for the file curl writes the headers to.

    The file is audit:badges' own temporary one, named at random, so
    only its suffix can be held.

    Returns:
        The argument list, the name after `-D` swapped when it ends in
        `.headers`; otherwise as it came.

    """
    argv = decoded.as_array(logged, "curl's arguments")
    if "-D" not in argv:
        return argv
    at = argv.index("-D") + 1
    named = argv[at]
    if not (isinstance(named, str) and named.endswith(".headers")):
        return argv
    return [*argv[:at], "<headers>", *argv[at + 1 :]]


class Site:
    """A planted repository and the stand-in curl that answers for the site."""

    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        track: support.Track,
        answers: Mapping[str, object],
    ) -> None:
        """Plant the answers and the README; put the stub on PATH."""
        self.root = root / "example"
        self.monkeypatch = monkeypatch
        self.track = track
        self.answers = answers
        bin_dir = root / "bin"
        bin_dir.mkdir()
        curl = bin_dir / "curl"
        curl.write_text(f"#!{sys.executable}\n{FETCHER}")
        curl.chmod(0o755)
        self.log = root / "log"
        self.plant({
            ".bestpractices.json": json.dumps(answers, indent=2) + "\n",
            "README.md": README,
        })
        monkeypatch.setenv("PATH", f"{bin_dir}:{support.environment()['PATH']}")
        monkeypatch.setenv("STUB_LOG", str(self.log))
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
        monkeypatch.chdir(self.root)
        self.serve(json.dumps(published(answers)) + "\n200")

    def plant(self, files: dict[str, str]) -> None:
        """Write the files and track the tree."""
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.track(self.root)

    def serve(self, out: str, status: int = 0) -> None:
        """Have curl print `out` and exit `status`."""
        self.monkeypatch.setenv("STUB_OUT", out)
        self.monkeypatch.setenv("STUB_RC", str(status))

    def asked(self) -> list[object]:
        """Read every argument list curl was given, in order.

        Returns:
            One list per call.

        """
        if not self.log.exists():
            return []
        lines = self.log.read_bytes().splitlines()
        return [decoded.load_json(line) for line in lines]


def audited(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the leg's command as the launcher ends it.

    Returns:
        Its status, stdout and stderr.

    """
    status = launcher.ended(lambda: drift.main([]))
    out, err = capfd.readouterr()
    return status, out, err


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding (#1934)."""
    as_task("audit:bestpractices")


pytestmark = pytest.mark.usefixtures("_task")


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track) -> Site:
    """Give a row a planted repository and site, run as the task.

    Returns:
        The site.

    """
    return Site(tmp_path, monkeypatch, track, dict(ANSWERS))


# The task's own decisions, now the command's (#2706).
def test_no_tracked_file_is_skipped_by_name(
    site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing tracks the answers: the task's skip, nothing asked (fails before)."""
    subprocess.run(
        ["git", "rm", "-q", "--cached", ".bestpractices.json"],
        cwd=site.root,
        env=support.environment(),
        check=True,
    )
    said = "audit:bestpractices: no tracked .bestpractices.json, skipped\n"
    assert audited(capfd) == (0, said, "")
    assert site.asked() == []


@pytest.mark.parametrize(
    ("tracked", "untracked"),
    [
        pytest.param({}, {}, id="no README"),
        pytest.param({"README.md": "# example\n"}, {}, id="no shield"),
        pytest.param({}, {"README.md": README}, id="a README git does not track"),
    ],
)
def test_no_shield_is_skipped_by_name(
    tracked: dict[str, str],
    untracked: dict[str, str],
    site: Site,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing to compare, said on stdout; nothing asked (fails before)."""
    subprocess.run(
        ["git", "rm", "-q", "--cached", "README.md"],
        cwd=site.root,
        env=support.environment(),
        check=True,
    )
    (site.root / "README.md").unlink()
    site.plant(tracked)
    for name, text in untracked.items():
        (site.root / name).write_text(text)
    said = f"audit:bestpractices: {REPO}: {SKIPPED}\n"
    assert audited(capfd) == (0, said, "")
    assert site.asked() == []


@pytest.mark.parametrize("name", ["readme", "Readme.markdown", "README.MD"])
def test_a_readme_in_any_case_is_read(
    name: str, site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """The README the page shows, by any case (fails before)."""
    subprocess.run(
        ["git", "mv", "README.md", "moved"],
        cwd=site.root,
        env=support.environment(),
        check=True,
    )
    subprocess.run(
        ["git", "mv", "moved", name],
        cwd=site.root,
        env=support.environment(),
        check=True,
    )
    said = f"{LABEL}: the published entry matches .bestpractices.json\n"
    assert audited(capfd) == (0, said, "")


def test_a_readme_ahead_of_a_long_listing_is_found(
    site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """The first README of the whole listing is the one read (#1637).

    A second, empty `readme.md` tracked after 3000 more files cannot
    unname the first, which wears the shield.
    """
    environ = support.environment()
    blob = subprocess.run(
        ["git", "hash-object", "-w", "--stdin"],
        cwd=site.root,
        env=environ,
        input="",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    names = [*(f"p/{n:0>72}.txt" for n in range(3000)), "readme.md"]
    subprocess.run(
        ["git", "update-index", "--index-info"],
        cwd=site.root,
        env=environ,
        input="".join(f"100644 {blob}\t{name}\n" for name in names),
        text=True,
        check=True,
    )
    said = f"{LABEL}: the published entry matches .bestpractices.json\n"
    assert audited(capfd) == (0, said, "")
    assert [named_headers(argv) for argv in site.asked()] == [ASKED]


def test_the_directory_names_the_repository_with_no_github_repository(
    site: Site, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Off a runner, or set empty, the tree's directory names it (fails before)."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "")
    site.serve(json.dumps(published(ANSWERS)) + "\n200")
    said = (
        "audit:bestpractices: example (bestpractices.dev project 14058):"
        " the published entry matches .bestpractices.json\n"
    )
    status, out, err = audited(capfd)
    assert (status, out, err) == (0, said, "")
    assert named_headers(site.asked()[0])[9] == (
        "User-Agent: audit:bestpractices (example)"
    )


# The leg's verdicts.
def test_a_matching_entry_passes(site: Site, capfd: pytest.CaptureFixture[str]) -> None:
    """One ask, by curl, identified and retried; the match said."""
    said = f"{LABEL}: the published entry matches .bestpractices.json\n"
    assert audited(capfd) == (0, said, "")
    assert [named_headers(argv) for argv in site.asked()] == [ASKED]


@pytest.mark.parametrize(
    ("edit", "lines"),
    [
        pytest.param(
            {"test_most_status": "Unmet"},
            ['test_most: status "Unmet" on the site, "Met" in the file'],
            id="a status",
        ),
        pytest.param(
            {"test_most_status": None},
            ['test_most: status absent on the site, "Met" in the file'],
            id="a status absent",
        ),
        pytest.param(
            {"osps_ac_01_01_status": "?"},
            ['osps_ac_01_01: status "?" on the site, "Met" in the file'],
            id="a Baseline status under its display name",
        ),
        pytest.param(
            {"test_most_status": "Unmet", "test_most_justification": "Not met."},
            [
                (
                    'test_most: status "Unmet" on the site, "Met" in the file;'
                    " justification differs"
                )
            ],
            id="both fields",
        ),
    ],
)
def test_a_drift_is_red_with_the_step(
    edit: dict[str, object],
    lines: list[str],
    site: Site,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each criterion named, then the step the red asks for."""
    site.serve(json.dumps(published(ANSWERS, edit)) + "\n200")
    said = f"{LABEL}: the published entry differs from .bestpractices.json:\n"
    said += "".join(f"  {line}\n" for line in lines) + STEP
    assert audited(capfd) == (1, "", said)


@pytest.mark.parametrize(
    ("out", "code"),
    [
        pytest.param("busy\n503", "503", id="a refusal"),
        pytest.param("", "none", id="nothing at all"),
    ],
)
def test_an_issuer_that_does_not_answer_is_red_not_drift(
    out: str, code: str, site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """The status, or none, is named; no answer is judged."""
    site.serve(out)
    said = (
        f"audit:bestpractices: {REPO}: {URL} did not answer — HTTP {code},"
        " a question unanswered, not a drift\n"
    )
    assert audited(capfd) == (1, "", said)


@pytest.mark.parametrize(
    ("out", "said"),
    [
        pytest.param(
            "<html>\n200",
            "the site's answer is not JSON: Expecting value: line 1 column 1 (char 0)",
            id="not JSON",
        ),
        pytest.param("[]\n200", "the site's answer is not a JSON object", id="a list"),
    ],
)
def test_an_answer_that_is_no_entry_is_red(
    out: str, said: str, site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """The site's answer is named as the site's."""
    site.serve(out)
    assert audited(capfd) == (1, "", f"{LABEL}: {said}\n")


def test_two_entries_on_one_readme_are_red(
    site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named under the repository, with both entries; nothing asked."""
    site.plant({"README.md": README + README.replace(ID, "16735")})
    said = (
        f"audit:bestpractices: {REPO}: cannot tell which entry to compare\n"
        f"  README shields name more than one entry: {ID}, 16735\n"
    )
    assert audited(capfd) == (1, "", said)
    assert site.asked() == []


def test_no_curl_is_red(
    site: Site, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The fetch is curl's; without it the leg cannot ask."""
    monkeypatch.setattr(shutil, "which", support.answers_none)
    assert audited(capfd) == (1, "", "audit:bestpractices: curl missing\n")
    assert site.asked() == []


def test_a_file_answer_that_is_not_a_string_is_refused(
    site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """The file's answers are strings or null, read once (#1681)."""
    site.plant({".bestpractices.json": '{"name": 1, "test_most_status": true}'})
    said = f"{LABEL}: .bestpractices.json: test_most_status is not a string or null\n"
    assert audited(capfd) == (1, "", said)


def test_an_unreadable_file_is_named_by_its_path(
    site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """The file that is not JSON is the one named."""
    site.plant({".bestpractices.json": "{"})
    said = (
        f"{LABEL}: .bestpractices.json is not JSON: Expecting property name"
        " enclosed in double quotes: line 1 column 2 (char 1)\n"
    )
    assert audited(capfd) == (1, "", said)


# The refusals, raised where found (#2706).
@pytest.mark.usefixtures("site")
def test_compare_refuses_a_drift_under_the_entry() -> None:
    """The drift's words, the step as detail, the entry its subject."""
    answer = json.dumps(published(ANSWERS, {"test_most_status": "Unmet"})).encode()
    with pytest.raises(findings.RefusedError) as refused:
        drift.compare(".bestpractices.json", REPO, ID, answer)
    assert (
        refused.value.subject,
        str(refused.value),
        refused.value.detail,
        refused.value.status,
    ) == (
        f"{REPO} (bestpractices.dev project {ID})",
        "the published entry differs from .bestpractices.json:",
        (
            'test_most: status "Unmet" on the site, "Met" in the file',
            "re-enter the form from the file (docs/best-practices.md); the file is",
            "the source, never edit it to match the site (#1536)",
        ),
        1,
    )


@pytest.mark.parametrize(
    ("source", "said"),
    [
        pytest.param(b"[", "x is not JSON: ", id="not JSON"),
        pytest.param(b"[]", "x is not a JSON object", id="not an object"),
    ],
)
def test_load_refuses_what_is_no_object(source: bytes, said: str) -> None:
    """A refusal naming what was read, status 1 (fails before)."""
    with pytest.raises(findings.RefusedError) as refused:
        drift.load(source, "x")
    assert str(refused.value).startswith(said)
    assert (refused.value.subject, refused.value.status) == ("", 1)


# The helper's pieces.
def test_site_key_maps_baseline_and_keeps_the_rest() -> None:
    """Only Baseline input names are renamed."""
    assert drift.site_key("osps_qa_02_02_status") == "OSPS-QA-02.02_status"
    assert (
        drift.site_key("osps_br_04_01_justification") == "OSPS-BR-04.01_justification"
    )
    assert drift.site_key("test_most_status") == "test_most_status"


def test_the_baseline_shield_names_the_entry_too() -> None:
    """Either shield on the entry names it."""
    readme = f"![b](https://bestpractices.dev/projects/{ID}/baseline)\n"
    assert drift.project(readme, REPO) == ID


def test_no_shield_names_no_entry() -> None:
    """A README without a live shield names nothing."""
    assert drift.project("# example\n", REPO) is None


def test_a_comment_inside_a_shield_is_cut_to_nothing() -> None:
    """The comment is removed, not replaced, so the shield it split is live."""
    readme = f"![b](https://www.bestpractices.dev/projects/{ID[:2]}<!-- x -->{ID[2:]}"
    assert drift.project(readme + "/badge)\n", REPO) == ID


def test_two_entries_are_refused_in_number_order() -> None:
    """9 before 10, as numbers sort; the repository the subject (fails before)."""
    readme = "".join(
        f"![b](https://bestpractices.dev/projects/{n}/badge)\n" for n in ("10", "9")
    )
    with pytest.raises(findings.RefusedError) as refused:
        drift.project(readme, REPO)
    assert (
        refused.value.subject,
        str(refused.value),
        refused.value.detail,
        refused.value.status,
    ) == (
        REPO,
        "cannot tell which entry to compare",
        ("README shields name more than one entry: 9, 10",),
        1,
    )


def test_keys_that_are_not_answers_are_ignored() -> None:
    """Only `_status` and `_justification` keys are compared."""
    document: dict[str, object] = {"name": "x", "a_status": "Met"}
    assert drift.answers(document, "f") == {"a_status": "Met"}


def test_a_null_justification_equals_an_empty_one() -> None:
    """The site's null and the file's empty string are one answer."""
    site = drift.published(
        published(ANSWERS, {"test_most_justification": None}), list(ANSWERS)
    )
    assert drift.drift({**ANSWERS, "test_most_justification": ""}, site) == []
    # And only then: against the file's real words, null is a drift.
    assert drift.drift(ANSWERS, site) == ["test_most: justification differs"]


def test_drift_passes_over_a_key_that_is_not_an_answer() -> None:
    """A key not `_status` or `_justification` ends nothing."""
    answers: dict[str, str | None] = {"name": "x", "a_status": "Met"}
    assert drift.drift(answers, {}) == [
        'a: status absent on the site, "Met" in the file'
    ]


@pytest.mark.parametrize(
    ("key", "named"),
    [
        pytest.param("test_most_status", "test_most_status", id="plain"),
        pytest.param(
            "osps_ac_01_01_justification", "OSPS-AC-01.01_justification", id="Baseline"
        ),
    ],
)
def test_published_refuses_a_site_answer_not_a_string(key: str, named: str) -> None:
    """The refusal names the key under the site's name."""
    entry: dict[str, object] = {named: 3}
    with pytest.raises(decoded.UndecodableError) as refused:
        drift.published(entry, [key])
    assert str(refused.value) == f"the site's answer: {named} is not a string or null"


# The fetch, read back (#1872).
@pytest.mark.parametrize(
    ("out", "status", "read"),
    [
        pytest.param('{"a":\n"b"}\n200', 0, ("200", b'{"a":\n"b"}'), id="a body"),
        pytest.param("\n000", 7, ("000", b""), id="curl failed"),
        pytest.param("x\n\udcff", 0, ("�", b"x"), id="a status not UTF-8"),
    ],
)
def test_the_fetch_splits_the_status_from_the_last_line(
    out: str, status: int, read: tuple[str, bytes], site: Site
) -> None:
    """The status is after the last newline; the body keeps its own."""
    site.serve(out, status)
    assert drift.fetch(URL, REPO) == read
    assert [named_headers(argv) for argv in site.asked()] == [ASKED]


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command reads its own tree: an argument is argparse's error."""
    with pytest.raises(SystemExit) as exited:
        drift.main([".bestpractices.json"])
    assert exited.value.code == support.USAGE
    assert capfd.readouterr().err.splitlines()[-1] == (
        "belt bestpractices-drift: error: unrecognized arguments: .bestpractices.json"
    )


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog and the module's first line."""
    with pytest.raises(SystemExit) as exited:
        drift.main(["--help"])
    assert exited.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said.startswith("usage: belt bestpractices-drift [-h] ")
    assert (
        " Compare a published Best Practices entry with the file it is answered from. "
    ) in said
