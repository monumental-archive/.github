"""Table tests for audit:bestpractices (#1536).

The leg compares a repository's published bestpractices.dev entry with
its own `.bestpractices.json`, criterion by criterion, and names the
step a red asks for: re-enter the form from the file.

The task under test is its own file (#2189), run by bash in a planted
git tree, with `curl` a stub on PATH that serves the row's planted entry and
status and logs the URL it was asked. Each red row asserts the whole
message, not just the exit status.

The answers planted are the canon's real `.bestpractices.json`, so a
row exercises every key shape the file carries, Baseline display names
included, and the entry is the same answers under the names the site
serves them by.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, Unpack

import pytest

from belt import bestpractices_drift as drift
from belt import decoded
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

CANON = support.CANON
BELT = CANON / "mise"
BASH = support.tool("bash")
GIT = support.tool("git")
ANSWERS = decoded.as_object(
    decoded.load_json((CANON / ".bestpractices.json").read_text(encoding="utf-8")),
    ".bestpractices.json",
)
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
CURL_STUB = """#!/usr/bin/env bash
printf 'curl %s\\n' "${*: -1}" >> "${PLANT_LOG}"
cat "${PLANT_ENTRY}"
printf '\\n%s' "${PLANT_CODE}"
"""


BODY = support.task_file("audit:bestpractices").read_text(encoding="utf-8")


def published(edit: dict[str, object] | None = None) -> dict[str, object]:
    """Return the canon's answers as the site serves them, edited.

    Returns:
        The entry: every file key under the site's name, plus the
        fields the site carries that the file does not.

    """
    entry: dict[str, object] = {drift.site_key(k): v for k, v in ANSWERS.items()}
    entry |= {"id": int(ID), "name": "example", "badge_percentage_0": 100}
    entry |= {drift.site_key(k): v for k, v in (edit or {}).items()}
    return entry


class Planted(TypedDict, total=False):
    """What a row plants, each with its default."""

    entry: dict[str, object] | str | None
    code: str
    readme: str | None
    answers: bool
    bulk: int


def track_bulk(tree: Path, bulk: int, environ: dict[str, str]) -> None:
    """Track `bulk` empty files after the README, then an empty readme.md."""
    blob = subprocess.run(
        [GIT, "hash-object", "-w", "--stdin"],
        cwd=tree,
        env=environ,
        input="",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    names = [*(f"p/{n:0>72}.txt" for n in range(bulk)), "readme.md"]
    index = "".join(f"100644 {blob}\t{name}\n" for name in names)
    subprocess.run(
        [GIT, "update-index", "--index-info"],
        cwd=tree,
        env=environ,
        input=index,
        text=True,
        check=True,
    )


def run(
    *,
    env: support.Env,
    task_run: support.TaskRunner,
    **options: Unpack[Planted],
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Run the leg in a planted tree.

    `bulk` tracks that many more (empty) files, sorted after the
    README, then a second, empty `readme.md` after them: the probe's
    second match, written long after its first.

    Returns:
        The finished process and the stub's log of URLs asked.

    """
    entry = options.get("entry")
    code = options.get("code", "200")
    readme = options.get("readme", README)
    answers = options.get("answers", True)
    bulk = options.get("bulk", 0)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "tree"
        bin_dir = root / "bin"
        tree.mkdir()
        bin_dir.mkdir()
        stub = bin_dir / "curl"
        stub.write_text(CURL_STUB, encoding="utf-8")
        stub.chmod(0o755)
        planted = root / "entry.json"
        if entry is None:
            entry = published()
        planted.write_text(
            entry if isinstance(entry, str) else json.dumps(entry),
            encoding="utf-8",
        )
        log = root / "log"
        log.touch()
        environ = env()
        environ |= {
            "ORG_BELT_DIR": str(BELT),
            "GITHUB_REPOSITORY": REPO,
            "PATH": f"{bin_dir}:{environ['PATH']}",
            "PLANT_ENTRY": str(planted),
            "PLANT_CODE": code,
            "PLANT_LOG": str(log),
        }
        subprocess.run([GIT, "init", "-q"], cwd=tree, env=environ, check=True)
        if answers:
            (tree / ".bestpractices.json").write_text(
                json.dumps(ANSWERS, indent=2) + "\n", encoding="utf-8"
            )
        if readme is not None:
            (tree / "README.md").write_text(readme, encoding="utf-8")
        subprocess.run([GIT, "add", "-A"], cwd=tree, env=environ, check=True)
        if bulk:
            track_bulk(tree, bulk, environ)
        as_mise = task_run("audit:bestpractices")
        done = subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
            check=False,
        )
        return done, log.read_text(encoding="utf-8")


# The shapes the leg passes or skips clean, by name.
def test_a_matching_entry_passes(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """The published entry says what the file says."""
    done, log = run(env=env, task_run=task_run)
    assert not done.stderr
    assert done.returncode == 0
    assert done.stdout == f"{LABEL}: the published entry matches .bestpractices.json\n"
    assert log == f"curl {URL}\n"


def test_a_readme_ahead_of_a_long_listing_is_found(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A second README a pipe buffer later cannot unname the first (#1637).

    A probe that stopped at its first match closed the pipe; the
    grep still reading `git ls-files` died writing its second
    match, and `|| true` read the killed pipeline as "no README":
    a skip where a comparison was owed. The first match is the one
    read, `README.md`, which wears the shield.
    """
    done, log = run(bulk=3000, env=env, task_run=task_run)
    assert not done.stderr
    assert done.returncode == 0
    assert done.stdout == f"{LABEL}: the published entry matches .bestpractices.json\n"
    assert log == f"curl {URL}\n"


def test_the_readme_probe_reads_to_the_end_and_masks_nothing() -> None:
    """No early-exit reader and no `|| true` on the probe (#1637).

    The row above passes with an early-exit probe too: its `grep`
    block-buffers into the pipe and reads `git ls-files` to the
    end, and whatever dies after the first match, `head` has
    already printed it (measured with 16,384 case variants of a
    README behind a 237 kB listing). So the form is what is held:
    the whole list is read into an array by `org_tracked_read`
    (#1986), which writes git's output to a file before reading it,
    and the first element is the one compared.
    """
    probe = next(line for line in BODY.splitlines() if line.startswith("readme="))
    assert probe == (
        "readme=() && org_tracked_read readme"
        " ':(icase)readme' ':(icase)readme.md' ':(icase)readme.markdown'"
    )


def test_a_null_justification_equals_an_empty_one() -> None:
    """The site's null and the file's empty string are one answer."""
    key = next(k for k in ANSWERS if k.endswith("_justification"))
    words: dict[str, str | None] = {k: decoded.as_str(v, k) for k, v in ANSWERS.items()}
    answers = dict(words)
    answers[key] = ""
    site = drift.published(published({key: None}), list(ANSWERS))
    assert drift.drift(answers, site) == list[str]()
    # And only then: against the file's real words, null is a drift.
    expected = [f"{key.removesuffix('_justification')}: justification differs"]
    assert drift.drift(words, site) == expected


def test_a_repository_with_no_badge_is_skipped_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """No shield names an entry, so there is nothing to compare."""
    done, log = run(readme="# example\n", env=env, task_run=task_run)
    assert not done.stderr
    assert done.returncode == 0
    assert done.stdout == (
        f"audit:bestpractices: {REPO}: README carries no bestpractices.dev"
        " shield, skipped\n"
    )
    assert not log


def test_a_commented_out_badge_is_not_a_badge(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A shield inside a comment is not worn."""
    shield = README.splitlines()[3]
    done, log = run(
        readme=README.replace(shield, f"<!-- {shield} -->"), env=env, task_run=task_run
    )
    assert done.returncode == 0
    assert SKIPPED in done.stdout
    assert not log


def test_a_repository_with_no_readme_is_skipped_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """No README, so no shield."""
    done, _ = run(readme=None, env=env, task_run=task_run)
    assert done.returncode == 0
    assert SKIPPED in done.stdout


def test_a_repository_with_no_file_is_skipped(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Nothing tracks the answers, so nothing is compared."""
    done, log = run(answers=False, env=env, task_run=task_run)
    assert done.returncode == 0
    assert (
        done.stdout == "audit:bestpractices: no tracked .bestpractices.json, skipped\n"
    )
    assert not log


# Each red row is red when planted, with the stated message.
def assert_red(
    message: str,
    *,
    env: support.Env,
    task_run: support.TaskRunner,
    **options: Unpack[Planted],
) -> None:
    """Assert exit 1 and exactly this message on stderr."""
    done, _ = run(env=env, task_run=task_run, **options)
    assert done.returncode == 1, done.stdout
    assert done.stderr == message


def test_a_status_that_differs_is_red_by_criterion(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """The defect measured on 14058: Unmet on the site, Met in the file."""
    assert_red(
        f"{LABEL}: the published entry differs from .bestpractices.json:\n"
        '  test_most: status "Unmet" on the site, "Met" in the file\n' + STEP,
        entry=published({"test_most_status": "Unmet"}),
        env=env,
        task_run=task_run,
    )


def test_a_baseline_status_is_read_under_its_display_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """`osps_ac_01_01` in the file is `OSPS-AC-01.01` on the site."""
    assert_red(
        f"{LABEL}: the published entry differs from .bestpractices.json:\n"
        '  osps_ac_01_01: status "?" on the site, "Met" in the file\n' + STEP,
        entry=published({"osps_ac_01_01_status": "?"}),
        env=env,
        task_run=task_run,
    )


def test_a_justification_that_differs_is_red(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Same status, older words: the 16735 shape."""
    assert_red(
        f"{LABEL}: the published entry differs from .bestpractices.json:\n"
        "  regression_tests_added50: justification differs\n" + STEP,
        entry=published({"regression_tests_added50_justification": "Not measured."}),
        env=env,
        task_run=task_run,
    )


def test_both_fields_of_one_criterion_are_one_line(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A criterion is named once, with every field that differs."""
    assert_red(
        f"{LABEL}: the published entry differs from .bestpractices.json:\n"
        '  dynamic_analysis: status "Unmet" on the site, "Met" in the file;'
        " justification differs\n" + STEP,
        entry=published({
            "dynamic_analysis_status": "Unmet",
            "dynamic_analysis_justification": "Not met.",
        }),
        env=env,
        task_run=task_run,
    )


def test_a_criterion_the_site_lacks_is_red(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """An answer the entry does not carry at all has not reached it."""
    entry = published()
    del entry["test_most_status"]
    assert_red(
        f"{LABEL}: the published entry differs from .bestpractices.json:\n"
        '  test_most: status absent on the site, "Met" in the file\n' + STEP,
        entry=entry,
        env=env,
        task_run=task_run,
    )


def test_an_issuer_that_does_not_answer_is_red_not_drift(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A 503 is a question unanswered, never a finding about answers."""
    assert_red(
        f"audit:bestpractices: {REPO}: {URL} did not answer — HTTP 503,"
        " a question unanswered, not a drift\n",
        code="503",
        entry="busy",
        env=env,
        task_run=task_run,
    )


def test_curl_answering_nothing_is_red_not_drift(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """No status at all is named as none, never as a finding."""
    assert_red(
        f"audit:bestpractices: {REPO}: {URL} did not answer — HTTP none,"
        " a question unanswered, not a drift\n",
        code="",
        entry="",
        env=env,
        task_run=task_run,
    )


def test_an_answer_that_is_not_json_is_red(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A 200 over HTML is not an entry."""
    done, _ = run(entry="<html>", env=env, task_run=task_run)
    assert done.returncode == 1
    assert done.stderr.startswith(f"{LABEL}: the site's answer is not JSON: "), (
        done.stderr
    )


def test_an_answer_that_is_not_an_object_is_red(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A JSON list is not a project."""
    assert_red(
        f"{LABEL}: the site's answer is not a JSON object\n",
        entry="[]",
        env=env,
        task_run=task_run,
    )


def test_a_site_answer_that_is_not_a_string_is_refused(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A number where a status belongs is no answer to compare (#1681)."""
    assert_red(
        f"{LABEL}: the site's answer: test_most_status is not a string or null\n",
        entry=published({"test_most_status": 3}),
        env=env,
        task_run=task_run,
    )


def test_a_baseline_answer_is_refused_under_its_display_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """The refusal names the key the site carries (#1681)."""
    assert_red(
        f"{LABEL}: the site's answer: OSPS-AC-01.01_justification is not"
        " a string or null\n",
        entry=published({"osps_ac_01_01_justification": ["x"]}),
        env=env,
        task_run=task_run,
    )


def test_two_entries_on_one_readme_are_red(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Which entry the file answers for cannot be guessed."""
    other = README.replace(ID, "16735")
    assert_red(
        f"audit:bestpractices: {REPO}: cannot tell which entry to compare\n"
        f"  README shields name more than one entry: {ID}, 16735\n",
        readme=README + other,
        env=env,
        task_run=task_run,
    )


# The helper's pieces, in process.
@fixture
def _set_up_test_helper(as_task: Callable[[str], None]) -> None:
    """Run as the task does, recording no finding (#1934)."""
    as_task("audit:bestpractices")


@pytest.mark.usefixtures("_set_up_test_helper")
def test_site_key_maps_baseline_and_keeps_the_rest() -> None:
    """Only Baseline input names are renamed."""
    assert drift.site_key("osps_qa_02_02_status") == "OSPS-QA-02.02_status"
    assert (
        drift.site_key("osps_br_04_01_justification") == "OSPS-BR-04.01_justification"
    )
    assert drift.site_key("test_most_status") == "test_most_status"


@pytest.mark.usefixtures("_set_up_test_helper")
def test_the_baseline_shield_names_the_entry_too() -> None:
    """Either shield on the entry names it."""
    readme = f"![b](https://bestpractices.dev/projects/{ID}/baseline)\n"
    assert drift.project(readme) == (ID, None)


@pytest.mark.usefixtures("_set_up_test_helper")
def test_keys_that_are_not_answers_are_ignored() -> None:
    """Only `_status` and `_justification` keys are compared."""
    document: dict[str, object] = {"name": "x", "a_status": "Met"}
    expected: dict[str, str | None] = {"a_status": "Met"}
    assert drift.answers(document, "f") == expected


@pytest.mark.usefixtures("_set_up_test_helper")
def test_an_empty_readme_names_no_entry() -> None:
    """No README text, no shield."""
    assert drift.project("") == (None, None)


@pytest.mark.usefixtures("_set_up_test_helper")
def test_no_curl_is_red(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The fetch is curl's; without it the leg cannot ask."""
    with tempfile.TemporaryDirectory() as tmp:
        readme = Path(tmp) / "README.md"
        readme.write_text(README, encoding="utf-8")
        monkeypatch.setattr(shutil, "which", support.answers_none)
        status = drift.main([".bestpractices.json", REPO, str(readme)])
        err = capfd.readouterr().err
    assert status == 1
    assert err == "audit:bestpractices: curl missing\n"


@pytest.mark.usefixtures("_set_up_test_helper")
def test_a_file_answer_that_is_not_a_string_is_refused(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The file's answers are strings or null, read once (#1681)."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as handle:
        handle.write('{"name": 1, "test_most_status": true}')
        handle.flush()
        assert drift.compare(handle.name, REPO, ID, "{}") == 1
        err = capfd.readouterr().err
    assert err == f"{LABEL}: {handle.name}: test_most_status is not a string or null\n"


@pytest.mark.usefixtures("_set_up_test_helper")
def test_an_unreadable_file_is_red(capfd: pytest.CaptureFixture[str]) -> None:
    """A file that is not JSON is a finding, not a crash."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as handle:
        handle.write("{")
        handle.flush()
        assert drift.compare(handle.name, REPO, ID, "{}") == 1
        err = capfd.readouterr().err
    assert " is not JSON: " in err


# The leg in this process (#1872): the rows above run it as a child,
# which runs the tracked belt, so these call `main` itself, with a
# stand-in curl first on PATH that logs every argument it was given.
ASKED = [
    "-s",
    *("--retry", "3", "--retry-all-errors", "--retry-delay", "2"),
    *("--max-time", "30"),
    *("-H", f"User-Agent: audit:bestpractices ({REPO})"),
    *("-w", "\n%{http_code}"),
    URL,
]
FETCHER = """\
import json, os, sys
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write(os.environ["STUB_OUT"])
sys.exit(int(os.environ["STUB_RC"]))
"""


class Site:
    """A planted repository and the stand-in curl that answers for the site."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Plant the canon's answers and the README; put the stub on PATH."""
        self.root = root
        self.monkeypatch = monkeypatch
        bin_dir = root / "bin"
        bin_dir.mkdir()
        self.curl = bin_dir / "curl"
        self.curl.write_text(f"#!{sys.executable}\n{FETCHER}", encoding="utf-8")
        self.curl.chmod(0o755)
        self.log = root / "log"
        (root / ".bestpractices.json").write_text(
            json.dumps(ANSWERS, indent=2) + "\n", encoding="utf-8"
        )
        (root / "README.md").write_text(README, encoding="utf-8")
        monkeypatch.setenv("PATH", str(bin_dir))
        monkeypatch.setenv("STUB_LOG", str(self.log))
        monkeypatch.chdir(root)
        self.serve(json.dumps(published()) + "\n200")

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
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [decoded.load_json(line) for line in lines]


@fixture
def site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> Site:
    """Give a row a planted repository and site, run as the task.

    Returns:
        The site.

    """
    as_task("audit:bestpractices")
    return Site(tmp_path, monkeypatch)


def audited(site: Site, readme: str = "README.md") -> int:
    """Run the leg's command as the task file does.

    Returns:
        Its status.

    """
    del site
    return drift.main([".bestpractices.json", REPO, readme])


def test_in_process_a_matching_entry_passes(
    site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """One ask, by curl, identified and retried; the match said."""
    status = audited(site)
    said = f"{LABEL}: the published entry matches .bestpractices.json\n"
    assert (status, *capfd.readouterr()) == (0, said, "")
    assert site.asked() == [ASKED]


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
            {
                "dynamic_analysis_status": "Unmet",
                "dynamic_analysis_justification": "Not met.",
            },
            [
                (
                    'dynamic_analysis: status "Unmet" on the site, "Met" in the file;'
                    " justification differs"
                )
            ],
            id="both fields",
        ),
    ],
)
def test_in_process_a_drift_is_red_with_the_step(
    edit: dict[str, object],
    lines: list[str],
    site: Site,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each criterion named, then the step the red asks for."""
    site.serve(json.dumps(published(edit)) + "\n200")
    status = audited(site)
    said = f"{LABEL}: the published entry differs from .bestpractices.json:\n"
    said += "".join(f"  {line}\n" for line in lines) + STEP
    assert (status, *capfd.readouterr()) == (1, "", said)


@pytest.mark.parametrize(
    ("out", "code"),
    [
        pytest.param("busy\n503", "503", id="a refusal"),
        pytest.param("", "none", id="nothing at all"),
    ],
)
def test_in_process_an_issuer_that_does_not_answer_is_red_not_drift(
    out: str, code: str, site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """The status, or none, is named; no answer is judged."""
    site.serve(out)
    status = audited(site)
    said = (
        f"audit:bestpractices: {REPO}: {URL} did not answer — HTTP {code},"
        " a question unanswered, not a drift\n"
    )
    assert (status, *capfd.readouterr()) == (1, "", said)


def test_in_process_an_answer_not_an_object_is_red(
    site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """The site's answer is named as the site's."""
    site.serve("[]\n200")
    status = audited(site)
    said = f"{LABEL}: the site's answer is not a JSON object\n"
    assert (status, *capfd.readouterr()) == (1, "", said)


def test_in_process_two_entries_on_one_readme_are_red(
    site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named under the repository, with both entries; nothing asked."""
    (site.root / "README.md").write_text(
        README + README.replace(ID, "16735"), encoding="utf-8"
    )
    status = audited(site)
    said = (
        f"audit:bestpractices: {REPO}: cannot tell which entry to compare\n"
        f"  README shields name more than one entry: {ID}, 16735\n"
    )
    assert (status, *capfd.readouterr()) == (1, "", said)
    assert site.asked() == []


@pytest.mark.parametrize(
    ("text", "readme"),
    [
        pytest.param("# example\n", "README.md", id="no shield"),
        pytest.param(README, "", id="no README"),
    ],
)
def test_in_process_no_shield_is_skipped_by_name(
    text: str, readme: str, site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing to compare, said on stdout; nothing asked."""
    (site.root / "README.md").write_text(text, encoding="utf-8")
    status = audited(site, readme)
    said = f"audit:bestpractices: {REPO}: {SKIPPED}\n"
    assert (status, *capfd.readouterr()) == (0, said, "")
    assert site.asked() == []


def test_help_names_the_command_and_its_arguments(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its prog, the module's first line, and each argument's help."""
    with pytest.raises(SystemExit) as exited:
        drift.main(["--help"])
    assert exited.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said.startswith("usage: belt bestpractices-drift [-h] file repo readme ")
    assert (
        " Compare a published Best Practices entry with the file it is answered from. "
    ) in said
    assert (
        " file the repository's .bestpractices.json"
        " repo the repository, for the findings"
        " readme the tracked README, or empty for none "
    ) in said


# The fetch, read back (#1872).
@pytest.mark.parametrize(
    ("out", "status", "read"),
    [
        pytest.param('{"a":\n"b"}\n200', 0, ("200", '{"a":\n"b"}'), id="a body"),
        pytest.param("\n000", 7, ("000", ""), id="curl failed"),
    ],
)
def test_the_fetch_splits_the_status_from_the_last_line(
    out: str, status: int, read: tuple[str, str], site: Site
) -> None:
    """The status is after the last newline; the body keeps its own."""
    site.serve(out, status)
    assert drift.fetch(URL, REPO) == read
    assert site.asked() == [ASKED]


@pytest.mark.usefixtures("_set_up_test_helper")
def test_shown_writes_a_status_as_json_or_absent() -> None:
    """None is `absent`; a string is quoted as JSON quotes it."""
    assert (drift.shown(None), drift.shown("Met")) == ("absent", '"Met"')


@pytest.mark.usefixtures("_set_up_test_helper")
def test_a_comment_inside_a_shield_is_cut_to_nothing() -> None:
    """The comment is removed, not replaced, so the shield it split is live."""
    readme = f"![b](https://www.bestpractices.dev/projects/{ID[:2]}<!-- x -->{ID[2:]}"
    assert drift.project(readme + "/badge)\n") == (ID, None)


@pytest.mark.usefixtures("_set_up_test_helper")
def test_two_entries_are_named_in_number_order() -> None:
    """9 before 10, as numbers sort."""
    readme = "".join(
        f"![b](https://bestpractices.dev/projects/{n}/badge)\n" for n in ("10", "9")
    )
    said = "README shields name more than one entry: 9, 10"
    assert drift.project(readme) == (None, said)


@pytest.mark.usefixtures("_set_up_test_helper")
def test_drift_passes_over_a_key_that_is_not_an_answer() -> None:
    """A key not `_status` or `_justification` ends nothing."""
    answers: dict[str, str | None] = {"name": "x", "a_status": "Met"}
    said = 'a: status absent on the site, "Met" in the file'
    assert drift.drift(answers, {}) == [said]


@pytest.mark.usefixtures("_set_up_test_helper")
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
    said = f"the site's answer: {named} is not a string or null"
    with pytest.raises(decoded.UndecodableError) as refused:
        drift.published(entry, [key])
    assert str(refused.value) == said


@pytest.mark.usefixtures("_set_up_test_helper")
def test_an_unreadable_file_is_named_by_its_path(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The file that is not JSON is the one named."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as handle:
        handle.write("{")
        handle.flush()
        assert drift.compare(handle.name, REPO, ID, "{}") == 1
        err = capfd.readouterr().err
    assert err.startswith(f"{LABEL}: {handle.name} is not JSON: "), err
