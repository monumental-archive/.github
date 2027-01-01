"""Table tests for lint:go-fuzz-seeds: belt/go_fuzz_seeds.py (#1413, #2191).

Each row calls the command's `main` in process, standing in a planted
git checkout. `go` is a stub (the canon pins no Go): it answers `test
-list` with the listing planted in the module directory, logs every call
with the directory it ran in, and answers the run with the planted
outcome. Each row asserts the calls, so a row cannot pass by stopping
somewhere else.

The listings are measured, never written by hand: go 1.27.4's
`go test -list '^Fuzz' ./...` in a scratch module of five packages, a
fuzz target in an internal test package (a), one in an external
`package b_test` (b), tests with no target (c), no test files (d), and
a target behind a build tag the run does not set (e). The toolchain
prints a package's matching names, then that package's `ok` line; a
package with no test files prints `?` and nothing else; the tagged
target is not listed, exactly as `go test` without the tag would not
build it. Timings are kept as measured: they are not parsed.

Fails before #1413 (the run was `./...`, whatever the listing said)
and passes after: `test_runs_only_the_packages_that_declare_a_target`.

A tree that tracks no go.mod is the command's skip (#2706). Each row
ends the command as the launcher does, so a refusal is its one finding.
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher
from belt import go_fuzz_seeds as command
from belt.no_repository import NO_REPOSITORY
from tests.support import shared as support
from tests.support import standins
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


BASH = support.tool("bash")
# A scratch repository must not inherit the caller's git: under a hook,
# GIT_DIR and GIT_INDEX_FILE point every `git` at the repository being
# pushed, and the planted go.mod would be staged into the canon's index.
GIT_ISOLATED = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}

# `cat` for the stub and `git` for the belt, linked into a PATH of its
# own so the go-missing row can leave go off it on any machine.
TOOLS = ("cat", "git")

# Stands in for go. `test -list` prints the planted listing and exits
# with the planted status; the run prints a seed failure naming each
# package when one is planted, as `go test` does. Anything else is red.
GO_STUB = """#!{bash}
printf '%s|%s\\n' "${PWD}" "$*" >> "${PLANT_LOG}"
printf '%s\\n' "${GIT_DIR:-}" "${GIT_INDEX_FILE:-}" >> "${PLANT_LOG}.git"
case "$1 ${2:-}" in
  "test -list")
    cat .listing
    exit "$(cat .list-status 2> /dev/null || echo 0)"
    ;;
  "test -race")
    if [[ -f .seed-fails ]]; then
      for p in "${@:5}"; do
        printf -- '--- FAIL: FuzzA (0.00s)\\nFAIL\\t%s\\t0.312s\\n' "${p}"
      done
      echo FAIL
      exit 1
    fi
    for p in "${@:5}"; do printf 'ok  \\t%s\\t0.312s\\n' "${p}"; done
    ;;
  *) exit 99 ;;
esac
"""

# go 1.27.4, byte for byte: the five-package module described above.
FIVE = (
    "FuzzA\n"
    "ok  \texample.com/probe/a\t0.601s\n"
    "FuzzB\n"
    "ok  \texample.com/probe/b\t0.843s\n"
    "ok  \texample.com/probe/c\t1.443s\n"
    "?   \texample.com/probe/d\t[no test files]\n"
    "?   \texample.com/probe/e\t[no test files]\n"
)
# The same toolchain on a module with tests and no target.
NONE = "ok  \texample.com/probe/c\t1.443s\n?   \texample.com/probe/d\t[no test files]\n"
# go 1.27.4 with a test file that does not compile in c, stdout only:
# the listing exits 1 and the package that failed is absent from it.
BROKEN = (
    "FAIL\texample.com/probe/c [setup failed]\n"
    "FuzzA\n"
    "ok  \texample.com/probe/a\t0.222s\n"
    "?   \texample.com/probe/d\t[no test files]\n"
    "FAIL\n"
)

# FIVE's lines, composed: a package with tests and no target (a) sorts
# before one with a target (b), so an `ok` line comes before any name.
LATE = "ok  \texample.com/probe/a\t1.443s\nFuzzB\nok  \texample.com/probe/b\t0.843s\n"

# Names with no `ok` line after them, which no toolchain prints: planted.
UNOWNED = "FuzzA\nFuzzB\n?   \texample.com/probe/d\t[no test files]\n"

LIST = "test -list ^Fuzz ./..."
RUN = "test -race -run ^Fuzz"

SKIPPED = "lint:go-fuzz-seeds: no Go fuzz targets, skipped\n"
NO_MOD = "lint:go-fuzz-seeds: no go.mod tracked, skipped\n"
NO_GO = f"lint:go-fuzz-seeds: {standins.unasked('go')}\n"


class GoFuzzSeeds:
    """lint:go-fuzz-seeds runs exactly the packages the listing names."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        store: standins.Store,
    ) -> None:
        """Plant an empty git checkout, the go stub, and the tool links."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.make_env = env
        self.root = tmp_path / "tree"
        self.root.mkdir()
        self.git("init", "-q")
        self.tools = tmp_path / "tools"
        self.tools.mkdir()
        for tool in TOOLS:
            (self.tools / tool).symlink_to(support.tool(tool))
        self.stubs = tmp_path / "stubs"
        store.toolchain(self.stubs / "go", GO_STUB.replace("{bash}", BASH))
        self.log = self.stubs / "calls.log"

    def git(self, *args: str) -> None:
        """Run git in the planted checkout."""
        subprocess.run(
            ["git", *args], cwd=self.root, env=self.make_env(**GIT_ISOLATED), check=True
        )

    def module(self, rel: str, listing: str, *, status: int = 0) -> Path:
        """Track a go.mod at `rel` and plant what go lists there.

        Returns:
            The module directory.

        """
        d = self.root / rel
        d.mkdir(parents=True, exist_ok=True)
        (d / "go.mod").write_text("module example.com/probe\n")
        (d / ".listing").write_text(listing)
        if status:
            (d / ".list-status").write_text(f"{status}\n")
        self.git("add", str(d / "go.mod"))
        return d

    def run_lint(self, *, with_go: bool = True) -> tuple[int, str, str, list[str]]:
        """Call the command in the planted checkout, as its task does.

        Returns:
            Exit status, stdout, stderr, and the go calls as `dir|args`
            with the dir relative to the checkout.

        """
        path = [str(self.tools)]
        if with_go:
            path.insert(0, str(self.stubs))
        env = self.make_env(**GIT_ISOLATED) | {
            "PATH": os.pathsep.join(path),
            "PLANT_LOG": str(self.log),
            "MISE_TASK_NAME": "lint:go-fuzz-seeds",
            "ORG_FINDINGS": "",
        }
        for name, value in env.items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.chdir(self.root)
        code = launcher.ended(lambda: command.main([]))
        out, err = self.capfd.readouterr()
        calls = [
            line.replace(f"{self.root}/", "").replace(str(self.root), ".")
            for line in (self.log.read_text().splitlines() if self.log.exists() else [])
        ]
        return code, out, err, calls


@pytest.fixture
def go_fuzz_seeds(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> GoFuzzSeeds:
    """Give each row its own GoFuzzSeeds.

    Returns:
        The row's GoFuzzSeeds.

    """
    return GoFuzzSeeds(
        tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store
    )


def test_runs_only_the_packages_that_declare_a_target(
    go_fuzz_seeds: GoFuzzSeeds,
) -> None:
    """Two of five packages declare targets: exactly those two run."""
    go_fuzz_seeds.module(".", FIVE)
    code, out, err, calls = go_fuzz_seeds.run_lint()
    assert code == 0, err
    assert calls == [
        f".|{LIST}",
        f".|{RUN} example.com/probe/a example.com/probe/b",
    ]
    assert out.endswith(
        "lint:go-fuzz-seeds: 2 target(s) built, seed corpora clean\n"
    ), out


def test_go_is_given_git_s_variables_naming_no_repository(
    go_fuzz_seeds: GoFuzzSeeds,
) -> None:
    """The listing runs the test programs as the replay does (#3943)."""
    go_fuzz_seeds.module(".", FIVE)
    code, _, err, calls = go_fuzz_seeds.run_lint()
    assert code == 0, err
    given = go_fuzz_seeds.log.with_name("calls.log.git").read_text().splitlines()
    assert given == [*NO_REPOSITORY.values()] * len(calls)


def test_each_module_runs_its_own_packages_in_its_own_directory(
    go_fuzz_seeds: GoFuzzSeeds,
) -> None:
    """A module with no target is listed and skipped; the other runs."""
    go_fuzz_seeds.module(".", NONE)
    go_fuzz_seeds.module("tools/gen", FIVE)
    code, out, err, calls = go_fuzz_seeds.run_lint()
    assert code == 0, err
    assert calls == [
        f".|{LIST}",
        f"tools/gen|{LIST}",
        f"tools/gen|{RUN} example.com/probe/a example.com/probe/b",
    ]
    assert out.endswith("2 target(s) built, seed corpora clean\n"), out


def test_no_fuzz_target_skips(
    go_fuzz_seeds: GoFuzzSeeds, flushed: Callable[[], support.Flushed]
) -> None:
    """Tests but no target: listed, never run, skipped as before."""
    go_fuzz_seeds.module(".", NONE)
    said = flushed()
    code, out, err, calls = go_fuzz_seeds.run_lint()
    assert (code, out, err) == (0, "", "")
    assert said.at == [said.getvalue()] == [SKIPPED]
    assert calls == [f".|{LIST}"]


def test_a_failing_seed_is_red_and_names_the_package(
    go_fuzz_seeds: GoFuzzSeeds,
) -> None:
    """A seed that fails reds the task, go's FAIL line and ours naming it."""
    d = go_fuzz_seeds.module(".", FIVE)
    (d / ".seed-fails").write_text("")
    code, out, err, calls = go_fuzz_seeds.run_lint()
    assert code == 1
    assert "FAIL\texample.com/probe/a\t" in out
    assert err == (
        "lint:go-fuzz-seeds: a seed corpus failed in . — packages run: "
        "example.com/probe/a example.com/probe/b\n"
    )
    assert calls[-1] == f".|{RUN} example.com/probe/a example.com/probe/b"


def test_a_listing_that_fails_is_red_not_a_shorter_list(
    go_fuzz_seeds: GoFuzzSeeds,
) -> None:
    """A package whose tests do not compile cannot drop out of the run."""
    go_fuzz_seeds.module(".", BROKEN, status=1)
    code, _out, err, calls = go_fuzz_seeds.run_lint()
    assert code == 1
    assert err == (
        BROKEN + "lint:go-fuzz-seeds: go test -list failed in . — "
        "the fuzz targets cannot be enumerated\n"
    )
    assert calls == [f".|{LIST}"]


def test_go_missing_with_go_mod_tracked_is_refused(go_fuzz_seeds: GoFuzzSeeds) -> None:
    """The existing refusal, unchanged."""
    go_fuzz_seeds.module(".", FIVE)
    code, out, err, calls = go_fuzz_seeds.run_lint(with_go=False)
    assert (code, out, err, calls) == (1, "", NO_GO, [])


@pytest.mark.parametrize("with_go", [True, False])
def test_no_go_mod_skips(go_fuzz_seeds: GoFuzzSeeds, *, with_go: bool) -> None:
    """No module tracked: the task's skip line, before go is asked or needed."""
    code, out, err, calls = go_fuzz_seeds.run_lint(with_go=with_go)
    assert (code, out, err, calls) == (0, NO_MOD, "", [])


def test_targets_no_package_line_owns_are_red(go_fuzz_seeds: GoFuzzSeeds) -> None:
    """Names with no `ok` line after them: printed, red, and nothing run."""
    go_fuzz_seeds.module(".", UNOWNED)
    code, out, err, calls = go_fuzz_seeds.run_lint()
    assert (code, out) == (1, "")
    assert err == (
        UNOWNED + "lint:go-fuzz-seeds: 2 target(s) listed in . but no package line owns"
        " them\n"
    )
    assert calls == [f".|{LIST}"]


def test_targets_in_every_module_are_counted(go_fuzz_seeds: GoFuzzSeeds) -> None:
    """Green counts the targets of every module, not the last one's."""
    go_fuzz_seeds.module(".", FIVE)
    go_fuzz_seeds.module("tools/gen", FIVE)
    code, out, err, _calls = go_fuzz_seeds.run_lint()
    assert (code, err) == (0, "")
    assert out.endswith(
        "\nlint:go-fuzz-seeds: 4 target(s) built, seed corpora clean\n"
    ), out


def test_a_package_before_the_first_target_is_not_run(
    go_fuzz_seeds: GoFuzzSeeds,
) -> None:
    """An `ok` line with no name above it owns nothing."""
    go_fuzz_seeds.module(".", LATE)
    code, _out, err, calls = go_fuzz_seeds.run_lint()
    assert code == 0, err
    assert calls == [f".|{LIST}", f".|{RUN} example.com/probe/b"]


def test_a_listing_that_fails_raises_its_refusal(
    go_fuzz_seeds: GoFuzzSeeds, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The module's listing fails: printed, and the refusal names the module."""
    go_fuzz_seeds.module(".", BROKEN, status=1)
    paths = (go_fuzz_seeds.stubs, go_fuzz_seeds.tools)
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, paths)))
    monkeypatch.setenv("PLANT_LOG", str(go_fuzz_seeds.log))
    monkeypatch.chdir(go_fuzz_seeds.root)
    with pytest.raises(findings.RefusedError) as refused:
        command.module(".")
    said = refused.value
    assert (str(said), said.subject, said.detail, said.status) == (
        "go test -list failed in . — the fuzz targets cannot be enumerated",
        "",
        (),
        1,
    )
    assert go_fuzz_seeds.capfd.readouterr().err == BROKEN


def test_a_listing_that_is_no_utf_8_is_shown_or_refused() -> None:
    """Shown where go failed, refused where its targets are read (#3664)."""
    with (
        answering(lambda _: Answer(1, b"\xff\n")) as tools,
        pytest.raises(findings.RefusedError, match=r"^go test -list failed in \. "),
    ):
        command.module(".")
    assert tools.err == "\\xff\n"
    with (
        answering(lambda _: Answer(0, b"\xff\n")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        command.module(".")
