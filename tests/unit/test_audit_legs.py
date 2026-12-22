"""belt/audit_legs.py in process, on the trees the scheduled runs meet (#1891).

The helper's rows are trees a row plants and tracks: an empty tree, a
Rust-only tree shaped like edtf, and a Go tree. The fuzz job's runner
list (#1899) has rows of its own: every target a planted tree
declares, each with the leg name the search reports it by. A table, a
fuzz manifest or a `_test.go` the helper cannot read is the one refusal
(#2706), written as an error annotation by `launcher.ended`.

The table held to the workflows and task bodies, and the helper on the
canon's own tree, are tests/repo/test_audit_legs.py's.
"""

import functools
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest

from belt import audit_legs, coverage_floor, decoded, findings, launcher
from belt.tracked import tracked as git_tracked
from tests.support import shared as support
from tests.support.audit_legs import applies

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
        "README.md": "# x\n",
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


# The twelve jobs edtf ran for a language it does not have: eight
# property shards are one job id here.
NOT_EDTF = (
    "python-properties-seed",
    "python-properties",
    "typescript-properties",
    "coverage-go-branches",
    "go-vulns",
)


# The helper's outputs for the trees the scheduled runs meet.
def test_an_empty_tree_runs_the_unconditional_jobs_only(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing tracked: every conditional job is skipped."""
    root = git_tree({}, env=env)
    got: dict[str, bool] = {}
    for workflow in audit_legs.load_table():
        assert audit_legs.main(["--root", str(root), workflow]) == 0
        got.update(applies(capfd.readouterr().out))
    for rows in audit_legs.load_table().values():
        for job, row in rows.items():
            assert (row.when is None) == got[job]


def test_a_rust_only_tree_shaped_like_edtf(
    edtf: dict[str, str], env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """The jobs edtf ran for languages it lacks come out false."""
    root = git_tree(edtf, env=env)
    got: dict[str, bool] = {}
    for workflow in audit_legs.load_table():
        assert audit_legs.main(["--root", str(root), workflow]) == 0
        got.update(applies(capfd.readouterr().out))
    for job in NOT_EDTF:
        assert not got[job]
    for job in (
        "deny",
        "fuzz",
        "semver",
        "coverage-branches",
        "actions",
        "action-pins",
        "lock-arch",
        "bestpractices",
    ):
        assert got[job]


@pytest.mark.parametrize(
    ("job", "want"),
    [
        ("go-vulns", True),
        ("coverage-go-branches", True),
        ("fuzz", True),
        ("deny", False),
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
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """go.mod brings the Go jobs and fuzz, and nothing Rust."""
    root = git_tree(go, env=env)
    got: dict[str, bool] = {}
    for workflow in audit_legs.load_table():
        assert audit_legs.main(["--root", str(root), workflow]) == 0
        got.update(applies(capfd.readouterr().out))
    assert want == got[job]


def test_a_floor_leg_must_be_recorded(go: dict[str, str], env: support.Env) -> None:
    """A floor job applies only where .coverage-floor records its leg."""
    for files, want in (
        (
            {**go, ".coverage-floor": floor_file()},
            "skipped: no go-branches line in .coverage-floor",
        ),
        (
            {k: v for k, v in go.items() if k != ".coverage-floor"},
            "skipped: no .coverage-floor is tracked",
        ),
        ({**go, ".coverage-floor": "not a floor\n"}, "applies: go.mod is tracked"),
        (go, "applies: go.mod is tracked"),
    ):
        root = git_tree(files, env=env)
        rows = audit_legs.load_table()["repo-deep-tests"]
        reasons = audit_legs.applies(rows, root, git_tracked(root=root))
        assert want == reasons["coverage-go-branches"]


def test_a_floor_not_utf8_applies_the_job(go: dict[str, str], env: support.Env) -> None:
    """A floor that is not UTF-8 will not parse: the job applies, its task names it."""
    root = git_tree(go, env=env)
    (root / ".coverage-floor").write_bytes(b"go-branches \xff\n")
    rows = audit_legs.load_table()["repo-deep-tests"]
    reasons = audit_legs.applies(rows, root, git_tracked(root=root))
    assert reasons["coverage-go-branches"] == "applies: go.mod is tracked"


def test_a_go_test_not_utf8_is_refused_by_name(
    go: dict[str, str], env: support.Env
) -> None:
    """A `_test.go` that is not UTF-8 is refused naming the file, as the manifest is."""
    root = git_tree(go, env=env)
    (root / "internal" / "policy" / "x_test.go").write_bytes(b"package policy\n\xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        audit_legs.fuzz_targets(root, git_tracked(root=root))
    got = refused.value
    assert (str(got), got.subject, got.status, got.annotate) == (
        "not UTF-8: byte 15 cannot be decoded",
        "internal/policy/x_test.go",
        1,
        True,
    )


def test_a_table_that_is_not_toml_is_refused_naming_it(tmp_path: Path) -> None:
    """The table's refusal: the loader's words, the file its subject."""
    table = tmp_path / "audit-legs.toml"
    table.write_text("w = 1\n")
    with pytest.raises(findings.RefusedError) as refused:
        audit_legs.load_table(table)
    got = refused.value
    assert (str(got), got.subject, got.status, got.annotate) == (
        "w is not an object",
        str(table),
        1,
        True,
    )


PROPTEST_LOCK = 'version = 4\n\n[[package]]\nname = "proptest"\nversion = "1.12.0"\n'
RAND_LOCK = 'version = 4\n\n[[package]]\nname = "rand"\nversion = "0.9.0"\n'


# The rust-properties job runs where a lock holds proptest (#1930).
@pytest.mark.parametrize("name", ["Cargo.lock", "crates/a/Cargo.lock"])
def test_a_lock_holding_proptest_runs_the_job(
    name: str, env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """At the root, or a workspace member's own lock."""
    status = audit_legs.main([
        "--root",
        str(git_tree({name: PROPTEST_LOCK}, env=env)),
        "repo-deep-tests",
    ])
    assert status == 0
    got = applies(capfd.readouterr().out)
    assert got["rust-properties"]


@pytest.mark.parametrize(
    "files",
    [
        {"Cargo.lock": RAND_LOCK},
        {"Cargo.lock": RAND_LOCK, "vendor/x/Cargo.lock": PROPTEST_LOCK},
        {},
    ],
)
def test_a_lock_without_proptest_skips_the_job(
    files: dict[str, str], env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """A Cargo.lock alone is not a property, nor a vendored proptest."""
    status = audit_legs.main([
        "--root",
        str(git_tree(files, env=env)),
        "repo-deep-tests",
    ])
    assert status == 0
    got = applies(capfd.readouterr().out)
    assert not got["rust-properties"]


def test_the_skip_names_what_was_read(env: support.Env) -> None:
    """The reason says the lock was read and held no proptest."""
    root = git_tree({"Cargo.lock": RAND_LOCK}, env=env)
    tracked = git_tracked(root=root)
    rows = audit_legs.load_table()["repo-deep-tests"]
    reasons = audit_legs.refine(
        "repo-deep-tests", audit_legs.applies(rows, root, tracked), root, tracked
    )
    assert reasons["rust-properties"] == "skipped: no tracked Cargo.lock locks proptest"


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
def test_two_bins_and_one_go_target_emit_three_entries(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two [[bin]]s and FuzzLoad in internal/policy: three entries, fuzz on.

    Against the helper before #1899 there is no `fuzz-targets`
    output, so this row fails there.
    """
    status = audit_legs.main([
        "--root",
        str(
            git_tree(
                {
                    "fuzz/Cargo.toml": fuzz_manifest("parse", "roundtrip"),
                    "go.mod": "module example.com/x\n",
                    "internal/policy/x_test.go": GO_FUZZ_TEST,
                },
                env=env,
            )
        ),
        "repo-deep-tests",
    ])
    assert status == 0
    got = written(capfd.readouterr().out)
    entries = decoded.as_array(decoded.load_json(got["fuzz-targets"].encode()), "list")
    got_entries: list[dict[str, object]] = [
        decoded.as_object(e, "entry") for e in entries
    ]
    assert got_entries == [
        {"kind": "rust", "target": "parse", "leg": "fuzz-parse"},
        {"kind": "rust", "target": "roundtrip", "leg": "fuzz-roundtrip"},
        {
            "kind": "go",
            "target": "FuzzLoad",
            "leg": "fuzz-internal-policy-load",
            "package": "internal/policy",
            "module": ".",
        },
    ]
    assert got["fuzz"] == "true"


def test_a_tree_with_neither_emits_an_empty_list(
    go: dict[str, str], env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """No fuzz crate and no Go fuzz target: `[]`, and fuzz is off."""
    trees: list[dict[str, str]] = [
        {},
        {**go, "internal/policy/x_test.go": "package policy\n"},
    ]
    for files in trees:
        status = audit_legs.main([
            "--root",
            str(git_tree(files, env=env)),
            "repo-deep-tests",
        ])
        assert status == 0
        got = written(capfd.readouterr().out)
        assert got["fuzz-targets"] == "[]"
        assert got["fuzz"] == "false"


def test_a_fuzz_crate_with_no_bin_is_skipped_by_name(env: support.Env) -> None:
    """fuzz/ applies by the table, but no [[bin]] means no runner."""
    root = git_tree({"fuzz/Cargo.toml": fuzz_manifest()}, env=env)
    rows = audit_legs.load_table()["repo-deep-tests"]
    tracked = git_tracked(root=root)
    reasons, lists = audit_legs.matrices(
        "repo-deep-tests", audit_legs.applies(rows, root, tracked), root, tracked
    )
    assert reasons["fuzz"] == "skipped: no fuzz target is declared"
    names: list[str] = list(lists)
    assert names == ["fuzz-targets"]
    assert len(lists["fuzz-targets"]) == 0


@pytest.mark.usefixtures("_step")
def test_an_unreadable_fuzz_manifest_is_red_naming_it(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """A fuzz/Cargo.toml that will not parse fails the applies job by name."""
    for text, message in (
        ("[[bin]\n", "fuzz/Cargo.toml: "),
        ("[[bin]]\npath = 'x.rs'\n", "fuzz/Cargo.toml: [[bin]] 1.name is not"),
    ):
        root = git_tree({"fuzz/Cargo.toml": text}, env=env)
        status = launcher.ended(
            functools.partial(audit_legs.main, ["--root", str(root), "repo-deep-tests"])
        )
        err = capfd.readouterr().err
        assert status == 1
        assert err.startswith(f"::error::{STEP}: {message}"), err


def test_the_list_names_every_target_and_its_leg(env: support.Env) -> None:
    """Every Rust and Go target of one tree, each with its leg name."""
    root = git_tree(PLANTED_TARGETS, env=env)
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
        for t in audit_legs.fuzz_targets(root, git_tracked(root=root))
    ]
    assert listed == [
        ("fuzz-parse", "rust", "-", "parse", "-"),
        ("fuzz-roundtrip", "rust", "-", "roundtrip", "-"),
        ("fuzz-internal-policy-load", "go", "internal/policy", "FuzzLoad", "."),
        ("fuzz-internal-policy-save", "go", "internal/policy", "FuzzSave", "."),
        ("fuzz-tools-gen-gen", "go", "tools/gen", "FuzzGen", "tools"),
        ("fuzz-", "go", ".", "Fuzz", "."),
    ]


def test_two_packages_sharing_a_fuzz_name_get_two_legs(env: support.Env) -> None:
    """a/FuzzLoad and b/FuzzLoad: two entries, two legs, two artifacts."""
    root = git_tree(
        {
            "go.mod": "module example.com/x\n",
            "a/a_test.go": GO_FUZZ_TEST,
            "b/b_test.go": GO_FUZZ_TEST,
        },
        env=env,
    )
    entries = audit_legs.fuzz_targets(root, git_tracked(root=root))
    legs: list[str] = [t["leg"] for t in entries]
    targets: list[str] = [t["target"] for t in entries]
    assert legs == ["fuzz-a-load", "fuzz-b-load"]
    assert targets == ["FuzzLoad", "FuzzLoad"]


class Refusals:
    """A table of the wrong shape, or a workflow it lacks, is refused by name."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def table(self, text: str) -> Path:
        """Write a table here.

        Returns:
            Its path.

        """
        table = Path(tempfile.mkdtemp(dir=self.tmp)) / "audit-legs.toml"
        table.write_text(text)
        return table


@pytest.fixture
def refusals(tmp_path: Path) -> Refusals:
    """Give each row its own Refusals.

    Returns:
        The row's Refusals.

    """
    return Refusals(tmp_path)


@pytest.mark.usefixtures("_step")
def test_wrong_shapes_in_the_table(
    refusals: Refusals, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each shape the decoder refuses, with the field it names."""
    rows = [
        ("[w\n", "Expected ']'"),
        ("w = 1\n", "w is not an object"),
        ("[w]\nx = 1\n", "w.x is not an object"),
        ('[w.x]\nwhen = "a"\n', "w.x.when is not a list of strings"),
        ("[w.x]\nwhen = [1]\n", "w.x.when is not a list of strings"),
        ('[w.x]\nfloor = "python"\n', "w.x.floor is not a leg read off the gate"),
        ('[w.x]\nfor = ["a"]\n', "w.x carries for: a row has `when` and `floor`"),
    ]
    for text, message in rows:
        table = refusals.table(text)
        status = launcher.ended(
            functools.partial(
                audit_legs.main,
                ["--root", str(refusals.tmp), "--table", str(table), "w"],
            )
        )
        err = capfd.readouterr().err
        assert status == 1
        assert err.startswith(f"::error::{STEP}: {table}: "), err
        assert message in err


@pytest.mark.usefixtures("_step")
def test_an_unknown_workflow(
    refusals: Refusals, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow the table has no section for is refused, not run."""
    table = refusals.table("[w.x]\n")
    status = launcher.ended(
        lambda: audit_legs.main([
            "--root",
            str(refusals.tmp),
            "--table",
            str(table),
            "v",
        ])
    )
    err = capfd.readouterr().err
    assert status == 1
    assert f"::error::{STEP}: {table} has no table for v\n" == err


@pytest.mark.usefixtures("refusals")
def test_a_well_formed_table_decodes() -> None:
    """Absent fields take their defaults."""
    with tempfile.TemporaryDirectory() as d:
        table = Path(d) / "t.toml"
        table.write_text('[w.a]\nwhen = ["x"]\nfloor = "go-branches"\n[w.b]\n')
        got = audit_legs.load_table(table)
    assert {
        "w": {
            "a": audit_legs.Row(when=("x",), floor="go-branches"),
            "b": audit_legs.Row(),
        }
    } == got


# Each decoder message whole, and the helpers' edges (#1872).
def test_every_unknown_field_is_named_in_order() -> None:
    """Two fields a row does not have: both named, sorted, comma-joined."""
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_legs.row_of("w.x", {"for": 1, "by": 1})
    want = "w.x carries by, for: a row has `when` and `floor`"
    assert str(refused.value) == want


def test_a_floor_off_the_gate_names_both_legs() -> None:
    """The refusal of an unknown floor lists the legs read off the gate."""
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_legs.row_of("w.x", {"floor": "python"})
    want = (
        "w.x.floor is not a leg read off the gate in .coverage-floor"
        " (rust-branches or go-branches)"
    )
    assert str(refused.value) == want


@pytest.mark.parametrize(
    ("pattern", "path", "hit"),
    [
        ("vendor/libX/", "vendor/libX/a.c", True),
        ("vendor/libX", "vendor/libXY/a.c", False),
        ("*.Dockerfile", "docker/x.Dockerfile", True),
    ],
)
def test_a_pathspec_matches_as_git_reads_it(
    pattern: str, path: str, *, hit: bool
) -> None:
    """A literal names itself and what is under it; a glob's `*` crosses `/`."""
    assert audit_legs.matches(pattern, path) is hit


def test_a_row_whose_paths_are_untracked_says_so(tmp_path: Path) -> None:
    """A `when` no tracked file matches: the job is skipped, and why."""
    rows = {"j": audit_legs.Row(when=("x",))}
    got = audit_legs.applies(rows, tmp_path, ["y"])
    assert got == {"j": "skipped: nothing it reads is tracked"}


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        pytest.param(b"bin = 1\n", "[[bin]] is not a list", id="bin not a list"),
        pytest.param(b"bin = [1]\n", "[[bin]] 1 is not an object", id="a bare bin"),
    ],
)
def test_a_bin_of_the_wrong_shape_is_named(manifest: bytes, message: str) -> None:
    """The fuzz manifest's decoder names the field it refuses."""
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_legs.bin_names(manifest)
    assert str(refused.value) == message


def test_a_test_no_module_owns_does_not_end_the_search(env: support.Env) -> None:
    """An unowned `_test.go` before an owned one: the owned target is listed."""
    root = git_tree(
        {
            "a/x_test.go": "package a\n\nfunc FuzzA(f *testing.F) {}\n",
            "b/go.mod": "module example.com/b\n",
            "b/y_test.go": "package b\n\nfunc FuzzB(f *testing.F) {}\n",
        },
        env=env,
    )
    targets: list[str] = [
        t["target"] for t in audit_legs.fuzz_targets(root, git_tracked(root=root))
    ]
    assert targets == ["FuzzB"]


@pytest.mark.parametrize(
    ("path", "want"),
    [
        pytest.param("vendor/x_test.go", True, id="the root's vendor"),
        pytest.param("a/vendor/b/x_test.go", True, id="a nested vendor"),
        pytest.param("vendor", False, id="a file named vendor"),
        pytest.param("a/vendor", False, id="a file named vendor in a dir"),
    ],
)
def test_vendored_reads_the_directories_only(path: str, *, want: bool) -> None:
    """`vendor` as any directory of the path, never its file name."""
    assert audit_legs.vendored(path) is want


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


def nothing(_root: Path, _tracked: list[str]) -> list[audit_legs.Target]:
    """List no entries, as a matrix with nothing to run does.

    Returns:
        An empty list.

    """
    return []


def test_a_matrix_job_the_workflow_lacks_skips_only_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A matrix whose job has no reason is passed over; the next is read."""
    monkeypatch.setitem(
        audit_legs.MATRICES,
        "w",
        {
            "gone": ("gone-list", nothing, "never read"),
            "here": ("here-list", nothing, "nothing to run"),
        },
    )
    reasons, lists = audit_legs.matrices(
        "w", {"here": "applies: every repository"}, tmp_path, []
    )
    assert reasons == {"here": "skipped: nothing to run"}
    assert lists == {"here-list": []}


def test_a_refined_job_the_workflow_lacks_is_left_out(tmp_path: Path) -> None:
    """A refining job with no reason is neither refined nor added."""
    got = audit_legs.refine("repo-deep-tests", {}, tmp_path, [])
    assert got == {}


def test_a_bad_call_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """The usage error names `belt audit-legs`."""
    with pytest.raises(SystemExit) as ended:
        audit_legs.main(["--x"])
    _out, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert err.startswith("usage: belt audit-legs "), err


def test_the_root_defaults_to_the_working_directory(
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no --root, the tree read is the one the command stands in."""
    root = git_tree({"fuzz/Cargo.toml": fuzz_manifest("parse")}, env=env)
    assert audit_legs.main(["--root", str(root), "repo-deep-tests"]) == 0
    named = capfd.readouterr()
    monkeypatch.chdir(root)
    assert audit_legs.main(["repo-deep-tests"]) == 0
    assert capfd.readouterr() == named


def test_each_reason_and_the_list_are_printed_whole(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """A reason per job on stderr; the list on stdout, compact JSON."""
    root = git_tree({"fuzz/Cargo.toml": fuzz_manifest("parse")}, env=env)
    assert audit_legs.main(["--root", str(root), "repo-deep-tests"]) == 0
    out, err = capfd.readouterr()
    jobs = [line.partition("=")[0] for line in out.splitlines()[:-1]]
    reasons = [line.removeprefix("audit-legs: ") for line in err.splitlines()]
    assert [r.partition(": ")[0] for r in reasons] == jobs
    assert "fuzz: applies: fuzz/Cargo.toml is tracked" in reasons
    listed = '[{"kind":"rust","target":"parse","leg":"fuzz-parse"}]'
    assert out.splitlines()[-1] == f"fuzz-targets={listed}"
