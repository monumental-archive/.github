"""Tests for regression_count.py, the fix-commit classifier (#1335).

Every row builds a real repository in a temporary directory, commits
into it, and asks the classifier what it sees: the classifier's input
is git history, so a hand-written diff would test a parser of a format
git never produces. A refusal (a shallow clone, a git that cannot
read) is ended as the launcher ends it (#2706).
"""

import os
import pathlib
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, launcher, tracked
from belt import regression_count as rc
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

# A git with no user or system config: no signing hook, no template,
# no default branch preference leaks in from the machine running this.
# Every inherited GIT_* goes too (#857): under the pre-push hook git
# exports GIT_DIR and friends, and a row would then read the real
# repository instead of the one it built.
# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:regression-tests"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


_GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


def run_git(cwd: pathlib.Path | str, *args: str) -> str:
    """Run git in `cwd`, failing the row if git fails.

    Returns:
        git's standard output.

    """
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


class Repo:
    """A throwaway repository the rows commit into."""

    def __init__(self, root: pathlib.Path) -> None:
        """Initialise an empty repository at `root` with one base commit."""
        self.root = root
        self.git("init", "--quiet", "--initial-branch=main")
        self.commit("chore: start", {"README.md": "start\n"})

    def git(self, *args: str) -> str:
        """Run git in the repository.

        Returns:
            git's standard output.

        """
        return run_git(self.root, *args)

    def commit(
        self,
        subject: str,
        files: dict[str, str] | None = None,
        *,
        delete: tuple[str, ...] = (),
    ) -> str:
        """Write `files`, delete `delete`, and commit with `subject`.

        Returns:
            The new commit's sha.

        """
        for name, content in (files or {}).items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            self.git("add", "--", name)
        for name in delete:
            self.git("rm", "--quiet", "--", name)
        self.git("commit", "--quiet", "--allow-empty", "-m", subject)
        return self.git("rev-parse", "HEAD").strip()

    def verdicts(self, **window: str) -> dict[str, tuple[str, str]]:
        """Classify every fix in the window.

        Returns:
            Subject -> (class, reason).

        """
        return {
            c.subject: (c.verdict, c.reason)
            for c in rc.measure(self.root, since=window.get("since"))
        }


class RepoCase:
    """A row with a fresh repository and an isolated git."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, env: support.Env
    ) -> None:
        """Isolate git's config, then build the repository."""
        self.make_env = env
        clean = self.make_env(MISE_TASK_NAME=TASK)
        isolated: dict[str, str] = {**clean, **_GIT_ENV}
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in isolated.items():
            monkeypatch.setenv(name, value)
        self.repo = Repo(pathlib.Path(str(tmp_path)))

    def assert_class(self, subject: str, want: str) -> None:
        """Assert the commit with `subject` landed in class `want`."""
        got = self.repo.verdicts()[subject]
        assert got[0] == want, f"{subject!r}: {got}"


@pytest.fixture
def repo_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> RepoCase:
    """Give each row its own RepoCase.

    Returns:
        The row's RepoCase.

    """
    return RepoCase(tmp_path, monkeypatch, env=env)


LANGUAGES: dict[str, tuple[str, str, str, str, dict[str, str]]] = {
    # language: (code file, code body, test file, test body,
    #            not-a-code-fix change)
    "python": (
        "tool/helper.py",
        "def f():\n    return 1\n",
        "tool/test_helper.py",
        "def test_f():\n    assert True\n",
        {"tool/requirements.lock": "pkg==2\n"},
    ),
    "go": (
        "cmd/main.go",
        "package main\nfunc f() int { return 1 }\n",
        "cmd/main_test.go",
        "package main\nfunc TestF(t *testing.T) {}\n",
        {"go.sum": "example.com/m v1.0.1 h1:x\n"},
    ),
    "rust": (
        "src/lib.rs",
        "pub fn f() -> u8 { 1 }\n",
        "tests/integration.rs",
        "#[test]\nfn f() {}\n",
        {"Cargo.lock": '[[package]]\nname = "x"\nversion = "2.0.0"\n'},
    ),
    "typescript": (
        "src/app.ts",
        "export const f = (): number => 1;\n",
        "src/app.test.ts",
        "test('f', () => {});\n",
        {"pnpm-lock.yaml": "lockfileVersion: '9.0'\n"},
    ),
    "javascript": (
        "lib/app.js",
        "export const f = () => 1;\n",
        "lib/app.spec.js",
        "it('f', () => {});\n",
        {"docs/usage.md": "how to\n"},
    ),
}


def test_each_class_in_each_language(repo_case: RepoCase) -> None:
    """Test added, no test, and not a code fix, per language."""
    for lang, (code, body, test, test_body, data) in LANGUAGES.items():
        repo_case.repo.commit(f"feat: add {lang}", {code: body})
        repo_case.repo.commit(
            f"fix: {lang} with test", {code: body + "# fixed\n", test: test_body}
        )
        repo_case.repo.commit(f"fix: {lang} without test", {code: body + "# again\n"})
        repo_case.repo.commit(f"fix: {lang} lockfile", data)
    got = {
        subject: verdict for subject, (verdict, _) in repo_case.repo.verdicts().items()
    }
    for lang in LANGUAGES:
        assert got[f"fix: {lang} with test"] == rc.TEST_ADDED
        assert got[f"fix: {lang} without test"] == rc.NO_TEST
        assert got[f"fix: {lang} lockfile"] == rc.NOT_CODE


@pytest.mark.parametrize("directory", ["tests", "testdata", "tests/fixtures"])
def test_test_directories(repo_case: RepoCase, directory: str) -> None:
    """Any path under tests/ or testdata/ is a test, fixtures included."""
    repo_case.repo.commit("feat: tool", {"tool/run.sh": "echo 1\n"})
    subject = f"fix: tool, with {directory}"
    repo_case.repo.commit(
        subject,
        {
            "tool/run.sh": f"echo {directory}\n",
            f"tool/{directory}/case.txt": "x\n",
        },
    )
    repo_case.assert_class(subject, rc.TEST_ADDED)


def test_fixtures_alone_is_not_a_test(repo_case: RepoCase) -> None:
    """A `fixtures` directory outside tests/ holds no tests (#1447).

    The row that fails before #1447: iiif-server's fixture-tool
    configuration, `tools/fixtures/mise.toml`, counted as a test.
    """
    repo_case.repo.commit("feat: tools", {"tools/fixtures/x.toml": "a = 1\n"})
    repo_case.repo.commit("fix: tool config", {"tools/fixtures/x.toml": "a = 2\n"})
    repo_case.assert_class("fix: tool config", rc.NO_TEST)


@pytest.mark.parametrize("attr", ["#[test]", "#[pg_test]", "#[tokio::test]"])
def test_rust_test_attribute_in_source(repo_case: RepoCase, attr: str) -> None:
    """An added `#[test]`-family line makes a `.rs` file a test."""
    repo_case.repo.commit("feat: lib", {"src/lib.rs": "pub fn f() -> u8 { 1 }\n"})
    subject = f"fix: f, held by {attr}"
    body = f"pub fn f() -> u8 {{ 2 }}\n{attr}\nfn t_{len(attr)}() {{}}\n"
    repo_case.repo.commit(subject, {"src/lib.rs": body})
    repo_case.assert_class(subject, rc.TEST_ADDED)


def test_rust_attribute_removed_is_not_a_test(repo_case: RepoCase) -> None:
    """Only an ADDED attribute line counts; deleting a test is not one."""
    repo_case.repo.commit(
        "feat: lib", {"src/lib.rs": "pub fn f() {}\n#[test]\nfn t() {}\n"}
    )
    repo_case.repo.commit("fix: drop the test", {"src/lib.rs": "pub fn f() { () }\n"})
    repo_case.assert_class("fix: drop the test", rc.NO_TEST)


def test_deleted_test_is_not_a_test_added(repo_case: RepoCase) -> None:
    """A fix that deletes a test file and changes code has no test."""
    repo_case.repo.commit(
        "feat: f", {"a.py": "x = 1\n", "test_a.py": "def test(): pass\n"}
    )
    repo_case.repo.commit(
        "fix: f, test dropped", {"a.py": "x = 2\n"}, delete=("test_a.py",)
    )
    repo_case.assert_class("fix: f, test dropped", rc.NO_TEST)


@pytest.mark.usefixtures("repo_case")
def test_dotfile_named_like_a_test_is_not_one() -> None:
    """`.test.yml` is a hidden config, not `x.test.yml`."""
    assert not rc.is_test_path(".test.yml")
    assert rc.is_test_path("a/b.test.yml")


def test_renovate_scopes(repo_case: RepoCase) -> None:
    """fix(deps) and fix(canon) are Renovate's, whatever they touch."""
    repo_case.repo.commit("fix(deps): update x", {"src/a.py": "x = 2\n"})
    repo_case.repo.commit("fix(canon): update canon", {"src/b.py": "y = 2\n"})
    got = repo_case.repo.verdicts()
    assert got["fix(deps): update x"] == (rc.NOT_CODE, "Renovate scope fix(deps)")
    assert got["fix(canon): update canon"][0] == rc.NOT_CODE


def test_other_scopes_are_not_renovate(repo_case: RepoCase) -> None:
    """A scope that only contains `deps` is an ordinary fix."""
    repo_case.repo.commit("fix(depsolver): x", {"src/a.py": "x = 2\n"})
    repo_case.assert_class("fix(depsolver): x", rc.NO_TEST)


def test_pin_only_change_to_code_file(repo_case: RepoCase) -> None:
    """A workflow whose only change is a SHA and its version comment."""
    old = "    uses: a/b@" + "1" * 40 + " # v1.2.3\n"
    new = "    uses: a/b@" + "2" * 40 + " # v1.3.0\n"
    repo_case.repo.commit("ci: add", {"wf.yml": "steps:\n" + old})
    repo_case.repo.commit("fix: bump the action", {"wf.yml": "steps:\n" + new})
    repo_case.assert_class("fix: bump the action", rc.NOT_CODE)


def test_pin_and_logic_is_code(repo_case: RepoCase) -> None:
    """A pin moved together with a changed line is a code change."""
    repo_case.repo.commit("ci: add", {"wf.yml": "a: v1.0.0\nb: on\n"})
    repo_case.repo.commit("fix: bump and change", {"wf.yml": "a: v1.1.0\nb: off\n"})
    repo_case.assert_class("fix: bump and change", rc.NO_TEST)


def test_docs_only(repo_case: RepoCase) -> None:
    """Prose is not code."""
    repo_case.repo.commit("fix: typo", {"README.md": "started\n"})
    assert repo_case.repo.verdicts()["fix: typo"] == (
        rc.NOT_CODE,
        "docs, lockfiles, data or pins only",
    )


def test_non_fix_types_are_not_counted(repo_case: RepoCase) -> None:
    """feat, chore, test and a revert of a fix are outside the count."""
    repo_case.repo.commit("feat: f", {"a.py": "1\n"})
    repo_case.repo.commit("test: f", {"test_a.py": "1\n"})
    repo_case.repo.commit('Revert "fix: f"', {"a.py": "2\n"})
    repo_case.repo.commit("fixup: f", {"a.py": "3\n"})
    assert repo_case.repo.verdicts() == {}


def test_merge_of_mixed_paths(repo_case: RepoCase) -> None:
    """A fix-typed merge is judged on its diff against the first parent."""
    repo_case.repo.git("switch", "--quiet", "-c", "topic")
    repo_case.repo.commit("wip: code", {"src/a.go": "package a\n"})
    repo_case.repo.commit("wip: test", {"src/a_test.go": "package a\n"})
    repo_case.repo.commit("wip: docs", {"docs/a.md": "a\n"})
    repo_case.repo.git("switch", "--quiet", "main")
    repo_case.repo.commit("chore: elsewhere", {"other.md": "o\n"})
    repo_case.repo.git(
        "merge", "--quiet", "--no-ff", "-m", "fix: merge the topic", "topic"
    )
    got = repo_case.repo.verdicts()
    subjects = set(got)
    want = {"fix: merge the topic"}
    assert subjects == want
    assert got["fix: merge the topic"] == (rc.TEST_ADDED, "src/a_test.go")


def test_merge_without_a_test(repo_case: RepoCase) -> None:
    """The same merge with code and docs only has no test."""
    repo_case.repo.git("switch", "--quiet", "-c", "topic")
    repo_case.repo.commit("wip: code", {"src/a.go": "package a\n", "docs/a.md": "a\n"})
    repo_case.repo.git("switch", "--quiet", "main")
    repo_case.repo.commit("chore: elsewhere", {"other.md": "o\n"})
    repo_case.repo.git(
        "merge", "--quiet", "--no-ff", "-m", "fix: merge the topic", "topic"
    )
    assert repo_case.repo.verdicts()["fix: merge the topic"] == (rc.NO_TEST, "src/a.go")


def test_empty_commit_is_listed(repo_case: RepoCase) -> None:
    """A fix with no diff is listed as unclassifiable, not dropped."""
    repo_case.repo.commit("fix: nothing at all")
    assert repo_case.repo.verdicts()["fix: nothing at all"] == (
        rc.UNCLASSIFIABLE,
        "empty diff",
    )


def test_unknown_path_is_listed(repo_case: RepoCase) -> None:
    """Paths no rule places, and nothing else, are unclassifiable, each named."""
    repo_case.repo.commit(
        "fix: the mystery",
        {"bin/frobnicate": "?\n", "bin/twiddle": "?\n", "NOTES.md": "n\n"},
    )
    assert repo_case.repo.verdicts()["fix: the mystery"] == (
        rc.UNCLASSIFIABLE,
        "no rule places bin/frobnicate, bin/twiddle",
    )


def test_unknown_beside_code_is_no_test(repo_case: RepoCase) -> None:
    """Code is enough to say "no test"; an unknown path ahead of it hides nothing."""
    repo_case.repo.commit("fix: both", {"bin/frobnicate": "?\n", "src/a.py": "x = 1\n"})
    assert repo_case.repo.verdicts()["fix: both"] == (rc.NO_TEST, "src/a.py")


@pytest.mark.usefixtures("repo_case")
def test_root_commit_is_classified() -> None:
    """A fix-typed first commit diffs against the empty tree."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        run_git(tmp, "init", "--quiet")
        (root / "a.py").write_text("x = 1\n")
        run_git(tmp, "add", "a.py")
        run_git(tmp, "commit", "--quiet", "-m", "fix: first")
        got = rc.measure(root)
    found = [(c.subject, c.verdict) for c in got]
    want = [("fix: first", rc.NO_TEST)]
    assert found == want


class Report(RepoCase):
    """The printed lists, the ratio, and the job summary."""


@pytest.fixture
def report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env) -> Report:
    """Give each row its own Report.

    Returns:
        The row's Report.

    """
    return Report(tmp_path, monkeypatch, env=env)


def test_empty_range_prints_no_fixes(
    report: Report, capfd: pytest.CaptureFixture[str]
) -> None:
    """A window with no fix commits says so and exits 0."""
    report.repo.commit("feat: something", {"a.py": "1\n"})
    status = rc.main(["--repo", str(report.repo.root), "--since", "2999-01-01"])
    out = capfd.readouterr().out
    assert status == 0
    assert "test added / (test added + no test) = no fixes" in out


@pytest.mark.usefixtures("report")
def test_branch_with_no_commits(capfd: pytest.CaptureFixture[str]) -> None:
    """A repository whose branch has no commits yet has no fixes."""
    with tempfile.TemporaryDirectory() as tmp:
        run_git(tmp, "init", "--quiet")
        status = rc.main(["--repo", tmp])
        out = capfd.readouterr().out
    assert status == 0
    assert "= no fixes" in out


def test_lists_and_ratio(report: Report, capfd: pytest.CaptureFixture[str]) -> None:
    """Every class is printed with its members, and the ratio below."""
    report.repo.commit("fix: a", {"a.py": "1\n", "test_a.py": "1\n"})
    report.repo.commit("fix: b", {"b.py": "1\n"})
    report.repo.commit("fix: c", {"c.py": "1\n"})
    report.repo.commit("fix: d", {"d.md": "1\n"})
    status = rc.main(["--repo", str(report.repo.root)])
    out = capfd.readouterr().out
    assert status == 0
    assert "== test added: 1\n" in out
    assert "== no test: 2\n" in out
    assert "== not a code fix: 1\n" in out
    assert "== unclassifiable: 0\n" in out
    assert "= 1 of 3 (33.3%)" in out


def test_summary_lists_only_recent_no_test(
    report: Report, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The summary carries the window's ratio and the recent fixes only."""
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T00:00:00Z")
    report.repo.commit("fix: old", {"old.py": "1\n"})
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    report.repo.commit("fix: new", {"new.py": "1\n"})
    report.repo.commit("fix: tested", {"t.py": "1\n", "test_t.py": "1\n"})
    with tempfile.TemporaryDirectory() as tmp:
        summary = pathlib.Path(tmp) / "summary.md"
        status = rc.main([
            "--repo",
            str(report.repo.root),
            "--since",
            "2019-01-01",
            "--recent",
            "2021-01-01",
            "--summary",
            str(summary),
        ])
        text = summary.read_text()
    assert status == 0
    assert "since 2019-01-01: **1 of 3 (33.3%)**" in text
    assert "fix: new" in text
    assert "fix: old" not in text
    assert "fix: tested" not in text


def test_shallow_clone_is_refused(
    report: Report, capfd: pytest.CaptureFixture[str]
) -> None:
    """A shallow clone cuts the window short; the ratio is not measured."""
    for i in range(3):
        report.repo.commit(f"fix: {i}", {f"{i}.py": "1\n"})
    with tempfile.TemporaryDirectory() as tmp:
        run_git(tmp, "clone", "--quiet", "--depth=1", f"file://{report.repo.root}", ".")
        status = launcher.ended(lambda: rc.main(["--repo", tmp]))
        err = capfd.readouterr().err
    assert status == 1
    assert err == (
        f"{TASK}: the clone is shallow, so the window is cut short and the"
        " ratio would be a guess; fetch full history\n"
    )


@pytest.mark.usefixtures("report")
def test_a_directory_that_is_no_repository_is_ended_at_1(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No git repository: git's words and 1, never a skip or "no fixes"."""
    with tempfile.TemporaryDirectory() as tmp:
        status = launcher.ended(lambda: rc.main(["--repo", tmp]))
        said = capfd.readouterr()
    assert (status, *said) == (
        1,
        "",
        (
            f"{TASK}: git could not say whether the clone is shallow (exit 128):"
            " fatal: not a git repository (or any of the parent directories): .git\n"
        ),
    )


def test_a_repository_git_refuses_to_read_is_ended_at_1(
    report: Report, capfd: pytest.CaptureFixture[str]
) -> None:
    """A repository is there and git will not read it: git's words and 1."""
    (report.repo.root / ".git" / "config").write_text("[core\n")
    status = launcher.ended(lambda: rc.main(["--repo", str(report.repo.root)]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{TASK}: git could not say whether the clone is shallow (exit 128):"
        " fatal: bad config line 1"
    )


@pytest.mark.parametrize(
    ("ref", "said"),
    [
        pytest.param("x\n", "say whether HEAD is on a branch", id="no id"),
        pytest.param(f"{'01' * 20}\n", "walk 'HEAD'", id="no such object"),
    ],
)
def test_a_broken_branch_is_ended_at_1(
    ref: str, said: str, report: Report, capfd: pytest.CaptureFixture[str]
) -> None:
    """A branch git cannot follow is not one with no commits."""
    (report.repo.root / ".git" / "refs" / "heads" / "main").write_text(ref)
    status = launcher.ended(lambda: rc.main(["--repo", str(report.repo.root)]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.startswith(f"{TASK}: git could not {said} (exit 128): fatal: ")


def test_a_detached_head_is_walked(repo_case: RepoCase) -> None:
    """HEAD on no branch names a commit: its history is the window's."""
    repo_case.repo.commit("fix: a", {"a.py": "1\n"})
    repo_case.repo.git("switch", "--quiet", "--detach")
    assert repo_case.repo.verdicts() == {"fix: a": (rc.NO_TEST, "a.py")}


def test_each_question_of_a_commit_is_refused_by_name(report: Report) -> None:
    """A git that will not read the repository: which question it left unanswered."""
    root = report.repo.root
    (root / ".git" / "config").write_text("[core\n")
    for ask, what in (
        (lambda: rc.empty_tree(root), "name the empty tree"),
        (lambda: rc.changes(root, "a", "b"), "list what b changed"),
        (lambda: rc.patch_of(root, "a", "b", "c.py"), "diff c.py in b"),
    ):
        with pytest.raises(
            tracked.GitUnanswerableError,
            match=rf"^git could not {what} \(exit 128\): fatal: bad config line 1 ",
        ):
            ask()


def test_the_working_directory_is_read_whatever_git_inherits(
    report: Report,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `--repo`: the directory's own repository, not GIT_DIR's (#857)."""
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "no-repository"))
    monkeypatch.chdir(report.repo.root)
    assert launcher.ended(lambda: rc.main([])) == 0
    assert not capfd.readouterr().err


@pytest.mark.usefixtures("repo_case")
def test_a_root_commit_is_judged_in_its_own_repository_format(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SHA-256: the empty tree is that repository's, wherever git is run from."""
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "sha256"
    root.mkdir()
    run_git(root, "init", "--quiet", "--object-format=sha256")
    (root / "a.py").write_text("1\n")
    run_git(root, "add", "--", "a.py")
    run_git(root, "commit", "--quiet", "-m", "fix: a")
    (found,) = rc.measure(root)
    assert (found.verdict, found.reason) == (rc.NO_TEST, "a.py")


def test_an_inherited_git_dir_does_not_outrank_the_repository_named(
    report: Report,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """GIT_DIR at another repository, as a hook exports it: `--repo` is read (#857)."""
    report.repo.commit("fix: here", {"a.py": "1\n"})
    other = Repo(tmp_path_factory.mktemp("other"))
    other.commit("fix: elsewhere", {"b.py": "1\n"})
    monkeypatch.setenv("GIT_DIR", str(other.root / ".git"))
    assert report.repo.verdicts() == {"fix: here": (rc.NO_TEST, "a.py")}


@pytest.mark.parametrize("rev", ["nowhere", "", "--all", "-1"])
def test_a_branch_git_cannot_walk_is_ended_at_1(
    rev: str, report: Report, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tip that names no commit: git's words as the one finding, status 1."""
    status = launcher.ended(
        lambda: rc.main(["--repo", str(report.repo.root), f"--rev={rev}"])
    )
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.startswith(f"{TASK}: git could not walk '{rev}' (exit 128): ")
    assert f"fatal: bad revision '{rev}'" in err


def test_the_summary_is_the_runner_s_when_none_is_named(
    report: Report, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With no --summary, the job summary the runner names is appended to."""
    report.repo.commit("fix: a", {"a.py": "1\n"})
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert rc.main(["--repo", str(report.repo.root)]) == 0
    assert summary.read_text().startswith("## Regression tests\n")


@pytest.mark.parametrize(
    ("path", "verdict"),
    [
        ("Dockerfile", rc.NO_TEST),
        ("pnpm-lock.yaml", rc.NOT_CODE),
        ("docs/LICENSE", rc.NOT_CODE),
        ("src/app.cts", rc.NO_TEST),
    ],
)
def test_a_name_or_suffix_places_a_path(
    repo_case: RepoCase, path: str, verdict: str
) -> None:
    """A name in the table places a path before its suffix does."""
    repo_case.repo.commit(f"fix: {path}", {path: "x\n"})
    repo_case.assert_class(f"fix: {path}", verdict)


@pytest.mark.usefixtures("repo_case")
def test_a_changed_first_character_is_not_a_pin() -> None:
    """Only the diff marker is cut from a line; the line is compared whole."""
    assert not rc.is_pin_only("@@ -1 +1 @@\n-xa = 1\n+a = 1\n")
    assert not rc.is_pin_only("@@ -1 +1 @@\n-a = 1\n+xa = 1\n")


# A patch is read by position (#2582): its headers come once, before the
# first `@@`, and every line after it is a hunk's.
PATCH_HEADER = "diff --git a/a.sql b/a.sql\n--- a/a.sql\n+++ b/a.sql\n"


@pytest.mark.usefixtures("repo_case")
def test_a_pin_moved_in_a_dash_comment_is_pin_only() -> None:
    """A removed `-- pinned` line reads `---` in the patch, and is text.

    Before #2582 both lines were dropped as headers, and the patch was
    neither pin-only nor anything.
    """
    hunk = (
        "@@ -1,2 +1,2 @@\n"
        " select 1;\n"
        "--- pinned postgres 16.1\n"
        "+-- pinned postgres 16.2\n"
    )
    assert rc.is_pin_only(PATCH_HEADER + hunk)


@pytest.mark.usefixtures("repo_case")
def test_a_pin_moved_in_a_plus_line_is_pin_only() -> None:
    """The `++` twin: removed and added text that starts `++`."""
    hunk = "@@ -1 +1 @@\n-++ pinned 1.2.3\n+++ pinned 1.2.4\n"
    assert rc.is_pin_only(PATCH_HEADER + hunk)


@pytest.mark.usefixtures("repo_case")
def test_a_patch_with_no_hunk_is_not_pin_only() -> None:
    """Headers alone: nothing removed or added."""
    assert not rc.is_pin_only(PATCH_HEADER)


def test_a_pin_in_a_dash_comment_is_not_a_code_fix(repo_case: RepoCase) -> None:
    """The probe #2582 ran: an SQL file whose pin moves inside `--`."""
    repo_case.repo.commit(
        "feat: sql", {"a.sql": "select 1;\n-- pinned postgres 16.1\n"}
    )
    repo_case.repo.commit(
        "fix: move the pin", {"a.sql": "select 1;\n-- pinned postgres 16.2\n"}
    )
    assert repo_case.repo.verdicts()["fix: move the pin"] == (
        rc.NOT_CODE,
        "docs, lockfiles, data or pins only",
    )


def test_a_merge_is_judged_on_its_diff_against_the_first_parent(
    repo_case: RepoCase,
) -> None:
    """A fix-typed merge that only moves a pin is not code.

    git prints no patch for a merge diffed against nothing, so the base
    is named.
    """
    repo_case.repo.commit("ci: add", {"wf.yml": "a: v1.0.0\n"})
    repo_case.repo.git("switch", "--quiet", "-c", "topic")
    repo_case.repo.commit("ci: bump", {"wf.yml": "a: v1.1.0\n"})
    repo_case.repo.git("switch", "--quiet", "main")
    repo_case.repo.commit("chore: elsewhere", {"other.md": "o\n"})
    repo_case.repo.git(
        "merge", "--quiet", "--no-ff", "-m", "fix: merge the bump", "topic"
    )
    assert repo_case.repo.verdicts()["fix: merge the bump"] == (
        rc.NOT_CODE,
        "docs, lockfiles, data or pins only",
    )


def test_a_pin_bump_is_judged_on_its_own_diff(repo_case: RepoCase) -> None:
    """A later change to the same file does not make the bump code."""
    repo_case.repo.commit("ci: add", {"wf.yml": "a: v1.0.0\nb: on\n"})
    repo_case.repo.commit("fix: bump", {"wf.yml": "a: v1.1.0\nb: on\n"})
    repo_case.repo.commit("ci: change", {"wf.yml": "a: v1.1.0\nb: off\n"})
    assert repo_case.repo.verdicts()["fix: bump"] == (
        rc.NOT_CODE,
        "docs, lockfiles, data or pins only",
    )


def test_each_path_is_judged_on_its_own_patch(repo_case: RepoCase) -> None:
    """A pin bump beside new code is not code; the new file is."""
    repo_case.repo.commit("ci: add", {"wf.yml": "a: v1.0.0\n"})
    repo_case.repo.commit(
        "fix: bump and add", {"wf.yml": "a: v1.1.0\n", "b.py": "x = 1\n"}
    )
    assert repo_case.repo.verdicts()["fix: bump and add"] == (rc.NO_TEST, "b.py")


def test_every_path_is_named(repo_case: RepoCase) -> None:
    """A reason lists each path that put the commit in its class."""
    repo_case.repo.commit("fix: code", {"a.py": "1\n", "b.py": "1\n"})
    repo_case.repo.commit("fix: tests", {"a_test.go": "1\n", "b_test.go": "1\n"})
    got = repo_case.repo.verdicts()
    assert got["fix: code"] == (rc.NO_TEST, "a.py, b.py")
    assert got["fix: tests"] == (rc.TEST_ADDED, "a_test.go, b_test.go")


def test_a_path_that_is_not_utf8_is_named_with_an_escape(
    repo_case: RepoCase,
) -> None:
    """A path that is not UTF-8 is still named, its bad bytes escaped."""
    blob = subprocess.run(
        ["git", "-C", str(repo_case.repo.root), "hash-object", "-w", "--stdin"],
        input="x\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    subprocess.run(
        [
            "git",
            "-C",
            str(repo_case.repo.root),
            "update-index",
            "--add",
            "--cacheinfo",
            f"100644,{blob},".encode() + b"name\xff.py",
        ],
        check=True,
    )
    repo_case.repo.git("commit", "--quiet", "-m", "fix: bytes")
    assert repo_case.repo.verdicts()["fix: bytes"] == (rc.NO_TEST, "name\\xff.py")


def test_a_patch_that_is_not_utf8_is_read(repo_case: RepoCase) -> None:
    """A file in another encoding: its pin is still seen to move alone."""
    script = repo_case.repo.root / "a.py"
    script.write_bytes(b"# \xe9 1.2.3\n")
    repo_case.repo.git("add", "a.py")
    repo_case.repo.commit("feat: a")
    script.write_bytes(b"# \xe9 1.2.4\n")
    repo_case.repo.git("add", "a.py")
    repo_case.repo.commit("fix: move the pin")
    assert repo_case.repo.verdicts()["fix: move the pin"][0] == rc.NOT_CODE


def test_a_subject_that_is_not_utf8_is_read_with_an_escape(
    repo_case: RepoCase,
) -> None:
    """A byte that is no text in a commit's message: named, never a traceback.

    `git commit` writes such a message as UTF-8, so the object is made.
    """
    sha = repo_case.repo.commit("fix: @", {"a.py": "1\n"})
    written = repo_case.repo.git("cat-file", "commit", sha).encode()
    made = subprocess.run(
        ["git", "hash-object", "-t", "commit", "-w", "--stdin"],
        cwd=repo_case.repo.root,
        input=written.replace(b"fix: @", b"fix: \xff"),
        capture_output=True,
        check=True,
    )
    repo_case.repo.git("reset", "--quiet", "--hard", made.stdout.decode().strip())
    assert list(repo_case.repo.verdicts()) == ["fix: \\xff"]


def test_a_subject_is_read_whole(repo_case: RepoCase) -> None:
    """A subject holding git's field separator is not cut at it."""
    repo_case.repo.commit("fix: a\x1fb", {"a.py": "1\n"})
    assert list(repo_case.repo.verdicts()) == ["fix: a\x1fb"]


def test_the_window_and_the_branch_are_git_s(
    repo_case: RepoCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--since, --until and the branch tip are git's, each commit whole.

    The branch is named like a file in the work tree, so git must be
    told which it is.
    """
    repo_case.repo.git("switch", "--quiet", "-c", "topic")
    for date in ("2020-01-01", "2021-01-01", "2022-01-01"):
        monkeypatch.setenv("GIT_COMMITTER_DATE", f"{date}T00:00:00Z")
        repo_case.repo.commit(f"fix: {date}", {f"{date}.py": "1\n"})
    mid = repo_case.repo.git("rev-parse", "HEAD~1").strip()
    repo_case.repo.git("switch", "--quiet", "main")
    repo_case.repo.commit("chore: a file named like the branch", {"topic": "t\n"})
    got = rc.measure(
        repo_case.repo.root, "topic", since="2020-06-01", until="2021-06-01"
    )
    assert got == [
        rc.Commit(mid, "2021-01-01", "fix: 2021-01-01", rc.NO_TEST, "2021-01-01.py")
    ]


def commit_of(verdict: str, letter: str = "a") -> rc.Commit:
    """Make a Commit in one class, its id and date from one letter.

    Returns:
        The commit.

    """
    return rc.Commit(
        letter * 40, f"2026-01-0{ord(letter) - 96}", f"fix: {letter}", verdict, "r"
    )


@pytest.mark.usefixtures("repo_case")
@pytest.mark.parametrize(
    ("verdicts", "want"),
    [
        ((), "no fixes"),
        ((rc.NOT_CODE, rc.UNCLASSIFIABLE), "no fixes"),
        ((rc.TEST_ADDED, rc.NO_TEST), "1 of 2 (50.0%)"),
        ((rc.TEST_ADDED, rc.TEST_ADDED, rc.NO_TEST), "2 of 3 (66.7%)"),
    ],
)
def test_the_ratio(verdicts: tuple[str, ...], want: str) -> None:
    """Test added over test added and no test; nothing else counts."""
    assert rc.ratio_text([commit_of(v) for v in verdicts]) == want


@pytest.mark.usefixtures("repo_case")
def test_the_text_report() -> None:
    """Each class with its members, then the window's ratio."""
    commits = [commit_of(rc.TEST_ADDED, "a"), commit_of(rc.NO_TEST, "b")]
    assert rc.text_report(commits, "since then") == (
        "== test added: 1\n"
        "  aaaaaaaaaaaa 2026-01-01 fix: a  [r]\n"
        "== no test: 1\n"
        "  bbbbbbbbbbbb 2026-01-02 fix: b  [r]\n"
        "== not a code fix: 0\n"
        "== unclassifiable: 0\n"
        "regression-count: since then: test added / (test added + no test)"
        " = 1 of 2 (50.0%)\n"
    )


@pytest.mark.usefixtures("repo_case")
def test_the_summary_report() -> None:
    """The window's ratio, then the recent fixes to look at, by class."""
    commits = [commit_of(rc.TEST_ADDED, "a"), commit_of(rc.NO_TEST, "b")]
    recent = [commit_of(rc.NO_TEST, "b"), commit_of(rc.TEST_ADDED, "c")]
    assert rc.summary_report(commits, recent, "since then", "since now") == (
        "## Regression tests\n"
        "\n"
        "Fixes with a test, since then: **1 of 2 (50.0%)**.\n"
        "\n"
        "`fix` commits classed **no test**, since now: 1\n"
        "\n"
        "- `bbbbbbbbbbbb` 2026-01-02 fix: b\n"
        "\n"
        "`fix` commits classed **unclassifiable**, since now: 0\n"
        "\n"
    )


def test_the_whole_history_of_the_working_directory(
    report: Report, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no options, the repository is the working directory's."""
    report.repo.commit("fix: a", {"a.py": "1\n"})
    monkeypatch.chdir(report.repo.root)
    status = rc.main([])
    out = capfd.readouterr().out
    assert status == 0
    assert out.endswith(
        "regression-count: all history: test added / (test added + no test)"
        " = 0 of 1 (0.0%)\n"
    )


def test_the_summary_reads_the_window_when_no_recent_is_named(
    report: Report, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Without --recent the summary lists the window's fixes."""
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T00:00:00Z")
    report.repo.commit("fix: old", {"old.py": "1\n"})
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2022-01-01T00:00:00Z")
    report.repo.commit("fix: new", {"new.py": "1\n"})
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2024-01-01T00:00:00Z")
    report.repo.commit("fix: later", {"later.py": "1\n"})
    summary = tmp_path / "summary.md"
    argv = ["--repo", str(report.repo.root), "--since", "2021-01-01"]
    argv += ["--until", "2023-01-01", "--summary", str(summary)]
    assert rc.main(argv) == 0
    text = summary.read_text()
    assert "Fixes with a test, since 2021-01-01: **0 of 1 (0.0%)**." in text
    assert "classed **no test**, since 2021-01-01: 1\n" in text
    assert "fix: new" in text


def test_the_recent_fixes_keep_the_window_s_end(
    report: Report, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """--until bounds the recent list as it bounds the window."""
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2022-01-01T00:00:00Z")
    report.repo.commit("fix: new", {"new.py": "1\n"})
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2024-01-01T00:00:00Z")
    report.repo.commit("fix: later", {"later.py": "1\n"})
    summary = tmp_path / "summary.md"
    argv = ["--repo", str(report.repo.root), "--recent", "2021-01-01"]
    argv += ["--until", "2023-01-01", "--summary", str(summary)]
    assert rc.main(argv) == 0
    text = summary.read_text()
    assert "classed **no test**, since 2021-01-01: 1\n" in text
    assert "fix: later" not in text


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(b"a \f1.2.3 b\n", b"a \f1.2.4 c\n", id="after a form feed"),
        pytest.param(b"# \xe9 1.2.3\n", b"# \xe8 1.2.4\n", id="a byte no text holds"),
        pytest.param(b"if x:\n    y = 1\n", b"if x:\ny = 1\n", id="indentation"),
    ],
)
def test_a_change_beside_a_pin_is_code_wherever_it_is(
    repo_case: RepoCase, before: bytes, after: bytes
) -> None:
    """Whatever moved but a pin is a change in behaviour."""
    script = repo_case.repo.root / "a.py"
    for subject, text in (("feat: a", before), ("fix: a", after)):
        script.write_bytes(text)
        repo_case.repo.git("add", "a.py")
        repo_case.repo.commit(subject)
    assert repo_case.repo.verdicts()["fix: a"] == (rc.NO_TEST, "a.py")


def test_a_pin_alone_moves_in_an_indented_line(repo_case: RepoCase) -> None:
    """The indentation stands, and the pin beside it is blanked."""
    repo_case.repo.commit("feat: a", {"a.yml": "a:\n    b: 1.2.3\n"})
    repo_case.repo.commit("fix: a", {"a.yml": "a:\n    b: 1.2.4\n"})
    repo_case.assert_class("fix: a", rc.NOT_CODE)


def test_an_attribute_in_a_line_adds_no_test(repo_case: RepoCase) -> None:
    """A form feed ends no line: the `+#[test]` after it is text."""
    repo_case.repo.commit("feat: a", {"a.rs": "// a\n"})
    repo_case.repo.commit("fix: a", {"a.rs": "// a\f+#[test]\n"})
    repo_case.assert_class("fix: a", rc.NO_TEST)


def test_a_pin_moved_in_a_file_whose_name_is_not_utf8_is_not_code(
    repo_case: RepoCase,
) -> None:
    """Git is asked for the file by the bytes of its name."""
    root = str(repo_case.repo.root)
    for subject, text in (("feat: a", "a: 1.2.3\n"), ("fix: a", "a: 1.2.4\n")):
        blob = subprocess.run(
            ["git", "-C", root, "hash-object", "-w", "--stdin"],
            input=text,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        entry = f"100644,{blob},".encode() + b"name\xff.yml"
        subprocess.run(
            ["git", "-C", root, "update-index", "--add", "--cacheinfo", entry],
            check=True,
        )
        repo_case.repo.git("commit", "--quiet", "-m", subject)
    repo_case.assert_class("fix: a", rc.NOT_CODE)


def test_an_empty_tree_whose_id_is_not_utf8_is_refused() -> None:
    """Git's answer is read by the belt's one rule (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        rc.empty_tree(pathlib.Path())
