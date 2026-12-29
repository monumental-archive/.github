"""Table tests for the workspace-inheritance check, guard branches first.

Every fixture here is shaped from a MEASURED cargo account, never from
what cargo's documentation implies. A hand-written fixture proves only
that the code agrees with the fixture, and three of the four resolution
shapes below would have been guessed wrong — each one a false RED on a
repository that had done nothing at all.

Measured 2026-08-24 with `cargo metadata --no-deps --format-version 1`
against a purpose-built two-member workspace (one member inheriting every
key, one inheriting none), and against release-lab and edtf:

    declared                     inheriting member    member taking none
    version/edition/license/…    the value verbatim   own value, or None
    authors/keywords/categories  the list verbatim    []  (not None)
    readme = "README.md"         "../../README.md"    None
    readme = true                "../../README.md"    None
    publish = false              []                   []   <- identical
    publish = true               None                 []

The `[]` row is why "every member reports null" is not the test, the
rebased-path row is why value equality alone is not the test, and the
two `publish` rows are why publish gets no verdict at all.

Every row calls the module in this process (#2706): `main` is ended
as the launcher ends it, so a refusal is the finding it carries. The
skip when no Cargo.toml is tracked, and cargo missing, which the task
file decided before, are the command's.

Run through the gate as `mise run test`, which `ci` collects.
"""

import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher
from belt import workspace_inherit as wi
from tests.support import shared as support
from tests.support import standins

if TYPE_CHECKING:
    from collections.abc import Callable


# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:workspace-inherit"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


ROOT = Path("/ws")


def refused(call: Callable[[], object]) -> findings.RefusedError:
    """Make a call that must refuse, and write its refusal as the launcher does.

    Returns:
        The refusal, written once.

    """
    with pytest.raises(findings.RefusedError) as raised:
        call()
    raised.value.write()
    return raised.value


# What a row expects when no key is inert.
NO_FINDINGS: list[wi.Finding] = []

# `readme = true` and `readme = false` as TOML hands them over: a
# declared VALUE the check resolves, never a flag on the call.
DISCOVER = True
NO_README = False


def member(name: str, **fields: object) -> wi.Member:
    """Build one member as the check decodes it from cargo metadata.

    Returns:
        The decoded member of `raw_member`'s package.

    """
    return wi.read_member(raw_member(name, **fields), name)


def raw_member(name: str, **fields: object) -> dict[str, object]:
    """Build one package as cargo metadata reports it.

    Returns:
        A package dict carrying a manifest two directories down, which
        is the layout every workspace in the org uses.

    """
    return {
        "name": name,
        "id": f"path+file:///ws/crates/{name}#0.1.0",
        "manifest_path": f"/ws/crates/{name}/Cargo.toml",
        **fields,
    }


# The one question this check asks, per key and per member.
def test_a_verbatim_value_is_taken() -> None:
    """The ordinary shape: cargo reports the declaration unchanged."""
    taker = member("taker", rust_version="1.82")
    assert wi.inherits("rust-version", "1.82", taker, ROOT) is True


def test_a_member_with_its_own_value_takes_nothing() -> None:
    """A different value is a different declaration, not inheritance."""
    own = member("own", edition="2018")
    assert wi.inherits("edition", "2021", own, ROOT) is False


def test_an_absent_field_takes_nothing() -> None:
    """release-lab's live case: rust_version None on all four."""
    bare = member("bare", rust_version=None)
    assert wi.inherits("rust-version", "1.97", bare, ROOT) is False


def test_a_list_valued_key_reports_empty_not_null() -> None:
    """Measured: a member taking no `keywords` reports `[]`.

    So an inertness test written as "every member reports null"
    would call this key taken and never fire.
    """
    rows = [member("bare", keywords=[]), member("taker", keywords=["k"])]
    assert [wi.inherits("keywords", ["k"], row, ROOT) for row in rows] == [
        False,
        True,
    ]


def test_a_path_key_is_rebased_by_cargo_and_still_counts() -> None:
    """THE row that value equality gets wrong.

    release-lab declares `readme = "README.md"` and all four members
    take it; cargo reports `../../README.md` for each. Comparing the
    two as strings reds a key nobody got wrong.
    """
    taker = member("taker", readme="../../README.md")
    assert wi.inherits("readme", "README.md", taker, ROOT) is True


def test_a_rebased_path_naming_another_file_does_not_count() -> None:
    """The other direction: rebasing is not a free pass."""
    other = member("other", readme="../../OTHER.md")
    assert wi.inherits("readme", "README.md", other, ROOT) is False


def test_a_bool_readme_resolves_to_whatever_cargo_found() -> None:
    """A readme declared true asks cargo to discover the file.

    The declared bool appears nowhere in the account, so the test is
    whether the member reports a readme at all.
    """
    rows = [member("taker", readme="../../README.md"), member("bare", readme=None)]
    assert [wi.inherits("readme", DISCOVER, row, ROOT) for row in rows] == [
        True,
        False,
    ]


def test_a_false_readme_is_undecidable() -> None:
    """A readme declared false and "no readme" are one account.

    A member taking it reports None, and so does a member taking
    nothing — so this returns None rather than a verdict that would
    be right by luck.
    """
    bare = member("bare", readme=None)
    assert wi.inherits("readme", NO_README, bare, ROOT) is None


# The rule: red only where NO member takes the key.
def test_a_key_every_member_takes_is_not_reported() -> None:
    """Every member inheriting, which is edtf's live shape."""
    members = [member("a", rust_version="1.82"), member("b", rust_version="1.82")]
    assert wi.judge({"rust-version": "1.82"}, members, ROOT, []) == NO_FINDINGS


def test_a_key_only_one_member_takes_is_not_reported() -> None:
    """THE branch a stricter rule would get wrong.

    A workspace legitimately declares a key only some members want.
    One taker is a reader, and a key with a reader is not inert.
    """
    members = [member("a", rust_version="1.82"), member("b", rust_version=None)]
    assert wi.judge({"rust-version": "1.82"}, members, ROOT, []) == NO_FINDINGS


def test_a_key_no_member_takes_is_reported_with_every_member() -> None:
    """release-lab's live case: the remedy names who could take it."""
    members = [member("a", rust_version=None), member("b", rust_version=None)]
    findings = wi.judge({"rust-version": "1.97"}, members, ROOT, [])
    assert len(findings) == 1
    assert findings[0].key == "rust-version"
    assert findings[0].takers == ["a", "b"]


def test_publish_is_reported_unjudged_rather_than_guessed() -> None:
    """Measured: an inherited and an own publish are one account.

    A declared false comes back `[]` either way, so a verdict here
    would be right by luck in both directions.
    """
    report: list[str] = []
    members = [member("a", publish=[])]
    assert wi.judge({"publish": False}, members, ROOT, report) == NO_FINDINGS
    assert report == [
        "publish: an inherited and an own `publish` are the same in cargo's account"
    ]


def test_a_key_cargo_does_not_report_is_named_not_skipped() -> None:
    """`exclude` and `include` have no per-package value at all."""
    report: list[str] = []
    members = [member("a")]
    assert wi.judge({"exclude": ["x"]}, members, ROOT, report) == NO_FINDINGS
    assert report == ["exclude: cargo reports no per-package value"]


def test_an_unknown_key_is_named_not_skipped() -> None:
    """A key this task cannot model is stated, never passed quietly."""
    report: list[str] = []
    assert wi.judge({"invented": 1}, [member("a")], ROOT, report) == NO_FINDINGS
    assert report == ["invented: not a key cargo reports per package"]


def test_an_undecidable_key_is_not_red() -> None:
    """No taker plus no verdict is a note, not a finding."""
    report: list[str] = []
    members = [member("a", readme=None)]
    assert wi.judge({"readme": False}, members, ROOT, report) == NO_FINDINGS
    assert report == ["readme: its declared value is not decidable per member"]


def test_a_key_that_names_no_path_is_never_rebased() -> None:
    """Only a path key is compared as a path.

    A description that reads like a path, reported as the rebased
    spelling of it, is another value, not the declaration.
    """
    other = member("other", description="../../README.md")
    assert wi.inherits("description", "README.md", other, ROOT) is False


def test_every_key_is_judged_past_the_ones_before_it() -> None:
    """Unjudged, unknown, undecidable and taken keys each let the next be read."""
    members = [member("a", publish=[], readme=None, rust_version="1.82")]
    table: dict[str, object] = {
        "publish": False,
        "invented": 1,
        "readme": NO_README,
        "rust-version": "1.82",
        "edition": "2021",
    }
    found = wi.judge(table, members, ROOT, [])
    assert found == [wi.Finding("edition", "2021", ["a"])]


def test_the_remedy_names_each_key_and_why() -> None:
    """Every line the red path prints after its headline."""
    findings = [wi.Finding("edition", "2021", ["a", "b"])]
    assert wi.explain(findings, ROOT) == [
        "",
        "edition = '2021' is declared and inherited by no member",
        "      could take it: a, b",
        "      add `edition.workspace = true`",
        "",
        "Declared in /ws/Cargo.toml under [workspace.package].",
        "Inheritance is opt-in per member AND per key, so a key nobody takes",
        "reaches no consumer and no tool — release-lab's `rust-version` left",
        "clippy's incompatible_msrv with nothing to check against (#863).",
        "A key only SOME members want is fine and is not reported here; this",
        "is the one nobody wants.",
    ]


def test_only_the_workspace_members_are_read() -> None:
    """A package cargo lists that is no member is not one; none listed is none."""
    taker = raw_member("taker")
    document: dict[str, object] = {
        "workspace_root": "/ws",
        "workspace_members": [taker["id"]],
        "packages": [raw_member("dependency"), taker],
    }
    root, members = wi.metadata(document)
    assert (root, [m.name for m in members]) == (ROOT, ["taker"])
    assert wi.metadata({"workspace_root": "/ws"}) == (ROOT, [])


# Reading the declaration, which is the one thing read as TEXT.
#
# Only the declared KEYS come from the manifest; whether anyone takes
# them is always cargo's account. Reading the members' text is what
# made this class invisible, and is what the issue rejected.
def test_reads_the_declared_table() -> None:
    """The table arrives as written."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "Cargo.toml").write_text('[workspace.package]\nrust-version = "1.82"\n')
        assert wi.workspace_package(root) == {"rust-version": "1.82"}


def test_a_workspace_without_the_table_reads_empty() -> None:
    """The skip-clean branch's input."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "Cargo.toml").write_text('[workspace]\nmembers = ["crates/*"]\n')
        assert wi.workspace_package(root) == {}


def test_a_manifest_with_no_workspace_reads_empty(tmp_path: Path) -> None:
    """A package manifest declares nothing for members to take."""
    (tmp_path / "Cargo.toml").write_text("[package]\nname = 'a'\n")
    assert wi.workspace_package(tmp_path) == {}


def test_a_package_table_of_the_wrong_shape_is_a_finding(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`[workspace] package = 1` is named, never a crash."""
    (tmp_path / "Cargo.toml").write_text("[workspace]\npackage = 1\n")
    said = refused(lambda: wi.workspace_package(tmp_path))
    assert (said.subject, said.status) == (f"{tmp_path}/Cargo.toml", 1)
    assert capfd.readouterr().err == (
        f"{TASK}: {tmp_path}/Cargo.toml: unreadable"
        " (workspace.package is not an object)\n"
    )


def test_an_unreadable_manifest_is_a_finding(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A manifest missing where cargo named the root is broken."""
    refused(lambda: wi.workspace_package(tmp_path))
    err = capfd.readouterr().err
    assert f"{TASK}: {tmp_path}/Cargo.toml: unreadable (" in err


# Each wrong-shaped account, and where its refusal says it is wrong.
WRONG_SHAPES: tuple[tuple[object, str], ...] = (
    ([], "the document is not an object"),
    ({"workspace_root": 1}, "workspace_root is not a string"),
    (
        {"workspace_root": "/ws", "workspace_members": [1]},
        "workspace_members is not a list of strings",
    ),
    ({"workspace_root": "/ws", "packages": {}}, "packages is not a list"),
    (
        {"workspace_root": "/ws", "packages": [1]},
        "packages[0] is not an object",
    ),
    (
        {
            "workspace_root": "/ws",
            "workspace_members": ["a"],
            "packages": [{"id": "a", "name": 1}],
        },
        "packages[0].name is not a string",
    ),
    (
        {
            "workspace_root": "/ws",
            "workspace_members": ["a"],
            "packages": [{"id": "a", "name": "a", "manifest_path": 1}],
        },
        "packages[0].manifest_path is not a string",
    ),
)


# The guards, driven end to end over a real metadata document.
def account(
    root: Path, manifest: str, packages: list[dict[str, object]]
) -> dict[str, object]:
    """Lay out a workspace root at `root`, and say cargo's account of it.

    Returns:
        The metadata document, decoded.

    """
    (root / "Cargo.toml").write_text(manifest)
    for package in packages:
        crate = root / "crates" / decoded.as_str(package["name"], "name")
        package["manifest_path"] = str(crate / "Cargo.toml")
    account: dict[str, object] = {
        "workspace_root": str(root),
        "workspace_members": [p["id"] for p in packages],
        "packages": packages,
    }
    return account


def test_no_workspace_package_table_skips_clean(
    flushed: Callable[[], support.Flushed], tmp_path: Path
) -> None:
    """Nothing is declared here, so nothing can be inert."""
    document = account(
        tmp_path, '[workspace]\nmembers = ["crates/*"]\n', [raw_member("a")]
    )
    out = flushed()
    wi.check(document, "Cargo.toml")
    line = f"{TASK}: Cargo.toml: no [workspace.package] table, skipped\n"
    assert (out.at, out.getvalue()) == ([line], line)


def test_an_inherited_key_passes_and_says_what_it_measured(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The green path counts the keys and the members."""
    document = account(
        tmp_path,
        '[workspace.package]\nrust-version = "1.82"\n',
        [raw_member("a", rust_version="1.82")],
    )
    wi.check(document, "Cargo.toml")
    out = capfd.readouterr().out
    assert f"{TASK}: Cargo.toml: 1 [workspace.package] key, every" in out


def test_an_inert_key_fails_with_the_one_line_remedy(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The red path names the key, the members and the fix."""
    document = account(
        tmp_path,
        '[workspace.package]\nrust-version = "1.97"\n',
        [raw_member("a", rust_version=None), raw_member("b", rust_version=None)],
    )
    said = refused(lambda: wi.check(document, "Cargo.toml"))
    assert (str(said), said.subject, said.status) == (
        "1 of 1 [workspace.package] key reach no member",
        "Cargo.toml",
        1,
    )
    err = capfd.readouterr().err
    assert "reach no member" in err
    assert "rust-version.workspace = true" in err
    assert "a, b" in err


def test_a_declared_table_with_no_member_fails(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A declaration with nobody to read it, in the limit.

    Skipping here would be the vacuous success this whole class is
    about: the keys are declared and reach nothing.
    """
    document = account(tmp_path, '[workspace.package]\nversion = "0.1.0"\n', [])
    said = refused(lambda: wi.check(document, "Cargo.toml"))
    assert (said.subject, said.status) == ("Cargo.toml", 1)
    err = capfd.readouterr().err
    assert err == (
        f"{TASK}: Cargo.toml: [workspace.package] is declared and cargo"
        " metadata names no workspace member to inherit it\n"
    )


def test_a_green_account_counts_its_keys_and_says_what_it_left(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A rebased readme is taken, publish unjudged, two keys counted."""
    document = account(
        tmp_path,
        '[workspace.package]\nreadme = "README.md"\npublish = false\n',
        [raw_member("a", readme="../../README.md", publish=[])],
    )
    wi.check(document, "Cargo.toml")
    out, err = capfd.readouterr()
    assert out == (
        f"{TASK}: Cargo.toml: 2 [workspace.package] keys, every one inherited"
        " by a member of 1\n"
    )
    assert err == (
        f"{TASK}: Cargo.toml: unjudged — publish: an inherited and an own"
        " `publish` are the same in cargo's account\n"
    )


@pytest.mark.parametrize(("document", "where"), WRONG_SHAPES)
def test_metadata_of_the_wrong_shape_stops_the_task_by_where(
    document: object, where: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A wrong-shaped account is refused naming where, never a crash."""
    said = f"{TASK}: Cargo.toml: cargo metadata is unreadable"
    refusal = refused(lambda: wi.check(document, "Cargo.toml"))
    assert (refusal.subject, refusal.status) == ("Cargo.toml", 1)
    err = capfd.readouterr().err
    assert f"{said} ({where})\n" == err


def test_a_manifest_of_the_wrong_shape_is_a_finding(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`[workspace]` that is not a table is named, never a crash."""
    (tmp_path / "Cargo.toml").write_text("workspace = 1\n")
    refused(lambda: wi.workspace_package(tmp_path))
    err = capfd.readouterr().err
    assert (
        f"{TASK}: {tmp_path}/Cargo.toml: unreadable (workspace is not an object)\n"
        == err
    )


# cargo for the two-root rows (#2004): locate-project names the fuzz
# crate its own root and every other manifest the top's, unless
# STUB_LOCATE_FAILS names the manifest; fetch, asked as the check asks
# it, passes unless STUB_FETCH_FAILS names the manifest; metadata prints the
# planted account of the root it is asked about, unless
# STUB_METADATA_FAILS names the manifest.
CARGO = """\
#!/usr/bin/env bash
case "$1" in
  locate-project)
    if [[ $4 == "${STUB_LOCATE_FAILS:-}" ]]; then
      echo "error: planted: failed to locate $4" >&2
      exit 101
    fi
    case "$4" in
      fuzz/*) echo "${PWD}/fuzz/Cargo.toml" ;;
      *) echo "${PWD}/Cargo.toml" ;;
    esac
    ;;
  fetch)
    if [[ "$2 $3" != "--locked --manifest-path" ]]; then
      echo "error: planted: not asked as the check asks: $*" >&2
      exit 1
    fi
    if [[ $4 == "${STUB_FETCH_FAILS:-}" ]]; then
      echo "error: planted: failed to fetch for $4" >&2
      exit 101
    fi
    ;;
  metadata)
    if [[ $7 == "${STUB_METADATA_FAILS:-}" ]]; then
      echo "error: planted: no account of $7" >&2
      exit 101
    fi
    cat "${STUB_ACCOUNTS}/${7//\\//_}.json"
    ;;
  *) exit 1 ;;
esac
"""

# Two workspaces: the top one's key is taken; the fuzz crate's own
# workspace declares `edition`, and its one member takes none.
TWO_ROOTS = {
    "Cargo.toml": '[workspace]\nmembers = ["crates/a"]\n\n'
    '[workspace.package]\nrust-version = "1.82"\n',
    "crates/a/Cargo.toml": "[package]\nname = 'a'\n",
    "fuzz/Cargo.toml": "[package]\nname = 'a-fuzz'\n\n"
    '[workspace]\n\n[workspace.package]\nedition = "2024"\n',
}
INERT_IN_FUZZ = (
    f"{TASK}: fuzz/Cargo.toml: 1 of 1 [workspace.package] key reach no member\n"
    "  \n"
    "  edition = '2024' is declared and inherited by no member\n"
    "        could take it: a-fuzz\n"
    "        add `edition.workspace = true`\n"
)
TOP_GREEN = (
    f"{TASK}: Cargo.toml: 1 [workspace.package] key, every one inherited"
    " by a member of 1\n"
)


def account_of(root: Path, crate: str, **fields: object) -> dict[str, object]:
    """Build cargo's account of a one-member workspace at `root`.

    Returns:
        The metadata document.

    """
    package_id = f"path+file://{root}#{crate}@0.1.0"
    return {
        "workspace_root": str(root),
        "workspace_members": [package_id],
        "packages": [
            {
                "name": crate,
                "id": package_id,
                "manifest_path": str(root / "Cargo.toml"),
                **fields,
            },
        ],
    }


class TwoRoots:
    """A planted tree with two workspaces, cargo stubbed."""

    def __init__(
        self,
        scratch: Path,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant the tree, the stub and each root's account in `scratch`.

        No cargo step fails, and the fuzz crate reports an edition its
        workspace does not declare.
        """
        base = scratch.resolve()
        self.tree = base / "repo"
        self.accounts = base / "accounts"
        self.accounts.mkdir()
        bindir = base / "bin"
        store.toolchain(bindir / "cargo", CARGO)
        for name, text in TWO_ROOTS.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        self.account("Cargo.toml", account_of(self.tree, "a", rust_version="1.82"))
        self.fuzz_edition("2021")
        self.env = env(
            base / "home",
            MISE_TASK_NAME=TASK,
            ORG_FINDINGS="",
            STUB_ACCOUNTS=str(self.accounts),
            **{f"STUB_{step}_FAILS": "" for step in ("FETCH", "LOCATE", "METADATA")},
        )
        self.env["PATH"] = f"{bindir}:{self.env.get('PATH', '')}"

    def account(self, name: str, document: dict[str, object]) -> None:
        """Plant cargo's account of one root, by the name the stub reads it."""
        (self.accounts / f"{name}.json").write_text(json.dumps(document))

    def fuzz_edition(self, edition: str) -> None:
        """Have the fuzz crate report an edition: its workspace declares 2024."""
        document = account_of(self.tree / "fuzz", "a-fuzz", edition=edition)
        self.account("fuzz_Cargo.toml", document)

    def fail(self, step: str, manifest: str) -> None:
        """Have a cargo step (FETCH, LOCATE or METADATA) fail for a manifest."""
        self.env[f"STUB_{step}_FAILS"] = manifest

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in the tracked tree as the task does, the stub cargo answering."""
        self.track()
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def track(self) -> None:
        """Track both roots, as the derivation reads them."""
        subprocess.run(["git", "init", "-q"], cwd=self.tree, env=self.env, check=True)
        subprocess.run(
            ["git", "add", "--", *TWO_ROOTS], cwd=self.tree, env=self.env, check=True
        )


@pytest.fixture
def two_roots(tmp_path: Path, env: support.Env, store: standins.Store) -> TwoRoots:
    """Give each row its own TwoRoots.

    Returns:
        The row's TwoRoots.

    """
    return TwoRoots(tmp_path, env=env, store=store)


# Each workspace in the tree is judged, past a red one (#2004).
def test_a_key_no_member_of_the_second_root_takes_is_red(
    two_roots: TwoRoots,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fuzz/Cargo.toml's `edition`: nonzero, naming the key and the root."""
    two_roots.enter(monkeypatch)
    status = launcher.ended(lambda: wi.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, TOP_GREEN)
    assert err.startswith(INERT_IN_FUZZ), err
    declared = f"  Declared in {two_roots.tree}/fuzz/Cargo.toml under"
    assert declared in err


def test_a_failing_cargo_is_red_with_its_text_and_the_rest_judged(
    two_roots: TwoRoots,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fetch refused for the top root: cargo's words; fuzz still judged."""
    two_roots.fail("FETCH", "Cargo.toml")
    two_roots.enter(monkeypatch)
    status = launcher.ended(lambda: wi.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert (
        f"{TASK}: Cargo.toml: cargo fetch failed\n"
        "  error: planted: failed to fetch for Cargo.toml\n"
    ) in err
    assert INERT_IN_FUZZ in err


def test_a_failing_fetch_that_prints_no_text_is_shown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, store: standins.Store
) -> None:
    """Its bytes escaped in the refusal, never a UnicodeDecodeError (#3666)."""
    failing = "#!/usr/bin/env bash\nprintf 'error: \\377\\n' >&2\nexit 101\n"
    store.toolchain(tmp_path / "cargo", failing)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(findings.RefusedError) as refused:
        wi.account("Cargo.toml")
    assert (str(refused.value), refused.value.detail) == (
        "cargo fetch failed",
        (r"error: \xff",),
    )


def test_a_root_no_path_can_be_is_refused() -> None:
    """A NUL in cargo's account: named, never a ValueError at the read (#3666)."""
    with pytest.raises(findings.RefusedError) as refused:
        wi.check({"workspace_root": "/a\0b"}, "Cargo.toml")
    assert str(refused.value) == (
        "cargo metadata is unreadable (workspace_root is not a path)"
    )


def test_an_unreadable_top_manifest_is_red_and_the_rest_judged(
    two_roots: TwoRoots,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The top root's manifest will not decode: said; fuzz still judged."""
    (two_roots.tree / "Cargo.toml").write_text("workspace = 1\n")
    two_roots.enter(monkeypatch)
    status = launcher.ended(lambda: wi.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    top = two_roots.tree / "Cargo.toml"
    assert f"{TASK}: {top}: unreadable (workspace is not an object)\n" in err
    assert INERT_IN_FUZZ in err


def test_a_failing_read_is_cargos_words_then_the_finding(
    two_roots: TwoRoots,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The read refused for the top root: cargo's line, the refusal; fuzz judged."""
    two_roots.fail("METADATA", "Cargo.toml")
    two_roots.enter(monkeypatch)
    status = launcher.ended(lambda: wi.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.startswith(
        "error: planted: no account of Cargo.toml\n"
        f"{TASK}: Cargo.toml: {support.METADATA} --manifest-path Cargo.toml"
        " exited 101\n"
        f"{TASK}: "
    ), err
    assert INERT_IN_FUZZ in err


def test_a_failing_read_keeps_cargos_status(
    two_roots: TwoRoots, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal raised again on its root is cargo's, status and words (#2690)."""
    two_roots.fail("METADATA", "Cargo.toml")
    two_roots.enter(monkeypatch)
    with pytest.raises(findings.RefusedError) as refused:
        wi.account("Cargo.toml")
    said = refused.value
    assert (said.subject, said.status) == ("Cargo.toml", 101)


@pytest.mark.parametrize(
    ("printed", "said"),
    [
        pytest.param(
            b"\xff",
            "cargo metadata did not give JSON\n  not UTF-8: byte 0 cannot be decoded\n",
            id="no JSON",
        ),
        pytest.param(b"[]", "cargo metadata is not a JSON object\n", id="no object"),
    ],
)
def test_an_account_that_is_none_names_its_root(
    two_roots: TwoRoots,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    printed: bytes,
    said: str,
) -> None:
    """The top root's read ends well and is no account: named; fuzz judged (#3666)."""
    (two_roots.accounts / "Cargo.toml.json").write_bytes(printed)
    two_roots.enter(monkeypatch)
    status = launcher.ended(lambda: wi.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.startswith(f"{TASK}: Cargo.toml: {said}{TASK}: "), err
    assert INERT_IN_FUZZ in err


def test_roots_that_cannot_be_derived_are_red_and_nothing_judged(
    two_roots: TwoRoots,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """locate-project refused: the derivation's finding, exit 1."""
    two_roots.fail("LOCATE", "fuzz/Cargo.toml")
    two_roots.enter(monkeypatch)
    status = launcher.ended(lambda: wi.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        f"{TASK}: cargo locate-project failed for fuzz/Cargo.toml\n"
        "  error: planted: failed to locate fuzz/Cargo.toml\n"
    )


def test_every_root_green_is_green(
    two_roots: TwoRoots,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fuzz crate takes its workspace's edition: both roots green, 0."""
    two_roots.fuzz_edition("2024")
    two_roots.enter(monkeypatch)
    status = launcher.ended(lambda: wi.main([]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == TOP_GREEN + (
        f"{TASK}: fuzz/Cargo.toml: 1 [workspace.package] key, every one inherited"
        " by a member of 1\n"
    )


def only_git(bindir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Put git, and nothing else, on PATH."""
    bindir.mkdir()
    (bindir / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(bindir))


def test_no_cargo_toml_tracked_is_the_task_s_skip(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A repository with no Cargo.toml (vendor/ is not its own): skipped, 0."""
    vendored = tmp_path / "vendor" / "up" / "Cargo.toml"
    vendored.parent.mkdir(parents=True)
    vendored.write_text("[package]\nname = 'up'\n")
    here = env(tmp_path / "home")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=here, check=True)
    subprocess.run(["git", "add", "--", "vendor"], cwd=tmp_path, env=here, check=True)
    monkeypatch.chdir(tmp_path)
    # Only git on PATH: the skip is said before cargo is looked for.
    only_git(tmp_path / "only-git", monkeypatch)
    assert launcher.ended(lambda: wi.main([])) == 0
    assert capfd.readouterr() == (f"{TASK}: no Cargo.toml tracked, skipped\n", "")


def test_no_cargo_is_red_by_name_before_any_root(
    two_roots: TwoRoots,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Cargo.toml tracked, no cargo named: the refusal, and no root asked."""
    two_roots.enter(monkeypatch)
    only_git(tmp_path / "only-git", monkeypatch)
    with pytest.raises(findings.RefusedError) as raised:
        wi.main([])
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        standins.unasked("cargo"),
        "",
        1,
    )
    assert launcher.ended(lambda: wi.main([])) == 1
    assert capfd.readouterr() == (
        "",
        f"{TASK}: {standins.unasked('cargo')}\n",
    )
