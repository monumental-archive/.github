"""Rows for audit:citations and belt/citations.py, one per branch (#1911).

The body was 79 lines of shell; its logic is the command now, the
canon guard included (#2706), and each message it printed is asserted
here, word for word, through `main` in this process, ended as the
launcher ends it. The live org is a stand-in (`Org`): the rows read no
network. Each row plants a canon-shaped repository, its
`security/identity.toml` and docs/ tracked, because the command reads
both from git (#2013): an untracked docs/ is a missing one.
"""

import itertools
import subprocess
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import citations, decoded, findings, launcher, pinned
from tests.support import shared as support
from tests.support import trees

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

TASK = "audit:citations"
OWNER = "monumental-archive"
CANON = {"security/identity.toml": 'owner = "monumental-archive"\n'}
TAIL = (
    "  a citation is a claim about the record — correct the document\n"
    "  or the record, never leave them disagreeing (#349 finding 2)\n"
)


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@dataclass
class Org:
    """The live org as a row states it."""

    repos: list[str] | None = field(default_factory=lambda: [".github", "stele"])
    tags: dict[str, set[str]] = field(default_factory=dict)
    runs: set[str] = field(default_factory=set)
    asked: list[str] = field(default_factory=list)

    def org_repos(self, owner: str) -> list[str] | None:
        """Answer the listing.

        Returns:
            The row's repositories.

        """
        self.asked.append(f"repos {owner}")
        return self.repos

    def repo_tags(self, owner: str, repo: str) -> set[str]:
        """Answer one repository's tags.

        Returns:
            The row's tags for it.

        """
        self.asked.append(f"tags {owner}/{repo}")
        return self.tags.get(repo, set())

    def run_resolves(self, owner: str, repo: str, run_id: str) -> bool:
        """Answer one run.

        Returns:
            Whether the row names it.

        """
        self.asked.append(f"run {owner}/{repo}/{run_id}")
        return f"{repo}/{run_id}" in self.runs


def plant(tree: Path, files: dict[str, str], *, env: support.Env) -> None:
    """Make `tree` a repository tracking `files`."""
    environ = env(tree.parent / "home")
    for name, text in files.items():
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=tree, env=environ, check=True)
    if files:
        subprocess.run(["git", "add", "--", *files], cwd=tree, env=environ, check=True)


class Repo(Protocol):
    """What the `repo` fixture hands a row."""

    def __call__(
        self, files: dict[str, str], *, owner: str = ..., canon: bool = ...
    ) -> Path:
        """Plant the files, the canon's identity with them unless told not."""
        ...


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env: support.Env) -> Repo:
    """Plant a repository tracking a row's files, under its owner.

    Returns:
        A function that plants `files` and returns the repository's top.

    """
    made = itertools.count()

    def lay_out(
        files: dict[str, str], *, owner: str = OWNER, canon: bool = True
    ) -> Path:
        tree = tmp_path / f"run{next(made)}" / "repo"
        tree.mkdir(parents=True)
        plant(tree, {**CANON, **files} if canon else files, env=env)
        monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", owner)
        return tree

    return lay_out


DOC = {"docs/a.md": "# A\n\nNothing cited.\n"}


# docs/ is read from git, and a missing one is red by name.
def test_an_untracked_docs_is_missing(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """docs/ on disk, nothing tracked under it: the missing-input red."""
    tree = repo({"README.md": "x\n"})
    (tree / "docs").mkdir()
    (tree / "docs" / "a.md").write_text("x\n")
    status = launcher.ended(lambda: citations.main([], net=Org(), top=tree))
    err = capfd.readouterr().err
    assert status == 1
    assert (
        f"{TASK}: on the canon, and the input this leg walks is missing: docs/\n"
        "  a canon-only audit reds on a missing input, never skips (#738).\n"
    ) == err


def test_docs_without_markdown_is_red(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A tracked docs/ holding no markdown resolves nothing: red."""
    tree = repo({"docs/a.txt": "x\n"})
    status = launcher.ended(lambda: citations.main([], net=Org(), top=tree))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert (
        f"{TASK}: on the canon, and docs/ holds no tracked markdown —\n"
        "  there is nothing to resolve, so there is nothing to report"
        " clean (#738).\n"
    ) == err


def test_each_document_that_is_no_file_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleted and not staged, or a submodule: nothing is asked (#3704)."""
    monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", OWNER)
    org = Org()
    with trees.standing(
        {**CANON, **DOC, "docs/gone.md": None}, submodules=["docs/sub.md"]
    ):
        status = launcher.ended(lambda: citations.main([], net=org))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        f"{TASK}: docs/gone.md: cannot be read: No such file or directory\n"
        f"{TASK}: docs/sub.md: cannot be read: Is a directory\n"
    )
    assert org.asked == []


def test_a_deleted_document_and_no_gh_are_both_named(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One missing input hides no other (#3704)."""
    monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", OWNER)
    with trees.standing({**CANON, "docs/gone.md": None}):
        monkeypatch.setattr("shutil.which", support.answers_none)
        status = launcher.ended(lambda: citations.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    heads = [line for line in err.splitlines() if not line.startswith("  ")]
    assert heads == [
        f"{TASK}: docs/gone.md: cannot be read: No such file or directory",
        f"{TASK}: gh is not on PATH",
    ]


def test_only_a_deleted_document_is_not_an_absent_docs(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git holds one, so what is said is that it cannot be read (#3704)."""
    monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", OWNER)
    with trees.standing({**CANON, "docs/gone.md": None}):
        status = launcher.ended(lambda: citations.main([], net=Org()))
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: docs/gone.md: cannot be read: No such file or directory\n",
    )


def test_no_gh_is_red(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    repo: Repo,
) -> None:
    """With no network stand-in and no gh on PATH: its refusal."""
    monkeypatch.setattr("shutil.which", support.answers_none)
    tree = repo(DOC)
    status = launcher.ended(lambda: citations.main([], net=None, top=tree))
    err = capfd.readouterr().err
    assert (1, f"{TASK}: gh is not on PATH\n  {pinned.FIX}\n") == (status, err)


def test_no_gh_and_no_owner_are_both_named(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    repo: Repo,
) -> None:
    """The owner is read whether or not gh is on PATH: both reds."""
    monkeypatch.setattr("shutil.which", support.answers_none)
    tree = repo(DOC, owner="")
    status = launcher.ended(lambda: citations.main([], net=None, top=tree))
    err = capfd.readouterr().err
    assert status == 1
    assert err == (
        f"{TASK}: gh is not on PATH\n  {pinned.FIX}\n{TASK}: {citations.OWNER_UNSET}\n"
    )


def test_no_owner_is_red(capfd: pytest.CaptureFixture[str], repo: Repo) -> None:
    """The org is the environment's to name (#579)."""
    tree = repo(DOC, owner="")
    status = launcher.ended(lambda: citations.main([], net=Org(), top=tree))
    err = capfd.readouterr().err
    assert (1, f"{TASK}: {citations.OWNER_UNSET}\n") == (status, err)


def test_a_missing_docs_and_no_owner_are_both_named(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """The org is reached whether or not docs/ is there: both reds."""
    tree = repo({"README.md": "x\n"}, owner="")
    status = launcher.ended(lambda: citations.main([], net=Org(), top=tree))
    err = capfd.readouterr().err
    assert status == 1
    assert (
        f"{TASK}: on the canon, and the input this leg walks is missing: docs/\n"
        "  a canon-only audit reds on a missing input, never skips (#738).\n"
        f"{TASK}: {citations.OWNER_UNSET}\n"
    ) == err


def test_an_owner_never_set_is_red(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset is as missing as empty, and the inputs are one group."""
    tree = repo(DOC)
    monkeypatch.delenv("GITHUB_REPOSITORY_OWNER")
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        citations.started(tree, Org())
    assert raised.value.message == "audit:citations cannot start"
    assert [str(e) for e in raised.value.exceptions] == [citations.OWNER_UNSET]


# The org listing is the population; a broken one resolves nothing.
def test_a_failed_listing_is_red(capfd: pytest.CaptureFixture[str], repo: Repo) -> None:
    """Gh could not list: nothing was resolved."""
    tree = repo(DOC)
    status = launcher.ended(lambda: citations.main([], net=Org(repos=None), top=tree))
    err = capfd.readouterr().err
    assert (
        1,
        f"{TASK}: could not enumerate org repos — nothing was resolved\n",
    ) == (status, err)


def test_an_empty_listing_is_red(capfd: pytest.CaptureFixture[str], repo: Repo) -> None:
    """Zero repositories is a broken walk, not clean docs."""
    tree = repo(DOC)
    status = launcher.ended(lambda: citations.main([], net=Org(repos=[]), top=tree))
    err = capfd.readouterr().err
    assert (
        1,
        (
            f"{TASK}: the org listing named zero repositories — the walk"
            " is\n  broken, not the docs, and nothing was resolved\n"
        ),
    ) == (status, err)


# Each citation form resolves against its own repository's tags.
CITING = (
    "Pinned at `.github@v1.24.1`, and `monumental-archive/stele@v0.2.2`;\n"
    "stele v0.16.0 too, and\n"
    "https://github.com/monumental-archive/stele/releases/tag/v0.3.0.\n"
    "Bare v9.9.9 is prose and is not walked.\n"
    "Run https://github.com/monumental-archive/stele/actions/runs/42 passed.\n"
)


def test_every_citation_resolving_passes_with_counts(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """Four release citations and one run, all live: the pass line."""
    org = Org(
        tags={".github": {"v1.24.1"}, "stele": {"v0.2.2", "v0.16.0", "v0.3.0"}},
        runs={"stele/42"},
    )
    tree = repo({"docs/b.md": CITING, **DOC})
    status = launcher.ended(lambda: citations.main([], net=org, top=tree))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert (
        f"{TASK}: 2 doc(s) walked, 4 org release citation(s) and 1 run URL(s)"
        " all resolve\n"
    ) == out
    assert sorted(a for a in org.asked if a.startswith("tags ")) == [
        f"tags {OWNER}/.github",
        f"tags {OWNER}/stele",
    ]


def test_a_missing_tag_and_a_dead_run_are_named(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """Each citation that resolves to nothing is a line of its own."""
    org = Org(tags={".github": {"v1.24.1"}, "stele": {"v0.2.2", "v0.3.0"}})
    tree = repo({"docs/a.md": CITING})
    status = launcher.ended(lambda: citations.main([], net=org, top=tree))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert (
        f"{TASK}: citations that resolve to nothing:\n"
        "  cited in docs/ as an org release, but no such tag in stele: v0.16.0\n"
        "  run URL cited in docs/ does not resolve:"
        " https://github.com/monumental-archive/stele/actions/runs/42\n" + TAIL
    ) == err


def test_a_version_resolves_against_its_own_repository(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """`.github@v0.2.2` is not satisfied by stele's v0.2.2."""
    org = Org(tags={".github": set(), "stele": {"v0.2.2"}})
    tree = repo({"docs/a.md": "At `.github@v0.2.2`.\n"})
    status = launcher.ended(lambda: citations.main([], net=org, top=tree))
    err = capfd.readouterr().err
    assert status == 1
    assert "no such tag in .github: v0.2.2" in err


def test_the_longer_name_wins_a_shared_prefix(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """`stele-lab@v1.0.0` is stele-lab's, never stele's."""
    org = Org(repos=["stele", "stele-lab"], tags={"stele-lab": {"v1.0.0"}})
    tree = repo({"docs/a.md": "At stele-lab@v1.0.0.\n"})
    status = launcher.ended(lambda: citations.main([], net=org, top=tree))
    out = capfd.readouterr().out
    assert status == 0
    assert "1 org release citation(s)" in out


def test_a_dot_in_a_name_is_literal(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """`.github` does not match `xgithub`."""
    tree = repo({"docs/a.md": "At xgithub@v1.0.0.\n"})
    status = launcher.ended(lambda: citations.main([], net=Org(), top=tree))
    out = capfd.readouterr().out
    assert status == 0
    assert "0 org release citation(s)" in out


# The canon guard, the task's once, now the command's (#2706).
def test_not_the_canon_skips(capfd: pytest.CaptureFixture[str], repo: Repo) -> None:
    """No tracked security/identity.toml: skipped, exit 0, nothing asked.

    Fails before: the command had no guard, and the task's shell held it.
    """
    org = Org()
    tree = repo(DOC, canon=False)
    status = launcher.ended(lambda: citations.main([], net=org, top=tree))
    assert (status, *capfd.readouterr()) == (
        0,
        f"{TASK}: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )
    assert org.asked == []


def test_an_untracked_identity_is_not_the_canon(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """The declaration on disk and untracked is no canon's (#2013)."""
    tree = repo(DOC, canon=False)
    (tree / "security").mkdir()
    (tree / "security" / "identity.toml").write_text("x\n")
    status = launcher.ended(lambda: citations.main([], net=Org(), top=tree))
    assert (status, capfd.readouterr().err) == (0, "")


# The leg's survivors, killed in this process (#1872).
STUB = """\
import json, os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write(os.environ["STUB_OUT"])
sys.exit(int(os.environ["STUB_RC"]))
"""


class Stub:
    """A stand-in gh and git that log their arguments and answer as told."""

    def __init__(
        self, root: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
    ) -> None:
        """Plant the stand-in as `root/bin/gh` and `root/bin/git`, alone on PATH."""
        self.monkeypatch = monkeypatch
        self.bin = root / "bin"
        for name in ("gh", "git"):
            store.plant(self.bin / name, f"#!{sys.executable}\n{STUB}")
        monkeypatch.setenv("PATH", str(self.bin))
        self.log = root / "log"
        monkeypatch.setenv("STUB_LOG", str(self.log))
        self.net = citations.Network()

    def serve(self, out: str, status: int = 0) -> None:
        """Have the stand-in print `out` and exit `status`."""
        self.monkeypatch.setenv("STUB_OUT", out)
        self.monkeypatch.setenv("STUB_RC", str(status))

    def asked(self) -> list[object]:
        """Read every argument list it was given, in order.

        Returns:
            One list per call.

        """
        return [decoded.load_json(line) for line in self.log.read_bytes().splitlines()]


@pytest.fixture
def stub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Stub:
    """Give a row its own stand-in.

    Returns:
        The stand-in.

    """
    return Stub(tmp_path, monkeypatch, store)


LISTING = ["api", f"orgs/{OWNER}/repos", "--paginate", "--jq", ".[].name"]


def test_the_listing_is_every_name_gh_prints(stub: Stub) -> None:
    """One ask, paginated; blank lines dropped."""
    stub.serve(".github\n\nstele\n")
    assert stub.net.org_repos(OWNER) == [".github", "stele"]
    assert stub.asked() == [LISTING]


@pytest.mark.parametrize("status", [1, 2])
def test_a_listing_gh_fails_is_none(status: int, stub: Stub) -> None:
    """Any failing exit is no listing, never an exception."""
    stub.serve(".github\n", status)
    assert stub.net.org_repos(OWNER) is None


def test_the_tags_are_the_release_refs_ls_remote_prints(stub: Stub) -> None:
    """Peeled refs and other refs name no tag."""
    sha = "0" * 40
    stub.serve(
        f"{sha}\trefs/tags/v1.0.0\n{sha}\trefs/tags/v1.0.0^{{}}\n"
        f"{sha}\trefs/tags/v2.1\n{sha}\trefs/heads/v3\n"
    )
    assert stub.net.repo_tags(OWNER, "stele") == {"v1.0.0", "v2.1"}
    url = f"https://github.com/{OWNER}/stele"
    assert stub.asked() == [["ls-remote", "--tags", url, "v[0-9]*"]]


def test_a_tag_listing_that_fails_is_no_tags(stub: Stub) -> None:
    """A failing ls-remote reads as no tags, never an exception."""
    stub.serve("", 128)
    assert stub.net.repo_tags(OWNER, "stele") == set()


@pytest.mark.parametrize("status", [0, 1, 2])
def test_a_run_resolves_when_gh_answers(
    status: int, stub: Stub, capfd: pytest.CaptureFixture[str]
) -> None:
    """Exit 0 alone resolves; gh's own output is kept off the stream."""
    stub.serve("42\n", status)
    assert stub.net.run_resolves(OWNER, "stele", "42") == (status == 0)
    endpoint = f"repos/{OWNER}/stele/actions/runs/42"
    assert stub.asked() == [["api", endpoint, "--jq", ".id"]]
    assert not capfd.readouterr().out


def test_gh_on_path_is_the_network(
    repo: Repo, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """No stand-in given: the gh PATH finds, under the environment's owner."""
    tree = repo(DOC)
    bin_dir = tree.parent / "bin"
    store.plant(bin_dir / "gh", "#!/bin/sh\n")
    monkeypatch.setenv("PATH", f"{bin_dir}:{support.environment()['PATH']}")
    texts, net, owner = citations.started(tree, None)
    assert (texts, type(net), owner) == ([*DOC.values()], citations.Network, OWNER)


def test_a_stand_in_is_the_network_with_no_gh(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row's own reads need no gh on PATH."""
    monkeypatch.setattr("shutil.which", support.answers_none)
    org = Org()
    tree = repo(DOC)
    assert citations.started(tree, org) == ([*DOC.values()], org, OWNER)


def test_the_org_is_asked_under_its_owner(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """The listing, the tags and the run, each under the owner."""
    org = Org(tags={"stele": {"v0.2.2"}}, runs={"stele/42"})
    run = f"https://github.com/{OWNER}/stele/actions/runs/42"
    tree = repo({"docs/a.md": f"At stele@v0.2.2, run {run}.\n"})
    status = launcher.ended(lambda: citations.main([], net=org, top=tree))
    assert (status, capfd.readouterr().err) == (0, "")
    want = [f"repos {OWNER}", f"tags {OWNER}/stele", f"run {OWNER}/stele/42"]
    assert org.asked == want


def test_a_doc_that_is_not_utf8_is_read(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """A byte that is not UTF-8 is replaced; its citations still resolve."""
    tree = repo(DOC)
    (tree / "docs/a.md").write_bytes(b"# A\n\xff at stele@v0.2.2\n")
    org = Org(tags={"stele": {"v0.2.2"}})
    status = launcher.ended(lambda: citations.main([], net=org, top=tree))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert "1 org release citation(s)" in out


def test_the_argv_handed_is_the_one_parsed(
    capfd: pytest.CaptureFixture[str], repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process's own arguments are not the command's."""
    monkeypatch.setattr(sys, "argv", ["belt", "--extra"])
    tree = repo(DOC)
    status = launcher.ended(lambda: citations.main([], net=Org(), top=tree))
    assert (status, capfd.readouterr().err) == (0, "")


def test_a_listing_that_is_not_utf8_is_refused(stub: Stub) -> None:
    """The org's or a repository's, garbled: a refusal, never a traceback."""
    stub.serve("\udcff\n")
    for asked in (
        lambda: stub.net.org_repos(OWNER),
        lambda: stub.net.repo_tags(OWNER, "stele"),
    ):
        with pytest.raises(
            decoded.UndecodableError, match=r"^not UTF-8: byte 0 cannot be decoded$"
        ):
            asked()


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        pytest.param("golangci-lint v2.1.0", [], id="a longer word"),
        pytest.param("x-t@v1.0.0", [], id="a longer name"),
        pytest.param("x.t v1.0.0", [], id="a longer name after a dot"),
        pytest.param("other/t@v1.0.0", [], id="another owner's"),
        pytest.param(f"x{OWNER}/t@v1.0.0", [], id="a longer owner's"),
        pytest.param(
            f"https://notgithub.com/{OWNER}/t/releases/tag/v1.0.0",
            [],
            id="another host's release",
        ),
        pytest.param("t@v1.0.0", [("t", "v1.0.0")], id="the name alone"),
        pytest.param("(`t v1.0.0`)", [("t", "v1.0.0")], id="in brackets"),
        pytest.param(f"{OWNER}/t@v1.0.0", [("t", "v1.0.0")], id="its owner's"),
        pytest.param(
            f"https://github.com/{OWNER}/t@v1.0.0", [("t", "v1.0.0")], id="by address"
        ),
        pytest.param(
            f"https://www.github.com/{OWNER}/t/releases/tag/v1.0.0",
            [("t", "v1.0.0")],
            id="a release page",
        ),
    ],
)
def test_a_name_never_begins_inside_a_longer_one(
    text: str, cited: list[tuple[str, str]]
) -> None:
    """A citation is of the whole name, under this owner or none."""
    assert citations.cited_pairs([text], OWNER, "t") == cited


@pytest.mark.parametrize(("host", "count"), [("github.com", 1), ("notgithub.com", 0)])
def test_a_run_of_another_host_is_no_run(host: str, count: int) -> None:
    """The host is read whole, as a name is."""
    text = f"https://{host}/{OWNER}/t/actions/runs/7"
    assert len(citations.cited_runs([text], OWNER)) == count


def test_a_doc_keeps_a_lone_carriage_return(repo: Repo) -> None:
    """The text walked is the file's, a byte that is no text replaced (#3679)."""
    tree = repo(DOC)
    (tree / "docs/a.md").write_bytes(b"a\rb \xff\n")
    texts, _, _ = citations.started(tree, Org())
    assert texts == ["a\rb \ufffd\n"]
