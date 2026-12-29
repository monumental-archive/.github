"""Unit rows for fix:badges and lint:badges, `belt badges` (#2191, #2706).

Each row plants a git tree and calls the command's `main` in this
process, ended as the launcher ends it, or one of its readers, and
asserts the exit status and every line printed: each half's skips,
each refusal with its message, each shield's branch, the splice, the
drift and the stray shield. A red row asserts the message, not only
the status: a planted row scored on exit alone can pass for the wrong
reason (#650).

The policy and the identity are the canon's own, read through the
package, except where a row plants a damaged one. The stubs are built
here, holding the lines the module reads; that the canon's templates
hold them too is tests/repo/test_badges.py's.
"""

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import badges, findings, identity, launcher, project_licence

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

FIX = "fix:badges"
LINT = "lint:badges"
DB = "monumental-archive-db"
ORG = "https://github.com/monumental-archive"

PUBLISH = ".github/workflows/publish.yml"
SELF_PUBLISH = ".github/workflows/self-publish.yml"
# Where the canon's policy puts a continuous publisher's stub, and its call.
CONTINUOUS = ".github/workflows/continuous.yml"
CONTINUOUS_STUB = (
    "jobs:\n  publish:\n"
    "    uses: monumental-archive/.github/.github/workflows/continuous.yml@v1\n"
    "    with:\n      smoke-test: scripts/image-smoke.sh\n"
)
NO_LOCATION = 'version = 1\n[[annotations]]\npath = "**"\n'

README = f"# {DB}\n\n{badges.BEGIN}\nstale\n{badges.END}\n\nProse.\n"
DOTS = "%E2%97%8F%20%E2%97%8F%20"
EMPTY = "%E2%97%8B"
FULL = "%E2%97%8F"
BP_PENDING = (
    "<!-- pending (human step): OpenSSF Best Practices — answer the form from"
    " docs/best-practices.md, then set 'bestpractices <BP_ID>' in .badge-states"
    " and re-run fix:badges -->"
)
REUSE_PENDING = (
    "<!-- pending (human step): REUSE — register at"
    " https://api.reuse.software/register (no account: name, email, project"
    " URL, confirmation link), then set 'reuse registered' in .badge-states"
    " and re-run fix:badges -->"
)
LICENCE = "[![license](https://img.shields.io/badge/license-0BSD-blue)](LICENSES/)"
FAIR_NONE = (
    "[![fair-software](https://img.shields.io/badge/fair--software.eu-"
    f"{DOTS}{EMPTY}%20{EMPTY}%20{EMPTY}-orange)](https://fair-software.eu)"
)
# What a tree holding nothing but REUSE.toml renders.
BARE = [BP_PENDING, REUSE_PENDING, LICENCE, FAIR_NONE]


def reuse_with(*expressions: str, repo: str = DB) -> str:
    """Return a REUSE.toml for a repository with these annotations.

    Returns:
        The file's text, one annotation per expression.

    """
    head = f'version = 1\nSPDX-PackageDownloadLocation = "{ORG}/{repo}"\n'
    return head + "".join(
        f'\n[[annotations]]\npath = "p{i}/**"\nSPDX-License-Identifier = "{e}"\n'
        for i, e in enumerate(expressions)
    )


def publish(classes: str, extra: str = "") -> str:
    """Build a publish stub declaring these classes.

    Returns:
        The stub's text, `extra` after its `classes:` line.

    """
    return (
        "jobs:\n  publish:\n"
        "    uses: monumental-archive/.github/.github/workflows/publish.yml@v1\n"
        "    with:\n      # Comma-separated.\n"
        f"      classes: {classes}\n{extra}"
    )


def published(files: dict[str, str]) -> dict[str, str]:
    """Render a row's files, its PUBLISH entry the classes the stub declares.

    Returns:
        The files, PUBLISH's text a publish stub.

    """
    return {
        rel: publish(text) if rel == PUBLISH else text for rel, text in files.items()
    }


def ghcr(img: str) -> str:
    """Build the ghcr shield line rendered for one image.

    Returns:
        The markdown line.

    """
    esc = img.replace("-", "--")
    return (
        f"[![ghcr {img}](https://img.shields.io/badge/ghcr.io-"
        f"monumental--archive%2F{esc}-blue)]"
        f"(https://github.com/orgs/monumental-archive/packages/container/"
        f"package/{img})"
    )


class Planted:
    """A planted git tree the command stands in."""

    def __init__(self, tree: Path, env: support.Env) -> None:
        """Plant a repository holding a REUSE.toml and a marked README."""
        self.tree = tree
        self.env = env()
        self.git("init", "-q")
        self.write("REUSE.toml", reuse_with("0BSD"))
        self.write("README.md", README)

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=self.env, capture_output=True, check=True
        )

    def write(self, rel: str, text: str, *, track: bool = True) -> None:
        """Write one file, tracked unless asked otherwise."""
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if track:
            self.git("add", "--", rel)

    def plant(self, files: dict[str, str], untracked: tuple[str, ...] = ()) -> None:
        """Write several files, those named in `untracked` untracked."""
        for rel, text in files.items():
            self.write(rel, text, track=rel not in untracked)

    def read(self, rel: str) -> str:
        """Read one planted file.

        Returns:
            Its text.

        """
        return (self.tree / rel).read_text()


@pytest.fixture
def planted(
    tmp_path: Path,
    env: support.Env,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own tree, stood in, as fix:badges.

    Returns:
        The row's Planted.

    """
    as_task(FIX)
    tree = tmp_path / "tree"
    tree.mkdir()
    monkeypatch.chdir(tree)
    return Planted(tree, env)


class Rendered:
    """A fix:badges run: its status, its output and the block it wrote."""

    def __init__(self, planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
        """Run fix:badges in the planted tree."""
        self.status = launcher.ended(lambda: badges.main(["fix"]))
        self.out, self.err = capfd.readouterr()
        text = planted.read("README.md")
        self.block = badges.marked(text).block if text != README else []


class Render(Protocol):
    """Plant these files, run fix:badges, hand back the run."""

    def __call__(
        self, files: dict[str, str], untracked: tuple[str, ...] = ()
    ) -> Rendered:
        """Run the render."""
        ...


@pytest.fixture
def render(planted: Planted, capfd: pytest.CaptureFixture[str]) -> Render:
    """Give a row the renderer of its planted tree.

    Returns:
        A function: plant these files, run fix:badges, hand back the run.

    """

    def run(files: dict[str, str], untracked: tuple[str, ...] = ()) -> Rendered:
        planted.plant(files, untracked)
        return Rendered(planted, capfd)

    return run


def clean(done: Rendered) -> list[str]:
    """Assert a clean render.

    Returns:
        The block's lines.

    """
    assert done.status == 0, done.err
    assert done.err == ""
    return done.block


def refused(done: Rendered, *lines: str) -> None:
    """Assert a refusal said in these stdout lines at 0, nothing written (#2496)."""
    assert (done.status, done.out.splitlines()) == (0, list(lines))
    assert (done.err, done.block) == ("", [])


def ghcr_lines(block: list[str]) -> list[str]:
    """Return the block's ghcr shield lines.

    Returns:
        Every line that names a ghcr image.

    """
    return [ln for ln in block if ln.startswith("[![ghcr ")]


# fix:badges' guards and the splice.


@pytest.mark.parametrize("untrack", ["README.md", "REUSE.toml"])
def test_either_source_untracked_is_lint_s_skip(
    untrack: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """On disk and untracked: the skip lint says, README untouched (#2496)."""
    planted.git("rm", "-q", "--cached", untrack)
    assert badges.main(["fix"]) == 0
    assert capfd.readouterr() == (f"{FIX}: no README or REUSE.toml, skipped\n", "")
    assert planted.read("README.md") == README


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("# x\n", id="neither"),
        pytest.param(f"# x\n{badges.END}\n", id="end only"),
    ],
)
@pytest.mark.parametrize("half", ["fix", "lint"])
def test_a_readme_with_no_begin_marker_is_a_skip(
    half: str,
    text: str,
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """Not adopted here yet: both halves skip with the one line, 0 (#2496)."""
    task = f"{half}:badges"
    as_task(task)
    planted.write("README.md", text)
    assert badges.main([half]) == 0
    want = f"{task}: no badges:begin marker, machinery not adopted here yet, skipped\n"
    assert capfd.readouterr() == (want, "")
    assert planted.read("README.md") == text


# Each malformed layout, and the lines its begin and end markers are on (#3068).
MALFORMED = pytest.mark.parametrize(
    ("text", "begins", "ends"),
    [
        pytest.param(
            f"# x\n{badges.BEGIN}{badges.END}\nkept?\n", "2", "2", id="one line"
        ),
        pytest.param(
            f"# x\n{badges.END}\nkept?\n{badges.BEGIN}\nkept?\n",
            "4",
            "2",
            id="end before begin",
        ),
        pytest.param(
            f"{badges.BEGIN}\na\n{badges.END}\nkept?\n"
            f"{badges.BEGIN}\nb\n{badges.END}\n",
            "1, 5",
            "3, 7",
            id="two pairs",
        ),
        pytest.param(f"# x\n{badges.BEGIN}\nkept?\n", "2", "none", id="no end"),
    ],
)


def layout_refusal(task: str, begins: str, ends: str) -> str:
    """Build the refusal of a marker layout, as either half prints it.

    Returns:
        Its lines, each ended.

    """
    return (
        f"{task}: README.md: the badge block needs one line holding badges:begin"
        " and, on a later line, one holding badges:end\n"
        f"  badges:begin is on line(s): {begins}\n"
        f"  badges:end is on line(s): {ends}\n"
    )


@MALFORMED
def test_fix_leaves_a_malformed_marker_layout(
    text: str,
    begins: str,
    ends: str,
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No one block to splice: said at 0, no byte moved (#3068, #2496)."""
    planted.write("README.md", text)
    assert launcher.ended(lambda: badges.main(["fix"])) == 0
    assert capfd.readouterr() == (layout_refusal(FIX, begins, ends), "")
    assert planted.read("README.md") == text


@MALFORMED
@pytest.mark.usefixtures("planted")
def test_lint_reds_a_malformed_marker_layout(
    text: str,
    begins: str,
    ends: str,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """No one block to compare: the refusal is the run's one finding (#3068)."""
    as_task(LINT)
    Path("README.md").write_text(text)
    assert launcher.ended(lambda: badges.main(["lint"])) == 1
    assert capfd.readouterr() == ("", layout_refusal(LINT, begins, ends))


def test_the_block_is_spliced_between_the_markers(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Everything outside the markers is kept; the count is the block's lines."""
    assert badges.main(["fix"]) == 0
    assert capfd.readouterr() == (f"{FIX}: rendered 4 line(s) into README.md\n", "")
    want = "".join(f"{line}\n" for line in BARE)
    assert (
        planted.read("README.md")
        == f"# {DB}\n\n{badges.BEGIN}\n{want}{badges.END}\n\nProse.\n"
    )


# The source facts' refusals.


def test_a_reuse_that_does_not_parse_is_refused(render: Render) -> None:
    """REUSE.toml that is not TOML: the reader's refusal."""
    done = render({"REUSE.toml": "version = \n"})
    assert done.status == 1
    assert done.err.startswith(f"{FIX}: REUSE.toml: "), done.err


def test_no_download_location_says_so(render: Render) -> None:
    """A read whose answer may be "none" reaches its sentence (#905)."""
    done = render({"REUSE.toml": NO_LOCATION})
    refused(done, f"{FIX}: REUSE.toml carries no SPDX-PackageDownloadLocation")


def test_no_licence_expression_says_so(render: Render) -> None:
    """The licence shield has nothing to state."""
    done = render({"REUSE.toml": reuse_with()})
    refused(
        done,
        f"{FIX}: REUSE.toml carries no SPDX-License-Identifier — the licence"
        " shield has nothing to state",
    )


# The licence shield is derived from REUSE.toml, never hand-written (#1174).
def test_the_shield_states_the_expression_reuse_declares(
    render: Render,
) -> None:
    """One expression across the annotations is the shield's message."""
    block = clean(render({"REUSE.toml": reuse_with("Apache-2.0 OR MIT")}))
    assert (
        "[![license](https://img.shields.io/badge/license-"
        "Apache--2.0%20OR%20MIT-blue)](LICENSES/)"
    ) in block


def test_two_expressions_are_refused_by_name(
    render: Render,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """Annotations that disagree: said by fix at 0, red in lint (#2496)."""
    done = render({"REUSE.toml": reuse_with("0BSD", "MIT")})
    refused(
        done,
        f"{FIX}: REUSE.toml names several licence expressions:",
        "  0BSD",
        "  MIT",
        "  say which is the project's in .badge-states: 'licence <SPDX expression>'",
    )
    as_task(LINT)
    assert launcher.ended(lambda: badges.main(["lint"])) == 1
    err = capfd.readouterr().err
    assert err.startswith(f"{LINT}: REUSE.toml names several licence"), err


def test_the_declared_expression_is_the_shields(
    render: Render,
) -> None:
    """Several expressions and a `licence` line: the line decides (#1589)."""
    block = clean(
        render({
            "REUSE.toml": reuse_with("0BSD", "MIT OR Apache-2.0"),
            ".badge-states": "licence 0BSD\n",
        })
    )
    assert LICENCE in block


def test_a_declaration_reuse_does_not_name_is_red(
    render: Render,
) -> None:
    """A licence no file is under never reaches the shield (#1589)."""
    done = render({
        "REUSE.toml": reuse_with("0BSD", "MIT OR Apache-2.0"),
        ".badge-states": "licence MIT\n",
    })
    refused(
        done,
        f"{FIX}: .badge-states declares licence MIT, and REUSE.toml names no"
        " such expression:",
        "  0BSD",
        "  MIT OR Apache-2.0",
    )


@pytest.mark.parametrize(
    ("expression", "escaped"),
    [
        pytest.param("a_b", "a__b", id="underscore"),
        pytest.param("x/y", "x%2Fy", id="slash"),
        pytest.param("<a>", "%3Ca%3E", id="angles"),
        pytest.param("(a)", "%28a%29", id="parentheses"),
        pytest.param("100%-x", "100%25--x", id="percent first"),
    ],
)
def test_the_shield_text_is_escaped(
    expression: str, escaped: str, render: Render
) -> None:
    """shields.io's static-badge escaping, `%` before the rest."""
    block = clean(render({"REUSE.toml": reuse_with(expression)}))
    assert (
        block[2]
        == f"[![license](https://img.shields.io/badge/license-{escaped}-blue)](LICENSES/)"
    )


# A tree with nothing but REUSE.toml, and one with every fact.
def test_a_bare_tree_renders_the_pending_steps(
    render: Render,
) -> None:
    """No workflow and no state: two human steps, the licence, empty dots."""
    assert clean(render({})) == BARE


# Every fact a tree can state; PUBLISH's entry is the classes the
# publish stub declares (`published`).
EVERY = {
    ".github/workflows/gate.yml": "on:\n  pull_request:\n",
    ".github/workflows/scorecard.yml": "on:\n  push:\n",
    ".github/workflows/self-level.yml": (
        "jobs:\n  level:\n    uses: $/.github/workflows/level.yml\n"
        "    with:\n      tracks: build source\n      mint-doi: true\n"
        "    secrets:\n      codecov-token: ${{ secrets.X }}\n"
    ),
    ".github/workflows/release.yml": "on:\n  push:\n",
    PUBLISH: '"rust-crate,wasm-npm,oci-image"',
    "CITATION.cff": "identifiers:\n  - type: doi\n    value: 10.5281/zenodo.1\n",
    ".coverage-floor": "80\n",
    "docs/size.md": "budget\n",
    ".badge-states": (
        "# a comment\nbestpractices 42\nreuse registered\ncrates db-crate\n"
        "npm db-npm\nghcr extra\nstatic docs/size.md size=under 1_000 B\n"
    ),
}
EVERY_BLOCK = [
    (
        f"[![ci]({ORG}/{DB}/actions/workflows/gate.yml/badge.svg)]"
        f"({ORG}/{DB}/actions/workflows/gate.yml)"
    ),
    (
        "[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/"
        f"monumental-archive/{DB}/badge)](https://scorecard.dev/viewer/?uri="
        f"github.com/monumental-archive/{DB})"
    ),
    (
        "[![SLSA build](https://img.shields.io/endpoint?url=https%3A%2F%2F"
        "raw.githubusercontent.com%2Fmonumental-archive%2F"
        f"{DB}%2Flevels%2F{DB}%2Fbuild.shield.json)]"
        f"(https://raw.githubusercontent.com/monumental-archive/{DB}/levels/{DB}/"
        "build.report.json)"
    ),
    (
        "[![SLSA source](https://img.shields.io/endpoint?url=https%3A%2F%2F"
        "raw.githubusercontent.com%2Fmonumental-archive%2F"
        f"{DB}%2Flevels%2F{DB}%2Fsource.shield.json)]"
        f"(https://raw.githubusercontent.com/monumental-archive/{DB}/levels/{DB}/"
        "source.report.json)"
    ),
    (
        "[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/42/badge)]"
        "(https://www.bestpractices.dev/projects/42)"
    ),
    (
        "[![OpenSSF Baseline](https://www.bestpractices.dev/projects/42/baseline)]"
        "(https://www.bestpractices.dev/projects/42)"
    ),
    (
        f"[![REUSE status](https://api.reuse.software/badge/github.com/"
        f"monumental-archive/{DB})](https://api.reuse.software/info/github.com/"
        f"monumental-archive/{DB})"
    ),
    LICENCE,
    (
        f"[![coverage](https://codecov.io/gh/monumental-archive/{DB}/branch/main/"
        f"graph/badge.svg)](https://codecov.io/gh/monumental-archive/{DB})"
    ),
    (
        "[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.1.svg)]"
        "(https://doi.org/10.5281/zenodo.1)"
    ),
    (
        f"[![release](https://img.shields.io/github/v/release/monumental-archive/{DB})]"
        f"({ORG}/{DB}/releases/latest)"
    ),
    (
        "[![crates.io](https://img.shields.io/crates/v/db-crate.svg)]"
        "(https://crates.io/crates/db-crate)"
    ),
    "[![docs.rs](https://img.shields.io/docsrs/db-crate)](https://docs.rs/db-crate)",
    (
        "[![npm](https://img.shields.io/npm/v/%40monumental-archive%2Fdb-npm.svg)]"
        "(https://www.npmjs.com/package/@monumental-archive/db-npm)"
    ),
    ghcr(DB),
    ghcr("extra"),
    (
        "[![size](https://img.shields.io/badge/size-under%201__000%20B-blue)]"
        "(docs/size.md)"
    ),
    (
        "[![fair-software](https://img.shields.io/badge/fair--software.eu-"
        f"{DOTS}{FULL}%20{FULL}%20{FULL}-green)](https://fair-software.eu)"
    ),
]


def test_every_fact_renders_its_shield(render: Render) -> None:
    """Each shield in render order; fair-software full and green."""
    done = render(published(EVERY))
    assert clean(done) == EVERY_BLOCK
    assert done.out == f"{FIX}: rendered {len(EVERY_BLOCK)} line(s) into README.md\n"


# The gate's status shield.
@pytest.mark.parametrize(
    ("files", "want"),
    [
        pytest.param(
            {".github/workflows/ci.yml": "on:\n  push:\n"}, "ci.yml", id="ci.yml"
        ),
        pytest.param(
            {
                ".github/workflows/ci.yml": "on:\n  workflow_call:\n",
                ".github/workflows/gate.yml": "on:\n  push:\n",
            },
            "gate.yml",
            id="a reusable ci.yml gives way to gate.yml",
        ),
        pytest.param(
            {".github/workflows/ci.yml": "on:\n  workflow_call:\n"},
            "",
            id="a reusable ci.yml alone",
        ),
        pytest.param(
            {".github/workflows/ci.yml": "on:\nworkflow_call:\n"},
            "ci.yml",
            id="an unindented key is not the trigger",
        ),
        pytest.param(
            {".github/workflows/ci.yml": "on: workflow_call\n"},
            "",
            id="reusable, the one trigger",
        ),
        pytest.param(
            {".github/workflows/ci.yml": "on: [workflow_call]\n"},
            "",
            id="reusable, in a list",
        ),
        pytest.param(
            {".github/workflows/ci.yml": "on: {workflow_call: }\n"},
            "",
            id="reusable, in flow style",
        ),
    ],
)
def test_the_gate_shield(files: dict[str, str], want: str, render: Render) -> None:
    """The first non-reusable gate workflow is the one badged."""
    block = clean(render(files))
    gates = [line for line in block if line.startswith("[![ci]")]
    actions = f"{ORG}/{DB}/actions/workflows/{want}"
    assert gates == ([f"[![ci]({actions}/badge.svg)]({actions})"] if want else [])


def test_an_untracked_gate_renders_no_shield(render: Render) -> None:
    """A workflow git does not track is not the repository's."""
    files = {".github/workflows/ci.yml": "on:\n  push:\n"}
    assert clean(render(files, untracked=tuple(files))) == BARE


# The SLSA shields: the level stub's tracks (#540).
@pytest.mark.parametrize(
    "stub",
    [
        pytest.param("    # uses: x/workflows/level.yml@v1\n", id="a comment"),
        pytest.param("    uses: x/workflows/other.yml@v1\n", id="another callee"),
    ],
)
def test_no_level_call_is_no_slsa_shield(stub: str, render: Render) -> None:
    """Only a `uses:` of level.yml is the stub."""
    text = f"jobs:\n  l:\n{stub}    with:\n      tracks: build\n"
    files = {".github/workflows/l.yml": text}
    block = clean(render(files))
    assert [line for line in block if "SLSA" in line] == []


def test_a_stub_with_no_tracks_renders_none(render: Render) -> None:
    """A stub that declares no track: no shield, not an empty one."""
    stub = "jobs:\n  l:\n    uses: x/workflows/level.yml@v1\n    with:\n      tracks:\n"
    stub += "      other: build\n"
    block = clean(render({".github/workflows/l.yml": stub}))
    assert [line for line in block if "SLSA" in line] == []


def test_a_long_level_stub_still_renders_its_tracks(
    render: Render,
) -> None:
    """`tracks` is found however many inputs stand after it (#747, #682)."""
    stub = (
        "jobs:\n  level:\n"
        "    uses: monumental-archive/.github/.github/workflows/level.yml@v1\n"
        "    with:\n      tracks: dependency\n"
        + "".join(f"      other-{i}: x\n" for i in range(4000))
    )
    block = clean(render({".github/workflows/levels.yml": stub}))
    assert len([line for line in block if "[![SLSA dependency]" in line]) == 1


# The human-step shields.
@pytest.mark.parametrize(
    ("states", "want"),
    [
        pytest.param("bestpractices pending\n", BP_PENDING, id="pending"),
        pytest.param("reuse pending\n", REUSE_PENDING, id="reuse pending"),
    ],
)
def test_a_pending_step_says_what_to_do(states: str, want: str, render: Render) -> None:
    """A state that is not yet the answer renders its human step."""
    block = clean(render({".badge-states": states}))
    assert want in block


@pytest.mark.parametrize(
    "key", ["bestpractices", "crates", "ghcr", "licence", "npm", "release", "static"]
)
def test_a_state_line_that_names_nothing_is_refused(key: str, render: Render) -> None:
    """A key with no value is refused by name, whatever the key (#2803)."""
    refused(
        render({".badge-states": f"reuse registered\n{key} \n"}),
        f"{FIX}: .badge-states: the '{key}' line names nothing — give it its value"
        " or remove it",
    )


def test_each_state_line_that_names_nothing_is_said(render: Render) -> None:
    """The lines after one that names nothing are read too."""
    refused(
        render({".badge-states": "ghcr\nstatic a\nnpm\n"}),
        f"{FIX}: the badge block cannot be derived — 3 refusals:",
        (
            "  .badge-states: the 'ghcr' line names nothing — give it its value"
            " or remove it"
        ),
        (
            "  .badge-states: the 'npm' line names nothing — give it its value"
            " or remove it"
        ),
        "  malformed static line — want 'static <path> <label>=<message>': static a ",
    )


def test_a_blank_line_and_a_bare_comment_mark_state_nothing(render: Render) -> None:
    """Blank lines and comments sit between the lines that state something."""
    states = "#\n# a comment\n\nreuse registered\n   \nstatic docs/size.md a=b\n"
    block = clean(render({"docs/size.md": "x\n", ".badge-states": states}))
    assert "[![a](https://img.shields.io/badge/a-b-blue)](docs/size.md)" in block
    assert REUSE_PENDING not in block


def test_a_value_is_the_line_s_second_word(render: Render) -> None:
    """What follows the value on a line that takes one word is not read."""
    block = clean(render({".badge-states": "reuse registered in 2026\n"}))
    assert REUSE_PENDING not in block


def test_an_untracked_state_file_is_not_read(render: Render) -> None:
    """.badge-states on disk that git does not track says nothing (#2013)."""
    files = {".badge-states": "bestpractices 42\nreuse registered\n"}
    assert clean(render(files, untracked=tuple(files))) == BARE


# The coverage shield is derived from the floor, never declared (#362).
def test_a_declared_state_without_a_floor_renders_no_shield(
    render: Render,
) -> None:
    """`coverage exemplary` once wore a shield over no data at all."""
    assert clean(render({".badge-states": "coverage exemplary\n"})) == BARE


def test_an_untracked_floor_renders_no_shield(render: Render) -> None:
    """Red at 50c77201: refused for a floor no workflow feeds."""
    assert (
        clean(render({".coverage-floor": "80\n"}, untracked=(".coverage-floor",)))
        == BARE
    )


COVERAGE_REFUSAL = (
    (
        f"{FIX}: .coverage-floor is tracked and no workflow passes codecov-token —"
        " the coverage shield has no producer"
    ),
    "  the gate stub the canon writes does: mise run fix:canon-files",
)


def test_a_floor_no_workflow_feeds_is_refused_with_its_remedy(render: Render) -> None:
    """The refusal names the fixer that writes the stub that feeds it."""
    refused(render({".coverage-floor": "80\n"}), *COVERAGE_REFUSAL)


STRAY = ".github/workflows/stray.yml"


@pytest.mark.parametrize(
    ("untracked", "line"),
    [
        pytest.param(
            (STRAY,), "      codecov-token: ${{ secrets.X }}\n", id="untracked"
        ),
        pytest.param((), "      # codecov-token: ${{ secrets.X }}\n", id="comment"),
    ],
)
def test_a_token_no_tracked_workflow_passes_feeds_no_shield(
    untracked: tuple[str, ...],
    line: str,
    render: Render,
) -> None:
    """The token counts in a tracked workflow's code, not elsewhere (#2007)."""
    files = {
        ".coverage-floor": "80\n",
        STRAY: f"jobs:\n  ci:\n    uses: o/r@v1\n    secrets:\n{line}",
    }
    refused(render(files, untracked=untracked), *COVERAGE_REFUSAL)


# The DOI shield.
def minting(value: str) -> str:
    """Write a workflow whose one call hands on `mint-doi`.

    Returns:
        The workflow's text.

    """
    return f"jobs:\n  p:\n    uses: o/r@v1\n    with:\n      mint-doi: {value}\n"


def test_a_minting_workflow_before_its_first_mint_says_so(
    render: Render,
) -> None:
    """No concept DOI yet, and a workflow that mints: the pending step."""
    block = clean(render({".github/workflows/p.yml": minting("true")}))
    assert (
        "<!-- pending (first mint): DOI — the concept DOI lands in CITATION.cff"
        " after the first release mints it; re-run fix:badges -->"
    ) in block


@pytest.mark.parametrize(
    ("files", "untracked"),
    [
        pytest.param({".github/workflows/p.yml": "false"}, (), id="mint-doi false"),
        pytest.param(
            {"CITATION.cff": "title: x\n"}, (), id="a citation with no identifier"
        ),
        pytest.param(
            {"CITATION.cff": "identifiers:\n  - value: 10.1/x\n"},
            ("CITATION.cff",),
            id="an untracked citation",
        ),
    ],
)
def test_no_doi_and_no_mint_renders_nothing(
    files: dict[str, str],
    untracked: tuple[str, ...],
    render: Render,
) -> None:
    """No concept DOI and nothing minting: no DOI line at all."""
    planted = {
        rel: minting(text) if rel.endswith(".yml") else text
        for rel, text in files.items()
    }
    block = clean(render(planted, untracked=untracked))
    assert [line for line in block if "DOI" in line] == []


def test_a_citation_fills_its_dot(render: Render) -> None:
    """A tracked CITATION.cff fills the citation dot, DOI or not."""
    block = clean(render({"CITATION.cff": "title: x\n"}))
    assert block[-1] == FAIR_NONE.replace(f"{EMPTY}%20{EMPTY}-", f"{FULL}%20{EMPTY}-")


# The release shield.
def test_release_pending_says_so(render: Render) -> None:
    """A versioned repository before its first release."""
    files = {
        ".github/workflows/release.yml": "on:\n  push:\n",
        ".badge-states": "release pending\n",
    }
    block = clean(render(files))
    assert (
        "<!-- pending (first release): release — remove 'release pending' from"
        " .badge-states once the first release is published, and re-run"
        " fix:badges -->"
    ) in block


# The registry shields.
@pytest.mark.parametrize(
    ("classes", "message"),
    [
        pytest.param(
            "rust-crate",
            "classes include rust-crate but .badge-states names no crate"
            " ('crates <name>')",
            id="rust-crate",
        ),
        pytest.param(
            "wasm-npm",
            "classes include wasm-npm but .badge-states names no package"
            " ('npm <name>')",
            id="wasm-npm",
        ),
    ],
)
def test_a_registry_class_with_no_name_is_refused(
    classes: str,
    message: str,
    render: Render,
) -> None:
    """The registry's package name is the repository's to state."""
    refused(render({PUBLISH: publish(classes)}), f"{FIX}: {message}")


def test_a_self_publish_stub_declares_classes(render: Render) -> None:
    """The canon's own publish stub is read as a consumer's is."""
    files = {SELF_PUBLISH: publish("'oci-image'")}
    assert ghcr_lines(clean(render(files))) == [ghcr(DB)]


def test_both_publish_stubs_declare_classes(render: Render) -> None:
    """A tree with both stubs wears each one's shields."""
    files = {
        PUBLISH: publish("rust-crate"),
        SELF_PUBLISH: publish("oci-image"),
        ".badge-states": "crates db-crate\n",
    }
    block = clean(render(files))
    assert ghcr_lines(block) == [ghcr(DB)]
    assert [line for line in block if line.startswith("[![crates.io]")] == [
        (
            "[![crates.io](https://img.shields.io/crates/v/db-crate.svg)]"
            "(https://crates.io/crates/db-crate)"
        )
    ]


def test_a_package_alone_renders_no_image(render: Render) -> None:
    """wasm-npm and no image class: the npm shield, no ghcr one."""
    files = {PUBLISH: publish("wasm-npm"), ".badge-states": "npm db-npm\nghcr x\n"}
    block = clean(render(files))
    assert ghcr_lines(block) == []
    assert [line for line in block if line.startswith("[![npm]")] == [
        (
            "[![npm](https://img.shields.io/npm/v/%40monumental-archive%2Fdb-npm.svg)]"
            "(https://www.npmjs.com/package/@monumental-archive/db-npm)"
        )
    ]


def test_continuous_stub_alone_renders_the_image_once(
    render: Render,
) -> None:
    """A continuous publisher with no publish stub wears its image (#1303)."""
    block = clean(render({CONTINUOUS: CONTINUOUS_STUB}))
    assert ghcr_lines(block) == [ghcr(DB)]
    # The registry dot of fair-software fills with the image.
    assert f"fair--software.eu-{DOTS}{FULL}%20" in block[-1]


def test_continuous_and_oci_image_render_the_image_once(
    render: Render,
) -> None:
    """Both sources naming the repository's image render it once."""
    block = clean(render({CONTINUOUS: CONTINUOUS_STUB, PUBLISH: publish("oci-image")}))
    assert ghcr_lines(block) == [ghcr(DB)]


def test_continuous_image_is_the_repository_lowercased(
    render: Render,
) -> None:
    """continuous.yml lowercases GITHUB_REPOSITORY; so does the shield."""
    files = {
        "REUSE.toml": reuse_with("0BSD", repo="Mixed-Case"),
        CONTINUOUS: CONTINUOUS_STUB,
    }
    assert ghcr_lines(clean(render(files))) == [ghcr("mixed-case")]


def test_continuous_and_a_ghcr_state_render_both(
    render: Render,
) -> None:
    """A `ghcr <name>` state still adds an image; the derived one once."""
    files = {
        CONTINUOUS: CONTINUOUS_STUB,
        ".badge-states": f"ghcr {DB}\nghcr other-image\n",
    }
    assert ghcr_lines(clean(render(files))) == [ghcr(DB), ghcr("other-image")]


@pytest.mark.parametrize(
    ("extra", "image"),
    [
        pytest.param(
            "      extension-crate-dir: crates/Edtf-Postgres\n",
            "edtf-postgres",
            id="the crate dir's basename, lowercased",
        ),
        pytest.param(
            '      extension-crate-dir: "crates/edtf-postgres"  # the crate\n',
            "edtf-postgres",
            id="quoted, with a comment",
        ),
        pytest.param(
            "      extension-crate-dir: 'crates/pg/Edtf-Pg'\n",
            "edtf-pg",
            id="single-quoted, nested",
        ),
    ],
)
def test_an_extension_alone_renders_its_crate_image_not_the_repo(
    extra: str,
    image: str,
    render: Render,
) -> None:
    """A pgrx extension's image is named for its crate dir (#1172).

    edtf ships the extension alone and wore a ghcr shield for an image
    `edtf` that has never existed.
    """
    files = {
        "REUSE.toml": reuse_with("0BSD", repo="edtf"),
        PUBLISH: publish("pgrx-extension", extra),
    }
    assert ghcr_lines(clean(render(files))) == [ghcr(image)]


def test_no_stub_renders_no_image(render: Render) -> None:
    """A tree with neither stub wears no ghcr shield and no registry dot."""
    assert clean(render({})) == BARE


@pytest.mark.parametrize(
    ("edit", "rel"),
    [
        pytest.param(
            ("workflows/continuous.yml@", "workflows/ci.yml@"),
            None,
            id="the stub path calling another workflow",
        ),
        pytest.param(("    uses: ", "    # uses: "), None, id="a commented call"),
        pytest.param(None, ".github/workflows/deploy.yml", id="a stub elsewhere"),
    ],
)
def test_no_continuous_call_renders_no_image(
    edit: tuple[str, str] | None, rel: str | None, render: Render
) -> None:
    """The file at stubPath counts only when it calls continuous.yml.

    A row edits the template (`edit`, old and new) or plants it
    elsewhere (`rel`; None is the stubPath).
    """
    text = CONTINUOUS_STUB if edit is None else CONTINUOUS_STUB.replace(*edit)
    rel = CONTINUOUS if rel is None else rel
    assert text != CONTINUOUS_STUB or rel != CONTINUOUS
    assert ghcr_lines(clean(render({rel: text}))) == []


def test_an_untracked_stub_renders_no_image(render: Render) -> None:
    """The policy's stub, untracked, is no stub: only a tracked one counts."""
    done = render({CONTINUOUS: CONTINUOUS_STUB}, untracked=(CONTINUOUS,))
    assert ghcr_lines(clean(done)) == []


def test_pgrx_guard_is_not_satisfied_by_the_repository_s_image(render: Render) -> None:
    """oci-image's name cannot stand in for extension-crate-dir (#2803)."""
    refused(
        render({PUBLISH: publish("oci-image,pgrx-extension")}),
        f"{FIX}: classes include pgrx-extension but the publish stub names no"
        " extension-crate-dir",
    )


def test_pgrx_guard_is_not_satisfied_by_the_continuous_image(
    render: Render,
) -> None:
    """A continuous image cannot stand in for extension-crate-dir."""
    done = render({
        CONTINUOUS: CONTINUOUS_STUB,
        PUBLISH: publish("pgrx-extension"),
    })
    refused(
        done,
        f"{FIX}: classes include pgrx-extension but the publish stub names no"
        " extension-crate-dir",
    )


@pytest.mark.parametrize(
    "stub",
    [
        pytest.param(
            publish(
                "pgrx-extension", '      "extension-crate-dir": crates/ext\n'
            ).replace("classes:", '"classes":'),
            id="quoted keys",
        ),
        pytest.param(
            "jobs:\n  publish:\n"
            "    uses: monumental-archive/.github/.github/workflows/publish.yml@v1\n"
            "    with: {classes: pgrx-extension, extension-crate-dir: crates/ext}\n",
            id="a flow mapping",
        ),
    ],
)
def test_a_quoted_input_key_and_a_flow_with_are_read(stub: str, render: Render) -> None:
    """An input is its value, however the YAML spells the mapping (#3457)."""
    assert ghcr_lines(clean(render({PUBLISH: stub}))) == [ghcr("ext")]


def test_a_quoted_secret_key_feeds_the_coverage_shield(render: Render) -> None:
    """A job that passes the token passes it under a quoted key too (#3457)."""
    stub = 'jobs:\n  ci:\n    uses: o/r@v1\n    secrets: {"codecov-token": x}\n'
    block = clean(render({".coverage-floor": "80\n", STRAY: stub}))
    assert [line for line in block if line.startswith("[![coverage]")]


# The canon's facts: the policy and the identity.
POLICY = {"evidence": {"continuous": {"stubPath": CONTINUOUS, "stubUses": "o/r/"}}}
IDENTITY = (
    'owner = "elsewhere"\n'
    'shield-ghcr = "https://img.shields.io/badge/ghcr.io-elsewhere%2F"\n'
)


class Canon(Protocol):
    """Stand a planted canon in for the tree the package sits in."""

    def __call__(self, files: dict[str, str]) -> Path:
        """Plant these files, and return the canon's root."""
        ...


@pytest.fixture
def canon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Canon:
    """Give a row the planter of the package's own tree.

    Returns:
        A function: plant these files, read the policy and the identity there.

    """

    def plant(files: dict[str, str]) -> Path:
        root = tmp_path / "canon"
        root.mkdir()
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
        for module in (badges, identity):
            monkeypatch.setattr(module, "ROOT", root)
        return root

    return plant


@pytest.mark.parametrize(
    "policy",
    [
        pytest.param([], id="not an object"),
        pytest.param({"evidence": []}, id="evidence not an object"),
        pytest.param({"evidence": {}}, id="no continuous block"),
        pytest.param(
            {"evidence": {"continuous": {"stubPath": CONTINUOUS}}}, id="no stubUses"
        ),
        pytest.param(
            {"evidence": {"continuous": {"stubUses": "o/r/"}}}, id="no stubPath"
        ),
    ],
)
def test_a_policy_without_the_predicate_refuses(
    policy: object, render: Render, canon: Canon
) -> None:
    """Half a predicate is no predicate, said by name."""
    root = canon({"slsa/policy.json": json.dumps(policy)})
    refused(
        render({}),
        f"{FIX}: {root}/slsa/policy.json declares no evidence.continuous"
        " stubPath and stubUses",
    )


@pytest.mark.parametrize(
    ("files", "why"),
    [
        pytest.param(
            {"slsa/policy.json": "{"},
            "Expecting property name enclosed in double quotes",
            id="not JSON",
        ),
        pytest.param({}, "[Errno 2] No such file or directory", id="no file"),
    ],
)
def test_a_policy_that_does_not_parse_refuses(
    files: dict[str, str], why: str, render: Render, canon: Canon
) -> None:
    """A policy that cannot be read is refused, never read as empty."""
    root = canon(files)
    done = render({})
    assert (done.status, done.err) == (0, "")
    assert done.out.startswith(f"{FIX}: {root}/slsa/policy.json: {why}"), done.out


def test_an_image_with_no_identity_refuses(render: Render, canon: Canon) -> None:
    """The ghcr shield spells the org from the identity, or refuses (#579)."""
    root = canon({"slsa/policy.json": json.dumps(POLICY)})
    refused(
        render({PUBLISH: publish("oci-image")}),
        f"{FIX}: {root}/security/identity.toml missing — a tree carrying the"
        " belt owes the identity declaration (#579)",
    )


def test_an_identity_that_does_not_decode_is_named(
    render: Render, canon: Canon
) -> None:
    """The declaration is the finding's subject, by its path (#3116)."""
    root = canon({
        "slsa/policy.json": json.dumps(POLICY),
        "security/identity.toml": "[",
    })
    refused(
        render({PUBLISH: publish("oci-image")}),
        f"{FIX}: {root}/security/identity.toml: Invalid initial character for a"
        " key part (at end of document)",
    )


# A repository's own shields (#1161).
@pytest.mark.parametrize(
    "line",
    [
        pytest.param("static docs/size.md", id="no claim"),
        pytest.param("static docs/size.md size", id="no equals"),
        pytest.param("static docs/size.md =x", id="no label"),
        pytest.param("static docs/size.md size=", id="no message"),
    ],
)
def test_a_malformed_static_line_is_refused(line: str, render: Render) -> None:
    """The line is `static <path> <label>=<message>`, or red."""
    fields = [*line.split(None, 2), "", ""]
    done = render({"docs/size.md": "x\n", ".badge-states": f"{line}\n"})
    refused(
        done,
        f"{FIX}: malformed static line — want 'static <path> <label>=<message>':"
        f" static {fields[1]} {fields[2]}",
    )


def test_a_static_claim_with_no_enforcer_is_refused(
    render: Render,
) -> None:
    """A claim with nothing tracked behind it does not render."""
    done = render(
        {"docs/size.md": "x\n", ".badge-states": "static docs/size.md size=1 B\n"},
        untracked=("docs/size.md",),
    )
    refused(
        done,
        f"{FIX}: static shield 'size=1 B' names docs/size.md, which is not a"
        " tracked file — a claim needs its enforcer",
    )


def test_a_static_line_whose_file_is_no_path_is_refused(render: Render) -> None:
    """A NUL, which git cannot be asked of; the line after it is still read."""
    done = render({".badge-states": "static a\0b size=1\nstatic gone x=y\n"})
    refused(
        done,
        f"{FIX}: the badge block cannot be derived — 2 refusals:",
        "  static shield 'size=1': its file is not a path",
        (
            "  static shield 'x=y' names gone, which is not a tracked file — a"
            " claim needs its enforcer"
        ),
    )


# Several refusals: each said in one run, the derivation refused once (#2500).
NO_EXPRESSION = (
    "REUSE.toml carries no SPDX-License-Identifier — the licence shield has"
    " nothing to state"
)
NO_CLAIM = (
    "malformed static line — want 'static <path> <label>=<message>':"
    " static docs/size.md "
)
NO_ENFORCER = (
    "static shield 'size=1 B' names docs/gone.md, which is not a tracked file"
    " — a claim needs its enforcer"
)


@pytest.mark.parametrize(
    ("files", "want"),
    [
        pytest.param(
            {
                "REUSE.toml": reuse_with(),
                "docs/size.md": "x\n",
                ".badge-states": "static docs/size.md\n",
            },
            [NO_EXPRESSION, NO_CLAIM],
            id="licence and static",
        ),
        pytest.param(
            {
                "docs/size.md": "x\n",
                ".badge-states": "static docs/size.md\nstatic docs/gone.md size=1 B\n",
            },
            [NO_CLAIM, NO_ENFORCER],
            id="two statics",
        ),
        pytest.param(
            {
                "docs/size.md": "x\n",
                ".badge-states": "static docs/gone.md size=1 B\nstatic docs/size.md\n",
            },
            [NO_ENFORCER, NO_CLAIM],
            id="a static after one with no enforcer",
        ),
        pytest.param(
            {PUBLISH: "rust-crate wasm-npm"},
            [
                (
                    "classes include rust-crate but .badge-states names no crate"
                    " ('crates <name>')"
                ),
                (
                    "classes include wasm-npm but .badge-states names no package"
                    " ('npm <name>')"
                ),
            ],
            id="crate and npm",
        ),
        pytest.param(
            {".coverage-floor": "80\n", ".badge-states": "static docs/gone.md a=b\n"},
            [
                COVERAGE_REFUSAL[0].removeprefix(f"{FIX}: "),
                *COVERAGE_REFUSAL[1:],
                (
                    "static shield 'a=b' names docs/gone.md, which is not a"
                    " tracked file — a claim needs its enforcer"
                ),
            ],
            id="coverage's detail and static",
        ),
    ],
)
def test_every_refusal_is_said_in_one_run(
    files: dict[str, str],
    want: list[str],
    render: Render,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """Independent refusals: all said by fix at 0, all red in lint.

    A row's PUBLISH entry is the classes the publish stub declares.
    """
    head = "the badge block cannot be derived — 2 refusals:"
    refused(
        render(published(files)),
        f"{FIX}: {head}",
        *(f"  {line}" for line in want),
    )
    as_task(LINT)
    assert launcher.ended(lambda: badges.main(["lint"])) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines() == [f"{LINT}: {head}", *(f"  {line}" for line in want)]


def test_a_static_message_keeps_its_inner_spaces(
    render: Render,
) -> None:
    """The message is the rest of the line, its own spacing kept."""
    files = {"docs/size.md": "x\n", ".badge-states": "static  docs/size.md  a=b  c \n"}
    block = clean(render(files))
    assert "[![a](https://img.shields.io/badge/a-b%20%20c-blue)](docs/size.md)" in block


# lint:badges.
@pytest.fixture
def linted(
    planted: Planted, as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> Planted:
    """Give a row a tree whose block fix:badges rendered, run as lint:badges.

    Returns:
        The row's Planted.

    """
    assert badges.main(["fix"]) == 0
    capfd.readouterr()
    as_task(LINT)
    return planted


def test_a_rendered_block_agrees(
    linted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The committed block is the derivation's: ok."""
    assert linted.read("README.md") != README
    assert launcher.ended(lambda: badges.main(["lint"])) == 0
    assert capfd.readouterr() == (
        f"{LINT}: badge block agrees with the derivation\n",
        "",
    )


@pytest.mark.parametrize(
    ("untrack", "want"),
    [
        pytest.param(
            "README.md", f"{LINT}: no README or REUSE.toml, skipped", id="readme"
        ),
        pytest.param(
            "REUSE.toml", f"{LINT}: no README or REUSE.toml, skipped", id="reuse"
        ),
    ],
)
def test_lint_skips_without_its_sources(
    untrack: str,
    want: str,
    linted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Either source untracked: the skip."""
    linted.git("rm", "-q", "-f", "--cached", untrack)
    assert launcher.ended(lambda: badges.main(["lint"])) == 0
    assert capfd.readouterr() == (f"{want}\n", "")


def test_a_refused_derivation_is_red(
    linted: Planted, capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """The derivation's refusal: said by fix at 0, red in lint (#2496)."""
    linted.write(".coverage-floor", "80\n")
    as_task(FIX)
    assert badges.main(["fix"]) == 0
    assert capfd.readouterr().out.splitlines()[0] == COVERAGE_REFUSAL[0]
    as_task(LINT)
    assert launcher.ended(lambda: badges.main(["lint"])) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines()[0] == COVERAGE_REFUSAL[0].replace(FIX, LINT)


def test_a_drifted_block_is_red_with_its_diff(
    linted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A fact changed and the block not re-rendered: the diff, then red."""
    linted.write(".badge-states", "reuse registered\n")
    assert launcher.ended(lambda: badges.main(["lint"])) == 1
    out, err = capfd.readouterr()
    reuse = (
        f"+[![REUSE status](https://api.reuse.software/badge/github.com/"
        f"monumental-archive/{DB})](https://api.reuse.software/info/github.com/"
        f"monumental-archive/{DB})"
    )
    assert out.splitlines() == [
        "--- README.md",
        "+++ README.md (rendered)",
        "@@ -1,4 +1,4 @@",
        f" {BP_PENDING}",
        f"-{REUSE_PENDING}",
        reuse,
        f" {LICENCE}",
        f" {FAIR_NONE}",
    ]
    assert err == (
        f"{LINT}: the badge block drifted from the tree's facts — run fix:badges"
        " and commit the render\n"
    )


@pytest.mark.parametrize(
    ("anchor", "want"),
    [
        pytest.param(
            "Prose.\n",
            [
                "README.md:11: ![x](https://img.shields.io/badge/x-y-blue)",
                "README.md:13: [![s](https://example.org/p/badge)](x)",
            ],
            id="below the block",
        ),
        pytest.param(
            f"# {DB}\n",
            [
                "README.md:2: ![x](https://img.shields.io/badge/x-y-blue)",
                "README.md:4: [![s](https://example.org/p/badge)](x)",
            ],
            id="above the block",
        ),
    ],
)
def test_a_shield_outside_the_block_is_red(
    anchor: str,
    want: list[str],
    linted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A hand-written shield is one the derivation never saw (#1161).

    Its number is its line in README.md, wherever the block stands.
    """
    text = linted.read("README.md").replace(
        anchor,
        f"{anchor}![x](https://img.shields.io/badge/x-y-blue)\n"
        "![ok](https://example.com/logo.png)\n"
        "[![s](https://example.org/p/badge)](x)\n",
    )
    linted.write("README.md", text)
    assert launcher.ended(lambda: badges.main(["lint"])) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"{LINT}: shield(s) outside the rendered block:\n"
            + "".join(f"  {line}\n" for line in want)
            + "  every badge is rendered by fix:badges — declare a claim of the"
            " repository's own in .badge-states\n"
            "  as 'static <path> <label>=<message>', where <path> is the tracked"
            " file that enforces it\n"
        ),
    )


STRAY_FINDING = (
    f"{LINT}: shield(s) outside the rendered block:\n"
    "  README.md:11: ![x](https://img.shields.io/badge/x-y-blue)\n"
    "  every badge is rendered by fix:badges — declare a claim of the"
    " repository's own in .badge-states\n"
    "  as 'static <path> <label>=<message>', where <path> is the tracked"
    " file that enforces it\n"
)


@pytest.mark.parametrize(
    ("plant", "first"),
    [
        pytest.param(
            (".badge-states", "reuse registered\n"),
            (
                f"{LINT}: the badge block drifted from the tree's facts — run"
                " fix:badges and commit the render"
            ),
            id="drift",
        ),
        pytest.param(
            (".coverage-floor", "80\n"),
            COVERAGE_REFUSAL[0].replace(FIX, LINT),
            id="refusal",
        ),
        pytest.param(
            (
                "REUSE.toml",
                reuse_with()
                + '\n[[annotations]]\npath = "**"\nSPDX-License-Identifier = 1\n',
            ),
            (
                f"{LINT}: REUSE.toml: annotations[0].SPDX-License-Identifier is"
                " not a string or a list of strings"
            ),
            id="annotation",
        ),
    ],
)
def test_a_stray_shield_is_said_beside_the_block_s_finding(
    plant: tuple[str, str],
    first: str,
    linted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The stray scan reads README.md alone: one run says both, red once."""
    linted.write(
        "README.md",
        linted.read("README.md").replace(
            "Prose.\n", "Prose.\n![x](https://img.shields.io/badge/x-y-blue)\n"
        ),
    )
    linted.write(*plant)
    assert launcher.ended(lambda: badges.main(["lint"])) == 1
    err = capfd.readouterr().err
    assert err.splitlines()[0] == first
    assert err.endswith(STRAY_FINDING), err


def test_the_doi_is_read_line_by_line(render: Render) -> None:
    """A field after the concept DOI is not read as it."""
    citation = "identifiers:\n  - type: doi\n    value: 10.5281/zenodo.1\ntitle: x\n"
    block = clean(render({"CITATION.cff": citation}))
    doi = (
        "[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.1.svg)]"
        "(https://doi.org/10.5281/zenodo.1)"
    )
    assert doi in block


def test_a_ghcr_state_with_no_image_class_renders_nothing(render: Render) -> None:
    """A crate and no image: the `ghcr` line has nothing to add to."""
    files = {PUBLISH: publish("rust-crate"), ".badge-states": "crates c\nghcr x\n"}
    assert ghcr_lines(clean(render(files))) == []


def test_an_image_and_an_extension_render_both(render: Render) -> None:
    """oci-image's repository image, then the extension's crate image."""
    extra = "      extension-crate-dir: crates/ext\n"
    files = {PUBLISH: publish("oci-image pgrx-extension", extra)}
    assert ghcr_lines(clean(render(files))) == [ghcr(DB), ghcr("ext")]


def test_a_static_message_keeps_its_equals_signs(render: Render) -> None:
    """The label ends at the first `=`; the message keeps any after it."""
    files = {"docs/size.md": "x\n", ".badge-states": "static docs/size.md k=a=b\n"}
    block = clean(render(files))
    assert "[![k](https://img.shields.io/badge/k-a=b-blue)](docs/size.md)" in block


def test_the_workflows_are_listed_from_the_working_tree(
    render: Render, tmp_path: Path, planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A GIT_DIR naming another repository does not hide the level stub."""
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, env=planted.env, check=True)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    stub = (
        "jobs:\n  l:\n    uses: x/workflows/level.yml@v1\n"
        "    with:\n      tracks: build\n"
    )
    block = clean(render({".github/workflows/l.yml": stub}))
    assert len([line for line in block if line.startswith("[![SLSA build]")]) == 1


def test_a_pending_checklist_leaves_its_dot_empty(render: Render) -> None:
    """`bestpractices pending` is no checklist: the fair dot stays empty."""
    block = clean(render({".badge-states": "bestpractices pending\n"}))
    assert block[-1] == FAIR_NONE


def test_fix_flushes_each_line_as_it_is_printed(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """The skip, then the render: each line reaches the log at once."""
    planted.git("rm", "-q", "--cached", "REUSE.toml")
    out = flushed()
    assert badges.main(["fix"]) == 0
    skipped = f"{FIX}: no README or REUSE.toml, skipped\n"
    assert out.at[-1:] == [skipped]
    planted.git("add", "--", "REUSE.toml")
    assert badges.main(["fix"]) == 0
    rendered = f"{FIX}: rendered 4 line(s) into README.md\n"
    assert out.at[-1:] == [f"{skipped}{rendered}"]
    assert out.getvalue() == f"{skipped}{rendered}"


def test_fix_flushes_what_it_says_and_leaves(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """No end marker, then a refusal: each said line reaches the log at once."""
    out = flushed()
    planted.write("README.md", f"# x\n{badges.BEGIN}\n")
    assert badges.main(["fix"]) == 0
    no_end = layout_refusal(FIX, "2", "none")
    assert out.at[-1:] == [no_end]
    planted.write("README.md", README)
    planted.write("REUSE.toml", reuse_with())
    assert badges.main(["fix"]) == 0
    assert out.at[-1:] == [f"{no_end}{FIX}: {NO_EXPRESSION}\n"]


def test_lint_flushes_each_line_as_it_is_printed(
    linted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """Agreement, the not-adopted skip, the no-sources skip: each flushed."""
    out = flushed()
    assert launcher.ended(lambda: badges.main(["lint"])) == 0
    lines = [f"{LINT}: badge block agrees with the derivation\n"]
    assert out.at[-1:] == ["".join(lines)]
    linted.write("README.md", "# x\n")
    assert launcher.ended(lambda: badges.main(["lint"])) == 0
    lines.append(
        f"{LINT}: no badges:begin marker, machinery not adopted here yet, skipped\n"
    )
    assert out.at[-1:] == ["".join(lines)]
    linted.git("rm", "-q", "-f", "--cached", "README.md")
    assert launcher.ended(lambda: badges.main(["lint"])) == 0
    lines.append(f"{LINT}: no README or REUSE.toml, skipped\n")
    assert out.at[-1:] == ["".join(lines)]
    assert out.getvalue() == "".join(lines)


# The readers one by one, the refusals as raised, and the command line.


def test_tracked_is_asked_of_the_working_tree(
    planted: Planted, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A GIT_DIR naming another repository does not hide the tree's files."""
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, env=planted.env, check=True)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert badges.has("REUSE.toml")


@pytest.mark.usefixtures("planted")
def test_a_tracked_file_gone_from_disk_reads_empty() -> None:
    """A file the working tree deleted reads as no text."""
    assert badges.read("deleted.md") == ""


def test_a_states_file_gone_from_disk_states_nothing(planted: Planted) -> None:
    """The working tree deleted it, git tracks it: no line, and no refusal."""
    planted.write(badges.STATES, "crates demo\n")
    (planted.tree / badges.STATES).unlink()
    refusals: list[project_licence.UnderivedError] = []
    assert badges.States.load(refusals) == badges.States(())
    assert refusals == []


def test_a_workflow_gone_from_disk_calls_nothing(planted: Planted) -> None:
    """The working tree deleted it, git tracks it: still the repository's."""
    ci = ".github/workflows/ci.yml"
    planted.write(ci, "on: workflow_call\njobs:\n  a:\n    uses: o/r@v1\n")
    assert (badges.reusable(ci), len(badges.calls(ci))) == (True, 1)
    (planted.tree / ci).unlink()
    assert (badges.reusable(ci), badges.calls(ci)) == (False, [])


def test_a_step_s_input_is_no_call_s(render: Render) -> None:
    """Only a job calls a workflow: a step's `with` hands on no input."""
    step = (
        "jobs:\n  p:\n    steps:\n"
        "      - uses: o/r@v1\n        with:\n          mint-doi: true\n"
    )
    assert clean(render({".github/workflows/p.yml": step})) == BARE


def test_a_job_named_steps_calls_too(render: Render) -> None:
    """A calling job is told from a step by where it sits, not by its name."""
    stub = "jobs:\n  steps:\n    uses: o/r@v1\n    with:\n      mint-doi: true\n"
    block = clean(render({".github/workflows/p.yml": stub}))
    assert [line for line in block if "(first mint)" in line]


@pytest.mark.parametrize("half", ["fix", "lint"])
def test_a_workflow_that_is_not_yaml_is_red_in_either_half(
    half: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow the parser cannot read is refused by name, never as empty."""
    planted.write(STRAY, "jobs: [\n")
    assert launcher.ended(lambda: badges.main([half])) == 1
    assert capfd.readouterr().err.startswith(f"{FIX}: {STRAY}: ")
    assert planted.read("README.md") == README


def test_publish_inputs_are_read_from_the_publish_call(render: Render) -> None:
    """Another job of the stub that takes a `classes` input declares none."""
    other = "  other:\n    uses: o/r@v1\n    with:\n      classes: wasm-npm\n"
    block = clean(render({PUBLISH: publish("oci-image", other)}))
    assert ghcr_lines(block) == [ghcr(DB)]


@pytest.mark.usefixtures("planted")
def test_no_state_file_is_no_lines() -> None:
    """No tracked .badge-states: no line at all."""
    refused: list[project_licence.UnderivedError] = []
    assert (badges.States.load(refused), refused) == (badges.States(()), [])


# The refusals, raised where found (#2706).
def test_no_download_location_is_a_derivation_refusal() -> None:
    """The kind a fixer says at 0: its words, no subject, status 1 (fails before)."""
    with pytest.raises(project_licence.UnderivedError) as refused:
        badges.org_path({})
    assert isinstance(refused.value, findings.RefusedError)
    assert (
        refused.value.subject,
        str(refused.value),
        refused.value.detail,
        refused.value.status,
    ) == ("", "REUSE.toml carries no SPDX-PackageDownloadLocation", (), 1)


def test_lint_says_a_refusal_and_a_stray_shield_in_one_run(
    planted: Planted, capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """The derivation's refusal, then the stray shields, red once (#2500)."""
    as_task(LINT)
    planted.write("REUSE.toml", NO_LOCATION)
    planted.write("README.md", README + "![x](https://img.shields.io/badge/x-y-blue)\n")
    status = launcher.ended(lambda: badges.main(["lint"]))
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        (
            f"{LINT}: REUSE.toml carries no SPDX-PackageDownloadLocation\n"
            f"{LINT}: shield(s) outside the rendered block:\n"
            "  README.md:8: ![x](https://img.shields.io/badge/x-y-blue)\n"
            "  every badge is rendered by fix:badges — declare a claim of the"
            " repository's own in .badge-states\n"
            "  as 'static <path> <label>=<message>', where <path> is the tracked"
            " file that enforces it\n"
        ),
    )


def test_lint_raises_its_findings_as_one_group(
    planted: Planted, as_task: Callable[[str], None]
) -> None:
    """Each finding is a refusal of the one group (#2706, C item 4)."""
    as_task(LINT)
    planted.write("REUSE.toml", NO_LOCATION)
    planted.write("README.md", README + "![x](https://img.shields.io/badge/x-y-blue)\n")
    with pytest.RaisesGroup(
        pytest.RaisesExc(
            project_licence.UnderivedError,
            match=r"^REUSE\.toml carries no SPDX-PackageDownloadLocation$",
        ),
        pytest.RaisesExc(
            findings.RefusedError, match=r"^shield\(s\) outside the rendered block:$"
        ),
        match=r"^lint:badges is red$",
    ):
        badges.main(["lint"])
