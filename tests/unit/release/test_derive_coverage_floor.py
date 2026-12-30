"""Run `belt derive-coverage-floor` end to end, in process (#1622).

In a planted tree with a stubbed forge (`gh`) and a stubbed measurement
that FAILS if it is called: an artifact for the commit is read and
nothing is measured; one for another commit, or none, is refused by
name and the step measures; and the floor written is the same either
way on one recorded figure. On main before #1622 the first row fails:
the step measures with an artifact present.

The forge's answers are built by tests/unit/release/test_coverage_figures.py's
helpers, shaped on real ones.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    coverage_floor,
    coverage_measure,
    decoded,
    findings,
    launcher,
    pinned,
)
from belt.release import coverage_figures as figures
from belt.release import derive_coverage_floor
from tests.support import shared as support
from tests.support.answering import Answer, answering
from tests.unit.release.test_coverage_figures import (
    LEGS,
    OTHER,
    artifact,
    listing,
    run_record,
    zipped,
)

if TYPE_CHECKING:
    from tests.support import standins

# `belt derive-coverage-floor`, in process: the forge (`gh`), the gate's
# measurement (`mise run coverage:check`) and the extension's
# (`belt coverage-measure`'s `main`) are stubs; the floor is written by
# coverage_floor's writer, for real.

# The forge: answers from files the row planted beside it, keyed by the
# artifact's name, the run's id and the artifact's id, and records every
# call. A path with no planted answer fails as gh does.
GH = """\
#!/usr/bin/env bash
echo "$*" >> "${STUB_DIR}/gh.log"
case "$2" in
  */artifacts\\?name=*)
    n=${2#*name=}
    f="listing-${n%%&*}.json"
    ;;
  */runs/*) f="run-${2##*/}.json" ;;
  */artifacts/*/zip)
    a=${2%/zip}
    f="zip-${a##*/}.zip"
    ;;
  *) f=none ;;
esac
if [[ -f ${STUB_DIR}/${f} ]]; then
  cat "${STUB_DIR}/${f}"
  exit 0
fi
echo "gh: Not Found (HTTP 404)" >&2
exit 1
"""

# `belt coverage-measure`, as the command calls it in process, asked as
# the step (any other label is red by name): `pgrx-majors` names the
# planted majors (or fails with 5 where
# STUB_MAJORS_FAIL is set), and `pgrx` prints the extension's planted
# legs, or fails loudly where the row says nothing may be measured. The
# gate's own legs are never asked of it outside mise (#1667): the
# command measures them through `mise run coverage:check`, and a direct
# call for them here is red by name.
# The statuses the stand-in fails with: `pgrx-majors` refused, a leg
# asked for outside mise, a measurement the row forbids, a measurement
# asked as another task.
MAJORS_FAILED = 3
OUTSIDE_MISE = 98
MEASURED_WHEN_FORBIDDEN = 97
ASKED_AS_ANOTHER = 96


def measure(label: str, selector: str = "all") -> list[str]:
    """Stand in for `coverage_measure.lines` (#2444).

    Returns:
        The selector's lines.

    Raises:
        findings.RefusedError: the row's refusal, in its words and with
            its status.

    """
    if label != derive_coverage_floor.LABEL:
        raise findings.RefusedError(
            f"coverage-measure asked as {label}", status=ASKED_AS_ANOTHER
        )
    if selector == "pgrx-majors":
        if os.environ.get("STUB_MAJORS_FAIL"):
            raise findings.RefusedError(
                "the stub majors listing failed", status=MAJORS_FAILED
            )
        return os.environ.get("STUB_MAJORS", "").split()
    if selector != "pgrx":
        raise findings.RefusedError(
            "coverage-measure measured outside mise: no run to read",
            status=OUTSIDE_MISE,
        )
    with (Path(os.environ["STUB_DIR"]) / "measured.log").open("a") as log:
        log.write("pgrx\n")
    if os.environ.get("STUB_NO_MEASURE"):
        raise findings.RefusedError(
            "the stub measurement (pgrx) was called", status=MEASURED_WHEN_FORBIDDEN
        )
    return os.environ["STUB_PGRX_LEGS"].splitlines()


# `mise run coverage:check`, the command's own measurement of the gate's
# legs (#1667): logged as `all`, they land in coverage-figures.txt
# under ORG_COVERAGE_REPORTS, where `belt coverage-measure`'s `reports`
# path writes them; or it fails loudly where the row says nothing may
# be measured, or as coverage:check does where STUB_CHECK_FAIL is set.
MISE = """\
#!/usr/bin/env bash
[[ "$1 $2" == "run coverage:check" ]] || exit 2
echo all >> "${STUB_DIR}/measured.log"
if [[ -n ${STUB_NO_MEASURE:-} ]]; then
  echo "the stub measurement (all) was called" >&2
  exit 97
fi
[[ -z ${STUB_CHECK_FAIL:-} ]] || exit 1
echo "coverage:check: held"
printf '%s' "${STUB_LEGS}" > "${ORG_COVERAGE_REPORTS}/coverage-figures.txt"
"""

PGRX_LEGS = "pgrx-pg17 96.5\npgrx-pg18 96.25\n"
# What the stub measurement was asked for: the gate's legs, or the
# extension's.
MEASURED_ALL = ["all"]
MEASURED_PGRX = ["pgrx"]


class Derive:
    """`belt derive-coverage-floor`, read or measured, in a planted tree."""

    def __init__(
        self,
        tmp_path: Path,
        capfd: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant the stubs and a committed tree with a floor; run from it."""
        self.capfd = capfd
        self.monkeypatch = monkeypatch
        self.base = Path(str(tmp_path))
        monkeypatch.setattr(coverage_measure, "lines", measure)
        self.stubs = self.base / "stubs"
        store.plant(self.stubs / "gh", GH)
        store.plant(self.stubs / "mise", MISE)
        self.tree = self.base / "tree"
        self.tree.mkdir()
        (self.tree / "a.py").write_text("")
        self.outputs = self.base / "outputs"
        floor = self.tree / ".coverage-floor"
        floor.touch()
        coverage_floor.adopt(floor, LEGS, "v1.0.0")
        capfd.readouterr()
        environ = env(self.base / "home")
        for argv in (
            ["git", "init", "-q"],
            ["git", "add", "-A"],
            ["git", "commit", "-qm", "plant"],
        ):
            subprocess.run(argv, cwd=self.tree, env=environ, check=True)
        self.sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.tree,
            env=environ,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        self.next_id = 100
        self.kept: dict[str, list[dict[str, object]]] = {}
        for name, value in {
            "VERSION": "1.1.0",
            "GITHUB_REPOSITORY": "monumental-archive/.github",
            # Any token: the stub forge reads none. Not a literal, so no
            # credential is written in the source.
            "GH_TOKEN": self.base.name,
            "GITHUB_OUTPUT": str(self.outputs),
            "STUB_DIR": str(self.base),
            "STUB_LEGS": LEGS,
            "STUB_PGRX_LEGS": PGRX_LEGS,
            "STUB_MAJORS": "",
            "PATH": f"{self.stubs}{os.pathsep}{os.environ['PATH']}",
            "ORG_FINDINGS": "",
            # Recorded first, so the name `main` defaults is undone.
            "MISE_TASK_NAME": "",
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("MISE_TASK_NAME")
        monkeypatch.delenv("STUB_NO_MEASURE", raising=False)
        monkeypatch.chdir(self.tree)

    def offer(
        self,
        leg: str,
        text: str,
        *,
        kept_by: str = "",
        ident: int = 0,
        ended: str | None = "success",
    ) -> int:
        """Plant one artifact: its listing entry, the run that kept it, its zip.

        `leg` is "" for the gate job's figures, else `pgrx-pg<major>`;
        `kept_by` is the commit the keeping run was for (this one unless
        named); `ident` is the artifact's id, the run's own unless given;
        `ended` is the run's conclusion, None while it is still going. A
        second one of a name joins the first in the listing, its run's id
        the higher.

        Returns:
            The run's id, which the step's log names.

        """
        self.next_id += 1
        run = self.next_id
        ident = ident or run
        name = figures.name(self.sha, leg)
        entry = artifact(self.sha, kept_by or self.sha, ident=ident, run=run)
        entry["name"] = name
        entries = self.kept.setdefault(name, [])
        entries.append(entry)
        record = run_record(
            kept_by or self.sha,
            status="completed" if ended else "in_progress",
            conclusion=ended,
        )
        record["id"] = run
        record["html_url"] = f"https://example.invalid/runs/{run}"
        (self.base / f"listing-{name}.json").write_text(json.dumps(listing(*entries)))
        (self.base / f"run-{run}.json").write_text(json.dumps(record))
        (self.base / f"zip-{ident}.zip").write_bytes(zipped(text))
        return run

    def none_for(self, leg: str = "") -> None:
        """Plant an empty listing for one artifact name: none was kept."""
        (self.base / f"listing-{figures.name(self.sha, leg)}.json").write_text(
            json.dumps(listing())
        )

    def derive(self, *, measure: bool, majors: str = "") -> tuple[int, str, str]:
        """Run the command as the release job's step does.

        Returns:
            Its status, stdout and stderr.

        """
        self.monkeypatch.setenv("STUB_MAJORS", majors)
        if measure:
            self.monkeypatch.delenv("STUB_NO_MEASURE", raising=False)
        else:
            self.monkeypatch.setenv("STUB_NO_MEASURE", "1")
        status = launcher.ended(lambda: derive_coverage_floor.main([]))
        return (status, *self.capfd.readouterr())

    def measured(self) -> list[str]:
        """Read which measurements the stub was asked for.

        Returns:
            The selectors, in order; empty when nothing was measured.

        """
        log = self.base / "measured.log"
        return log.read_text().split() if log.exists() else []

    def emitted(self) -> str | None:
        """Read the `files` output the step stated.

        Returns:
            Its value; None when the step stated none.

        """
        if not self.outputs.exists():
            return None
        lines = self.outputs.read_text().splitlines()
        values = [line.removeprefix("files=") for line in lines]
        assert len(values) == 1, lines
        return values[0]


@pytest.fixture
def derive_state(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    store: standins.Store,
) -> Derive:
    """Give each row its own Derive.

    Returns:
        The row's Derive.

    """
    return Derive(tmp_path, capfd, monkeypatch, env=env, store=store)


def test_the_version_is_required(
    derive_state: Derive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The floor records the release it was measured for."""
    monkeypatch.delenv("VERSION")
    status, out, err = derive_state.derive(measure=False)
    assert (status, out) == (1, "")
    assert err == (
        "release:coverage-floor: VERSION must be set (the version being released)\n"
    )
    assert derive_state.emitted() is None


@pytest.mark.usefixtures("derive_state")
def test_no_version_raises_the_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """No VERSION: one `findings.RefusedError`, its words, no subject, status 1."""
    monkeypatch.delenv("VERSION")
    with pytest.raises(findings.RefusedError) as refused:
        derive_coverage_floor.main([])
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "VERSION must be set (the version being released)",
        "",
        1,
    )


def test_a_failed_measurement_raises_the_refusal(
    derive_state: Derive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """coverage:check red: `measured` raises the refusal naming the commit."""
    monkeypatch.setenv("STUB_CHECK_FAIL", "1")
    with pytest.raises(findings.RefusedError) as refused:
        derive_coverage_floor.measured(derive_state.sha)
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        f"coverage:check failed measuring {derive_state.sha} (above)",
        "",
        1,
    )


def test_no_floor_file_is_an_adoption_decision_not_a_failure(
    derive_state: Derive,
) -> None:
    """The belt offers the mechanism; the committed file is the adoption."""
    (derive_state.tree / ".coverage-floor").unlink()
    status, out, err = derive_state.derive(measure=False)
    assert (status, out, err) == (
        0,
        "release:coverage-floor: no .coverage-floor, skipped\n",
        "",
    )
    assert derive_state.emitted() is not None
    assert not derive_state.emitted()
    assert not derive_state.measured()


def test_usage_errors_are_status_two(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        derive_coverage_floor.main(["--version", "1.1.0"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt derive-coverage-floor: error: unrecognized arguments: --version 1.1.0"
    )


def test_the_commits_artifact_is_read_and_nothing_measured(
    derive_state: Derive,
) -> None:
    """The figure the gate kept becomes the floor; the step measures nothing."""
    run = derive_state.offer("", LEGS)
    status, _, err = derive_state.derive(measure=False)
    assert status == 0, err
    assert not derive_state.measured(), err
    assert (
        f"release:coverage-floor: read coverage-figures-{derive_state.sha} from"
        f" https://example.invalid/runs/{run}\n"
    ) == err
    assert derive_state.emitted() == ".coverage-floor"
    api = "api repos/monumental-archive/.github/actions"
    assert (derive_state.base / "gh.log").read_text().splitlines() == [
        f"{api}/artifacts?name=coverage-figures-{derive_state.sha}&per_page=100",
        f"{api}/runs/{run}",
        f"{api}/artifacts/{run}/zip",
    ]


# The finished run's artifact id and the unfinished one's, either higher.
@pytest.mark.parametrize(("finished", "going"), [(902, 901), (901, 902)])
def test_a_finished_runs_figures_are_read_past_one_still_going(
    derive_state: Derive, finished: int, going: int
) -> None:
    """The run still going is refused by name, and the next one read (#3640)."""
    unfinished = derive_state.offer("", "python 1.0\n", ident=going, ended=None)
    run = derive_state.offer("", LEGS, ident=finished)
    status, _, err = derive_state.derive(measure=False)
    assert status == 0, err
    assert err == (
        "release:coverage-floor: not reading the gate's figures:"
        f" run {unfinished} is in_progress/None, not completed/success\n"
        f"release:coverage-floor: read coverage-figures-{derive_state.sha} from"
        f" https://example.invalid/runs/{run}\n"
    )
    assert not derive_state.measured()
    assert derive_state.emitted() == ".coverage-floor"


@pytest.mark.parametrize(("finished", "going"), [(902, 901), (901, 902)])
def test_the_first_runs_figures_are_read_and_no_later_run_asked_for(
    derive_state: Derive, finished: int, going: int
) -> None:
    """The queue's run finished before the push's began: it alone is read (#3640)."""
    run = derive_state.offer("", LEGS, ident=finished)
    derive_state.offer("", "python 1.0\n", ident=going, ended=None)
    status, _, err = derive_state.derive(measure=False)
    assert status == 0, err
    assert err == (
        f"release:coverage-floor: read coverage-figures-{derive_state.sha} from"
        f" https://example.invalid/runs/{run}\n"
    )
    assert not derive_state.measured()


def test_no_finished_run_measures_saying_why_for_each(derive_state: Derive) -> None:
    """One run failed, one still going: both named, and the step measures."""
    failed = derive_state.offer("", LEGS, ended="failure")
    going = derive_state.offer("", LEGS, ended=None)
    status, _, err = derive_state.derive(measure=True)
    assert status == 0, err
    assert err == (
        "release:coverage-floor: not reading the gate's figures:"
        f" run {failed} is completed/failure, not completed/success\n"
        "release:coverage-floor: not reading the gate's figures:"
        f" run {going} is in_progress/None, not completed/success\n"
        f"release:coverage-floor: measuring {derive_state.sha}\n"
        "coverage:check: held\n"
    )
    assert derive_state.measured() == MEASURED_ALL


def test_a_finished_runs_unreadable_figures_leave_the_next_to_be_read(
    derive_state: Derive,
) -> None:
    """An artifact refused for what it holds: said, and the other one read."""
    derive_state.offer("", "")
    run = derive_state.offer("", LEGS)
    status, _, err = derive_state.derive(measure=False)
    assert status == 0, err
    assert err == (
        "release:coverage-floor: not reading the gate's figures:"
        " coverage-figures.txt holds no leg\n"
        f"release:coverage-floor: read coverage-figures-{derive_state.sha} from"
        f" https://example.invalid/runs/{run}\n"
    )
    assert not derive_state.measured()


def test_another_commits_artifact_is_refused_and_the_step_measures(
    derive_state: Derive,
) -> None:
    """Never a floor from another commit's figure."""
    derive_state.offer("", LEGS, kept_by=OTHER)
    status, _, err = derive_state.derive(measure=True)
    assert status == 0, err
    assert derive_state.measured() == MEASURED_ALL
    assert f"was kept by a run of {OTHER}, not {derive_state.sha}" in err
    assert f"release:coverage-floor: measuring {derive_state.sha}" in err


def test_no_artifact_measures_saying_so(derive_state: Derive) -> None:
    """A repository with no queue, or a run that kept nothing."""
    derive_state.none_for()
    status, out, err = derive_state.derive(measure=True)
    assert status == 0, err
    assert derive_state.measured() == MEASURED_ALL
    # coverage:check's own output is the log's, on stderr.
    assert "coverage:check: held" not in out
    assert (
        f"release:coverage-floor: not reading the gate's figures: no unexpired"
        f" gate artifact coverage-figures-{derive_state.sha}\n"
        f"release:coverage-floor: measuring {derive_state.sha}\n"
        "coverage:check: held\n"
    ) == err
    assert derive_state.emitted() == ".coverage-floor"


@pytest.mark.parametrize("unset", ["GH_TOKEN", "GITHUB_REPOSITORY"])
def test_no_forge_measures_saying_so(
    derive_state: Derive, monkeypatch: pytest.MonkeyPatch, unset: str
) -> None:
    """No token or no repository: nothing is asked of the forge."""
    derive_state.offer("", LEGS)
    monkeypatch.delenv(unset)
    status, _, err = derive_state.derive(measure=True)
    assert status == 0, err
    assert derive_state.measured() == MEASURED_ALL
    assert not (derive_state.base / "gh.log").exists()
    assert (
        "release:coverage-floor: not reading the gate's figures:"
        " no GH_TOKEN or GITHUB_REPOSITORY\n"
    ) in err


def test_no_gh_of_the_belts_is_red_and_measures_nothing(
    derive_state: Derive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job that installed no gh is wrong, never a reason to measure (#3544)."""
    (derive_state.stubs / "gh").unlink()
    monkeypatch.setenv("PATH", support.git_only(derive_state.stubs))
    status, _, err = derive_state.derive(measure=True)
    assert (status, err.splitlines()[-2:]) == (
        1,
        ["release:coverage-floor: gh is not on PATH", f"  {pinned.FIX}"],
    )
    assert not derive_state.measured()


def test_a_forge_call_that_fails_measures_naming_it(derive_state: Derive) -> None:
    """The forge refused the listing (none planted): the call and its status."""
    status, _, err = derive_state.derive(measure=True)
    assert status == 0, err
    assert derive_state.measured() == MEASURED_ALL
    assert (
        "release:coverage-floor: not reading the gate's figures: gh api"
        " repos/monumental-archive/.github/actions/artifacts?name="
        f"coverage-figures-{derive_state.sha}&per_page=100 exited 1\n"
    ) in err


def test_a_forge_answer_that_is_not_json_measures(derive_state: Derive) -> None:
    """decoded.py's refusal becomes the step's."""
    (derive_state.base / f"listing-{figures.name(derive_state.sha)}.json").write_text(
        "<html>rate limited</html>"
    )
    status, _, err = derive_state.derive(measure=True)
    assert status == 0, err
    assert derive_state.measured() == MEASURED_ALL
    assert (
        "release:coverage-floor: not reading the gate's figures: the forge"
        " answered with something that is not JSON"
    ) in err


def test_a_failed_measurement_fails_the_step(
    derive_state: Derive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """coverage:check red: a finding, and no floor carried."""
    derive_state.none_for()
    monkeypatch.setenv("STUB_CHECK_FAIL", "1")
    status, _, err = derive_state.derive(measure=True)
    assert status == 1
    assert err.endswith(
        f"release:coverage-floor: coverage:check failed measuring"
        f" {derive_state.sha} (above)\n"
    )
    assert derive_state.emitted() is None


def test_a_failed_majors_listing_is_the_steps_status(
    derive_state: Derive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The measurement's own status is the step's."""
    derive_state.offer("", LEGS)
    monkeypatch.setenv("STUB_MAJORS_FAIL", "1")
    status, _, err = derive_state.derive(measure=False)
    assert status == MAJORS_FAILED, err
    assert err.endswith(
        f"{derive_coverage_floor.LABEL}: the stub majors listing failed\n"
    ), err
    assert derive_state.emitted() is None


def test_a_floor_the_writer_refuses_carries_nothing(derive_state: Derive) -> None:
    """A leg measured below its floor: the writer's refusal, no file stated."""
    derive_state.offer("", "python 50.0\npython-branches 50.0\n")
    status, _, err = derive_state.derive(measure=False)
    assert status == 1
    assert "python" in err
    assert derive_state.emitted() is None


def test_the_floor_is_the_same_either_way(derive_state: Derive) -> None:
    """One recorded figure, read or measured: the same file is written."""
    before = (derive_state.tree / ".coverage-floor").read_text()
    written = {}
    for read in (True, False):
        (derive_state.tree / ".coverage-floor").write_text(before)
        if read:
            derive_state.offer("", LEGS)
        else:
            derive_state.none_for()
        status, _, err = derive_state.derive(measure=not read)
        assert status == 0, err
        written[read] = (derive_state.tree / ".coverage-floor").read_text()
    assert written[True] == written[False]
    assert "v1.1.0" in written[True]


def test_every_majors_figure_is_read_and_nothing_measured(derive_state: Derive) -> None:
    """Each pgrx job's figure read, each run named: no measurement (#1692)."""
    derive_state.offer("", LEGS)
    runs = {
        major: derive_state.offer(f"pgrx-pg{major}", line + "\n")
        for major, line in (("17", "pgrx-pg17 96.5"), ("18", "pgrx-pg18 96.25"))
    }
    status, _, err = derive_state.derive(measure=False, majors="17 18")
    assert status == 0, err
    assert not derive_state.measured(), err
    for major, run in runs.items():
        assert (
            "release:coverage-floor: read"
            f" coverage-figures-pgrx-pg{major}-{derive_state.sha}"
            f" from https://example.invalid/runs/{run}"
        ) in err
    floor = (derive_state.tree / ".coverage-floor").read_text().splitlines()
    assert "# derived: v1.1.0" in floor
    assert "# legs: python python-branches pgrx-pg17 pgrx-pg18" in floor


def test_a_missing_major_measures_the_extension_naming_it(derive_state: Derive) -> None:
    """pg18's job kept nothing: every major is measured, pg18 named."""
    derive_state.offer("", LEGS)
    derive_state.offer("pgrx-pg17", "pgrx-pg17 96.5\n")
    derive_state.none_for("pgrx-pg18")
    status, _, err = derive_state.derive(measure=True, majors="17 18")
    assert status == 0, err
    assert derive_state.measured() == MEASURED_PGRX
    assert (
        "release:coverage-floor: no figure read for the extension at pg18;"
        " measuring every major\n"
    ) in err


def test_every_missing_major_is_named(derive_state: Derive) -> None:
    """Both majors kept nothing: both named, in order."""
    derive_state.offer("", LEGS)
    derive_state.none_for("pgrx-pg17")
    derive_state.none_for("pgrx-pg18")
    status, _, err = derive_state.derive(measure=True, majors="17 18")
    assert status == 0, err
    assert derive_state.measured() == MEASURED_PGRX
    assert "no figure read for the extension at pg17 pg18;" in err


def test_a_figure_for_another_major_is_refused(derive_state: Derive) -> None:
    """pg18's artifact holding pg17's line is not pg18's figure."""
    derive_state.offer("", LEGS)
    derive_state.offer("pgrx-pg17", "pgrx-pg17 96.5\n")
    derive_state.offer("pgrx-pg18", "pgrx-pg17 96.5\n")
    status, _, err = derive_state.derive(measure=True, majors="17 18")
    assert status == 0, err
    assert derive_state.measured() == MEASURED_PGRX
    assert "coverage-figures.txt holds pgrx-pg17, not exactly pgrx-pg18" in err
    assert "no figure read for the extension at pg18" in err


def test_another_commits_major_is_refused(derive_state: Derive) -> None:
    """A pgrx job of another commit kept pg17's figure: refused, measured."""
    derive_state.offer("", LEGS)
    derive_state.offer("pgrx-pg17", "pgrx-pg17 96.5\n", kept_by=OTHER)
    derive_state.offer("pgrx-pg18", "pgrx-pg18 96.25\n")
    status, _, err = derive_state.derive(measure=True, majors="17 18")
    assert status == 0, err
    assert derive_state.measured() == MEASURED_PGRX
    assert (
        f"coverage-figures-pgrx-pg17-{derive_state.sha} was kept by a run of {OTHER}"
        in err
    )
    assert "no figure read for the extension at pg17" in err


def test_a_floor_the_law_refuses_is_refused_before_anything_is_measured(
    derive_state: Derive,
) -> None:
    """No record to hold to: `load`'s refusal, and nothing asked (#2143, #2893)."""
    floor = derive_state.tree / ".coverage-floor"
    floor.write_text("python 90\n")
    status, out, err = derive_state.derive(measure=False)
    assert (status, out) == (1, "")
    assert err == (
        "release:coverage-floor: .coverage-floor records no `legs:` line: the"
        " line names every leg the gate measures, and each has a floor of its own"
        " (#2143). Write the file from a real measurement with"
        " `mise run coverage:adopt`\n"
    )
    assert not (derive_state.base / "gh.log").exists()
    assert not derive_state.measured()
    assert floor.read_text() == "python 90\n"
    assert derive_state.emitted() is None


def test_a_tree_git_cannot_read_stops_the_step(
    derive_state: Derive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No commit to read the figure of: git's own failure, nothing measured."""
    monkeypatch.setenv("GIT_DIR", str(derive_state.base / "no-repository"))
    status, _, err = derive_state.derive(measure=False)
    assert status == 1
    assert "git could not name the commit to measure (exit 128): fatal: " in err
    assert not (derive_state.base / "gh.log").exists()


@pytest.mark.usefixtures("derive_state")
def test_a_commit_whose_id_is_not_utf8_is_refused() -> None:
    """Git's answer is read by the belt's one rule (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff\n")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        derive_coverage_floor.derive("1.1.0")
