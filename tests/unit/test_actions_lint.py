"""Tests for belt/actions_lint.py, lint:actions' command (#2007, #3538).

arbitre runs for real, under the delivered config, on files each row
plants in a tree it tracks, through the command's `main` as the launcher
ends it. RED holds one row for each bad case the belt's own lints once
held, and what actionlint could not read, each asserting arbitre's own
message at its line: the label rows were lint:runner-pin's, the pin rows
lint:action-pins', the allowlist rows lint:actions-allowed's, the
shellcheck rows lint:shell-embedded's, the secret and ignore rows
lint:zizmor's. The regression line is the undefined input of a `$/`
workflow call, which actionlint 1.7.12 passed.

The other rows hold the command: the files it hands over, its skip, the
canon source shellcheck follows, no arbitre and no shellcheck on PATH,
what a machine or a repository cannot switch off, and the usage error.

The rows run the belt's arbitre and shellcheck, so this file runs under
the belt's tools (`mise run test`, or `mise x --`).
"""

import os
from typing import TYPE_CHECKING

import pytest

from belt import actions_lint, launcher, tree
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:actions"
FIX = (
    f"{TASK}: arbitre findings above — fix:actions writes the fixes it has, the rest"
    " by hand"
)
UNFINISHED = (
    f"{TASK}: arbitre exited 3: it could not judge every file, and says why above"
)
SHA = "0123456789abcdef0123456789abcdef01234567"
WORKFLOW = ".github/workflows/w.yml"
ACTION = "actions/x/action.yml"
TEMPLATE = "workflow-templates/t.yml"
CALLEE = ".github/workflows/callee.yml"

HEAD = (
    "name: w\non: push\npermissions: {}\n"
    "concurrency:\n  group: w\n  cancel-in-progress: false\n"
    "defaults:\n  run:\n    shell: bash\n"
)


def job(steps: str, *, runs_on: str = "ubuntu-26.04", more: str = "") -> str:
    """Write a workflow of one job that arbitre has nothing to say of.

    Returns:
        Its text: `more` starts on line 13, or the steps on line 16.

    """
    return (
        f"{HEAD}jobs:\n  a:\n    name: a\n{more}    runs-on: {runs_on}\n"
        f"    timeout-minutes: 5\n    steps:\n{steps}"
    )


def call(uses: str, more: str = "") -> str:
    """Write a workflow of one job that calls another.

    Returns:
        Its text, the call on line 13.

    """
    return f"{HEAD}jobs:\n  a:\n    name: a\n    uses: {uses}\n{more}"


def script(lines: list[str], header: str = "|") -> str:
    """Write a workflow step holding a script.

    Returns:
        The step's text, its first script line the file's line 18.

    """
    body = "".join(f"          {line}\n" for line in lines)
    return f"      - name: s\n        run: {header}\n{body}"


def action(run: str) -> str:
    """Write a composite action of one bash step.

    Returns:
        Its text, the step's `run:` on line 8.

    """
    return (
        "name: x\ndescription: x\nruns:\n  using: composite\n  steps:\n"
        f"    - name: s\n      shell: bash\n      run: {run}\n"
    )


OK = "      - run: echo ok\n"
LINES = [f"echo {number}" for number in range(99)]
STUB = job(OK).replace(
    "on: push\n", 'on:\n  pull_request:\n    paths:\n      - "**/mise.lock"\n'
)
CALLED = (
    "name: callee\n"
    "on: {workflow_call: {inputs: {held: {type: string, description: held}}}}\n"
    "permissions: {}\ndefaults:\n  run:\n    shell: bash\n"
    "jobs:\n  a:\n    name: a\n    runs-on: ubuntu-26.04\n    timeout-minutes: 5\n"
    "    steps:\n      - run: echo ok\n"
    "        env:\n          HELD: ${{ inputs.held }}\n"
)


def deploy(environment: str, comment: str, above: str = "") -> str:
    """Write a workflow whose one job reads a secret.

    Returns:
        Its text, `comment` after the secret and `above` the line before
        it; with no `environment` and no `above`, the secret is on line 18.

    """
    return job(
        f"      - name: use the key\n        env:\n{above}"
        f"          KEY: ${{{{ secrets.AUDIT_TOKEN }}}}{comment}\n"
        '        run: test -n "${KEY}"\n',
        more=environment,
    )


class Planted:
    """A tracked tree, arbitre's verdict on it through the command."""

    def __init__(self, root: Path, track: support.Track) -> None:
        """Make the row's tree a repository, with nothing tracked yet."""
        self.root = root
        self.track = track
        track(root)

    def plant(self, files: dict[str, str], *, tracked: bool = True) -> None:
        """Write files, tracked unless asked otherwise."""
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        if tracked:
            self.track(self.root)


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own tree, entered, under the task's name.

    Returns:
        The row's Planted.

    """
    as_task(TASK)
    root = tmp_path / "tree"
    root.mkdir()
    monkeypatch.chdir(root)
    return Planted(root, track)


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command in the working directory, as the launcher ends it.

    Returns:
        The status, stdout and stderr.

    """
    status = launcher.ended(lambda: actions_lint.main([]))
    out, err = capfd.readouterr()
    return status, out, err


MATRIX = "    strategy:\n      matrix:\n        os: [{0}]\n"
RED = [
    pytest.param(
        {
            WORKFLOW: call(
                "$/.github/workflows/callee.yml", "    with:\n      gone: x\n"
            ),
            CALLEE: CALLED,
        },
        f'{WORKFLOW}:15:7: input "gone" is not defined in'
        ' "$/.github/workflows/callee.yml" reusable workflow.',
        "unknown-workflow-input",
        id="an undefined input to a $/ workflow call",
    ),
    pytest.param(
        {WORKFLOW: call("./.github/workflows/callee.yml"), CALLEE: CALLED},
        f'{WORKFLOW}:13:11: info: "./.github/workflows/callee.yml" is a path that',
        "self-repository",
        id="a workflow call spelled ./",
    ),
    pytest.param(
        {WORKFLOW: job("      - run: echo ${{ nope.x }}\n")},
        f'{WORKFLOW}:16:23: undefined variable "nope".',
        "undefined-property",
        id="an undefined context",
    ),
    pytest.param(
        {WORKFLOW: "on: [push\n"},
        f"{WORKFLOW}:2:1: could not parse as YAML:",
        "yaml-syntax",
        id="a file that is not YAML",
    ),
    # lint:runner-pin (#290, #3454).
    pytest.param(
        {WORKFLOW: job(OK, runs_on="ubuntu-latest")},
        f'{WORKFLOW}:13:14: warning: runner label "ubuntu-latest" is an alias',
        "mutable-runner-label",
        id="a floating label",
    ),
    pytest.param(
        {TEMPLATE: job(OK, runs_on="ubuntu-latest")},
        f'{TEMPLATE}:13:14: warning: runner label "ubuntu-latest" is an alias',
        "mutable-runner-label",
        id="a floating label in a template",
    ),
    pytest.param(
        {
            WORKFLOW: job(
                OK, runs_on="${{ matrix.os }}", more=MATRIX.format("windows-latest")
            )
        },
        f'{WORKFLOW}:15:14: warning: runner label "windows-latest" is an alias',
        "mutable-runner-label",
        id="a floating label in a matrix",
    ),
    pytest.param(
        {WORKFLOW: job(OK, runs_on="[ubuntu-24.04, self-hosted]")},
        f"{WORKFLOW}:13:29: info: job runs on a self-hosted runner"
        ' (label "self-hosted")',
        "self-hosted-runner",
        id="a self-hosted label in a list",
    ),
    pytest.param(
        {WORKFLOW: job(OK, runs_on="{group: big, labels: x}")},
        f'{WORKFLOW}:13:35: label "x" is unknown.',
        "unknown-runner-label",
        id="an unknown label beside a group",
    ),
    pytest.param(
        {WORKFLOW: job(OK, runs_on="{group: big}")},
        f'{WORKFLOW}:13:22: info: job runs on a self-hosted runner (runner group "big"',
        "self-hosted-runner",
        id="a group with no labels",
    ),
    pytest.param(
        {WORKFLOW: job(OK, runs_on="")},
        f"{WORKFLOW}:13:13: string should not be empty",
        "workflow-syntax",
        id="an empty runs-on",
    ),
    pytest.param(
        {WORKFLOW: job(OK, runs_on="${{ inputs.runner }}")},
        f'{WORKFLOW}:13:18: property "runner" is not defined',
        "undefined-property",
        id="a runner input nobody declares",
    ),
    pytest.param(
        {WORKFLOW: job(OK, runs_on="ubuntu-26x04")},
        f'{WORKFLOW}:13:14: label "ubuntu-26x04" is unknown.',
        "unknown-runner-label",
        id="a label near a real one",
    ),
    # lint:action-pins (#82).
    pytest.param(
        {ACTION: action("echo ok") + "    - uses: actions/setup-go@v5\n"},
        f'{ACTION}:9:13: action "actions/setup-go@v5" must be pinned to a'
        " full-length commit SHA",
        "unpinned-uses",
        id="a tag",
    ),
    pytest.param(
        {WORKFLOW: job(f"      - uses: jdx/mise-action@{SHA}\n")},
        f'{WORKFLOW}:16:15: warning: action "jdx/mise-action@{SHA}" is pinned to a'
        " commit but has no comment",
        "missing-version-comment",
        id="a pin with no version comment",
    ),
    pytest.param(
        {
            WORKFLOW: job("      - uses: jdx/mise-action@v5\n"),
            ".github/workflows/actions.lock": "",
        },
        f'{WORKFLOW}:16:15: action "jdx/mise-action@v5" must be pinned to a'
        " full-length commit SHA",
        "unpinned-uses",
        id="a tag beside an Actions lock file",
    ),
    # lint:actions-allowed (#207, #1448).
    pytest.param(
        {WORKFLOW: job(f"      - uses: evil/thing@{SHA} # v1.0.0\n")},
        f'{WORKFLOW}:16:15: action "evil/thing@{SHA}" is not allowed',
        "forbidden-uses",
        id="an action outside the allowlist",
    ),
    pytest.param(
        {ACTION: action("echo ok") + f"    - uses: evil/thing@{SHA} # v1.0.0\n"},
        f'{ACTION}:9:13: action "evil/thing@{SHA}" is not allowed',
        "forbidden-uses",
        id="one in an action outside .github/actions",
    ),
    pytest.param(
        {WORKFLOW: job(f'      - "uses": jdx/mise-action-fork@{SHA} # v1.0.0\n')},
        f'{WORKFLOW}:16:17: action "jdx/mise-action-fork@{SHA}" is not allowed',
        "forbidden-uses",
        id="a longer name, under a quoted key",
    ),
    pytest.param(
        {WORKFLOW: call(f"evil/x/.github/workflows/sign.yml@{SHA} # v1.0.0")},
        f"{WORKFLOW}:13:11: reusable workflow"
        f' "evil/x/.github/workflows/sign.yml@{SHA}" is not allowed',
        "forbidden-uses",
        id="a reusable workflow outside the allowlist",
    ),
    # lint:shell-embedded's shellcheck pass (#82, #1396, #1846).
    pytest.param(
        {ACTION: action("rm $UNQUOTED")},
        f"{ACTION}:8:15: shellcheck reported issue in this script: SC2086:info:1:4:",
        "shellcheck",
        id="an unquoted variable in an action",
    ),
    pytest.param(
        {ACTION: action(">-\n        rm $UNQUOTED")},
        f"{ACTION}:9:12: shellcheck reported issue in this script: SC2086:info:1:4:",
        "shellcheck",
        id="one in a folded block",
    ),
    pytest.param(
        {WORKFLOW: job('      - {run: "rm $A"}\n')},
        f"{WORKFLOW}:16:19: shellcheck reported issue in this script: SC2086:info:1:4:",
        "shellcheck",
        id="one in a flow step",
    ),
    pytest.param(
        {WORKFLOW: job(script(['rm "$UNBRACED"']))},
        f"{WORKFLOW}:18:15: shellcheck reported issue in this script: SC2250:style:",
        "shellcheck",
        id="an optional check the delivered shellcheckrc turns on",
    ),
    # An environment's secret read by a job that names none (#1602).
    pytest.param(
        {WORKFLOW: deploy("", "")},
        f'{WORKFLOW}:18:20: warning: secret "AUDIT_TOKEN" is used by a job which has'
        ' no "environment:"',
        "secrets-outside-env",
        id="a secret read outside an environment",
    ),
    # lint:zizmor's stale-ignore pass (#2370).
    pytest.param(
        {
            WORKFLOW: deploy(
                "    environment: production\n",
                " # zizmor: ignore[secrets-outside-env]",
            )
        },
        f'{WORKFLOW}:19:60: zizmor ignore comment for "secrets-outside-env" did not'
        " suppress any error.",
        "unused-ignore",
        id="an ignore over nothing",
    ),
    pytest.param(
        {WORKFLOW: deploy("", " # zizmor: ignore[secrets-outside-env, github-env]")},
        f'{WORKFLOW}:18:81: zizmor ignore comment for "github-env" did not suppress'
        " any error.",
        "unused-ignore",
        id="the dead audit of a list",
    ),
    # The dead ignore of a rule arbitre has itself.
    pytest.param(
        {WORKFLOW: job("      # arbitre ignore=shellcheck\n" + OK)},
        f'{WORKFLOW}:16:24: ignore pattern "shellcheck" did not suppress any error.',
        "unused-ignore",
        id="an arbitre ignore over nothing",
    ),
    pytest.param(
        {
            WORKFLOW: deploy(
                "",
                "",
                "          # arbitre ignore=secrets-outside-env,github-env\n",
            )
        },
        f'{WORKFLOW}:18:48: ignore pattern "github-env" did not suppress any error.',
        "unused-ignore",
        id="the dead rule of a list",
    ),
    # lint:shell-embedded's sourced-file check (#1715).
    pytest.param(
        {WORKFLOW: job(script(['. "${CANON_PATH}/mise/no-such-file.sh"']))},
        f"{WORKFLOW}:18:13: shellcheck reported issue in this script: SC1091:info:1:3:"
        " Not following: ./mise/no-such-file.sh",
        "shellcheck",
        id="a source the canon does not hold",
    ),
    # What the delivered config asks beyond the profile.
    pytest.param(
        {WORKFLOW: job(OK).replace("timeout-minutes: 5", "timeout-minutes: 61")},
        f"{WORKFLOW}:14:22: ",
        "timeout-too-long",
        id="a limit past the top step",
    ),
    pytest.param(
        {WORKFLOW: job(OK, runs_on="depot-ubuntu-24.04")},
        f'{WORKFLOW}:13:14: label "depot-ubuntu-24.04" is unknown.',
        "unknown-runner-label",
        id="a hosted-runner service's label",
    ),
    pytest.param(
        {
            WORKFLOW: job(
                OK * 2, more="    env:\n      KEY: ${{ secrets.ZENODO_TOKEN }}\n"
            )
        },
        f'{WORKFLOW}:14:16: warning: secret "ZENODO_TOKEN" is assigned to the env',
        "workflow-secret-scope",
        id="a secret every step of a job is given",
    ),
    pytest.param(
        {
            WORKFLOW: job(
                "      - run: echo ok\n"
                "        if: ${{ startsWith(github.ref, 'refs/heads/main') }}\n"
            )
        },
        f"{WORKFLOW}:17:17: startsWith(github.ref,",
        "unsound-prefix-match",
        id="a branch judged by how its name starts",
    ),
    pytest.param(
        {
            WORKFLOW: job(
                f"      - uses: anthropics/claude-code-action@{SHA} # v1.0.0\n"
                "        with:\n"
                "          claude_args: --allowedTools Bash\n"
            )
        },
        f"{WORKFLOW}:18:24: Claude Code Action:",
        "agentic-actions",
        id="an agent that may run anything, on a push",
    ),
    pytest.param(
        {WORKFLOW: deploy("", "").replace("AUDIT_TOKEN", "ZENODO_TOKN")},
        f'{WORKFLOW}:18:20: undefined secret "zenodo_tokn"',
        "undefined-property",
        id="a misspelt secret",
    ),
    pytest.param(
        {WORKFLOW: job("      - run: echo ${{ vars.GATE_SHARD }}\n")},
        f'{WORKFLOW}:16:23: undefined configuration variable "gate_shard"',
        "undefined-property",
        id="a misspelt variable",
    ),
    # What the delivered config narrows, and no more.
    pytest.param(
        {
            ".github/workflows/repo-mutants.yml": job(OK).replace(
                "    timeout-minutes: 5\n", ""
            )
        },
        '.github/workflows/repo-mutants.yml:11:3: "timeout-minutes" is not set',
        "missing-timeout",
        id="a short job of a file whose others grow",
    ),
    pytest.param(
        {WORKFLOW: STUB},
        f'{WORKFLOW}:5:9: warning: the entry "**/mise.lock" of "paths" matches no file',
        "unmatched-paths-filter",
        id="a paths filter that matches no file",
    ),
    # What a file could otherwise say to be read less strictly.
    pytest.param(
        {
            WORKFLOW: "# Generated by a tool. DO NOT EDIT.\n"
            + job(OK).replace("    timeout-minutes: 5\n", "")
        },
        f'{WORKFLOW}:12:3: "timeout-minutes" is not set at this job.',
        "missing-timeout",
        id="a file that says a tool wrote it",
    ),
    pytest.param(
        {
            WORKFLOW: job(OK).replace("    timeout-minutes: 5\n", ""),
            ".github/arbitre.yaml": "rules: {missing-timeout: off}\n",
        },
        f'{WORKFLOW}:11:3: "timeout-minutes" is not set at this job.',
        "missing-timeout",
        id="a repository's own arbitre config",
    ),
]


@pytest.mark.parametrize(("files", "message", "rule"), RED)
def test_a_planted_case_is_red_by_name(
    files: dict[str, str],
    message: str,
    rule: str,
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The one finding, its rule at the end of its line, then the refusal."""
    planted.plant(files)
    status, out, err = run(capfd)
    found = [line for line in out.splitlines() if line.startswith(message)]
    assert found, out
    assert found[0].endswith(f"[{rule}]")
    assert (status, err.splitlines()) == (1, [FIX])


GREEN = [
    pytest.param({WORKFLOW: job(OK)}, id="a pinned label"),
    pytest.param({WORKFLOW: job(OK, runs_on="macos-15-intel")}, id="a suffixed label"),
    pytest.param(
        {
            WORKFLOW: job(
                OK, runs_on="${{ matrix.os }}", more=MATRIX.format("ubuntu-24.04-arm")
            )
        },
        id="a pinned label in a matrix",
    ),
    pytest.param(
        {WORKFLOW: call("$/.github/workflows/callee.yml"), CALLEE: CALLED},
        id="a $/ workflow call",
    ),
    pytest.param(
        {WORKFLOW: job(f"      - uses: jdx/mise-action@{SHA} # v5.6.2\n")},
        id="a permitted action, pinned",
    ),
    pytest.param(
        {
            WORKFLOW: call(
                f"monumental-archive/signer/.github/workflows/sign.yml@{SHA} # main"
            )
        },
        id="the signer, which has no version",
    ),
    pytest.param(
        {
            WORKFLOW: job(
                f"      - uses: jdx/mise-action@{SHA} # v5.6.2\n",
            ),
            "actions/mine/action.yml": action("echo ok"),
        },
        id="a tracked actions directory",
    ),
    pytest.param(
        {WORKFLOW: deploy("", " # zizmor: ignore[secrets-outside-env]")},
        id="an ignore over a finding",
    ),
    pytest.param(
        {WORKFLOW: deploy("", "", "          # arbitre ignore=secrets-outside-env\n")},
        id="an arbitre ignore over a finding",
    ),
    pytest.param(
        {WORKFLOW: deploy("    environment: production\n", "")},
        id="a secret read in an environment",
    ),
    pytest.param({WORKFLOW: job(script(LINES))}, id="a long script"),
    pytest.param(
        {
            ".github/workflows/repo-mutants.yml": job(OK)
            .replace("    timeout-minutes: 5\n", "")
            .replace("  a:\n", "  mutants-rust:\n")
        },
        id="a job that grows with the code, with no limit",
    ),
    pytest.param(
        {
            ".github/workflows/dependencies.yml": STUB,
            ".github/workflows/self-dependencies.yml": STUB.replace(
                "group: w", "group: s"
            ),
            "workflow-templates/dependencies.yml": STUB,
        },
        id="the dependencies stub, its master and the canon's copy",
    ),
    pytest.param({ACTION: action('rm "${QUOTED}"')}, id="a clean action"),
]


@pytest.mark.parametrize("files", GREEN)
def test_a_clean_case_passes_and_writes_nothing(
    files: dict[str, str], planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Exit 0, no output, and the tree as it was."""
    planted.plant(files)
    before = sorted(path.name for path in planted.root.rglob("*"))
    assert run(capfd) == (0, "", "")
    assert sorted(path.name for path in planted.root.rglob("*")) == before


def test_a_file_that_is_not_utf8_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Undecodable bytes are a finding on the file, never read past (#3454)."""
    planted.plant({WORKFLOW: ""}, tracked=False)
    (planted.root / WORKFLOW).write_bytes(b"jobs: \xff\n")
    planted.track(planted.root)
    status, out, err = run(capfd)
    assert out.startswith(f"{WORKFLOW}:0:0: could not parse as YAML: invalid"), out
    assert (status, err.splitlines()) == (1, [FIX])


def test_a_tracked_file_that_is_gone_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Arbitre cannot read it, and says which."""
    planted.plant({WORKFLOW: job(OK)})
    (planted.root / WORKFLOW).unlink()
    status, out, err = run(capfd)
    assert (status, out) == (3, "")
    assert f'could not read "{WORKFLOW}"' in err
    assert err.splitlines()[-1] == UNFINISHED


def test_no_tracked_file_is_skipped_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow git does not track: the command says it skipped (#2706)."""
    planted.plant({WORKFLOW: job(OK, runs_on="ubuntu-latest")}, tracked=False)
    assert run(capfd) == (
        0,
        "lint:actions: no workflows, actions or templates, skipped\n",
        "",
    )


# A stand-in arbitre: it records its arguments and passes.
RECORDER = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$RECORDED/args"
"""


def test_arbitre_is_handed_the_tracked_files_and_the_delivered_configs(
    planted: Planted,
    store: standins.Store,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Workflows and actions in git's order, then templates; no untracked one."""
    planted.plant({name: job(OK) for name in (TEMPLATE, WORKFLOW, ACTION)})
    planted.plant({".github/workflows/loose.yml": job(OK)}, tracked=False)
    store.plant(tmp_path / "bin" / "arbitre", RECORDER)
    monkeypatch.setenv("RECORDED", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    assert run(capfd) == (0, "", "")
    assert (tmp_path / "args").read_text().splitlines() == [
        f"--config-file={tree.MISE / 'arbitre.yaml'}",
        "--shellcheck=shellcheck",
        f"--shellcheck-rcfile={tree.MISE / 'shellcheckrc'}",
        "--no-online",
        WORKFLOW,
        ACTION,
        TEMPLATE,
    ]


# A step sourcing the canon's writer and calling org_error with no
# arguments, which it reads: SC2119, a finding shellcheck can make only
# once it has followed the source into the canon (#1715, #1997).
SOURCED = [
    "set -euo pipefail",
    '. "${CANON_PATH}/mise/workflow-command.sh"',
    "[[ -n ${X:-} ]] || { org_error; exit 1; }",
]


@pytest.mark.parametrize("given", [None, "--severity=style"])
def test_shellcheck_follows_the_canon_source(
    given: str | None,
    planted: Planted,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A finding made inside the canon's file, whatever SHELLCHECK_OPTS held."""
    planted.plant({WORKFLOW: job(script(SOURCED))})
    if given is None:
        monkeypatch.delenv("SHELLCHECK_OPTS", raising=False)
    else:
        monkeypatch.setenv("SHELLCHECK_OPTS", given)
    status, out, err = run(capfd)
    assert "SC2119:info:3:22:" in out
    assert (status, err.splitlines()) == (1, [FIX])


def test_a_flag_of_the_machine_s_own_is_kept(
    planted: Planted,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """SHELLCHECK_OPTS keeps what it held, the canon's path beside it."""
    planted.plant({WORKFLOW: job(script(["rm ${A}"]))})
    monkeypatch.setenv("SHELLCHECK_OPTS", "--exclude=SC2086")
    assert run(capfd) == (0, "", "")


def test_a_home_shellcheckrc_cannot_lower_the_org_checks(
    planted: Planted,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A machine's own rc file does not switch a belt check off (#733)."""
    (tmp_path / ".shellcheckrc").write_text("disable=SC2250\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    planted.plant({WORKFLOW: job(script(['rm "$UNBRACED"']))})
    status, out, _err = run(capfd)
    assert status == 1
    assert "SC2250:style:" in out


def test_no_arbitre_is_refused_by_name(
    planted: Planted,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Not on PATH: a refusal, never a pass."""
    planted.plant({WORKFLOW: job(OK)})
    monkeypatch.setenv("PATH", support.git_only(tmp_path))
    assert run(capfd) == (
        127,
        "",
        f"{TASK}: arbitre: No such file or directory\n",
    )


def test_no_shellcheck_is_refused_by_name(
    planted: Planted,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The scripts are never passed over unread: arbitre refuses the run."""
    planted.plant({WORKFLOW: job(OK)})
    only = tmp_path / "only"
    only.mkdir()
    (only / "arbitre").symlink_to(support.tool("arbitre"))
    path = support.git_only(tmp_path)
    monkeypatch.setenv("PATH", f"{only}{os.pathsep}{path}")
    status, out, err = run(capfd)
    assert (status, out) == (3, "")
    assert "shellcheck" in err.splitlines()[0]
    assert err.splitlines()[-1] == UNFINISHED


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        actions_lint.main(["w.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt actions-lint [-h]",
        "belt actions-lint: error: unrecognized arguments: w.yml",
    ]
