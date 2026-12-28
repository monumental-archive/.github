"""Which App each job mints a token of, and with what (#3543).

Read from the canon's own workflows and stubs. The App that may push a
`v*` tag and the audit App (#3559) have no key: each trusts named workflow
files on main, so a job that mints holds `id-token: write` and passes a
client id alone. The Apps that have a key are lent to the jobs that need
what they hold, and to no other. A trust policy names a branch and never a
tag, so no release run may start on one: the refresh after a publish is a
dispatch.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

WORKFLOWS = repo_support.CANON / ".github" / "workflows"
TEMPLATES = repo_support.CANON / "workflow-templates"
MINT = "actions/create-github-app-token@"

# Each App by the variable that names it: the key its jobs pass, None for
# an App with none, and every job that mints its token.
APPS = {
    "TAG_MINT_APP_CLIENT_ID": (None, ["release.yml tag"]),
    "AUDIT_APP_CLIENT_ID": (
        None,
        [
            "level-assert.yml assert",
            "org-settings.yml security-config",
            "rekor-monitor.yml watch",
            "slsa.yml attestation-coverage",
            "slsa.yml blast-radius",
            "slsa.yml caller-permissions",
            "slsa.yml release-tags",
            "slsa.yml source-vsa",
            "vex-attest.yml plan",
        ],
    ),
    "RELEASE_APP_CLIENT_ID": (
        "release-app-private-key",
        [
            "attach-release.yml attach",
            "publish.yml burn-record",
            "publish.yml fix-forward-record",
            "release.yml release-pr",
            "security-release.yml assess",
            "security-release.yml merge",
        ],
    ),
    "PROPOSE_APP_CLIENT_ID": (
        "propose-app-private-key",
        [
            "repo-deep-tests.yml propose",
            "repo-dependencies.yml propose-lock",
            "repo-dependencies.yml propose-lock-follow",
        ],
    ),
}


def jobs() -> dict[str, dict[str, object]]:
    """Read every job of the canon's workflows.

    Returns:
        Each job, by `<workflow> <id>`.

    """
    return {
        f"{path.name} {name}": job
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for name, job in workflow_yaml.jobs(workflow_yaml.document(path)).items()
    }


def mints() -> dict[str, dict[str, object]]:
    """Read what each job that mints an App's token passes the action.

    Returns:
        The step's `with`, by `<workflow> <job>`; no job mints twice.

    """
    found = [
        (name, decoded.as_object(step["with"], "with"))
        for name, job in jobs().items()
        if "steps" in job
        for step in workflow_yaml.steps(job)
        if str(step.get("uses", "")).startswith(MINT)
    ]
    assert len(dict(found)) == len(found)
    return dict(found)


def test_each_job_mints_the_app_that_holds_what_it_needs() -> None:
    """Every mint in the tree, by App; the tag's App is minted once."""
    minted = {name: str(given["client-id"]) for name, given in mints().items()}
    assert minted == {
        job: f"${{{{ vars.{client} }}}}"
        for client, (_, minting) in APPS.items()
        for job in minting
    }


def test_only_the_apps_that_have_a_key_are_passed_one() -> None:
    """The tag-mint and audit Apps have none to pass."""
    passed = {name: given.get("private-key") for name, given in mints().items()}
    assert passed == {
        job: None if key is None else f"${{{{ secrets.{key} }}}}"
        for key, minting in APPS.values()
        for job in minting
    }


def test_every_mint_with_no_key_has_an_identity_to_exchange() -> None:
    """The action asks the forge for the job's own OIDC token."""
    every = jobs()
    keyless = [job for key, minting in APPS.values() if key is None for job in minting]
    held = {
        job: decoded.as_object(every[job]["permissions"], "permissions")
        for job in keyless
    }
    assert {job: grants.get("id-token") for job, grants in held.items()} == (
        dict.fromkeys(keyless, "write")
    )


def secrets_passed(path: Path) -> list[tuple[str, object]]:
    """Read every secret a workflow's calling jobs pass.

    Returns:
        Each input's name and the value given, in order.

    """
    return [
        passed
        for job in workflow_yaml.jobs(workflow_yaml.document(path)).values()
        for passed in decoded.as_object(job.get("secrets", {}), "secrets").items()
    ]


def test_every_caller_passes_the_key_its_callee_takes() -> None:
    """The stubs and the canon's own callers; nothing passes the old one."""
    stubs = {
        "release.yml": ["release"],
        "security-release.yml": ["release"],
        "publish.yml": ["release"],
        "dependencies.yml": ["propose"],
        "deep-tests.yml": ["propose"],
    }
    selves = {
        "self-release.yml": ["release"],
        "self-publish.yml": ["release"],
        "self-dependencies.yml": ["propose"],
        "self-deep-tests.yml": ["propose"],
    }
    for directory, callers in ((TEMPLATES, stubs), (WORKFLOWS, selves)):
        passed = {
            path.name: keys
            for path in sorted(directory.glob("*.yml"))
            if (keys := [p for p in secrets_passed(path) if "app-private-key" in p[0]])
            and (directory == TEMPLATES or path.name.startswith("self-"))
        }
        assert passed == {
            name: [
                (
                    f"{app}-app-private-key",
                    f"${{{{ secrets.{app.upper()}_APP_PRIVATE_KEY }}}}",
                )
                for app in apps
            ]
            for name, apps in callers.items()
        }


@pytest.mark.parametrize(
    "caller", [TEMPLATES / "release.yml", WORKFLOWS / "self-release.yml"]
)
def test_no_release_run_starts_off_the_default_branch(caller: Path) -> None:
    """A `release: published` run is on the tag, where nothing may mint."""
    document = workflow_yaml.document(caller)
    events = decoded.as_object(document["on"], "on")
    assert sorted(events) == ["push", "workflow_dispatch"]
    assert list(decoded.as_object(events["push"], "push")) == ["branches"]


def test_a_finished_publish_starts_the_release_workflow() -> None:
    """By dispatch on the default branch, with one grant and no App's token."""
    refresh = jobs()["publish.yml refresh"]
    assert (refresh["needs"], refresh["if"], refresh["permissions"]) == (
        "attach",
        "${{ !cancelled() && needs.attach.result == 'success' && !inputs.dry-run }}",
        {"actions": "write"},
    )
    (step,) = workflow_yaml.steps(refresh)
    assert step["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
        "RELEASE_WORKFLOW": "${{ inputs.release-workflow }}",
    }
    assert step["run"] == (
        'gh workflow run "${RELEASE_WORKFLOW}" --repo "${GITHUB_REPOSITORY}"'
        ' --ref "${DEFAULT_BRANCH}"'
    )


def test_the_workflow_a_publish_starts_is_there() -> None:
    """The input's default is the stub's name; the canon passes its own."""
    called = workflow_yaml.document(WORKFLOWS / "publish.yml")
    on = decoded.as_object(called["on"], "on")
    declared = decoded.as_object(
        decoded.as_object(on["workflow_call"], "workflow_call")["inputs"], "inputs"
    )
    taken = decoded.as_object(declared["release-workflow"], "release-workflow")
    assert (TEMPLATES / decoded.as_str(taken["default"], "default")).is_file()
    given = decoded.as_object(jobs()["self-publish.yml publish"]["with"], "with")
    assert given["release-workflow"] == "self-release.yml"
    assert (WORKFLOWS / "self-release.yml").is_file()
