"""Table tests for audit:security-config (#1213).

The readers of the records, the roster and gh's answers, the record
comparison, the audit of one org and the command that runs it. The
records and the live answers a row judges are recorded ones
(tests/testdata/security-config/, through
tests/support/security_config.py), the roster is written here, and
each red case changes one thing and asserts every line the audit
collects. A red is a refusal, those of one run raised together and
written by the launcher (#2706): the rows on `report` and on `main`
hold that, the others read the verdict. The row over the tree's own
records and roster is tests/repo/test_security_config.py's.
"""

import json
import os
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, findings, identity, launcher, pinned, stele_findings
from belt import security_config as sc
from tests.support import shared as support
from tests.support.answering import answering
from tests.support.security_config import (
    ATTACHED,
    DEFAULTS,
    LISTING,
    OWNER,
    PRIVATE_ATTACHED,
    PRIVATE_CID,
    Live,
    recorded,
)
from tests.support.shared import answers_none

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:security-config"
# A roster with a name, for the rows whose record is the one refused.
NAMED = {"population": {"repositories": [{"repo": "x"}]}}
NAMES = sc.roster_names
# The roster the recorded answers cover: the public members, then the
# private one.
PUBLIC = (
    "edtf",
    "iiif-server",
    "monumental-archive-db",
    "monumental-archive-ledger",
    "release-lab",
    "signer",
    ".github",
    "stele",
)
ROSTER = {
    "population": {
        "repositories": [{"repo": name} for name in (*PUBLIC, "monumental-archive")]
    }
}


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def test_a_report_ends_with_what_to_do(capfd: pytest.CaptureFixture[str]) -> None:
    """Passes on stdout; each red, each blind read, then the two instructions."""
    verdict = sc.Verdict()
    verdict.passed.append("a pass")
    verdict.red.append("a red")
    verdict.blind.append("a blind read")
    assert launcher.ended(lambda: sc.report(verdict)) == 1
    assert capfd.readouterr() == (
        f"{TASK}: a pass\n",
        (
            f"{TASK}: a red\n"
            f"{TASK}: a blind read\n"
            f"{TASK}: a blind read is not a pass. Grant the audit App"
            " organisation permission Administration: read (#1213).\n"
            f"{TASK}: reconcile security/*.json with the live settings, or put"
            " the live settings back (security/README.md)\n"
        ),
    )


@pytest.mark.parametrize(
    ("record", "live", "found"),
    [
        pytest.param(
            {"k": {"b": 1, "a": [1, 2]}},
            {"k": {"a": 0}},
            ['r.json states k={"a":[1,2],"b":1}; configuration 7 has {"a":0}'],
            id="a value, written compact with sorted keys",
        ),
        pytest.param(
            {"k": "on"},
            {},
            ['r.json states k="on"; configuration 7 has no k'],
            id="a stated field live lacks",
        ),
        pytest.param(
            {"a": 1, "b": 2},
            {"a": 1, "b": 3},
            ["r.json states b=2; configuration 7 has 3"],
            id="a field after one that agrees",
        ),
        pytest.param(
            {},
            {"k": {"b": 1, "a": 2}},
            ['configuration 7 sets k={"a":2,"b":1}, which r.json does not state'],
            id="a live field the record does not state",
        ),
    ],
)
def test_a_disagreement_names_both_values(
    record: dict[str, object], live: dict[str, object], found: list[str]
) -> None:
    """Each value is written as the record writes it."""
    assert sc.compare_record(record, live, 7, "r.json") == found


REPOS = "population.repositories"
RECORDS_AND_ROSTER_ROWS: list[object] = [
    (lambda: NAMES([]), "the roster is not an object"),
    pytest.param(
        lambda: NAMES({}),
        f"{REPOS} is absent or empty",
        id="population absent",
    ),
    (lambda: NAMES({"population": []}), "population is not an object"),
    pytest.param(
        lambda: NAMES({"population": {}}),
        f"{REPOS} is absent or empty",
        id="repositories absent",
    ),
    pytest.param(
        lambda: NAMES({"population": {"repositories": []}}),
        f"{REPOS} is absent or empty",
        id="repositories empty",
    ),
    (
        lambda: NAMES({"population": {"repositories": ["x"]}}),
        f"{REPOS}[0] is not an object",
    ),
    (
        lambda: NAMES({"population": {"repositories": [{"r": 1}]}}),
        f"{REPOS}[0].repo is not a string",
    ),
    (lambda: sc.pages("e", {}), "e: the pages is not a list"),
    (lambda: sc.pages("e", [[1], 2]), "e: a page is not a list"),
]


# An input of the wrong shape is refused by name.
@pytest.mark.parametrize(("call", "message"), RECORDS_AND_ROSTER_ROWS)
def test_records_and_roster(call: Callable[[], object], message: str) -> None:
    """Each input field the audit reads, wrongly shaped in turn."""
    with pytest.raises(decoded.UndecodableError) as cm:
        call()
    assert str(cm.value) == message


@pytest.mark.parametrize(
    ("public", "private", "roster", "said"),
    [
        ([], {}, NAMED, ["org-default.json is not an object"]),
        ({}, 1, NAMED, ["org-private.json is not an object"]),
        ({}, {}, {"population": {}}, [f"{REPOS} is absent or empty"]),
        pytest.param(
            [],
            1,
            {"population": {}},
            [
                "org-default.json is not an object",
                "org-private.json is not an object",
                f"{REPOS} is absent or empty",
            ],
            id="each a refusal of its own",
        ),
    ],
)
def test_every_wrongly_shaped_input_is_refused(
    public: object, private: object, roster: object, said: list[str]
) -> None:
    """One wrongly shaped input does not hide another (#2500)."""
    with pytest.RaisesGroup(*(findings.RefusedError,) * len(said)) as caught:
        sc.read_records(public, private, roster)
    assert caught.value.message == "an input is wrongly shaped"
    assert [str(e) for e in caught.value.exceptions] == [
        f"cannot read an input: {why}" for why in said
    ]


def test_pages_flatten() -> None:
    """A paginated read's pages are one list, in order."""
    assert sc.pages("e", [[1], [], [2, 3]]) == [1, 2, 3]


class Gh(Protocol):
    """The `gh_answers` fixture: what the stub gh says, and its calls."""

    def __call__(self, stdout: str, stderr: str = "", status: int = 0) -> Path:
        """Make the stub print `stdout` and `stderr`, then exit `status`."""
        ...


@pytest.fixture
def gh_answers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Gh:
    """Stand a stub `gh` first on PATH, printing a row's answer.

    Returns:
        A function that sets what the stub says, returning the log of
        its arguments, one call per line.

    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "gh.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def answer(stdout: str, stderr: str = "", status: int = 0) -> Path:
        stub = bin_dir / "gh"
        stub.write_text(
            f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\n"
            f"printf '%s' '{stdout}'\nprintf '%s' '{stderr}' >&2\nexit {status}\n"
        )
        stub.chmod(0o755)
        return log

    return answer


def test_gh_reads_strictly_and_names_the_endpoint(gh_answers: Gh) -> None:
    """A duplicate key in gh's output is refused with the endpoint."""
    gh_answers('{"a": 1, "a": 2}')
    with pytest.raises(decoded.UndecodableError) as cm:
        sc.gh_fetch("x/y", paginate=False)
    assert str(cm.value) == 'x/y: duplicate key "a"'


def test_gh_reads_a_paginated_endpoint_as_one_list(gh_answers: Gh) -> None:
    """Every page slurped, then flattened in order."""
    log = gh_answers("[[1], [2]]")
    assert sc.gh_fetch("x/y", paginate=True) == (200, [1, 2])
    assert log.read_text() == "api x/y --paginate --slurp\n"


def test_gh_reads_one_object_as_it_is(gh_answers: Gh) -> None:
    """An unpaginated read is the document itself, not pages."""
    log = gh_answers('{"a": 1}')
    assert sc.gh_fetch("x/y", paginate=False) == (200, {"a": 1})
    assert log.read_text() == "api x/y\n"


def test_gh_pages_that_are_not_a_list_name_the_endpoint(gh_answers: Gh) -> None:
    """A paginated answer that is no list of pages is refused by name."""
    gh_answers("{}")
    with pytest.raises(decoded.UndecodableError) as cm:
        sc.gh_fetch("x/y", paginate=True)
    assert str(cm.value) == "x/y: the pages is not a list"


@pytest.mark.parametrize(
    ("stdout", "stderr", "status", "want"),
    [
        pytest.param("", "", 0, (204, None), id="an empty body is no content"),
        pytest.param(
            " \n", "", 0, (204, None), id="a body of whitespace is no content"
        ),
        pytest.param(
            "",
            "gh: Not Found (HTTP 404)",
            1,
            (404, None),
            id="a failure carries gh's status",
        ),
        pytest.param(
            "", "error connecting to api.github.com", 1, (0, None), id="or none"
        ),
    ],
)
def test_gh_answers_without_a_body(
    gh_answers: Gh,
    stdout: str,
    stderr: str,
    status: int,
    want: tuple[int, object],
) -> None:
    """No body to read: the status alone, as gh reported it."""
    gh_answers(stdout, stderr, status)
    assert sc.gh_fetch("x/y", paginate=False) == want


def test_a_tree_with_no_identity_is_skipped(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Off the canon the command skips clean, and reads nothing."""
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: sc.main([], sc.gh_fetch))
    assert (status, *capfd.readouterr()) == (
        0,
        f"{TASK}: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )


def test_each_red_and_blind_read_is_a_refusal_of_its_own() -> None:
    """The report raises one group: each red, each blind read, then what to do."""
    verdict = sc.Verdict()
    verdict.red.append("a red")
    verdict.blind.append("a blind read")
    with pytest.RaisesGroup(*(findings.RefusedError,) * 4) as caught:
        sc.report(verdict)
    assert caught.value.message == "the records and live disagree"
    said = [
        (str(e), e.status)
        for e in caught.value.exceptions
        if isinstance(e, findings.RefusedError)
    ]
    assert said == [
        ("a red", 1),
        ("a blind read", 1),
        (
            (
                "a blind read is not a pass. Grant the audit App organisation"
                " permission Administration: read (#1213)."
            ),
            1,
        ),
        (
            (
                "reconcile security/*.json with the live settings, or put the"
                " live settings back (security/README.md)"
            ),
            1,
        ),
    ]


def test_every_input_that_cannot_be_read_is_a_refusal_of_its_own(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No gh, no owner and three unread inputs: five refusals, in that order."""
    (tmp_path / "security").mkdir()
    (tmp_path / identity.DECLARATION).write_text("")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    with pytest.RaisesGroup(*(findings.RefusedError,) * 5) as caught:
        sc.main([])
    assert caught.value.message == "an input cannot be read"
    assert [str(e) for e in caught.value.exceptions] == [
        "gh is not on PATH",
        (
            f"field 'owner' missing from {tmp_path / identity.DECLARATION} — declare"
            " it; a task never defaults an identity (#579)"
        ),
        *(
            f"cannot read an input: [Errno 2] No such file or directory: '{path}'"
            for path in (sc.RECORD, sc.PRIVATE_RECORD, stele_findings.POLICY)
        ),
    ]


@pytest.fixture
def records() -> sc.Records:
    """Read the recorded records, and the roster beside them.

    Returns:
        The inputs, a row's own to edit.

    """
    return sc.read_records(
        public=recorded("org-default.json"),
        private=recorded("org-private.json"),
        roster=ROSTER,
    )


@pytest.fixture
def live() -> Live:
    """Stand in for `gh api`, answering what agrees with the records.

    Returns:
        The stand-in, its answers a row's own to edit.

    """
    return Live(decoded.as_object(recorded("org-private.json"), "org-private.json"))


def without(rows: list[object], name: str) -> list[object]:
    """Drop one repository from an attachment list.

    Returns:
        The other rows.

    """
    return [
        row
        for row in rows
        if decoded.as_object(row, "a row")["repository"]
        != {"name": name, "private": False}
    ]


def attachment(name: str, *, private: bool) -> dict[str, object]:
    """Write one enforced row of an attachment list.

    Returns:
        The row.

    """
    return {"status": "enforced", "repository": {"name": name, "private": private}}


def judged(records: sc.Records, live: Live) -> tuple[list[str], list[str]]:
    """Audit the org.

    Returns:
        Every red line, and every blind one.

    """
    verdict = sc.Audit(OWNER, records, live).run()
    return verdict.red, verdict.blind


def test_agreement_passes_with_a_line_per_repository(
    records: sc.Records, live: Live
) -> None:
    """The live answers agree with the records; lists are paginated.

    The live configurations carry the server's own fields and another
    name and description, and none of those is a finding.
    """
    verdict = sc.Audit(OWNER, records, live).run()
    assert (verdict.red, verdict.blind) == ([], [])
    assert live.calls == [
        (LISTING, True),
        (DEFAULTS, False),
        (ATTACHED, True),
        (PRIVATE_ATTACHED, True),
    ]
    assert verdict.passed == [
        (
            "org-default.json: 23 fields equal configuration 265775 "
            "(the default for new public repositories), nothing unstated"
        ),
        (
            f"org-private.json: 22 fields equal configuration {PRIVATE_CID} "
            "(the default for new private repositories), nothing unstated"
        ),
        *(
            f"{repo}: public, attached to configuration 265775, enforced"
            for repo in PUBLIC
        ),
        (
            f"monumental-archive: private, attached to configuration {PRIVATE_CID},"
            " enforced"
        ),
    ]


def test_changed_record_field_reds(records: sc.Records, live: Live) -> None:
    """A record value that differs from live names both values."""
    records.public["dependabot_reachability"] = "disabled"
    assert judged(records, live) == (
        [
            (
                'org-default.json states dependabot_reachability="disabled"; '
                'configuration 265775 has "enabled"'
            )
        ],
        [],
    )


def test_unstated_live_field_reds(records: sc.Records, live: Live) -> None:
    """A live field the record does not state is red."""
    del records.public["secret_scanning_generic_secrets_push_protection"]
    assert judged(records, live) == (
        [
            (
                "configuration 265775 sets "
                'secret_scanning_generic_secrets_push_protection="disabled", '
                "which org-default.json does not state"
            )
        ],
        [],
    )


def test_changed_private_record_field_reds(records: sc.Records, live: Live) -> None:
    """A private record value the live configuration does not equal."""
    records.private["code_scanning_default_setup"] = "enabled"
    assert judged(records, live) == (
        [
            (
                'org-private.json states code_scanning_default_setup="enabled"; '
                f'configuration {PRIVATE_CID} has "disabled"'
            )
        ],
        [],
    )


def test_unattached_public_repository_reds(records: sc.Records, live: Live) -> None:
    """A public roster member missing from the attachment list is named."""
    live.answers[ATTACHED] = (200, without(live.rows(ATTACHED), "stele"))
    assert judged(records, live) == (
        ["stele: public and not attached to configuration 265775"],
        [],
    )


def test_unenforced_public_repository_reds(records: sc.Records, live: Live) -> None:
    """Attached but not enforced is red with its status."""
    decoded.as_object(live.rows(ATTACHED)[0], "edtf's row")["status"] = "failed"
    assert judged(records, live) == (
        [
            (
                "edtf: public and attached to configuration 265775 "
                "with status failed, not enforced"
            )
        ],
        [],
    )


def test_private_repository_attached_to_public_shape_reds(
    records: sc.Records, live: Live
) -> None:
    """A private member on the public configuration bills, and is named."""
    live.rows(ATTACHED).append(attachment("monumental-archive", private=True))
    live.answers[PRIVATE_ATTACHED] = (200, [])
    assert judged(records, live) == (
        [
            (
                "monumental-archive: private and attached to the public "
                "configuration 265775 — on a private repository that bills"
            )
        ],
        [],
    )


def test_unattached_private_repository_reds(records: sc.Records, live: Live) -> None:
    """A private member attached to nothing is named.

    Red before #2223: the repository-level reads passed it.
    """
    live.answers[PRIVATE_ATTACHED] = (200, [])
    assert judged(records, live) == (
        [
            (
                "monumental-archive: private and not attached to configuration"
                f" {PRIVATE_CID}"
            )
        ],
        [],
    )


def test_public_repository_attached_to_private_shape_reds(
    records: sc.Records, live: Live
) -> None:
    """A public member on the private configuration is named."""
    live.answers[ATTACHED] = (200, without(live.rows(ATTACHED), "stele"))
    live.rows(PRIVATE_ATTACHED).append(attachment("stele", private=False))
    assert judged(records, live) == (
        [f"stele: public and attached to the private configuration {PRIVATE_CID}"],
        [],
    )


def test_default_for_all_reds(records: sc.Records, live: Live) -> None:
    """A default of `all` hands a new private repository the public shape.

    It is no shape's own default either, so the public record then
    describes nothing.
    """
    row = decoded.as_object(live.rows(DEFAULTS)[0], "[0]")
    row["default_for_new_repos"] = "all"
    assert judged(records, live) == (
        [
            (
                "configuration 265775 is the default for new repositories of "
                "every visibility (all); it hands a new private repository the "
                "public shape, which bills"
            ),
            (
                "0 configurations are the default for new public repositories; "
                "org-default.json describes exactly one"
            ),
        ],
        [],
    )


def test_a_default_for_all_with_no_configuration_names_none(
    records: sc.Records, live: Live
) -> None:
    """A row for `all` whose configuration is not an object still reds."""
    live.rows(DEFAULTS).append({"default_for_new_repos": "all"})
    assert judged(records, live) == (
        [
            (
                "configuration None is the default for new repositories of every "
                "visibility (all); it hands a new private repository the public "
                "shape, which bills"
            )
        ],
        [],
    )


def test_no_private_default_reds(records: sc.Records, live: Live) -> None:
    """With no default for new private repositories there is nothing to describe."""
    live.answers[DEFAULTS] = (200, live.rows(DEFAULTS)[:1])
    assert judged(records, live) == (
        [
            (
                "0 configurations are the default for new private repositories; "
                "org-private.json describes exactly one"
            )
        ],
        [],
    )


def test_two_public_defaults_red(records: sc.Records, live: Live) -> None:
    """Two defaults for one visibility: which one is described is not guessed."""
    live.rows(DEFAULTS).append(live.rows(DEFAULTS)[0])
    assert judged(records, live) == (
        [
            (
                "2 configurations are the default for new public repositories; "
                "org-default.json describes exactly one"
            )
        ],
        [],
    )


@pytest.mark.parametrize(
    ("row", "default", "visibility"),
    [(0, "public", "public"), (1, "private_and_internal", "private")],
)
def test_a_default_whose_configuration_is_no_object_reds(
    records: sc.Records, live: Live, row: int, default: str, visibility: str
) -> None:
    """The one default there is, malformed, is reported as that."""
    live.rows(DEFAULTS)[row] = {"default_for_new_repos": default, "configuration": 7}
    assert judged(records, live) == (
        [
            (
                f"the default for new {visibility} repositories has a configuration"
                " that is not an object"
            )
        ],
        [],
    )


def test_refused_defaults_still_check_the_roster(
    records: sc.Records, live: Live
) -> None:
    """A refused org read is never a pass, names the grant, and hides nothing."""
    live.answers[DEFAULTS] = (403, None)
    live.answers[LISTING] = (200, live.rows(LISTING)[:-1])
    verdict = sc.Audit(OWNER, records, live).run()
    assert (verdict.red, verdict.blind, verdict.passed) == (
        [
            (
                "stele: in the roster and not in the org listing — gone, or the "
                "token cannot see it"
            )
        ],
        [
            (
                f"CANNOT_JUDGE {DEFAULTS} (HTTP 403) — needs organisation "
                "permission Administration: read"
            )
        ],
        [],
    )


def test_blind_listing_still_compares_the_records(
    records: sc.Records, live: Live
) -> None:
    """A refused listing does not hide a record that disagrees (#2500)."""
    live.answers[LISTING] = (403, None)
    records.public["dependabot_reachability"] = "disabled"
    assert judged(records, live) == (
        [
            (
                'org-default.json states dependabot_reachability="disabled"; '
                'configuration 265775 has "enabled"'
            )
        ],
        [
            (
                f"CANNOT_JUDGE {LISTING} (HTTP 403) — needs repository permission "
                "Metadata: read"
            )
        ],
    )


def test_no_http_status_is_cannot_judge_saying_so(
    records: sc.Records, live: Live
) -> None:
    """A read gh reported no status for is blind, and says it had none."""
    live.answers[LISTING] = (0, None)
    assert judged(records, live) == (
        [],
        [
            (
                f"CANNOT_JUDGE {LISTING} (no HTTP status) — needs repository "
                "permission Metadata: read"
            )
        ],
    )


def test_refused_attachments_still_judge_the_other_shape(
    records: sc.Records, live: Live
) -> None:
    """The public attachments refused: blind, and the private member still judged."""
    live.answers[ATTACHED] = (403, None)
    live.answers[PRIVATE_ATTACHED] = (200, [])
    assert judged(records, live) == (
        [
            (
                "monumental-archive: private and not attached to configuration"
                f" {PRIVATE_CID}"
            )
        ],
        [
            (
                f"CANNOT_JUDGE {ATTACHED} (HTTP 403) — needs organisation "
                "permission Administration: read"
            )
        ],
    )


LIVE_ANSWERS_ROWS: list[tuple[str, object, str]] = [
    (LISTING, {}, f"{LISTING} is not a list"),
    (DEFAULTS, {}, f"{DEFAULTS} is not a list"),
    (ATTACHED, {}, f"{ATTACHED} is not a list"),
    (LISTING, [1], f"{LISTING}: [0] is not an object"),
    (LISTING, [{"name": "x"}], f"{LISTING}: [0].private is not a boolean"),
    (ATTACHED, [1], f"{ATTACHED}: [0] is not an object"),
    (
        ATTACHED,
        [{"repository": {"name": "x"}}],
        f"{ATTACHED}: [0].status is not a string",
    ),
    (
        LISTING,
        [{"name": "x", "private": "no"}],
        f"{LISTING}: [0].private is not a boolean",
    ),
    (LISTING, [{"private": True}], f"{LISTING}: [0].name is not a string"),
    (DEFAULTS, ["x"], f"{DEFAULTS}: [0] is not an object"),
    (
        ATTACHED,
        [{"status": "enforced"}],
        f"{ATTACHED}: [0].repository is not an object",
    ),
    (
        ATTACHED,
        [{"repository": {"name": 1}}],
        f"{ATTACHED}: [0].repository.name is not a string",
    ),
    (
        ATTACHED,
        [{"repository": {"name": "x"}, "status": 2}],
        f"{ATTACHED}: [0].status is not a string",
    ),
]


# A live answer of the wrong shape is refused by name.
@pytest.mark.parametrize(("endpoint", "body", "message"), LIVE_ANSWERS_ROWS)
def test_live_answers(
    records: sc.Records, live: Live, endpoint: str, body: object, message: str
) -> None:
    """Each live field the audit reads, wrongly shaped in turn."""
    live.answers[endpoint] = (200, body)
    with pytest.raises(decoded.UndecodableError) as cm:
        sc.Audit(OWNER, records, live).run()
    assert str(cm.value) == message


@pytest.fixture
def canon(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, track: support.Track
) -> Path:
    """Plant the command's inputs in a canon tree it runs in.

    The tree tracks an identity declaration, which makes it the canon;
    the owner is the package's own (`identity.field`).

    Returns:
        The tree, the working directory, holding the three inputs.

    """
    for path, document in (
        (sc.RECORD, recorded("org-default.json")),
        (sc.PRIVATE_RECORD, recorded("org-private.json")),
        (stele_findings.POLICY, ROSTER),
    ):
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(json.dumps(document))
    (tmp_path / identity.DECLARATION).write_text("")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.usefixtures("canon")
def test_main_judges_the_tree_as_the_canon_owner(
    live: Live, capfd: pytest.CaptureFixture[str]
) -> None:
    """The inputs come from the tree, the owner from identity.toml."""
    assert launcher.ended(lambda: sc.main([], live)) == 0
    out, err = capfd.readouterr()
    assert (len(out.splitlines()), out.splitlines()[-1], err) == (
        len(PUBLIC) + 3,
        (
            f"{TASK}: monumental-archive: private, attached to configuration"
            f" {PRIVATE_CID}, enforced"
        ),
        "",
    )


def test_main_reports_a_refusal_as_an_unreadable_input(
    canon: Path, live: Live, capfd: pytest.CaptureFixture[str]
) -> None:
    """The refusal exits as the audit's other input errors exit."""
    (canon / stele_findings.POLICY).write_text('{"population": {"repositories": [{}]}}')
    assert launcher.ended(lambda: sc.main([], live)) == 1
    assert capfd.readouterr().err == (
        f"{TASK}: cannot read an input: "
        "population.repositories[0].repo is not a string\n"
    )


def test_main_writes_a_finding_for_each_wrongly_shaped_input(
    canon: Path, live: Live, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two inputs of the wrong shape are two findings, never one joined."""
    (canon / sc.RECORD).write_text("[]")
    (canon / sc.PRIVATE_RECORD).write_text("1")
    assert launcher.ended(lambda: sc.main([], live)) == 1
    assert capfd.readouterr().err == (
        f"{TASK}: cannot read an input: org-default.json is not an object\n"
        f"{TASK}: cannot read an input: org-private.json is not an object\n"
    )


def test_main_names_a_missing_input(
    canon: Path, live: Live, capfd: pytest.CaptureFixture[str]
) -> None:
    """A missing record is red by its path, never a skip (#738)."""
    (canon / sc.PRIVATE_RECORD).unlink()
    assert launcher.ended(lambda: sc.main([], live)) == 1
    assert capfd.readouterr().err == (
        f"{TASK}: {sc.PRIVATE_RECORD}: cannot read an input: [Errno 2] No such"
        " file or directory: 'security/org-private.json'\n"
    )


def test_main_names_an_input_that_is_not_json(
    canon: Path, live: Live, capfd: pytest.CaptureFixture[str]
) -> None:
    """A record that does not decode is red in the decoder's words."""
    (canon / sc.RECORD).write_text('{"a": 1, "a": 2}')
    assert launcher.ended(lambda: sc.main([], live)) == 1
    assert capfd.readouterr().err == (
        f'{TASK}: {sc.RECORD}: cannot read an input: duplicate key "a"\n'
    )


@pytest.mark.usefixtures("canon")
def test_main_without_gh_is_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """With no fetch handed in, gh is required on PATH."""
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    assert launcher.ended(lambda: sc.main([])) == 1
    assert capfd.readouterr().err == f"{TASK}: gh is not on PATH\n  {pinned.FIX}\n"


@pytest.mark.usefixtures("canon")
def test_an_input_unread_beside_an_owner_is_the_same_group(
    canon: Path, live: Live
) -> None:
    """The group is named alike whether or not the owner was read."""
    (canon / sc.RECORD).unlink()
    with pytest.RaisesGroup(findings.RefusedError) as caught:
        sc.main([], live)
    assert caught.value.message == "an input cannot be read"


def test_a_fetch_handed_in_needs_no_gh(
    canon: Path, live: Live, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reads are the caller's own, so gh is not asked for."""
    monkeypatch.setenv("PATH", support.git_only(canon / "bin"))
    assert sc.main([], live) == 0


def test_no_gh_and_an_input_unread_are_both_refused(
    canon: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the owner read, each of the two is still said, gh first."""
    (canon / sc.RECORD).unlink()
    monkeypatch.setenv("PATH", support.git_only(canon / "bin"))
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as caught:
        sc.main([])
    assert [str(each) for each in caught.value.exceptions] == [
        "gh is not on PATH",
        f"cannot read an input: [Errno 2] No such file or directory: '{sc.RECORD}'",
    ]


@pytest.mark.usefixtures("canon")
def test_a_live_answer_that_does_not_decode_is_refused_in_its_words(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The reader's words for the answer are the finding's."""

    def torn(endpoint: str, *, paginate: bool) -> tuple[int, object]:
        del paginate
        said = f"{endpoint}: not JSON"
        raise decoded.UndecodableError(said)

    assert launcher.ended(lambda: sc.main([], torn)) == 1
    err = capfd.readouterr().err
    assert err == (
        f"{TASK}: cannot read an input:"
        " orgs/monumental-archive/repos?per_page=100: not JSON\n"
    )


@pytest.mark.usefixtures("canon")
def test_main_reads_live_through_gh(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """With gh on PATH, its answers (empty here) are what is judged."""
    bin_dir = tmp_path / "gh"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text("#!/bin/sh\nprintf '[]'\n")
    (bin_dir / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    assert launcher.ended(lambda: sc.main([])) == 1
    first = capfd.readouterr().err.splitlines()[0]
    assert first == (
        f"{TASK}: 0 configurations are the default for new public"
        " repositories; org-default.json describes exactly one"
    )


def test_a_name_no_process_can_be_given_is_a_read_that_failed() -> None:
    """A NUL in an endpoint is no HTTP status, never a traceback (#3667)."""
    with answering(answers_none):
        assert sc.gh_fetch("x/\0", paginate=False) == (0, None)
