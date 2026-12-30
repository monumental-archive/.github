"""Table tests for lint:canon-pins, belt/canon_pins.py (#1911, #2706).

Each row plants files on the five surfaces in a git tree of its own
and calls the command's `main` in this process, standing in the tree,
with the canon's identity planted as the package's tree: it asserts
the exit status and every line printed. Versioned and unversioned
workflow pins (no comment, a short SHA, a branch, a pre-release), a
pin written where Renovate does not read it, comment lines and other
owners (not counted), a lefthook remote on a tag or a branch, a
Renovate preset with and without its tag, canon checkouts (counted,
each named), and the skip when nothing names the canon. The files
each surface reads are the tracked ones (#2706):
vendor/ and untracked files are never read. A file that cannot be
read and an identity that cannot be are the one refusal.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import canon_pins, findings, identity, launcher
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:canon-pins"
CANON = "monumental-archive/.github"
SHA = "0123456789abcdef0123456789abcdef01234567"
PIN = f"      - uses: {CANON}/.github/actions/canon@{SHA} # v1.2.3\n"
SKIPPED = ["lint:canon-pins: no canon references, skipped"]
TAIL = [
    "  every canon reference pins a tag Renovate can bump (#133);",
    "  workflow pins: '@<sha> # vX.Y.Z', lefthook: 'ref: vX.Y.Z',",
    f"  preset: 'github>{CANON}#vX.Y.Z', a mise config's",
    "  includes: '?ref=<sha>' and '# vX.Y.Z', the gate stub's; canon",
    "  content in a job comes only via $/.github/actions/canon (#165).",
]
UNPINNED = "(canon pin without '@<full-sha> # vX.Y.Z')"
UNREAD = "(canon pin Renovate will never bump: it reads 'uses: <pin>' on one line)"
BRANCH = "(lefthook canon remote must ref a v* tag, not a branch)"
UNTAGGED = "(preset reference must carry #vX.Y.Z)"


def ok(found: int) -> list[str]:
    """Build the clean line for some references.

    Returns:
        Its lines.

    """
    return [f"lint:canon-pins: {found} canon references, all versioned"]


def red(*offences: str) -> list[str]:
    """Build the red message naming some offences.

    Returns:
        Its lines.

    """
    listed = "".join(f" {o}" for o in offences)
    return [f"{TASK}: unversioned canon references:{listed}", *TAIL]


def steps(*lines: str) -> str:
    """Write a workflow with one job holding some step lines.

    Returns:
        Its text.

    """
    return "jobs:\n  a:\n    steps:\n" + "".join(lines)


def hook(ref: str) -> str:
    """Write a lefthook config with the canon as a remote at a ref.

    Returns:
        Its text.

    """
    return f"remotes:\n  - git_url: https://github.com/{CANON}\n    ref: {ref}\n"


def checkout(tail: str = "") -> str:
    """Write a checkout step of the canon.

    Returns:
        Its lines.

    """
    return (
        f"      - uses: actions/checkout@{SHA} # v5\n"
        f"        with:\n          repository: {CANON}{tail}\n"
    )


class Planted:
    """A planted git tree, the working directory, under the canon's identity."""

    def __init__(self, tree: Path, env: support.Env) -> None:
        """Plant an empty tree."""
        self.tree = tree
        self.env = env()
        subprocess.run(["git", "init", "-q"], cwd=tree, env=self.env, check=True)

    def plant(self, rel: str, text: str | bytes, *, track: bool = True) -> str:
        """Write one file, tracked unless asked otherwise.

        Returns:
            Its path from the tree's top.

        """
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        if track:
            subprocess.run(
                ["git", "add", "--", rel], cwd=self.tree, env=self.env, check=True
            )
        return rel


@pytest.fixture
def planted(
    tmp_path_factory: pytest.TempPathFactory,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Planted:
    """Give each row a tree to stand in and a canon tree declaring the canon.

    Returns:
        The row's Planted.

    """
    as_task(TASK)
    canon = tmp_path_factory.mktemp("canon")
    (canon / "security").mkdir()
    (canon / "security" / "identity.toml").write_text(
        'owner = "monumental-archive"\nrepo = ".github"\n'
    )
    monkeypatch.setattr(identity, "ROOT", canon)
    tree = tmp_path_factory.mktemp("tree")
    monkeypatch.chdir(tree)
    return Planted(tree, env)


def test_a_tree_with_no_files_is_skipped(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing tracked on any surface: the task's skip line, 0 (#2706)."""
    assert planted.tree.is_dir()
    assert canon_pins.main([]) == 0
    assert capfd.readouterr() == ("lint:canon-pins: no canon references, skipped\n", "")


def test_nothing_names_the_canon_is_skipped(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No reference anywhere: the task says it skipped."""
    planted.plant(".github/workflows/ci.yml", steps("      - run: true\n"))
    assert canon_pins.main([]) == 0
    assert capfd.readouterr().out.splitlines() == SKIPPED


def test_every_surface_is_its_tracked_files(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each surface's offender, in surface order, one finding; vendor/ unread."""
    flow = planted.plant(".github/workflows/ci.yml", steps(PIN, checkout()))
    bare = steps(PIN.replace(" # v1.2.3", ""))
    stub = planted.plant("workflow-templates/a.yaml", bare)
    untagged = f'{{"extends": ["github>{CANON}"]}}\n'
    planted.plant("vendor/x.yml", bare)
    planted.plant("vendor/lefthook.yml", hook("main"))
    planted.plant("vendor/renovate.json", untagged)
    hooks = planted.plant("lefthook.yml", hook("main"))
    preset = planted.plant("renovate.json", untagged)
    assert canon_pins.main([]) == 1
    expected = red(
        f"{stub}{UNPINNED}",
        f"{hooks}{BRANCH}",
        f"{preset}{UNTAGGED}",
        f"{flow}(1 canon checkout(s) — use $/.github/actions/canon)",
    )
    assert capfd.readouterr().err.splitlines() == expected


def test_a_file_of_no_surface_is_not_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Prose that quotes an offender of each surface holds no reference."""
    quoted = steps(f"  - uses: {CANON}/x@main\n") + hook("main") + f"github>{CANON}\n"
    planted.plant("notes.md", quoted)
    assert canon_pins.main([]) == 0
    assert capfd.readouterr() == ("\n".join(SKIPPED) + "\n", "")


def test_untracked_files_are_never_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked versioned pin, and offenders git does not track: clean."""
    planted.plant(".github/workflows/ci.yml", steps(PIN))
    planted.plant("lefthook.yml", hook("main"), track=False)
    planted.plant(".github/workflows/x.yml", steps(checkout()), track=False)
    assert canon_pins.main([]) == 0
    assert capfd.readouterr() == ("\n".join(ok(1)) + "\n", "")


def test_versioned_pins_are_counted_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each versioned pin counts once, however its comment is spaced (#3456)."""
    lines = (
        PIN,
        PIN,
        f"      - uses:\t{CANON}/x@{SHA} # v10.0.12\n",
        f"      - uses: {CANON}/x@{SHA}  # v1.2.3\n",
        f"      - uses: {CANON}/x@{SHA} #v1.2.3\n",
        f'      - uses: "{CANON}/x@{SHA}" # v1.2.3\n',
        f"      - uses: '{CANON}/x@{SHA}' # v1.2.3\n",
    )
    planted.plant("a.yml", steps(*lines))
    status = canon_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == ok(7)


def test_a_jobs_pin_is_counted_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A reusable workflow's versioned pin, a job's `uses` with no dash."""
    pin = f"{CANON}/.github/workflows/ci.yml@{SHA} # v1.2.3"
    planted.plant("a.yml", f"jobs:\n  a:\n    uses: {pin}\n")
    status = canon_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == ok(1)


def test_unversioned_pins_are_each_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No comment, a short SHA, a branch, a pre-release, a v-less tag."""
    lines = (
        f"      - uses: {CANON}/x@{SHA}\n",
        f"      - uses: {CANON}/x@{SHA[:12]} # v1.2.3\n",
        f"      - uses: {CANON}/x@main\n",
        f"      - uses: {CANON}/x@{SHA} # v1.2\n",
    )
    rel = planted.plant("a.yml", steps(*lines))
    assert canon_pins.main([]) == 1
    assert capfd.readouterr().err.splitlines() == red(*[f"{rel}{UNPINNED}"] * 4)


def test_a_canon_uses_under_a_quoted_key_is_judged(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A quoted `uses` is a `uses`, on a branch or versioned (#3456)."""
    branch = f'      - "uses": {CANON}/x@main\n'
    versioned = f'      - "uses": {CANON}/x@{SHA} # v1.2.3\n'
    rel = planted.plant("a.yml", steps(branch, versioned))
    assert canon_pins.main([]) == 1
    assert capfd.readouterr().err.splitlines() == red(*[f"{rel}{UNREAD}"] * 2)


@pytest.mark.parametrize(
    "step",
    [
        f"      - {{uses: {CANON}/x@{SHA}}} # v1.2.3\n",
        f"      - uses:\n          {CANON}/x@{SHA} # v1.2.3\n",
        f"      - uses: >-\n          {CANON}/x@{SHA}\n",
        f'      - uses: "{CANON}/x@{SHA}\\\n          " # v1.2.3\n',
    ],
    ids=["flow", "next line", "folded", "quote closed on the next line"],
)
def test_a_pin_renovate_does_not_read_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], step: str
) -> None:
    """A full pin whose line Renovate's pattern misses is never bumped (#3456)."""
    rel = planted.plant("a.yml", steps(step))
    assert canon_pins.main([]) == 1
    assert capfd.readouterr().err.splitlines() == red(f"{rel}{UNREAD}")


def test_comments_and_other_owners_are_not_pins(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A commented line, a `#` before uses:, another owner: not counted."""
    lines = (
        f"# uses: {CANON}/x@main\n",
        f"      - run: true # uses: {CANON}/x@main\n",
        "      - uses: other/.github/x@main\n",
        f"      - uses: {CANON.replace('.', 'x')}/x@main\n",
    )
    planted.plant("a.yml", steps(*lines))
    status = canon_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == SKIPPED


def test_lefthook_on_a_tag_is_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A remote at `ref: v…`: one reference, clean."""
    planted.plant("lefthook.yml", hook("v1.76.0"))
    status = canon_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == ok(1)


def test_lefthook_on_a_branch_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A remote at a branch, or with no ref at all: named."""
    one = planted.plant("lefthook.yml", hook("main"))
    two = planted.plant("sub/lefthook.yml", f"# github.com/{CANON}\n")
    assert canon_pins.main([]) == 1
    assert capfd.readouterr().err.splitlines() == red(
        f"{one}{BRANCH}", f"{two}{BRANCH}"
    )


def test_lefthook_without_the_canon_is_not_counted(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A lefthook config that names no canon remote: nothing."""
    planted.plant("lefthook.yml", "pre-commit:\n  jobs: []\n")
    status = canon_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == SKIPPED


def test_presets_tagged_or_naming_no_canon_are_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tagged: counted, clean; no canon: not counted."""
    planted.plant("renovate.json", f'["github>{CANON}#v1.2.3"]\n')
    planted.plant(".github/renovate.json", '["github>other/x"]\n')
    status = canon_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == ok(1)


def test_an_untagged_preset_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Untagged: named, beside a tagged one."""
    planted.plant("renovate.json", f'["github>{CANON}#v1.2.3"]\n')
    bare = planted.plant("a/renovate.json", f'["github>{CANON}:default"]\n')
    assert canon_pins.main([]) == 1
    assert capfd.readouterr().err.splitlines() == red(f"{bare}{UNTAGGED}")


def test_an_untagged_preset_beside_a_tagged_one_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each reference of a config carries its version, not one of them (#3655)."""
    both = f'["github>{CANON}#v1.2.3", "github>{CANON}:default"]\n'
    config = planted.plant("renovate.json", both)
    assert canon_pins.main([]) == 1
    assert capfd.readouterr().err.splitlines() == red(f"{config}{UNTAGGED}")


def test_checkouts_are_counted_and_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Trailing blanks or a comment change nothing: three, named once (#3456)."""
    three = steps(checkout(), checkout(" \t"), checkout(" # no"))
    rel = planted.plant(".github/workflows/a.yml", three)
    assert canon_pins.main([]) == 1
    named = f"{rel}(3 canon checkout(s) — use $/.github/actions/canon)"
    assert capfd.readouterr().err.splitlines() == red(named)


def test_a_canon_checkout_in_flow_style_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A checkout step written as one flow mapping is a checkout (#3456)."""
    step = f"{{uses: actions/checkout@{SHA}, with: {{repository: {CANON}}}}}"
    rel = planted.plant(".github/workflows/a.yml", steps(f"      - {step}\n"))
    assert canon_pins.main([]) == 1
    named = f"{rel}(1 canon checkout(s) — use $/.github/actions/canon)"
    assert capfd.readouterr().err.splitlines() == red(named)


def test_a_job_that_hands_on_the_canon_is_a_checkout(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A reusable workflow's `with.repository` counts as a step's does (#3456)."""
    called = f"other/x/.github/workflows/a.yml@{SHA}"
    text = f"jobs:\n  a:\n    uses: {called}\n    with:\n      repository: {CANON}\n"
    rel = planted.plant(".github/workflows/a.yml", text)
    assert canon_pins.main([]) == 1
    named = f"{rel}(1 canon checkout(s) — use $/.github/actions/canon)"
    assert capfd.readouterr().err.splitlines() == red(named)


def test_what_is_not_a_checkout(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Commented, a longer name, or another repository: nothing."""
    lines = (
        checkout().replace("repository:", "ref: main # repository:"),
        checkout("-lab"),
        checkout().replace(f"repository: {CANON}", "repository: other/.github"),
    )
    planted.plant(".github/workflows/a.yml", steps(*lines))
    status = canon_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == SKIPPED


def test_the_order_is_surface_then_file(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Offenders surface by surface, files in git's order."""
    bad = steps(f"      - uses: {CANON}/x@main\n")
    one = planted.plant("b.yml", bad)
    two = planted.plant("a.yml", bad)
    hooks = planted.plant("lefthook.yml", hook("main"))
    assert canon_pins.main([]) == 1
    expected = red(f"{two}{UNPINNED}", f"{one}{UNPINNED}", f"{hooks}{BRANCH}")
    assert capfd.readouterr().err.splitlines() == expected


def test_yaml_that_is_not_utf8_is_refused(planted: Planted) -> None:
    """No parser reads it: refused, the file its subject, status 2 (#3456)."""
    planted.plant("a.yml", b"x: \xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        canon_pins.main([])
    assert str(refused.value) == "not UTF-8: byte 3 cannot be decoded"
    assert (refused.value.subject, refused.value.status) == ("a.yml", 2)


def test_a_preset_that_is_not_utf8_is_judged_on_its_bytes(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A Renovate config is read as grep reads it: its preset is named."""
    text = f'["\xff", "github>{CANON}"]\n'
    rel = planted.plant("renovate.json", text.encode("latin-1"))
    assert canon_pins.main([]) == 1
    assert capfd.readouterr().err.splitlines() == red(f"{rel}{UNTAGGED}")


@pytest.mark.parametrize(
    "text",
    ["", f"- uses: {CANON}/x@main\n", f"a: 1\n---\nuses: {CANON}/x@main\n"],
    ids=["empty", "sequence", "two documents"],
)
def test_yaml_that_is_no_workflow_is_not_judged(
    planted: Planted, capfd: pytest.CaptureFixture[str], text: str
) -> None:
    """A file that is empty, a sequence or two documents has no `uses` (#3456)."""
    planted.plant("playbook.yml", text)
    assert canon_pins.main([]) == 0
    assert capfd.readouterr() == ("\n".join(SKIPPED) + "\n", "")


def test_a_tracked_file_gone_from_the_disk_is_refused(planted: Planted) -> None:
    """A file that cannot be read is the one refusal: its subject, status 2 (#2706)."""
    planted.plant("renovate.json", "[]\n")
    (planted.tree / "renovate.json").unlink()
    with pytest.raises(findings.RefusedError) as refused:
        canon_pins.main([])
    assert str(refused.value) == (
        "cannot be read: [Errno 2] No such file or directory: 'renovate.json'"
    )
    assert (refused.value.subject, refused.value.status) == ("renovate.json", 2)


def test_a_yaml_file_gone_from_the_disk_is_refused(planted: Planted) -> None:
    """Refused in the shared reader's words, its subject, status 2 (#3456)."""
    planted.plant("a.yml", steps(PIN))
    (planted.tree / "a.yml").unlink()
    with pytest.raises(findings.RefusedError) as refused:
        canon_pins.main([])
    assert str(refused.value) == "[Errno 2] No such file or directory: 'a.yml'"
    assert (refused.value.subject, refused.value.status) == ("a.yml", 2)


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("include = \n", "Invalid value (at line 1, column 11)"),
        ("include = 1\n", "include is not a list"),
    ],
)
def test_a_mise_config_that_does_not_decode_is_refused(
    planted: Planted, text: str, said: str
) -> None:
    """As a YAML file that does not parse is: its subject, status 2 (#3655)."""
    planted.plant("mise.toml", text)
    with pytest.raises(findings.RefusedError) as refused:
        canon_pins.main([])
    assert str(refused.value) == said
    assert (refused.value.subject, refused.value.status) == ("mise.toml", 2)


def test_the_refusal_is_the_launchers_finding(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Ended as the launcher ends it: one finding naming the file, exit 2."""
    planted.plant("renovate.json", "[]\n")
    (planted.tree / "renovate.json").unlink()
    assert launcher.ended(lambda: canon_pins.main([])) == 2
    _out, err = capfd.readouterr()
    assert err.startswith(f"{TASK}: renovate.json: cannot be read:"), err


def test_no_identity_is_the_launchers_finding(
    planted: Planted,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon is the identity's, never a default: its refusal, exit 1 (#579)."""
    planted.plant("a.yml", steps(PIN))
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    assert launcher.ended(lambda: canon_pins.main([])) == 1
    declaration = tmp_path / "security" / "identity.toml"
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: {declaration} missing — a tree carrying the belt owes the"
            " identity declaration (#579)\n"
        ),
    )


def test_an_argument_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The command reads its own files: a file named is argparse's exit 2."""
    assert planted.tree.is_dir()
    with pytest.raises(SystemExit) as ended:
        canon_pins.main(["a.yml"])
    _out, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert err.splitlines() == [
        "usage: belt canon-pins [-h]",
        "belt canon-pins: error: unrecognized arguments: a.yml",
    ]


# The leg's survivors, killed in this process (#1872).
def test_each_tagged_config_counts_once(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two lefthook remotes and two presets on tags: four references."""
    planted.plant("lefthook.yml", hook("v1.76.0"))
    planted.plant("sub/lefthook.yml", hook("v1.76.0"))
    tagged = f'["github>{CANON}#v1.2.3"]\n'
    planted.plant("renovate.json", tagged)
    planted.plant(".github/renovate.json", tagged)
    status = canon_pins.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == ok(4)


# The belt in a mise config, at the gate stub's commit (#3459).
GATE = f"jobs:\n  ci:\n    uses: {CANON}/.github/workflows/ci.yml@{SHA} # v1.2.3\n"
AT = f"git::https://github.com/{CANON}.git//mise"


def belt(sha: str = SHA, version: str = " # v1.2.3") -> str:
    """Write a mise config that includes the belt at a commit.

    Returns:
        Its text.

    """
    return (
        f'include = [\n  "{AT}/include/base.toml?ref={sha}",{version}\n]\n'
        f'[task_config]\nincludes = [\n  "{AT}/tasks?ref={sha}",{version}\n'
        '  "mise-tasks",\n]\n'
    )


@pytest.mark.parametrize("name", ["mise.toml", "mise.rust.toml", ".mise.toml"])
def test_a_belt_at_the_gates_commit_is_clean(
    name: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The stub's pin and the two includes: three references."""
    planted.plant(".github/workflows/ci.yml", GATE)
    planted.plant(name, belt())
    assert canon_pins.main([]) == 0
    assert capfd.readouterr() == ("\n".join(ok(3)) + "\n", "")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (belt("a" * 40), f"at {'a' * 40}, not the gate stub's)"),
        (belt().replace(f"?ref={SHA}", ""), "at no commit, not the gate stub's)"),
        (belt(version=""), "without '# vX.Y.Z')"),
        (belt(version=" # latest"), "without '# vX.Y.Z')"),
    ],
    ids=["another commit", "no commit", "no version", "a word for a version"],
)
def test_a_belt_renovate_cannot_move_is_named(
    text: str, said: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Off the stub's commit, or with no version beside it: each entry, by path."""
    planted.plant(".github/workflows/ci.yml", GATE)
    planted.plant("mise.toml", text)
    assert canon_pins.main([]) == 1
    err = capfd.readouterr().err
    for path in ("mise/include/base.toml", "mise/tasks"):
        assert f"mise.toml({path} {said}" in err


def test_a_version_on_a_commented_line_is_not_counted(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The version that counts is on the line mise reads."""
    planted.plant(".github/workflows/ci.yml", GATE)
    commented = "".join(f"# {line}\n" for line in belt().splitlines())
    planted.plant("mise.toml", commented + belt(version=""))
    assert canon_pins.main([]) == 1
    assert "(mise/tasks without '# vX.Y.Z')" in capfd.readouterr().err


@pytest.mark.parametrize("name", ["mise.toml", ".config/mise.toml"])
def test_a_remote_that_is_not_the_canons_is_named(
    name: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Another spelling of the canon's address, beside a belt that holds (#3459)."""
    planted.plant(".github/workflows/ci.yml", GATE)
    entry = f"git::https://github.com/{CANON}//mise/tasks?ref={'a' * 40}"
    planted.plant("mise.toml", belt())
    text = belt().replace('  "mise-tasks",\n', f'  "{entry}",\n')
    planted.plant(name, text)
    assert canon_pins.main([]) == 1
    err = capfd.readouterr().err
    assert err.splitlines()[0].endswith(
        f"unversioned canon references: {name}({entry} is a remote include, and"
        " not the canon's)"
    )


def test_an_entry_after_a_remote_that_is_not_the_canons_is_judged(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every offender is named, not the first alone."""
    planted.plant(".github/workflows/ci.yml", GATE)
    text = belt("a" * 40).replace("include = [", 'include = [\n  "zip::https://x",', 1)
    planted.plant("mise.toml", text)
    assert canon_pins.main([]) == 1
    err = capfd.readouterr().err
    assert "mise.toml(zip::https://x is a remote include" in err
    assert f"mise.toml(mise/tasks at {'a' * 40}, not the gate stub's)" in err


def test_a_belt_with_no_gate_stub_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing pins the commit it should be at."""
    planted.plant("mise.toml", belt())
    assert canon_pins.main([]) == 1
    assert f"(mise/tasks at {SHA}, not the gate stub's)" in capfd.readouterr().err


def included(name: str, ref: str, version: str = " # v1.2.3") -> str:
    """Write an environment's mise config, which includes its file of the belt.

    Returns:
        Its text.

    """
    return f'include = [\n  "{AT}/include/{name}.toml?ref={ref}",{version}\n]\n'


def test_an_environments_include_is_held_as_the_roots_is(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """At another commit, or with no version: red, by its file (#3460)."""
    planted.plant(".github/workflows/ci.yml", GATE)
    planted.plant("mise.toml", belt())
    planted.plant("mise.go.toml", included("go", SHA))
    assert canon_pins.main([]) == 0
    assert capfd.readouterr().out.splitlines() == ok(4)
    planted.plant("mise.rust.toml", included("rust", "f" * 40))
    planted.plant("mise.sql.toml", included("sql", SHA, ""))
    assert canon_pins.main([]) == 1
    err = capfd.readouterr().err
    rust = f"mise/include/rust.toml at {'f' * 40}, not the gate stub's"
    assert f"mise.rust.toml({rust})" in err
    assert "mise.sql.toml(mise/include/sql.toml without '# vX.Y.Z')" in err
    assert "mise.go.toml(" not in err
