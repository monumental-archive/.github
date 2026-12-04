"""Table tests for the release scripts' guard branches (#772).

The scripts in `release/` are mostly capability — build a container,
call an API, sign a tag — and capability is release-lab's to prove at
full width. What is testable here without any of that is every branch
that maps an input to a DECISION before the capability starts: a missing
variable, a tree that is not applicable, a forge answer that means
"nothing to do", a refusal.

Those branches are the least exercised code in the org, and #364 named
the failure mode precisely: a guard that skips when it should run looks
exactly like success. Each row below therefore states which branch it
is, and the negative rows matter as much as the positive ones — a skip
that cannot be told from a pass is the defect.

WHAT IS NOT HERE, deliberately. #772 kept the container integration
legs with release-lab. `belt rust-build`'s rows are in process, in
test_rust_build.py.
The Release-PR writers' rows are `belt release-pr`'s, in process, in
test_release_pr.py; `belt tag-release`'s are in test_tag_release.py.

WHAT IT MAY NOT TOUCH. Every subprocess here takes `hermetic_env()`,
the contract `test_generate_pgrx_upgrade.py` states for #857: every
`GIT_*` dropped but the editor, HOME redirected, an identity supplied.
`cwd=` is no defence, because `GIT_DIR` is an absolute override git
obeys wherever it is standing.

Run through the gate as `mise run test`, which `ci` collects.
"""

import os
import subprocess
import tempfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    import pytest

CANON = support.CANON
BASH = support.tool("bash")


IDENTITY_NAME = "release guard harness"
IDENTITY_EMAIL = "harness@example.invalid"


# A row that asserts an input is REQUIRED only means something in an
# environment where the input is genuinely absent, and a GitHub runner
# supplies several of them ambiently — `GITHUB_REPOSITORY`, `GITHUB_SHA`,
# `RUNNER_TEMP` — as the release job supplies its step inputs
# (`VERSION`, `PLAN`, `APP_SLUG`). So nothing reaches a fixture by
# inheritance except what tests/support.py names; every input a row wants is
# supplied explicitly through `overrides`.


def hermetic_env(home: Path, *, env: support.Env, **overrides: str) -> dict[str, str]:
    """Build a fixture's environment through tests/support.py (#1508, #1514).

    Returns:
        support.env for `home`, with this harness's git identity, and
        any overrides applied last.

    """
    stated = {
        "GIT_AUTHOR_NAME": IDENTITY_NAME,
        "GIT_AUTHOR_EMAIL": IDENTITY_EMAIL,
        "GIT_COMMITTER_NAME": IDENTITY_NAME,
        "GIT_COMMITTER_EMAIL": IDENTITY_EMAIL,
    }
    return env(home, **(stated | overrides))


# A fixture's environment is what the row gives it (#1508).
def test_the_release_job_inputs_do_not_reach_a_fixture(
    env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The release job exports its step inputs; no fixture sees them."""
    planted = {"VERSION": "1.69.4", "PLAN": "{}", "APP_SLUG": "canon-release"}
    with TemporaryDirectory() as d:
        for name, value in planted.items():
            monkeypatch.setenv(name, value)
        environ = hermetic_env(Path(d), env=env)
    leaked = sorted(set(planted) & set(environ))
    assert list[str]() == leaked


def test_a_row_still_states_its_own_input(
    env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Overrides are how a row gives a fixture an input."""
    planted = {"VERSION": "1.69.4"}
    with TemporaryDirectory() as d:
        for name, value in planted.items():
            monkeypatch.setenv(name, value)
        environ = hermetic_env(Path(d), VERSION="2.0.0", env=env)
    assert environ["VERSION"] == "2.0.0"


STEP = "Derive the per-artifact inventories and the release view"


class InventoryStepWiring:
    """publish.yml's inventory step: what it hands its one stele call.

    The class rules this step used to hold in shell (.github#784's
    binaries-beside-a-plan refusal, the binaries and plans branches, the
    per-major coverage) are stele's now, tabled there (stele#396,
    TestDeriveInventoriesRefusals), so the rows that ran them here went
    with them (#1371). What stays canon-side is the call's wiring: the
    rows run the step's own `run:` block, extracted from the workflow,
    with `stele`, `git` and `date` stubbed — stele records its argv and
    prints a list, and GNU `date -d` is not the Mac's.
    """

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.make_env = env
        self.tmp = tmp_path

    def run(
        self, *, binaries: bool, plans: int, variants: str, refuse: bool = False
    ) -> tuple[subprocess.CompletedProcess[str], list[str], Path]:
        """Run the inventory step over planted binaries, plans and variants.

        Returns:
            The finished step, the stub stele's argv and the planted root.

        """
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        stubs = root / ".stubs"
        stubs.mkdir()
        calls = root / ".stele-argv"
        (stubs / "stele").write_text(
            "#!/usr/bin/env bash\n"
            f"printf '%s\\n' \"$@\" > {calls}\n"
            + ("echo refused >&2; exit 1\n" if refuse else "echo '[\"\"]'\n"),
            encoding="utf-8",
        )
        (stubs / "git").write_text(
            "#!/usr/bin/env bash\n[[ $1 == log ]] && echo 1700000000\nexit 0\n",
            encoding="utf-8",
        )
        (stubs / "date").write_text(
            "#!/usr/bin/env bash\necho 2023-11-14T22:13:20Z\n", encoding="utf-8"
        )
        for stub in stubs.iterdir():
            stub.chmod(0o755)
        (root / ".org-canon").mkdir()
        (root / ".org-canon" / "CITATION.cff").write_text("version: 1.69.1\n")
        for n in range(plans):
            leg = root / "plans" / f"sbom-plan-{n}"
            leg.mkdir(parents=True)
            (leg / "plan.json").write_text("[]\n", encoding="utf-8")
        bins = root / ".bins"
        bins.mkdir()
        script = root / ".step.sh"
        script.write_text(_block(), encoding="utf-8")
        home = root / ".home"
        home.mkdir()
        extra = {"BINARIES_DIR": str(bins)} if binaries else {}
        env = hermetic_env(
            home,
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            CLASSES="go-binary",
            EVIDENCE_CLASSES="go-binary",
            VERSION="1.0.0",
            SBOM_BASENAME="",
            VARIANTS=variants,
            GITHUB_REPOSITORY="monumental-archive/tool",
            GITHUB_ENV=str(root / ".env"),
            GITHUB_OUTPUT=str(root / ".output"),
            **extra,
            env=self.make_env,
        )
        result = subprocess.run(
            [BASH, str(script)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        argv = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        return result, argv, root


@fixture
def inventory_step_wiring(tmp_path: Path, env: support.Env) -> InventoryStepWiring:
    """Give each row its own InventoryStepWiring.

    Returns:
        The row's InventoryStepWiring.

    """
    return InventoryStepWiring(tmp_path, env=env)


def _block() -> str:
    workflow = CANON / ".github/workflows/publish.yml"
    lines = workflow.read_text(encoding="utf-8").splitlines()
    name = f"- name: {STEP}"
    start = next(i for i, line in enumerate(lines) if line.strip() == name)
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    body = []
    indent = None
    for line in lines[run + 1 :]:
        if not line.strip():
            body.append("")
            continue
        width = len(line) - len(line.lstrip())
        if indent is None:
            indent = width
        if width < indent:
            break
        body.append(line[indent:])
    return "\n".join(body) + "\n"


def test_a_binaries_release_hands_stele_the_binaries(
    inventory_step_wiring: InventoryStepWiring,
) -> None:
    """The binaries directory goes in; the list comes out unchanged."""
    result, argv, root = inventory_step_wiring.run(binaries=True, plans=0, variants="")
    assert result.returncode == 0, result.stdout + result.stderr
    want: list[str] = ["derive", "inventories"]
    assert want == argv[:2]
    assert str(root / ".bins") == argv[argv.index("--binaries-dir") + 1]
    assert "--variants" not in argv
    assert argv[argv.index("--machinery-version") + 1] == "1.69.1"
    assert argv[argv.index("--created") + 1] == "2023-11-14T22:13:20Z"
    output = (root / ".output").read_text(encoding="utf-8")
    assert output == 'list=[""]\n'
    assert "SBOM_CREATED=2023-11-14T22:13:20Z" in (root / ".env").read_text()


def test_plans_follow_every_flag(inventory_step_wiring: InventoryStepWiring) -> None:
    """Go's flag parser stops at the first operand: plans go last."""
    result, argv, _ = inventory_step_wiring.run(
        binaries=False, plans=2, variants="16,17"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    want: list[str] = ["plans/sbom-plan-0/plan.json", "plans/sbom-plan-1/plan.json"]
    assert want == argv[-2:]
    assert argv[argv.index("--variants") + 1] == "16,17"
    assert "--binaries-dir" not in argv
    assert all(a.startswith("plans/") for a in argv[-2:])
    flags = [a for a in argv[:-2] if a.startswith("--")]
    assert flags, argv


def test_no_plans_hands_stele_no_operand(
    inventory_step_wiring: InventoryStepWiring,
) -> None:
    """An unmatched glob is no plan, never a literal path."""
    result, argv, _ = inventory_step_wiring.run(binaries=False, plans=0, variants="")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not any("sbom-plan-" in a for a in argv), argv
    assert argv[argv.index("--tree") + 1] == "."
    assert argv[argv.index("--out-dir") + 1] == "dist"


def test_a_stele_refusal_fails_the_step(
    inventory_step_wiring: InventoryStepWiring,
) -> None:
    """Nothing is written for a refused derivation."""
    result, _, root = inventory_step_wiring.run(
        binaries=True, plans=0, variants="", refuse=True
    )
    assert result.returncode != 0
    assert "refused" in result.stderr
    output = root / ".output"
    assert not (output.exists() and output.read_text()), "a list was written"
