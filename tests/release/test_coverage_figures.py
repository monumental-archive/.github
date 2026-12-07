"""The release job derives the floor from the gate's figure (#1622).

Two halves. `coverage_figures.py`'s decisions, row by row, each refusal
asserted by its message. Then `belt derive-coverage-floor` end to end,
in process, in a planted tree with a stubbed forge (`gh`) and a stubbed
measurement that FAILS if it is called: an artifact for the commit is read and
nothing is measured; one for another commit, or none, is refused by
name and the step measures; and the floor written is the same either
way on one recorded figure. On main before #1622 the first row fails:
the step measures with an artifact present.

The forge's answers are shaped on real ones: the artifacts listing and
a merge-group run read from monumental-archive/.github on 2026-11-20
(`gh api .../actions/artifacts?name=coverage-reports`, `.../runs`), with
the ids, commits and outcomes each row needs.
"""

import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from belt import coverage_floor, coverage_measure
from belt.release import coverage_figures as figures
from belt.release import derive_coverage_floor
from belt.testing.typed_pytest import fixture
from tests import support

SHA = "977d99f0ee27ca9d8a3c9c4cf5911105c88241bf"
OTHER = "2980f36dba6e88b75ecd97536850263c140a4103"
LEGS = "python 95.23\npython-branches 91.45\n"


def artifact(
    sha: str,
    head: str,
    *,
    ident: int = 14582536594,
    run: int = 44631546473,
    expired: bool = False,
) -> dict[str, object]:
    """Build one artifacts-listing entry, in GitHub's shape.

    Returns:
        The entry.

    """
    return {
        "expired": expired,
        "id": ident,
        "name": figures.name(sha),
        "workflow_run": {
            "head_branch": "main",
            "head_repository_id": 1328349227,
            "head_sha": head,
            "id": run,
            "repository_id": 1328349227,
        },
    }


def listing(*entries: dict[str, object]) -> dict[str, object]:
    """Build an artifacts listing.

    Returns:
        The listing.

    """
    return {"total_count": len(entries), "artifacts": list(entries)}


def run_record(
    head: str,
    *,
    event: str = "merge_group",
    status: str = "completed",
    conclusion: str | None = "success",
) -> dict[str, object]:
    """Build one workflow run, in GitHub's shape.

    Returns:
        The run.

    """
    return {
        "conclusion": conclusion,
        "event": event,
        "head_sha": head,
        "html_url": "https://github.com/monumental-archive/.github/actions/runs/44631546473",
        "id": 44631546473,
        "name": "gate",
        "status": status,
    }


def zipped(text: str | bytes | None, member: str = figures.FILE) -> bytes:
    """Zip a figures file as the artifact download does.

    Returns:
        The archive's bytes.

    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if text is not None:
            archive.writestr(member, text)
    return buffer.getvalue()


# Which artifact is this commit's.
def test_the_commits_own_artifact_is_chosen() -> None:
    """Named for the commit, kept by a run of the commit."""
    got = figures.choose(listing(artifact(SHA, SHA)), SHA)
    assert figures.Choice(14582536594, 44631546473) == got


def test_the_newest_of_two_is_chosen() -> None:
    """A re-run kept a second one: the newest artifact wins."""
    got = figures.choose(
        listing(
            artifact(SHA, SHA, ident=1, run=10), artifact(SHA, SHA, ident=2, run=20)
        ),
        SHA,
    )
    assert figures.Choice(2, 20) == got


def kept(sha: str, head: object, **fields: object) -> dict[str, object]:
    """Build an artifacts-listing entry kept by a run of `head`.

    Returns:
        `artifact(sha, ...)`'s entry, its keeping run's head as given,
        and any of its own fields replaced.

    """
    run = {"head_sha": head, "id": 44631546473}
    return artifact(sha, SHA) | {"workflow_run": run} | fields


NONE = f"no unexpired gate artifact coverage-figures-{SHA}"


@pytest.mark.parametrize(
    ("given", "said"),
    [
        pytest.param(given, said, id=case)
        for case, given, said in [
            ("none", listing(), NONE),
            ("expired", listing(artifact(SHA, SHA, expired=True)), NONE),
            (
                "another commit",
                listing(artifact(SHA, OTHER)),
                (
                    f"the artifact coverage-figures-{SHA} was kept by a run of {OTHER},"
                    f" not {SHA}"
                ),
            ),
            (
                "two other commits",
                listing(artifact(SHA, SHA[::-1]), artifact(SHA, OTHER)),
                (
                    f"the artifact coverage-figures-{SHA} was kept by a run of {OTHER},"
                    f" {SHA[::-1]}, not {SHA}"
                ),
            ),
            (
                "not a listing",
                ["artifacts"],
                "the artifacts listing is not one GitHub writes",
            ),
            (
                "an id not a number",
                listing(kept(SHA, SHA, id="14582536594")),
                f"the artifact coverage-figures-{SHA}'s id is not an integer",
            ),
            (
                "a run id not a number",
                listing(
                    kept(SHA, SHA, workflow_run={"head_sha": SHA, "id": "44631546473"})
                ),
                f"the artifact coverage-figures-{SHA}'s run id is not an integer",
            ),
            (
                "an id not a number beside a good one",
                listing(artifact(SHA, SHA), kept(SHA, SHA, id=True)),
                f"the artifact coverage-figures-{SHA}'s id is not an integer",
            ),
            (
                "a run not an object",
                listing(kept(SHA, SHA, workflow_run=44631546473)),
                f"the artifact coverage-figures-{SHA}'s run is not an object",
            ),
            (
                "no head",
                listing(kept(SHA, None)),
                f"the artifact coverage-figures-{SHA}'s run head is not a string",
            ),
        ]
    ],
)
def test_refusals_say_why(given: object, said: str) -> None:
    """No artifact, an expired one, another commit's, a strange listing."""
    with pytest.raises(figures.RefusedError) as raised:
        figures.choose(given, SHA)
    assert str(raised.value) == said


@pytest.mark.parametrize(
    "stray",
    [
        pytest.param("an artifact", id="entry"),
        pytest.param(
            kept(SHA[::-1], SHA, workflow_run=44631546473),
            id="another name's, its run not an object",
        ),
        pytest.param(kept(SHA[::-1], SHA, id="x"), id="another name's, its id bad"),
        pytest.param(kept(SHA[::-1], None), id="another name's, no head"),
        pytest.param(kept(SHA, SHA, id="x", expired=True), id="expired, its id bad"),
    ],
)
def test_a_stray_entry_before_the_commits_own_is_passed_over(stray: object) -> None:
    """An entry not in GitHub's shape is no artifact; the next is read."""
    got = figures.choose({"artifacts": [stray, artifact(SHA, SHA)]}, SHA)
    assert figures.Choice(14582536594, 44631546473) == got


# The run that kept the artifact judged the tree that lands.
@pytest.mark.parametrize("event", ["merge_group", "push"])
def test_a_green_merge_group_or_push_run_is_named(event: str) -> None:
    """Its address is what the step's log names."""
    assert (
        figures.judge(run_record(SHA, event=event), SHA)
        == "https://github.com/monumental-archive/.github/actions/runs/44631546473"
    )


@pytest.mark.parametrize(
    ("given", "said"),
    [
        pytest.param(given, said, id=case)
        for case, given, said in [
            (
                "another commit",
                run_record(OTHER),
                f"run 44631546473 is for {OTHER}, not {SHA}",
            ),
            (
                "pull request",
                run_record(SHA, event="pull_request"),
                "run 44631546473 is a pull_request run, not merge_group or push",
            ),
            (
                "in progress",
                run_record(SHA, status="in_progress", conclusion=None),
                "run 44631546473 is in_progress/None, not completed/success",
            ),
            (
                "failed",
                run_record(SHA, conclusion="failure"),
                "run 44631546473 is completed/failure, not completed/success",
            ),
            ("not a run", [SHA], "the run is not one GitHub writes"),
        ]
    ],
)
def test_judge_refusals_say_why(given: object, said: str) -> None:
    """Another commit, a pull request's run, a run not green, not a run."""
    with pytest.raises(figures.RefusedError) as raised:
        figures.judge(given, SHA)
    assert str(raised.value) == said


def test_a_run_with_no_address_is_named_by_its_id() -> None:
    """The step's log names the run either way."""
    record = run_record(SHA)
    del record["html_url"]
    assert figures.judge(record, SHA) == "run 44631546473"


# The file holds `belt coverage-measure`'s leg lines and nothing else.
def test_the_lines_come_back_as_written() -> None:
    """Read out of the zip, newline-terminated."""
    assert figures.figures(figures.unpack(zipped(LEGS))) == LEGS


def test_a_leg_not_held_is_a_leg_line() -> None:
    """`<leg> not-held` (#2163) reaches the derivation, which keeps it."""
    text = "plpgsql 95.00\nplpgsql-branches not-held\n"
    assert text == figures.figures(figures.unpack(zipped(text)))
    with pytest.raises(figures.RefusedError):
        figures.figures("plpgsql-branches held\n")


@pytest.mark.parametrize(
    ("data", "said"),
    [
        pytest.param(data, said, id=case)
        for case, data, said in [
            ("empty", zipped(""), "coverage-figures.txt holds no leg"),
            (
                "stray line",
                zipped("python 95.23\nupload lcov.info\n"),
                "holds a line that is not a leg: 'upload lcov.info'",
            ),
            (
                "no member",
                zipped(None),
                "the artifact holds no readable coverage-figures.txt",
            ),
            (
                "not a zip",
                b"not a zip",
                "the artifact holds no readable coverage-figures.txt",
            ),
            (
                "not UTF-8",
                zipped(b"python \xff\n"),
                (
                    "the artifact holds no readable coverage-figures.txt"
                    " (not UTF-8: byte 7 cannot be decoded)"
                ),
            ),
        ]
    ],
)
def test_figures_refusals_say_why(data: bytes, said: str) -> None:
    """Empty, a stray line, no file in the zip, not a zip, not UTF-8."""
    with pytest.raises(figures.RefusedError) as raised:
        figures.figures(figures.unpack(data))
    assert said in str(raised.value)


# A pgrx job's figure: its own name, and exactly its leg (#1692).
def test_the_name_carries_the_leg() -> None:
    """`coverage-figures-pgrx-pg17-<sha>` beside the gate's own."""
    assert f"coverage-figures-{SHA}" == figures.name(SHA)
    assert f"coverage-figures-pgrx-pg17-{SHA}" == figures.name(SHA, "pgrx-pg17")


def test_choose_reads_the_legs_name_only() -> None:
    """The gate's artifact is not pg17's, and pg17's is."""
    gate = artifact(SHA, SHA, ident=1, run=10)
    pg17 = {
        **artifact(SHA, SHA, ident=2, run=20),
        "name": figures.name(SHA, "pgrx-pg17"),
    }
    got = figures.choose(listing(gate, pg17), SHA, "pgrx-pg17")
    assert figures.Choice(2, 20) == got
    with pytest.raises(figures.RefusedError) as raised:
        figures.choose(listing(gate), SHA, "pgrx-pg17")
    assert f"no unexpired gate artifact coverage-figures-pgrx-pg17-{SHA}" in str(
        raised.value
    )


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("pgrx-pg18 96.5\n", "holds pgrx-pg18, not exactly pgrx-pg17"),
        (
            "pgrx-pg17 96.5\npython 90.0\n",
            "holds pgrx-pg17 python, not exactly pgrx-pg17",
        ),
    ],
)
def test_exactly_the_leg(text: str, said: str) -> None:
    """Its line alone; another major's, or a second line, is refused."""
    assert figures.figures("pgrx-pg17 96.5\n", "pgrx-pg17") == "pgrx-pg17 96.5\n"
    with pytest.raises(figures.RefusedError) as raised:
        figures.figures(text, "pgrx-pg17")
    assert said in str(raised.value)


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

# `belt coverage-measure`, as the command calls it in process:
# `pgrx-majors` names the planted majors (or fails with 5 where
# STUB_MAJORS_FAIL is set), and `pgrx` prints the extension's planted
# legs, or fails loudly where the row says nothing may be measured. The
# gate's own legs are never asked of it outside mise (#1667): the
# command measures them through `mise run coverage:check`, and a direct
# call for them here is red by name.
# The statuses the stand-in fails with: `pgrx-majors` refused, a leg
# asked for outside mise, a measurement the row forbids.
MAJORS_FAILED = 3
OUTSIDE_MISE = 98
MEASURED_WHEN_FORBIDDEN = 97


def measure(_label: str, selector: str = "all") -> list[str]:
    """Stand in for `coverage_measure.lines` (#2444).

    Returns:
        The selector's lines.

    Raises:
        coverage_measure.RedError: the row's refusal, with its status.

    """
    if selector == "pgrx-majors":
        if os.environ.get("STUB_MAJORS_FAIL"):
            raise coverage_measure.RedError(MAJORS_FAILED)
        return os.environ.get("STUB_MAJORS", "").split()
    if selector != "pgrx":
        print("coverage-measure measured outside mise: no run to read", file=sys.stderr)
        raise coverage_measure.RedError(OUTSIDE_MISE)
    with (Path(os.environ["STUB_DIR"]) / "measured.log").open("a") as log:
        log.write("pgrx\n")
    if os.environ.get("STUB_NO_MEASURE"):
        print("the stub measurement (pgrx) was called", file=sys.stderr)
        raise coverage_measure.RedError(MEASURED_WHEN_FORBIDDEN)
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
MEASURED_ALL: list[str] = ["all"]
MEASURED_PGRX: list[str] = ["pgrx"]


class Derive:
    """`belt derive-coverage-floor`, read or measured, in a planted tree."""

    def __init__(
        self,
        tmp_path: Path,
        capfd: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
        *,
        belt: support.Belt,
        env: support.Env,
    ) -> None:
        """Plant the stubs and a committed tree with a floor; run from it."""
        self.capfd = capfd
        self.monkeypatch = monkeypatch
        self.base = Path(str(tmp_path))
        belt_dir = belt(self.base / "canon")
        monkeypatch.setattr(coverage_measure, "lines", measure)
        self.stubs = self.base / "stubs"
        self.stubs.mkdir()
        for path, text in ((self.stubs / "gh", GH), (self.stubs / "mise", MISE)):
            path.write_text(text)
            path.chmod(0o755)
        self.tree = self.base / "tree"
        self.tree.mkdir()
        (self.tree / "a.py").write_text("")
        self.outputs = self.base / "outputs"
        monkeypatch.setattr(sys, "stdin", io.StringIO(LEGS))
        assert not coverage_floor.main([
            *("--path", str(self.tree / ".coverage-floor")),
            *("write", "--adopt", "--provenance", "v1.0.0"),
        ])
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
            "ORG_BELT_DIR": str(belt_dir),
            "ORG_FINDINGS": "",
            # Recorded first, so the name `main` defaults is undone.
            "MISE_TASK_NAME": "",
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("MISE_TASK_NAME")
        monkeypatch.delenv("STUB_NO_MEASURE", raising=False)
        monkeypatch.chdir(self.tree)

    def offer(self, leg: str, text: str, *, kept_by: str = "") -> int:
        """Plant one artifact: its listing, the run that kept it, its zip.

        `leg` is "" for the gate job's figures, else `pgrx-pg<major>`;
        `kept_by` is the commit the keeping run was for (this one unless
        named).

        Returns:
            The run's id, which the step's log names.

        """
        self.next_id += 1
        ident = self.next_id
        name = figures.name(self.sha, leg)
        entry = artifact(self.sha, kept_by or self.sha, ident=ident, run=ident)
        entry["name"] = name
        record = run_record(kept_by or self.sha)
        record["id"] = ident
        record["html_url"] = f"https://example.invalid/runs/{ident}"
        (self.base / f"listing-{name}.json").write_text(json.dumps(listing(entry)))
        (self.base / f"run-{ident}.json").write_text(json.dumps(record))
        (self.base / f"zip-{ident}.zip").write_bytes(zipped(text))
        return ident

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
        status = derive_coverage_floor.main([])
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


@fixture
def derive_state(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    belt: support.Belt,
    env: support.Env,
) -> Derive:
    """Give each row its own Derive.

    Returns:
        The row's Derive.

    """
    return Derive(tmp_path, capfd, monkeypatch, belt=belt, env=env)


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


def test_no_floor_file_is_an_adoption_decision_not_a_failure(
    derive_state: Derive,
) -> None:
    """The belt offers the mechanism; the committed file is the adoption."""
    (derive_state.tree / ".coverage-floor").unlink()
    status, out, err = derive_state.derive(measure=False)
    assert (status, out, err) == (0, "no .coverage-floor, skipped\n", "")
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


def test_a_floor_a_release_did_not_write_is_not_repaired(
    derive_state: Derive,
) -> None:
    """No record to hold to: refused, never adopted over (#2143)."""
    floor = derive_state.tree / ".coverage-floor"
    floor.write_text("python 90\n")
    derive_state.offer("", LEGS)
    status, _, err = derive_state.derive(measure=False)
    assert status == 1
    assert err.endswith(
        "release:coverage-floor: a release does not repair a floor it did not"
        " write — fix the file, then release\n"
    )
    assert floor.read_text() == "python 90\n"
    assert derive_state.emitted() is None


def test_a_tree_git_cannot_read_stops_the_step(
    derive_state: Derive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No commit to read the figure of: git's own failure, nothing measured."""
    monkeypatch.setenv("GIT_DIR", str(derive_state.base / "no-repository"))
    with pytest.raises(subprocess.CalledProcessError) as failed:
        derive_state.derive(measure=False)
    assert failed.value.returncode == support.GIT_FATAL
    assert not (derive_state.base / "gh.log").exists()


def test_the_help_names_the_command(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        derive_coverage_floor.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt derive-coverage-floor [-h]\n\n"
            "Re-derive the coverage floor from the tree being released\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )
