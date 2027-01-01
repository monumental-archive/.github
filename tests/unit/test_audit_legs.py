"""belt/audit_legs.py in process, on the trees the scheduled runs meet (#1891).

The helper's rows are trees a row plants, tracks and runs in: an empty
tree, a Rust-only tree shaped like edtf, and a Go tree. What each
command's first step reads is its own unit file's; here a row holds the
job to that step's answer, its words and its refusal (#2885). The fuzz
job's runner list (#1899) has rows of its own: every target a planted
tree declares, each with the leg name the search reports it by, on each
Linux platform the tree names, as the repository's own audits are planned
(#3910). A fuzz
manifest or a `_test.go` the helper cannot read is the one refusal
(#2706), written as an error annotation by `launcher.ended`.

The helper on the canon's own tree is tests/repo/test_audit_legs.py's.
"""

import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    audit_legs,
    coverage_floor,
    decoded,
    findings,
    gate_table,
    launcher,
    own_audits,
)
from tests.support import shared as support

if TYPE_CHECKING:
    from tests.support.workflow_command import Runner

# Every command here writes to the files its runner names.
pytestmark = pytest.mark.usefixtures("runner")

# A workflow step runs the helper outside mise, so its findings carry the
# command's own name, which the launcher makes argv[0]
# (findings.task_name, #1934).
STEP = "audit-legs"


@pytest.fixture
def _step(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run as a workflow step does: no task name, no findings file."""
    monkeypatch.setenv("MISE_TASK_NAME", "")
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setattr(sys, "argv", [STEP])


def git_tree(files: dict[str, str], *, env: support.Env) -> Path:
    """Plant a git tree with the files tracked.

    Returns:
        The tree's root, removed at process exit by tempfile.

    """
    root = Path(tempfile.mkdtemp(prefix="audit-legs-"))
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    environ = env()
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, env=environ)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=environ)
    return root


def floor_file(*legs: str) -> str:
    """Write a .coverage-floor holding the given legs read off the gate.

    Returns:
        The file, as the derivation writes it.

    """
    measured = {"python": Decimal(95)} | dict.fromkeys(legs, Decimal(80))
    return coverage_floor.render(
        {leg: coverage_floor.fresh(m) for leg, m in measured.items()}, "v1.0.0"
    )


def written(out: str) -> dict[str, str]:
    """Read what the helper wrote, as $GITHUB_OUTPUT would read it.

    Returns:
        Each output to its value.

    """
    return dict(line.split("=", 1) for line in out.splitlines())


def matrix(outputs: dict[str, str], output: str) -> list[dict[str, object]]:
    """Read one output as the workflow's `fromJSON` reads it.

    Returns:
        The matrix's rows.

    """
    rows = decoded.as_array(decoded.load_json(outputs[output].encode()), output)
    return [decoded.as_object(row, output) for row in rows]


# Plants a tree's files, tracks them, and stands in it.
Planted = Callable[[dict[str, str]], Path]


@pytest.fixture
def planted(env: support.Env, monkeypatch: pytest.MonkeyPatch) -> Planted:
    """Give a row the planter of the tree it runs in.

    Returns:
        The planter: it returns the tree's root, the working directory.

    """

    def plant(files: dict[str, str]) -> Path:
        root = git_tree(files, env=env)
        monkeypatch.chdir(root)
        return root

    return plant


@dataclass(frozen=True)
class Answers:
    """What the helper said of one workflow: its outputs, and why."""

    outputs: dict[str, str]
    reasons: dict[str, str]


# Runs the helper for a workflow, in a tree of the files.
Asked = Callable[[dict[str, str], str], Answers]


@pytest.fixture
def asked(planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner) -> Asked:
    """Give a row the helper, run in a tree of the row's files.

    Returns:
        The runner.

    """

    def ask(files: dict[str, str], workflow: str) -> Answers:
        planted(files)
        capfd.readouterr()
        assert audit_legs.main([workflow]) == 0
        out, err = runner.outputs(), capfd.readouterr().err
        said = (line.removeprefix("audit-legs: ") for line in err.splitlines())
        return Answers(written(out), dict(line.split(": ", 1) for line in said))

    return ask


def fuzz_manifest(*targets: str) -> str:
    """Write a fuzz crate's manifest with one `[[bin]]` per target.

    Returns:
        The manifest.

    """
    bins = "".join(
        f'\n[[bin]]\nname = "{t}"\npath = "fuzz_targets/{t}.rs"\n' for t in targets
    )
    return f'[package]\nname = "x-fuzz"\n\n[workspace]\n{bins}'


GO_FUZZ_TEST = """\
package policy

import "testing"

func FuzzLoad(f *testing.F) {
\tf.Fuzz(func(t *testing.T, b []byte) {})
}
"""


@pytest.fixture
def edtf() -> dict[str, str]:
    """Plant edtf's shape (run 44825163551).

    A Rust workspace with a pgrx crate, its fuzz crate, locks, workflows
    and records, and no Python, TypeScript or Go.

    Returns:
        Its files, each path to its text.

    """
    return {
        "Cargo.toml": "[workspace]\n",
        "Cargo.lock": "",
        "crates/edtf/Cargo.toml": "[package]\n",
        "crates/edtf-pg/Cargo.toml": "[package]\n",
        "fuzz/Cargo.toml": fuzz_manifest("parse", "roundtrip"),
        "fuzz/Cargo.lock": "",
        "deny.toml": "",
        "mise.toml": "",
        "mise.lock": "",
        ".github/workflows/ci.yml": "on: push\n",
        "README.md": "![b](https://www.bestpractices.dev/projects/1/badge)\n",
        ".bestpractices.json": "{}\n",
        ".coverage-floor": floor_file("rust-branches"),
    }


@pytest.fixture
def go() -> dict[str, str]:
    """Plant a Go tree with one fuzz target.

    Returns:
        Its files, each path to its text.

    """
    return {
        "go.mod": "module x\n",
        "cmd/x/main.go": "package main\n",
        "internal/policy/x_test.go": GO_FUZZ_TEST,
        ".github/workflows/ci.yml": "on: push\n",
        ".coverage-floor": floor_file("go-branches"),
    }


# The helper's outputs for the trees the scheduled runs meet.
def test_an_empty_tree_runs_no_job(asked: Asked) -> None:
    """Nothing tracked: every job is skipped, in its command's words."""
    none = "skipped: no"
    want = {
        "repo-dependencies": {
            "deny": f"{none} Cargo.lock tracked",
            "std-replacements": f"{none} Cargo.lock tracked",
            "go-vulns": f"{none} go.mod tracked",
            "actions": f"{none} workflows, actions or templates",
            "lock-arch": f"{none} mise.lock tracked",
            "lock-idempotent": f"{none} mise.lock tracked",
        },
        "repo-deep-tests": {
            "coverage-branches": f"{none} Cargo.toml",
            "coverage-go-branches": f"{none} go.mod",
            "python-properties": f"{none} prop_*.py tracked",
            "typescript-properties": f"{none} fast-check in a tracked lockfile",
            "rust-properties": f"{none} tracked Cargo.lock locks proptest",
            "speed": f"{none} speed.toml tracked",
            "fuzz-build": f"{none} Rust fuzz target is declared",
            "fuzz": f"{none} fuzz target is declared",
        },
        "repo-mutants": {
            "rust": f"{none} .cargo/mutants.toml tracked",
            "go": f"{none} .gomuignore tracked",
            "python": f"{none} mutmut configuration tracked (setup.cfg [mutmut])",
            "typescript": f"{none} stryker.config.json tracked",
        },
        "repo-public-api": {"semver": f"{none} Cargo.toml tracked"},
        "repo-records": {
            "links": f"{none} markdown tracked",
            "bestpractices": f"{none} tracked .bestpractices.json",
        },
    }
    assert {w: asked({}, w).reasons for w in audit_legs.ASKS} == want


def test_a_lockfile_with_no_property_file_skips_the_job(asked: Asked) -> None:
    """fast-check locked and nothing to run: no runner is started (#2885)."""
    lock = "packages:\n\n  fast-check@4.9.0:\n    x\n"
    got = asked({"pnpm-lock.yaml": lock}, "repo-deep-tests")
    assert got.outputs["typescript-properties"] == "false"
    assert got.reasons["typescript-properties"] == (
        "skipped: no *.prop.test.{ts,tsx,mts,cts} tracked"
    )


def test_a_mutmut_section_alone_runs_pythons_mutants(asked: Asked) -> None:
    """One language's config tracked: its job runs, and no other's (#2895)."""
    got = asked({"setup.cfg": support.MUTMUT_SETUP}, "repo-mutants")
    assert got.outputs == {
        "rust": "false",
        "go": "false",
        "python": "true",
        "typescript": "false",
    }


def test_a_readme_with_no_shield_skips_the_job(
    asked: Asked, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Answers tracked, no entry named: the command's own words (#2885)."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/example")
    files = {".bestpractices.json": "{}\n", "README.md": "# x\n"}
    got = asked(files, "repo-records")
    assert got.outputs["bestpractices"] == "false"
    assert got.reasons["bestpractices"] == (
        "skipped: o/example: README carries no bestpractices.dev shield"
    )


# The jobs edtf ran for a language it does not have: eight property
# shards are one job id here.
NOT_EDTF = (
    "python-properties",
    "typescript-properties",
    "coverage-go-branches",
    "go-vulns",
)


def test_a_rust_only_tree_shaped_like_edtf(edtf: dict[str, str], asked: Asked) -> None:
    """The jobs edtf ran for languages it lacks come out false."""
    got: dict[str, str] = {}
    for workflow in audit_legs.ASKS:
        got |= asked(edtf, workflow).outputs
    for job in NOT_EDTF:
        assert got[job] == "false"
    for job in (
        "deny",
        "std-replacements",
        "fuzz",
        "semver",
        "coverage-branches",
        "actions",
        "lock-arch",
        "bestpractices",
    ):
        assert got[job] == "true"


@pytest.mark.parametrize(
    ("job", "want"),
    [
        ("go-vulns", True),
        ("coverage-go-branches", True),
        ("fuzz", True),
        ("deny", False),
        ("std-replacements", False),
        ("semver", False),
        ("coverage-branches", False),
        ("python-properties", False),
    ],
)
def test_a_go_tree(
    *,
    job: str,
    want: bool,
    go: dict[str, str],
    asked: Asked,
) -> None:
    """go.mod brings the Go jobs and fuzz, and nothing Rust."""
    got: dict[str, str] = {}
    for workflow in audit_legs.ASKS:
        got |= asked(go, workflow).outputs
    assert got[job] == ("true" if want else "false")


def test_a_floor_leg_must_be_recorded(go: dict[str, str], asked: Asked) -> None:
    """A floor job applies only where .coverage-floor records its leg."""
    skipped = "skipped: no go-branches line in .coverage-floor"
    for files, want in (
        ({**go, ".coverage-floor": floor_file()}, skipped),
        ({k: v for k, v in go.items() if k != ".coverage-floor"}, skipped),
        (go, "applies"),
    ):
        got = asked(files, "repo-deep-tests")
        assert got.reasons["coverage-go-branches"] == want


@pytest.mark.usefixtures("_step")
def test_a_first_step_that_refuses_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A README whose shields name two entries: the refusal, not an answer (#2885)."""
    shields = "".join(
        f"![b](https://www.bestpractices.dev/projects/{n}/badge)\n" for n in (1, 2)
    )
    planted({".bestpractices.json": "{}\n", "README.md": shields})
    status = launcher.ended(lambda: audit_legs.main(["repo-records"]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert status == 1
    assert "bestpractices=" not in out
    assert err.splitlines()[-1].endswith(
        "README shields name more than one entry: 1, 2"
    ), err


@pytest.mark.usefixtures("_step")
def test_a_stray_stryker_config_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A config the TypeScript leg cannot read ends the adoption job (#2895)."""
    planted({"stryker.config.mjs": "export default {};\n"})
    status = launcher.ended(lambda: audit_legs.main(["repo-mutants"]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert status == 1
    assert "typescript=" not in out
    assert err.endswith(
        f"{STEP}: typescript: a StrykerJS config the leg cannot read:"
        " stryker.config.mjs\n"
        "  the leg reads stryker.config.json only; move the config there\n"
    ), err


@pytest.mark.usefixtures("_step")
def test_a_floor_off_its_law_is_red_by_name(
    go: dict[str, str],
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    runner: Runner,
) -> None:
    """The floor's own refusal ends the applies job (#2885)."""
    planted({**go, ".coverage-floor": "not a floor\n"})
    status = launcher.ended(lambda: audit_legs.main(["repo-deep-tests"]))
    out, err = runner.outputs(), capfd.readouterr().err
    assert status == 1
    assert "coverage-go-branches=" not in out
    assert f"{STEP}: .coverage-floor records no `legs:` line" in err, err


def test_a_go_test_not_utf8_is_refused_by_name(
    go: dict[str, str], planted: Planted
) -> None:
    """A `_test.go` that is not UTF-8 is refused naming the file, as the manifest is."""
    root = planted(go)
    (root / "internal" / "policy" / "x_test.go").write_bytes(b"package policy\n\xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        audit_legs.fuzz_targets()
    got = refused.value
    assert (str(got), got.subject, got.status, got.annotate) == (
        "not UTF-8: byte 15 cannot be decoded",
        "internal/policy/x_test.go",
        1,
        True,
    )


@pytest.mark.parametrize(
    ("files", "said"),
    [
        pytest.param(
            {"fuzz/Cargo.toml": fuzz_manifest("a_b", "c", "a-b")},
            "fuzz-a-b: a_b in fuzz/Cargo.toml, and a-b in fuzz/Cargo.toml",
            id="two bins",
        ),
        pytest.param(
            {
                "go.mod": "module x\n",
                "x-y/a_test.go": GO_FUZZ_TEST,
                "x/y/a_test.go": GO_FUZZ_TEST,
            },
            "fuzz-x-y-load: FuzzLoad in x-y, and FuzzLoad in x/y",
            id="two packages",
        ),
    ],
)
def test_two_targets_of_one_leg_are_refused(
    files: dict[str, str], said: str, planted: Planted
) -> None:
    """Two runners would hand on artifacts of one name: both named (#3664)."""
    planted(files)
    with pytest.raises(findings.RefusedError) as refused:
        audit_legs.fuzz_targets()
    got = refused.value
    assert (str(got), got.detail, got.annotate) == (
        f"two fuzz targets share the leg {said}",
        ("a leg names its runner's artifacts, so rename one of the two",),
        True,
    )


def test_a_go_target_is_read_by_go_s_rule_for_a_name(planted: Planted) -> None:
    """Letters of any script; a lower-case one after `Fuzz` is no target (#3664).

    `go test -list` of go 1.27.5 names the three and passes over the others.
    """
    names = ("Fuzzy", "Fuzz\u00c9", "Fuzz\u00e9", "Fuzz\u01c5x", "Fuzz_1")
    tests = "".join(f"func {name}(f *testing.F) {{}}\n" for name in names)
    planted({"go.mod": "module x\n", "x_test.go": f"package x\n\n{tests}"})
    targets: list[str] = [t["target"] for t in audit_legs.fuzz_targets()]
    assert targets == ["Fuzz\u00c9", "Fuzz\u01c5x", "Fuzz_1"]


PROPTEST_LOCK = 'version = 4\n\n[[package]]\nname = "proptest"\nversion = "1.12.0"\n'
RAND_LOCK = 'version = 4\n\n[[package]]\nname = "rand"\nversion = "0.9.0"\n'


# The rust-properties job runs where a lock holds proptest (#1930).
@pytest.mark.parametrize("name", ["Cargo.lock", "crates/a/Cargo.lock"])
def test_a_lock_holding_proptest_runs_the_job(name: str, asked: Asked) -> None:
    """At the root, or a workspace member's own lock."""
    got = asked({name: PROPTEST_LOCK}, "repo-deep-tests")
    assert got.outputs["rust-properties"] == "true"


@pytest.mark.parametrize(
    "files",
    [
        {"Cargo.lock": RAND_LOCK},
        {"Cargo.lock": RAND_LOCK, "vendor/x/Cargo.lock": PROPTEST_LOCK},
        {},
    ],
)
def test_a_lock_without_proptest_skips_the_job(
    files: dict[str, str], asked: Asked
) -> None:
    """A Cargo.lock alone is not a property, nor a vendored proptest."""
    got = asked(files, "repo-deep-tests")
    assert got.outputs["rust-properties"] == "false"
    assert got.reasons["rust-properties"] == (
        "skipped: no tracked Cargo.lock locks proptest"
    )


def test_an_unreadable_lock_runs_the_job(asked: Asked) -> None:
    """Not a refusal here: the job runs, and its task names the file (#2885)."""
    got = asked({"Cargo.lock": "[[package\n"}, "repo-deep-tests")
    assert got.outputs["rust-properties"] == "true"


# Every shape the enumeration meets: two Rust targets, a root-package
# and a nested-package Go target, the bare `Fuzz` name, a helper that
# takes no *testing.F, a nested module's target (#1899), a vendored one
# at the root and one in the nested module, and an untracked one. All
# but the vendored, the helper and the untracked are measured, so run.
PLANTED_TARGETS = {
    "fuzz/Cargo.toml": fuzz_manifest("parse", "roundtrip"),
    "go.mod": "module example.com/x\n",
    "x_test.go": "package x\n\nfunc Fuzz(f *testing.F) {}\n",
    "internal/policy/x_test.go": GO_FUZZ_TEST
    + "\nfunc FuzzHelper(t *testing.T) {}\nfunc FuzzSave(f *testing.F) {}\n",
    "tools/go.mod": "module example.com/x/tools\n",
    "tools/gen/gen_test.go": "package gen\n\nfunc FuzzGen(f *testing.F) {}\n",
    "vendor/y/y_test.go": "package y\n\nfunc FuzzY(f *testing.F) {}\n",
    "tools/vendor/z/z_test.go": "package z\n\nfunc FuzzZ(f *testing.F) {}\n",
}


# One target as the list names it: leg, kind, package, name and module.
Record = tuple[str, str, str, str, str]


# The fuzz job runs one runner per fuzz target (#1899).
def test_two_bins_and_one_go_target_emit_three_entries(asked: Asked) -> None:
    """Two [[bin]]s and FuzzLoad in internal/policy: three entries, fuzz on.

    Against the helper before #1899 there is no `fuzz-targets`
    output, so this row fails there.
    """
    files = {
        "fuzz/Cargo.toml": fuzz_manifest("parse", "roundtrip"),
        "go.mod": "module example.com/x\n",
        "internal/policy/x_test.go": GO_FUZZ_TEST,
    }
    got = asked(files, "repo-deep-tests").outputs
    image = gate_table.images()["linux-x64"]
    assert matrix(got, "fuzz-targets") == [
        {"kind": "rust", "target": "parse", "leg": "fuzz-parse", "image": image},
        {
            "kind": "rust",
            "target": "roundtrip",
            "leg": "fuzz-roundtrip",
            "image": image,
        },
        {
            "kind": "go",
            "target": "FuzzLoad",
            "leg": "fuzz-internal-policy-load",
            "package": "internal/policy",
            "module": ".",
            "image": image,
        },
    ]
    assert got["fuzz"] == "true"


# The platforms a repository's `shards.toml` names, and what each Linux one
# adds to its rows' names (#3910).
NAMED = [
    pytest.param("", {"linux-x64": ""}, id="none"),
    pytest.param('platforms = ["linux-x64"]\n', {"linux-x64": ""}, id="x64 alone"),
    pytest.param(
        'platforms = ["linux-x64", "macos-arm64", "linux-arm64"]\n',
        {"linux-x64": " (linux-x64)", "linux-arm64": " (linux-arm64)"},
        id="both",
    ),
]


@pytest.mark.parametrize(("shards", "where"), NAMED)
def test_each_target_is_searched_on_each_linux_platform(
    shards: str, where: dict[str, str], go: dict[str, str], asked: Asked
) -> None:
    """A leg of each on each, and a build of Rust's on each, on its image."""
    files = {**go, "fuzz/Cargo.toml": fuzz_manifest("parse"), "shards.toml": shards}
    got = asked(files, "repo-deep-tests").outputs
    images = gate_table.images()
    searched: list[tuple[object, ...]] = [
        (row["target"], row["leg"], row["image"]) for row in matrix(got, "fuzz-targets")
    ]
    assert searched == [
        (target, f"{leg}{named}", images[platform])
        for target, leg in (
            ("parse", "fuzz-parse"),
            ("FuzzLoad", "fuzz-internal-policy-load"),
        )
        for platform, named in where.items()
    ]
    assert got["fuzz-build"] == "true"
    assert matrix(got, "fuzz-builds") == [
        {"image": images[platform], "where": named} for platform, named in where.items()
    ]


@pytest.mark.parametrize(("shards", "where"), NAMED)
def test_each_own_audit_runs_on_each_linux_platform(
    shards: str, where: dict[str, str], planted: Planted, runner: Runner
) -> None:
    """A row of each on each, planned as the fuzz search's legs are."""
    tasks = "".join(f'[tasks."audit:{name}"]\nrun = "true"\n' for name in ("b", "a"))
    planted({"mise.toml": tasks, "shards.toml": shards})
    assert own_audits.main([]) == 0
    images = gate_table.images()
    assert matrix(written(runner.outputs()), "tasks") == [
        {"task": task, "name": f"{task}{named}", "image": images[platform]}
        for task in ("audit:a", "audit:b")
        for platform, named in where.items()
    ]


def test_a_tree_of_go_targets_alone_makes_no_rust_build(
    go: dict[str, str], asked: Asked
) -> None:
    """The searches run, and the job that builds for Rust's is skipped (#3530)."""
    got = asked(go, "repo-deep-tests")
    assert (got.outputs["fuzz"], got.outputs["fuzz-build"]) == ("true", "false")
    assert got.outputs["fuzz-builds"] == "[]"
    assert got.reasons["fuzz-build"] == "skipped: no Rust fuzz target is declared"


def test_a_tree_with_no_target_emits_an_empty_list(
    go: dict[str, str], asked: Asked
) -> None:
    """No fuzz crate, one with no [[bin]], no Go target: `[]`, and fuzz is off."""
    trees: list[dict[str, str]] = [
        {},
        {"fuzz/Cargo.toml": fuzz_manifest()},
        {**go, "internal/policy/x_test.go": "package policy\n"},
    ]
    for files in trees:
        got = asked(files, "repo-deep-tests")
        assert got.outputs["fuzz-targets"] == "[]"
        assert got.outputs["fuzz"] == "false"
        assert got.reasons["fuzz"] == "skipped: no fuzz target is declared"


@pytest.mark.usefixtures("_step")
def test_an_unreadable_fuzz_manifest_is_red_naming_it(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A fuzz/Cargo.toml that will not parse fails the applies job by name."""
    for text, message in (
        ("[[bin]\n", "fuzz/Cargo.toml: "),
        ("[[bin]]\npath = 'x.rs'\n", "fuzz/Cargo.toml: [[bin]] 1.name is not"),
    ):
        planted({"fuzz/Cargo.toml": text})
        status = launcher.ended(lambda: audit_legs.main(["repo-deep-tests"]))
        err = capfd.readouterr().err
        assert status == 1
        said = err.splitlines()[-1]
        assert said.startswith(f"::error::{STEP}: {message}"), err


def test_the_list_names_every_target_and_its_leg(planted: Planted) -> None:
    """Every Rust and Go target of one tree, each with its leg name."""
    root = planted(PLANTED_TARGETS)
    (root / "internal" / "policy" / "y_test.go").write_text(
        "package policy\n\nfunc FuzzUntracked(f *testing.F) {}\n"
    )
    listed: list[Record] = [
        (
            t["leg"],
            t["kind"],
            t.get("package", "-"),
            t["target"],
            t.get("module", "-"),
        )
        for t in audit_legs.fuzz_targets()
    ]
    assert listed == [
        ("fuzz-parse", "rust", "-", "parse", "-"),
        ("fuzz-roundtrip", "rust", "-", "roundtrip", "-"),
        ("fuzz-internal-policy-load", "go", "internal/policy", "FuzzLoad", "."),
        ("fuzz-internal-policy-save", "go", "internal/policy", "FuzzSave", "."),
        ("fuzz-tools-gen-gen", "go", "tools/gen", "FuzzGen", "tools"),
        ("fuzz-", "go", ".", "Fuzz", "."),
    ]


def test_two_packages_sharing_a_fuzz_name_get_two_legs(planted: Planted) -> None:
    """a/FuzzLoad and b/FuzzLoad: two entries, two legs, two artifacts."""
    planted({
        "go.mod": "module example.com/x\n",
        "a/a_test.go": GO_FUZZ_TEST,
        "b/b_test.go": GO_FUZZ_TEST,
    })
    entries = audit_legs.fuzz_targets()
    legs: list[str] = [t["leg"] for t in entries]
    targets: list[str] = [t["target"] for t in entries]
    assert legs == ["fuzz-a-load", "fuzz-b-load"]
    assert targets == ["FuzzLoad", "FuzzLoad"]


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        pytest.param({"bin": 1}, "[[bin]] is not a list", id="bin not a list"),
        pytest.param({"bin": [1]}, "[[bin]] 1 is not an object", id="a bare bin"),
    ],
)
def test_a_bin_of_the_wrong_shape_is_named(
    manifest: dict[str, object], message: str
) -> None:
    """The fuzz manifest's decoder names the field it refuses."""
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_legs.bin_names(manifest)
    assert str(refused.value) == message


def test_a_test_no_module_owns_does_not_end_the_search(planted: Planted) -> None:
    """An unowned `_test.go` before an owned one: the owned target is listed."""
    planted({
        "a/x_test.go": "package a\n\nfunc FuzzA(f *testing.F) {}\n",
        "b/go.mod": "module example.com/b\n",
        "b/y_test.go": "package b\n\nfunc FuzzB(f *testing.F) {}\n",
    })
    targets: list[str] = [t["target"] for t in audit_legs.fuzz_targets()]
    assert targets == ["FuzzB"]


@pytest.mark.parametrize(
    ("package", "modules", "want"),
    [
        pytest.param("x", [".", "x"], "x", id="a nested module beats the root"),
        pytest.param("a", ["b"], None, id="no module owns it"),
    ],
)
def test_the_owner_is_the_deepest_module(
    package: str, modules: list[str], want: str | None
) -> None:
    """The deepest module at or above the package, or none."""
    assert audit_legs.owner(package, modules) == want


def test_a_bad_call_names_the_command(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """The usage error names `belt audit-legs`."""
    with pytest.raises(SystemExit) as ended:
        audit_legs.main(["--x"])
    _out, err = runner.outputs(), capfd.readouterr().err
    assert ended.value.code == support.USAGE
    assert err.startswith("usage: belt audit-legs "), err


def test_each_reason_and_the_list_are_printed_whole(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A reason per job on stderr, in order; each list its output, compact JSON."""
    planted({"fuzz/Cargo.toml": fuzz_manifest("parse")})
    assert audit_legs.main(["repo-deep-tests"]) == 0
    out, err = runner.outputs(), capfd.readouterr().err
    outputs = written(out)
    image = gate_table.images()["linux-x64"]
    lists = {
        "fuzz-builds": f'[{{"image":"{image}","where":""}}]',
        "fuzz-targets": (
            f'[{{"kind":"rust","target":"parse","leg":"fuzz-parse","image":"{image}"}}]'
        ),
    }
    assert {name: outputs[name] for name in lists} == lists
    reasons = [line.removeprefix("audit-legs: ") for line in err.splitlines()]
    jobs = [name for name in outputs if name not in lists]
    assert [r.partition(": ")[0] for r in reasons] == jobs
    assert "fuzz: applies" in reasons


def test_a_workflow_with_no_job_to_ask_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """repo-own-audits has no `applies` job: refused, naming the ones that do."""
    with pytest.raises(SystemExit) as ended:
        audit_legs.main(["repo-own-audits"])
    err = capfd.readouterr().err
    assert ended.value.code == support.USAGE
    assert err.endswith(
        "argument workflow: invalid choice: 'repo-own-audits' (choose from"
        " 'repo-deep-tests', 'repo-dependencies', 'repo-mutants',"
        " 'repo-public-api', 'repo-records')\n"
    ), err
