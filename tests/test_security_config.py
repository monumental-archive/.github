"""Table tests for audit:security-config (#1213).

Every live answer here was fetched with read-only `gh api` calls and
reduced only by `jq`, on 2026-11-15 except `defaults.json`, fetched
again on 2026-12-03 when the org recorded `dependabot_reachability`
(#2222):

  defaults.json            orgs/<org>/code-security/configurations/defaults
                           (jq .)
  repositories.json        .../configurations/265775/repositories
                           ({status, repository: {name, private}})
  listing.json             orgs/<org>/repos, paginated and slurped
                           ({name, private})

The private configuration (#2223) is not in those answers: it did not
exist when they were fetched. `private_configuration` builds the
answers GitHub gives for one made from `org-private.json` and attached
to the private member, enforced, under an id no live configuration
has. It is the shape the audit expects, not evidence of the live org.

The records and the roster are the tree's own. Each red case changes
one thing and asserts the exact message, not merely the exit status: a
case scored on exit alone can pass for the wrong reason.
"""

import copy
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, identity
from belt import security_config as sc
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:security-config"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


HERE = support.MISE
DATA = Path(__file__).resolve().parent / "testdata" / "security-config"
TREE = HERE.parent
OWNER = "monumental-archive"
CFG = "orgs/monumental-archive/code-security/configurations"
DEFAULTS = f"{CFG}/defaults"
ATTACHED = f"{CFG}/265775/repositories?per_page=100"
PRIVATE_CID = 999001
PRIVATE_ATTACHED = f"{CFG}/{PRIVATE_CID}/repositories?per_page=100"
LISTING = "orgs/monumental-archive/repos?per_page=100"
OFF = "disabled"


def load(path: Path) -> object:
    """Read one JSON file.

    Returns:
        The parsed value.

    """
    return decoded.load_json(path.read_bytes())


def private_configuration() -> dict[str, object]:
    """Build the defaults row for a configuration made from the record.

    Returns:
        The row, with the server's fields GitHub adds.

    """
    record = load(TREE / "security" / "org-private.json")
    return {
        "default_for_new_repos": "private_and_internal",
        "configuration": {
            "id": PRIVATE_CID,
            "target_type": "organization",
            **decoded.as_object(record, "org-private.json"),
            "url": f"https://api.github.com/{CFG}/{PRIVATE_CID}",
            "html_url": "https://github.com/organizations/monumental-archive/"
            f"settings/security_products/configurations/edit/{PRIVATE_CID}",
            "created_at": "2026-12-03T00:00:00Z",
            "updated_at": "2026-12-03T00:00:00Z",
        },
    }


class Live:
    """A fake `gh api`: the fetched answers, editable per case, and its calls."""

    def __init__(self) -> None:
        """Load the live answers and add the private configuration's."""
        self.calls: list[tuple[str, bool]] = []
        defaults = decoded.as_array(load(DATA / "defaults.json"), "defaults")
        self.answers: dict[str, tuple[int, object]] = {
            LISTING: (200, load(DATA / "listing.json")),
            DEFAULTS: (200, [*defaults, private_configuration()]),
            ATTACHED: (200, load(DATA / "repositories.json")),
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


def records() -> sc.Records:
    """Read the tree's records and roster.

    Returns:
        The inputs the task passes.

    """
    return sc.read_records(
        public=load(TREE / "security" / "org-default.json"),
        private=load(TREE / "security" / "org-private.json"),
        roster=load(TREE / "slsa" / "assert-policy.json"),
    )


def rows_of(live: Live, endpoint: str) -> list[object]:
    """Read one answer's body as the list of rows a case edits in place.

    Returns:
        The body itself, not a copy.

    """
    _, body = live.answers[endpoint]
    return decoded.as_array(body, endpoint)


def field(value: object, *path: str) -> object:
    """Follow keys down through nested objects, as `value[a][b]` does.

    Returns:
        The value at the end of the path.

    """
    for key in path:
        value = decoded.as_object(value, key)[key]
    return value


# Agreement passes; each single disagreement reds by name.
def test_agreement_passes_with_a_line_per_repository(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The live answers against the tree's records agree; lists are paginated."""
    live = Live()
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    out, err = capfd.readouterr()
    assert rc == 0, err
    assert not err
    assert live.calls == [
        (LISTING, True),
        (DEFAULTS, False),
        (ATTACHED, True),
        (PRIVATE_ATTACHED, True),
    ]
    assert (
        "org-default.json: 23 fields equal configuration 265775 "
        "(the default for new public repositories), nothing unstated"
    ) in out
    for repo in (
        "edtf",
        "iiif-server",
        "monumental-archive-db",
        "monumental-archive-ledger",
        "release-lab",
        "signer",
        ".github",
        "stele",
    ):
        assert (
            f"audit:security-config: {repo}: public, attached to "
            "configuration 265775, enforced\n"
        ) in out
    assert (
        f"org-private.json: 22 fields equal configuration {PRIVATE_CID} "
        "(the default for new private repositories), nothing unstated"
    ) in out
    assert (
        "audit:security-config: monumental-archive: private, attached to "
        f"configuration {PRIVATE_CID}, enforced\n"
    ) in out


def test_changed_record_field_reds(capfd: pytest.CaptureFixture[str]) -> None:
    """A record value that differs from live names both values."""
    recs = records()
    recs.public["secret_scanning_validity_checks"] = OFF
    rc = sc.report(sc.Audit(OWNER, recs, Live()).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        'org-default.json states secret_scanning_validity_checks="disabled"; '
        'configuration 265775 has "enabled"'
    ) in err


def test_unstated_live_field_reds(capfd: pytest.CaptureFixture[str]) -> None:
    """A live field the record does not state is red."""
    recs = records()
    del recs.public["secret_scanning_generic_secrets_push_protection"]
    rc = sc.report(sc.Audit(OWNER, recs, Live()).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "configuration 265775 sets "
        'secret_scanning_generic_secrets_push_protection="disabled", '
        "which org-default.json does not state"
    ) in err


def test_server_and_own_fields_are_not_findings(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """id, url, timestamps, target_type, name and description are excepted."""
    sc.report(sc.Audit(OWNER, records(), Live()).run())
    err = capfd.readouterr().err
    for key in sorted(sc.SERVER_FIELDS | sc.OWN_FIELDS):
        assert f"sets {key}=" not in err


def test_unattached_public_repository_reds(capfd: pytest.CaptureFixture[str]) -> None:
    """A public roster member missing from the attachment list is named."""
    live = Live()
    ep = ATTACHED
    rows = rows_of(live, ep)
    live.answers[ep] = (
        200,
        [r for r in rows if field(r, "repository", "name") != "stele"],
    )
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "audit:security-config: stele: public and not attached to "
        "configuration 265775\n"
    ) in err


def test_unenforced_public_repository_reds(capfd: pytest.CaptureFixture[str]) -> None:
    """Attached but not enforced is red with its status."""
    live = Live()
    ep = ATTACHED
    rows = rows_of(live, ep)
    for r in rows:
        if field(r, "repository", "name") == "edtf":
            decoded.as_object(r, "a row")["status"] = "failed"
    live.answers[ep] = (200, rows)
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "edtf: public and attached to configuration 265775 "
        "with status failed, not enforced"
    ) in err


def test_private_repository_attached_to_public_shape_reds(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A private member on the public configuration bills, and is named."""
    live = Live()
    ep = ATTACHED
    rows = rows_of(live, ep)
    rows.append({
        "status": "enforced",
        "repository": {"name": "monumental-archive", "private": True},
    })
    live.answers[ep] = (200, rows)
    live.answers[PRIVATE_ATTACHED] = (200, [])
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "audit:security-config: monumental-archive: private and attached to "
        "the public configuration 265775 — on a private repository that "
        "bills\n"
    ) in err


def test_unattached_private_repository_reds(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A private member attached to nothing is named.

    Red before #2223: the repository-level reads passed it.
    """
    live = Live()
    live.answers[PRIVATE_ATTACHED] = (200, [])
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "audit:security-config: monumental-archive: private and not "
        f"attached to configuration {PRIVATE_CID}\n"
    ) in err


def test_public_repository_attached_to_private_shape_reds(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A public member on the private configuration is named."""
    live = Live()
    rows = rows_of(live, ATTACHED)
    live.answers[ATTACHED] = (
        200,
        [r for r in rows if field(r, "repository", "name") != "stele"],
    )
    rows_of(live, PRIVATE_ATTACHED).append({
        "status": "enforced",
        "repository": {"name": "stele", "private": False},
    })
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "audit:security-config: stele: public and attached to the private "
        f"configuration {PRIVATE_CID}\n"
    ) in err


def test_changed_private_record_field_reds(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A private record value the live configuration does not equal."""
    live = Live()
    row = decoded.as_object(rows_of(live, DEFAULTS)[1], "[1]")
    config = decoded.as_object(row["configuration"], "configuration")
    config["code_scanning_default_setup"] = "enabled"
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        'org-private.json states code_scanning_default_setup="disabled"; '
        f'configuration {PRIVATE_CID} has "enabled"'
    ) in err


def test_default_for_all_reds(capfd: pytest.CaptureFixture[str]) -> None:
    """A default of `all` hands a new private repository the public shape."""
    live = Live()
    decoded.as_object(rows_of(live, DEFAULTS)[0], "[0]")["default_for_new_repos"] = (
        "all"
    )
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "audit:security-config: configuration 265775 is the default for new "
        "repositories of every visibility (all); it hands a new private "
        "repository the public shape, which bills\n"
    ) in err


def test_no_private_default_reds(capfd: pytest.CaptureFixture[str]) -> None:
    """With no default for new private repositories there is nothing to describe."""
    live = Live()
    live.answers[DEFAULTS] = (200, rows_of(live, DEFAULTS)[:1])
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "audit:security-config: 0 configurations are the default for new "
        "private repositories; org-private.json describes exactly one\n"
    ) in err


def test_org_403_is_cannot_judge_naming_the_grant(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A refused org read is never a pass, and names the grant."""
    live = Live()
    live.answers[DEFAULTS] = (403, None)
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    out, err = capfd.readouterr()
    assert rc == 1
    assert "public, attached" not in out
    assert (
        f"CANNOT_JUDGE {DEFAULTS} "
        "(HTTP 403) — needs organisation permission Administration: read"
    ) in err


def test_blind_listing_still_compares_the_records(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A refused listing does not hide a record that disagrees (#2500)."""
    live = Live()
    live.answers[LISTING] = (403, None)
    recs = records()
    recs.public["secret_scanning_validity_checks"] = OFF
    rc = sc.report(sc.Audit(OWNER, recs, live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"CANNOT_JUDGE {LISTING} "
        "(HTTP 403) — needs repository permission Metadata: read"
    ) in err
    assert (
        'org-default.json states secret_scanning_validity_checks="disabled"; '
        'configuration 265775 has "enabled"'
    ) in err


def test_no_public_default_reds(capfd: pytest.CaptureFixture[str]) -> None:
    """With no default for new public repositories there is nothing to describe."""
    live = Live()
    ep = DEFAULTS
    live.answers[ep] = (200, rows_of(live, ep)[1:])
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert "0 configurations are the default for new public repositories" in err


def test_roster_member_missing_from_listing_reds(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A roster repository the listing lacks is named."""
    live = Live()
    ep = LISTING
    rows = rows_of(live, ep)
    live.answers[ep] = (200, [r for r in rows if field(r, "name") != "signer"])
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{TASK}: signer: in the roster and not in the org listing — gone, or"
        " the token cannot see it\n"
    ) in err


def test_no_http_status_is_cannot_judge_saying_so(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A read gh reported no status for is blind, and says it had none."""
    live = Live()
    live.answers[LISTING] = (0, None)
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    assert rc == 1
    assert (
        f"CANNOT_JUDGE {LISTING} (no HTTP status) — needs repository permission"
        " Metadata: read"
    ) in capfd.readouterr().err


def test_a_refused_attachment_read_names_its_endpoint_and_grant(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The public configuration's attachments refused: blind, and named."""
    live = Live()
    live.answers[ATTACHED] = (403, None)
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    assert rc == 1
    assert (
        f"{TASK}: CANNOT_JUDGE {ATTACHED} (HTTP 403) — needs organisation"
        " permission Administration: read\n"
    ) in capfd.readouterr().err


def test_a_default_for_all_with_no_configuration_names_none(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A row for `all` whose configuration is not an object still reds."""
    live = Live()
    rows_of(live, DEFAULTS).append({"default_for_new_repos": "all"})
    rc = sc.report(sc.Audit(OWNER, records(), live).run())
    assert rc == 1
    assert (
        f"{TASK}: configuration None is the default for new repositories of"
        " every visibility (all)"
    ) in capfd.readouterr().err


def test_a_report_ends_with_what_to_do(capfd: pytest.CaptureFixture[str]) -> None:
    """Passes on stdout; each red, each blind read, then the two instructions."""
    verdict = sc.Verdict()
    verdict.passed.append("a pass")
    verdict.red.append("a red")
    verdict.blind.append("a blind read")
    assert sc.report(verdict) == 1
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
    ],
)
def test_a_disagreement_names_both_values(
    record: dict[str, object], live: dict[str, object], found: list[str]
) -> None:
    """Each value is written as the record writes it."""
    assert sc.compare_record(record, live, 7, "r.json") == found


ROSTER = load(TREE / "slsa" / "assert-policy.json")
NAMES = sc.roster_names
REPOS = "population.repositories"
RECORDS_AND_ROSTER_ROWS: list[object] = [
    (
        lambda: sc.read_records([], {}, ROSTER),
        "org-default.json is not an object",
    ),
    (
        lambda: sc.read_records({}, 1, ROSTER),
        "org-private.json is not an object",
    ),
    pytest.param(
        lambda: sc.read_records({}, {}, {"population": {}}),
        f"{REPOS} is absent or empty",
        id="records whole, roster without names",
    ),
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


# An input or a live answer of the wrong shape is refused by name.
@pytest.mark.parametrize(("call", "message"), RECORDS_AND_ROSTER_ROWS)
def test_records_and_roster(call: Callable[[], object], message: str) -> None:
    """Each input field the audit reads, wrongly shaped in turn."""
    with pytest.raises(decoded.UndecodableError) as cm:
        call()
    assert str(cm.value) == message


def test_every_wrongly_shaped_input_is_refused() -> None:
    """A wrong-shape record does not hide a roster without names (#2500)."""
    with pytest.raises(decoded.UndecodableError) as cm:
        sc.read_records([], {}, {"population": {}})
    assert str(cm.value) == (
        f"org-default.json is not an object; {REPOS} is absent or empty"
    )


def test_pages_flatten() -> None:
    """A paginated read's pages are one list, in order."""
    flat: list[object] = [1, 2, 3]
    assert sc.pages("e", [[1], [], [2, 3]]) == flat


@pytest.mark.parametrize(("endpoint", "body", "message"), LIVE_ANSWERS_ROWS)
def test_live_answers(
    endpoint: str,
    body: object,
    message: str,
) -> None:
    """Each live field the audit reads, wrongly shaped in turn."""
    live = Live()
    live.answers[endpoint] = (200, body)
    audit = sc.Audit(OWNER, records(), live)
    with pytest.raises(decoded.UndecodableError) as cm:
        audit.run()
    assert str(cm.value) == message


class Gh(Protocol):
    """The `gh_answers` fixture: what the stub gh says, and its calls."""

    def __call__(self, stdout: str, stderr: str = "", status: int = 0) -> Path:
        """Make the stub print `stdout` and `stderr`, then exit `status`."""
        ...


@fixture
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


@fixture
def canon(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Plant the task's inputs in a tree it runs in, owner from the canon.

    Returns:
        The tree, the working directory, holding the three inputs.

    """
    for name in (sc.RECORD, sc.PRIVATE_RECORD, sc.ROSTER):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes((TREE / name).read_bytes())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORG_CANON_DIR", str(TREE))
    return tmp_path


@pytest.mark.usefixtures("canon")
def test_main_judges_the_tree_as_the_canon_owner(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The inputs come from the tree, the owner from identity.toml."""
    assert sc.main([], Live()) == 0
    out = capfd.readouterr().out
    assert (
        f"{TASK}: monumental-archive: private, attached to configuration"
        f" {PRIVATE_CID}, enforced\n"
    ) in out


def test_main_reports_a_refusal_as_an_unreadable_input(
    canon: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The refusal exits as the audit's other input errors exit."""
    (canon / sc.ROSTER).write_text('{"population": {"repositories": [{}]}}')
    assert sc.main([], Live()) == 1
    assert capfd.readouterr().err == (
        f"{TASK}: cannot read an input: "
        "population.repositories[0].repo is not a string\n"
    )


def test_main_names_a_missing_input(
    canon: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A missing record is red by its path, never a skip (#738)."""
    (canon / sc.PRIVATE_RECORD).unlink()
    assert sc.main([], Live()) == 1
    assert capfd.readouterr().err == (
        f"{TASK}: cannot read an input: [Errno 2] No such file or directory: "
        "'security/org-private.json'\n"
    )


@pytest.mark.usefixtures("canon")
def test_main_without_gh_is_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """With no fetch handed in, gh is required on PATH."""
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert sc.main([]) == 1
    assert capfd.readouterr().err == f"{TASK}: gh missing\n"


@pytest.mark.usefixtures("canon")
def test_main_reads_live_through_gh(
    gh_answers: Gh, capfd: pytest.CaptureFixture[str]
) -> None:
    """With gh on PATH, its answers (empty here) are what is judged."""
    gh_answers("[]")
    assert sc.main([]) == 1
    first = capfd.readouterr().err.splitlines()[0]
    assert first == (
        f"{TASK}: 0 configurations are the default for new public"
        " repositories; org-default.json describes exactly one"
    )


@pytest.mark.usefixtures("canon")
def test_main_without_an_owner_is_red(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The owner is the canon's declaration, refused by name if unread."""
    monkeypatch.delenv("ORG_CANON_DIR")
    assert sc.main([], Live()) == 1
    assert capfd.readouterr().err == f"{TASK}: {identity.NO_BELT}\n"


def test_main_names_every_missing_input(
    canon: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No gh, no owner and two unread records are all named (#2500)."""
    (canon / "bin").mkdir()
    monkeypatch.setenv("PATH", str(canon / "bin"))
    monkeypatch.delenv("ORG_CANON_DIR")
    (canon / sc.RECORD).unlink()
    (canon / sc.PRIVATE_RECORD).unlink()
    assert sc.main([]) == 1
    assert capfd.readouterr().err == (
        f"{TASK}: gh missing\n"
        f"{TASK}: {identity.NO_BELT}\n"
        f"{TASK}: cannot read an input: [Errno 2] No such file or directory: "
        "'security/org-default.json'\n"
        f"{TASK}: cannot read an input: [Errno 2] No such file or directory: "
        "'security/org-private.json'\n"
    )


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        sc.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt security-config [-h]",
        "",
        "Hold the org's security configuration records to what is live (#1213).",
    ]
