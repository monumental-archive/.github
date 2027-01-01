"""Table tests for CITATION.cff's render and reader, belt/citation.py (#316, #2191).

Each row plants a repository, stands in it, calls the command's `main`
in this process and asserts its status and every line it prints. A
repository whose release mints no DOI is skipped (#3886), and every other
row's has a workflow that mints one. Each
absent field says which, never a mute exit 1 (#911); the licence is
the one the badge shield states (#1589); the human and stamped fields
of a committed CITATION.cff are kept, and the canon's own stamped file
renders unchanged (#327): that row reads the canon's tree, and is
tests/repo/test_citation.py's. What `render` writes, `read_citation` reads
back (#3099).

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import datetime as dt
import shutil
import time
from typing import TYPE_CHECKING

import pytest

from belt import citation, clock, decoded, findings, tracked
from tests.support import shared as support
from tests.support.answering import Answer, answering
from tests.support.citation import DATE, MINT, PUBLISHING, WORKFLOW, Repo, run

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the command, whose name its findings carry (#1934).
TASK = "fix:citation"
# The last second of a day in UTC, where the belt's clock is stopped.
NOW = dt.datetime(2026, 3, 4, 23, 59, 59, tzinfo=dt.UTC)


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


LICENCE = '[[annotations]]\npath = "**"\nSPDX-License-Identifier = "0BSD"\n'
SUPPLIER = 'SPDX-PackageSupplier = "A Maintainer <a@example.invalid>"\n'
LOCATION = (
    'SPDX-PackageDownloadLocation = "https://github.com/monumental-archive/demo"\n'
)
# Top-level keys come before the first table.
SOURCES = "version = 1\n" + SUPPLIER + LOCATION + LICENCE
HEADER = [
    "# Derived file (#316): fix:citation renders licence, authors and",
    "# repository-code from REUSE.toml; the release pipeline stamps",
    "# version and date-released; title and the concept-DOI identifier",
    "# are the two human fields, preserved on regeneration.",
    "# lint:citation reddens hand drift. Edit REUSE.toml, not this.",
    "cff-version: 1.2.0",
    "message: If you use this software, please cite it using these metadata.",
]


DEFAULTS = {
    "title": "demo",
    "family": "Maintainer",
    "given": "A",
    "licence": "0BSD",
    "version": "0.0.0",
    "released": DATE,
}


def rendered(**fields: str) -> list[str]:
    """Write the lines a render of these fields is, DEFAULTS for the rest.

    Returns:
        The file's lines, with no concept DOI.

    """
    f = DEFAULTS | fields
    return [
        *HEADER,
        f"title: {f['title']}",
        "type: software",
        "authors:",
        f"  - family-names: {f['family']}",
        f"    given-names: {f['given']}",
        "repository-code: https://github.com/monumental-archive/demo",
        f"license: {f['licence']}",
        f"version: {f['version']}",
        f"date-released: {f['released']}",
    ]


@pytest.fixture
def bare(tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch) -> Repo:
    """Give the row its own repository, with no file.

    Returns:
        The row's Repo.

    """
    return Repo(tmp_path, env, monkeypatch)


@pytest.fixture
def repo(bare: Repo) -> Repo:
    """Give the row its own repository, whose release mints a DOI.

    Returns:
        The row's Repo, its workflow tracked and not committed.

    """
    bare.plant({WORKFLOW: MINT}, commit=False)
    return bare


def refused(capfd: pytest.CaptureFixture[str], repo: Repo, *want: str) -> None:
    """Assert the fixer says these lines at 0 and writes nothing (#2496)."""
    assert run(capfd) == (0, list(want), [])
    assert not (repo.root / "CITATION.cff").exists()


def ok_line(licence: str = "0BSD", person: str = "A Maintainer") -> list[str]:
    """Write the line a render prints.

    Returns:
        It, alone.

    """
    return [f"{TASK}: rendered CITATION.cff (licence {licence}, author {person})"]


# Nothing mints a DOI: a citation does not belong (#3886).
SKIPPED = [f"{TASK}: no mint-doi request, skipped"]


@pytest.mark.parametrize(
    "workflow",
    [
        pytest.param({}, id="no workflow"),
        pytest.param({WORKFLOW: PUBLISHING}, id="a release with no DOI"),
        pytest.param(
            {WORKFLOW: MINT.replace("true", "false")}, id="a DOI refused by name"
        ),
    ],
)
def test_a_tree_that_mints_nothing_gets_no_citation(
    workflow: dict[str, str], capfd: pytest.CaptureFixture[str], bare: Repo
) -> None:
    """Every source there and no DOI to cite: nothing written (fails before)."""
    bare.plant({"REUSE.toml": SOURCES} | workflow)
    assert run(capfd) == (0, SKIPPED, [])
    assert not (bare.root / "CITATION.cff").exists()


def test_a_tracked_citation_is_no_reason_to_write_one(
    capfd: pytest.CaptureFixture[str], bare: Repo
) -> None:
    """A citation nothing mints for is lint:citation's to report: left alone."""
    bare.plant({"REUSE.toml": SOURCES, "CITATION.cff": "title: Mine\n"})
    assert run(capfd) == (0, SKIPPED, [])
    assert bare.cff() == ["title: Mine"]


def test_an_untracked_workflow_mints_nothing(
    capfd: pytest.CaptureFixture[str], bare: Repo
) -> None:
    """A minting workflow git does not track is not the tree's (#2013)."""
    bare.plant({"REUSE.toml": SOURCES, WORKFLOW: MINT})
    bare.git("rm", "-q", "--cached", "--", WORKFLOW)
    assert run(capfd) == (0, SKIPPED, [])


def test_each_minting_workflow_is_named_in_order(bare: Repo) -> None:
    """Each tracked workflow that mints, and no other."""
    workflows = ".github/workflows"
    bare.plant({
        f"{workflows}/c.yaml": MINT,
        f"{workflows}/b.yml": PUBLISHING,
        f"{workflows}/a.yml": MINT,
    })
    assert citation.minting() == [f"{workflows}/a.yml", f"{workflows}/c.yaml"]


def test_a_workflow_that_does_not_read_is_a_refusal(bare: Repo) -> None:
    """The loader's words, the workflow its subject, status 2, no skip."""
    bare.plant({"REUSE.toml": SOURCES, WORKFLOW: MINT})
    (bare.root / WORKFLOW).write_bytes(b"\xff")
    with pytest.raises(findings.RefusedError) as refused:
        citation.main([])
    assert (refused.value.subject, str(refused.value), refused.value.status) == (
        WORKFLOW,
        "not UTF-8: byte 0 cannot be decoded",
        2,
    )
    assert not (bare.root / "CITATION.cff").exists()


# No source: said, and nothing written.
def test_no_reuse_is_skipped(capfd: pytest.CaptureFixture[str], repo: Repo) -> None:
    """Nothing to derive from: said, exit 0, nothing written."""
    assert run(capfd) == (0, [f"{TASK}: no REUSE.toml, nothing to derive from"], [])
    assert not (repo.root / "CITATION.cff").exists()


def test_an_untracked_reuse_is_no_source(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """REUSE.toml on disk and not in git: the tree has none (#2013)."""
    (repo.root / "REUSE.toml").write_text(SOURCES)
    assert run(capfd) == (0, [f"{TASK}: no REUSE.toml, nothing to derive from"], [])


# A missing field is a sentence, not a mute exit 1 (#911).
def test_a_reuse_that_does_not_parse_is_named(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """REUSE.toml that is not TOML: said, not rendered."""
    repo.plant({"REUSE.toml": "x = \n"})
    status, out, err = run(capfd)
    assert (status, out) == (1, [])
    assert err[0].startswith(f"{TASK}: REUSE.toml: Invalid value "), err


def test_no_licence_expression_is_named(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """No licence identifier at all: the licence guard speaks."""
    repo.plant({"REUSE.toml": "version = 1\n" + SUPPLIER + LOCATION})
    refused(
        capfd,
        repo,
        f"{TASK}: REUSE.toml declares no licence expression"
        " — fill it first (lint:licence)",
    )


def test_the_stubs_placeholder_is_no_licence(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """The scaffold's `<SPDX expression>` is not filled in."""
    stub = LICENCE.replace("0BSD", "<SPDX expression>")
    repo.plant({"REUSE.toml": "version = 1\n" + SUPPLIER + LOCATION + stub})
    refused(
        capfd,
        repo,
        f"{TASK}: REUSE.toml declares no licence expression"
        " — fill it first (lint:licence)",
    )


def test_no_supplier_is_named(capfd: pytest.CaptureFixture[str], repo: Repo) -> None:
    """No SPDX-PackageSupplier: the author guard speaks."""
    repo.plant({"REUSE.toml": "version = 1\n" + LOCATION + LICENCE})
    refused(
        capfd,
        repo,
        f"{TASK}: REUSE.toml carries no SPDX-PackageSupplier"
        " — the citation needs an author",
    )


def test_a_supplier_that_is_not_a_string_is_none(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A supplier that is not a string names no author."""
    reuse = "version = 1\nSPDX-PackageSupplier = 1\n" + LOCATION + LICENCE
    repo.plant({"REUSE.toml": reuse})
    refused(
        capfd,
        repo,
        f"{TASK}: REUSE.toml carries no SPDX-PackageSupplier"
        " — the citation needs an author",
    )


def test_no_download_location_is_named(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """No SPDX-PackageDownloadLocation: the repository guard speaks."""
    repo.plant({"REUSE.toml": "version = 1\n" + SUPPLIER + LICENCE})
    refused(capfd, repo, f"{TASK}: REUSE.toml carries no SPDX-PackageDownloadLocation")


# The render.
def test_all_three_fields_render(capfd: pytest.CaptureFixture[str], repo: Repo) -> None:
    """Every field present, no committed citation: the defaults."""
    repo.plant({"REUSE.toml": SOURCES})
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == rendered()


def test_with_no_commit_the_date_is_today(
    capfd: pytest.CaptureFixture[str], repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No commit to read a date from: today's, in UTC."""
    monkeypatch.setattr(clock, "now", lambda: NOW)
    repo.plant({"REUSE.toml": SOURCES}, commit=False)
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == rendered(released="2026-03-04")


def test_a_one_word_name_is_both_names(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A supplier of one word is the family and the given name."""
    one = SUPPLIER.replace("A Maintainer", "Mononym")
    repo.plant({"REUSE.toml": "version = 1\n" + one + LOCATION + LICENCE})
    assert run(capfd) == (0, ok_line(person="Mononym"), [])
    assert repo.cff() == rendered(family="Mononym", given="Mononym")


def test_the_last_word_is_the_family_name(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """Every word before the last is the given name."""
    three = SUPPLIER.replace("A Maintainer", "Ada B Lovelace")
    repo.plant({"REUSE.toml": "version = 1\n" + three + LOCATION + LICENCE})
    assert run(capfd) == (0, ok_line(person="Ada B Lovelace"), [])
    assert repo.cff() == rendered(family="Lovelace", given="Ada B")


def test_the_committed_fields_are_kept(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """Title, version, a quoted date and the concept DOI carry over."""
    committed = (
        "title: Demo Title\n"
        "version: 1.2.3\n"
        'date-released: "2025-05-06"\n'
        "license: MIT\n"
        "identifiers:\n"
        "  - type: doi\n"
        "    value: 10.5281/zenodo.1\n"
    )
    repo.plant({"REUSE.toml": SOURCES, "CITATION.cff": committed})
    assert run(capfd) == (0, ok_line(), [])
    want = rendered(title="Demo Title", version="1.2.3", released="2025-05-06")
    assert repo.cff() == [
        *want,
        "identifiers:",
        "  - type: doi",
        "    value: 10.5281/zenodo.1",
        "    description: The concept DOI of the software.",
    ]


def test_a_committed_file_with_crlf_line_ends_keeps_its_fields(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A file whose lines end in CRLF keeps its fields, no CR carried over."""
    committed = (
        "title: Demo Title\r\n"
        "version: 1.2.3\r\n"
        "date-released: 2025-05-06\r\n"
        "identifiers:\r\n"
        "  - type: doi\r\n"
        "    value: 10.5281/zenodo.1\r\n"
    )
    repo.plant({"REUSE.toml": SOURCES, "CITATION.cff": committed})
    assert run(capfd) == (0, ok_line(), [])
    want = rendered(title="Demo Title", version="1.2.3", released="2025-05-06")
    assert repo.cff() == [
        *want,
        "identifiers:",
        "  - type: doi",
        "    value: 10.5281/zenodo.1",
        "    description: The concept DOI of the software.",
    ]


def test_a_committed_file_that_is_not_utf8_is_refused_by_the_loader(
    repo: Repo,
) -> None:
    """The loader's refusal ends the command; nothing is written over it."""
    repo.plant({"REUSE.toml": SOURCES})
    (repo.root / "CITATION.cff").write_bytes(b"title: \xff\n")
    repo.git("add", "--", "CITATION.cff")
    with pytest.raises(
        decoded.UndecodableError, match=r"^not UTF-8: byte 7 cannot be decoded$"
    ):
        citation.main([])
    assert (repo.root / "CITATION.cff").read_bytes() == b"title: \xff\n"


def test_a_committed_file_gone_from_disk_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """Tracked, then deleted: its fields are not dropped for defaults (#3712)."""
    repo.plant({"REUSE.toml": SOURCES, "CITATION.cff": "title: Mine\n"})
    (repo.root / "CITATION.cff").unlink()
    said = "[Errno 2] No such file or directory: 'CITATION.cff'"
    assert run(capfd) == (1, [], [f"{TASK}: CITATION.cff: {said}"])
    assert not (repo.root / "CITATION.cff").exists()


def test_an_annotation_that_does_not_decode_is_red(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A licence identifier of the wrong shape: the reader's refusal, red."""
    shape = '[[annotations]]\npath = "**"\nSPDX-License-Identifier = 1\n'
    repo.plant({"REUSE.toml": "version = 1\n" + SUPPLIER + LOCATION + shape})
    status, out, err = run(capfd)
    assert (status, out) == (1, [])
    assert err == [
        (
            f"{TASK}: REUSE.toml: annotations[0].SPDX-License-Identifier is not a"
            " string or a list of strings"
        )
    ]
    assert not (repo.root / "CITATION.cff").exists()


def test_a_committed_file_stating_nothing_keeps_the_defaults(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """Empty human fields, a value before `identifiers:`: the defaults."""
    committed = "title: \nversion: \ndate-released: soon\nvalue: 10.5281/x\n"
    repo.plant({"REUSE.toml": SOURCES, "CITATION.cff": committed})
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == rendered()


def test_an_untracked_citation_keeps_nothing(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """CITATION.cff on disk and not in git is not the tree's (#2013)."""
    repo.plant({"REUSE.toml": SOURCES})
    (repo.root / "CITATION.cff").write_text("title: Loose\n")
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == rendered()


# Two annotations: the project's own, and a copied fixture's (#1589).
TWO = (
    SOURCES
    + '\n[[annotations]]\npath = "fixture.crate"\n'
    + 'SPDX-License-Identifier = "MIT OR Apache-2.0"\n'
)


# The citation states the licence the badge shield states (#1589).
def test_the_declared_expression_is_the_citations(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """With a `licence` line, the citation carries that expression."""
    repo.plant({"REUSE.toml": TWO, ".badge-states": "licence 0BSD\n"})
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == rendered()


def test_the_other_declared_expression_is_the_citations(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """The line decides, not the order of the annotations."""
    expression = "MIT OR Apache-2.0"
    repo.plant({"REUSE.toml": TWO, ".badge-states": f"licence {expression}\n"})
    assert run(capfd) == (0, ok_line(licence=expression), [])
    assert repo.cff() == rendered(licence=expression)


def test_several_without_a_declaration_are_refused(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """No line: refused, naming the line to add, as the badges do."""
    repo.plant({"REUSE.toml": TWO})
    refused(
        capfd,
        repo,
        f"{TASK}: REUSE.toml names several licence expressions:",
        "  0BSD",
        "  MIT OR Apache-2.0",
        "  say which is the project's in .badge-states: 'licence <SPDX expression>'",
    )


def test_a_declaration_reuse_does_not_name_is_red(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A licence no file is under is not the project's."""
    repo.plant({"REUSE.toml": TWO, ".badge-states": "licence MIT\n"})
    refused(
        capfd,
        repo,
        f"{TASK}: .badge-states declares licence MIT,"
        " and REUSE.toml names no such expression:",
        "  0BSD",
        "  MIT OR Apache-2.0",
    )


def test_a_declaration_is_held_with_one_expression_too(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """One expression and a line that contradicts it: red, not ignored."""
    repo.plant({"REUSE.toml": SOURCES, ".badge-states": "licence MIT\n"})
    refused(
        capfd,
        repo,
        f"{TASK}: .badge-states declares licence MIT,"
        " and REUSE.toml names no such expression:",
        "  0BSD",
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none."""
    with pytest.raises(SystemExit) as exit_info:
        citation.main(["extra"])
    assert exit_info.value.code == support.USAGE
    assert "unrecognized arguments: extra" in capfd.readouterr().err


# The render byte-matches what a release stamped (#327).


# The leg's survivors, killed in this process (#1872).
def test_a_branch_whose_commit_is_gone_has_no_date(repo: Repo) -> None:
    """The branch is there and leads nowhere: refused, never today."""
    repo.plant({"REUSE.toml": SOURCES})
    head = (repo.root / ".git" / "HEAD").read_text().strip().removeprefix("ref: ")
    (repo.root / ".git" / head).write_text(f"{'01' * 20}\n")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not date the last commit \(exit 128\): fatal: ",
    ):
        citation.last_commit_date()


def test_a_repository_git_cannot_read_has_no_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No repository is not a branch with no commit: refused, never today."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not say whether HEAD is on a branch \(exit 128\): fatal: ",
    ):
        citation.last_commit_date()


@pytest.mark.usefixtures("repo")
@pytest.mark.parametrize(
    ("zone", "now"),
    [
        pytest.param("Etc/GMT-14", NOW, id="tomorrow there"),
        pytest.param("Etc/GMT+12", NOW.replace(hour=0), id="yesterday there"),
    ],
)
def test_today_is_utcs_whatever_the_local_zone(
    zone: str, now: dt.datetime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At a moment whose date in the machine's zone is another."""
    with monkeypatch.context() as local:
        local.setattr(clock, "now", lambda: now)
        local.setenv("TZ", zone)
        time.tzset()
        try:
            got = citation.last_commit_date()
        finally:
            local.undo()
            time.tzset()
    assert got == "2026-03-04"


def test_a_committed_file_without_the_human_fields_keeps_the_defaults(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """No `title:` or `version:` line: the defaults, nothing invented."""
    repo.plant({"REUSE.toml": SOURCES, "CITATION.cff": "license: MIT\n"})
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == rendered()


def test_a_concept_doi_opening_its_list_item_is_kept(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """`  - value: …`: the value is the line's last word, not its second."""
    committed = "identifiers:\n  - value: 10.5281/zenodo.1\n    type: doi\n"
    repo.plant({"REUSE.toml": SOURCES, "CITATION.cff": committed})
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == [
        *rendered(),
        "identifiers:",
        "  - type: doi",
        "    value: 10.5281/zenodo.1",
        "    description: The concept DOI of the software.",
    ]


def test_the_author_ends_at_the_first_address(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A supplier naming two addresses is still the name before both."""
    two = SUPPLIER.replace(">", "> <b@example.invalid>")
    repo.plant({"REUSE.toml": "version = 1\n" + two + LOCATION + LICENCE})
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == rendered()


def test_the_index_git_named_for_the_run_says_what_is_tracked(
    capfd: pytest.CaptureFixture[str], repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A commit that leaves CITATION.cff out keeps none of its fields (#4019).

    git hands a `pre-commit` hook that commit's index in GIT_INDEX_FILE;
    the repository's own still holds the file.
    """
    repo.plant({"REUSE.toml": SOURCES, "CITATION.cff": "title: Kept\n"})
    index = repo.root / ".git" / "next-index"
    shutil.copyfile(repo.root / ".git" / "index", index)
    repo.git("rm", "-q", "--cached", "CITATION.cff", GIT_INDEX_FILE=str(index))
    monkeypatch.setenv("GIT_INDEX_FILE", str(index))
    assert run(capfd) == (0, ok_line(), [])
    assert repo.cff() == rendered()


# The reader, beside the render it reads (#3099).
@pytest.mark.parametrize("concept", [None, "10.5281/zenodo.1"])
def test_what_is_rendered_reads_back(concept: str | None) -> None:
    """The author, the licence and the concept DOI, with one and without."""
    kept = citation.Kept("Demo Title", "1.2.3", DATE, concept)
    text = citation.render(
        "MIT OR Apache-2.0", "Ada B Lovelace", "https://example.invalid/demo", kept
    )
    assert citation.read_citation(text) == citation.Citation(
        ["Lovelace, Ada B"], "MIT OR Apache-2.0", concept
    )


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param(
            "authors:\n"
            "  - family-names: Allen\n"
            "    given-names: Carl\n"
            '  - family-names: "van Rossum"\n'
            '    given-names: "Guido"\n',
            (["Allen, Carl", "van Rossum, Guido"], "", None),
            id="quoted names unquote",
        ),
        pytest.param(
            "license: MIT\n",
            ([], "MIT", None),
            id="no authors",
        ),
        pytest.param(
            "  - family-names: Allen\n  orcid: x\n",
            ([], "", None),
            id="family without given is no author",
        ),
        pytest.param(
            "license: MIT OR 0BSD \nlicense: Apache-2.0\n",
            ([], "MIT OR 0BSD ", None),
            id="first license line wins, verbatim",
        ),
        pytest.param(
            "  license: MIT\n",
            ([], "", None),
            id="an indented license is not the top-level key",
        ),
        pytest.param(
            "  value: 10.1/a\nidentifiers:\n  - type: doi\n    value: 10.1/b\n",
            ([], "", "10.1/b"),
            id="value before identifiers is ignored",
        ),
        pytest.param(
            "identifiers:\n  - value: 10.1/c\n  - value: 10.1/d\n",
            ([], "", "10.1/c"),
            id="first value after identifiers wins",
        ),
        pytest.param(
            "title: x\n",
            ([], "", None),
            id="no identifiers is a first mint",
        ),
        # #1556's shrunk example: zip(strict=True) raised on it.
        pytest.param(
            "",
            ([], "", None),
            id="an empty file reads as nothing",
        ),
    ],
)
def test_each_field_is_read_by_its_line(
    text: str, want: tuple[list[str], str, str | None]
) -> None:
    """Text in, the creators, the licence and the concept DOI out."""
    got = citation.read_citation(text)
    assert (got.creators, got.licence, got.concept_doi) == want


def test_a_date_that_is_not_utf8_is_refused() -> None:
    """Git's answer is read by the belt's one rule (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        citation.last_commit_date()
