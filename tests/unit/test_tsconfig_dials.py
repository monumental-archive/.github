"""Table tests for the tsconfig dial floor (#699).

One row per branch of each guard, both directions: a config that states
the org's level and the nearest one that does not. The org's level itself
is read from the DELIVERED `mise/tsc-flags.txt`, through `belt.tree`,
rather than a copy, so a dial added to that file is covered the moment
it lands — which is the whole point of deriving the comparison from it.
The rows that judge the canon's own scaffold stub are
tests/repo/test_tsconfig_dials.py's.

Mutation-checked: each test was run against a deliberately broken helper
and observed to fail. A floor check that admits a weaker config looks
exactly like a floor check that works.
"""

import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, tsconfig_dials
from tests.support.tsconfig_dials import FLAGS_FILE, TASK, command, judged, passed

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

ABSENT = (
    '"strict" is absent — the belt forces it for tsc, but every other'
    " type-aware tool reads this file and would not"
)
UNCOMPARABLE = (
    "--target es2025 — a value this check cannot compare; teach it the shape"
    " rather than letting the dial go unenforced"
)


def flags(*lines: str) -> Path:
    """Write a flags file into a temporary tree.

    Returns:
        Its path.

    """
    path = Path(tempfile.mkdtemp()) / "tsc-flags.txt"
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture
def required() -> dict[str, bool]:
    """Read the org's level out of the delivered flags file.

    Returns:
        Each dial and the value a conforming config must state.

    """
    level, _unreadable = tsconfig_dials.dials(FLAGS_FILE)
    return level


# The file the org actually ships must be comparable as it stands.
def test_every_flag_is_readable() -> None:
    """A flag this check cannot compare is a dial nobody enforces."""
    _level, unreadable = tsconfig_dials.dials(FLAGS_FILE)
    assert unreadable == []


def test_the_level_is_not_empty(required: dict[str, bool]) -> None:
    """An empty level would pass every config in the org."""
    assert required


def test_the_inverted_dials_are_required_false(required: dict[str, bool]) -> None:
    """`--allowUnreachableCode false` must demand false, not true."""
    assert required["allowUnreachableCode"] is False
    assert required["allowUnusedLabels"] is False
    assert required["skipLibCheck"] is False


def test_a_bare_flag_is_required_true(required: dict[str, bool]) -> None:
    """The ordinary shape."""
    assert required["strict"] is True
    assert required["noUncheckedIndexedAccess"] is True


def test_declaration_is_required(required: dict[str, bool]) -> None:
    """TS5069: isolatedDeclarations cannot be set without it."""
    assert "declaration" in required
    assert "isolatedDeclarations" in required


def test_adjudicated_lines_are_not_dials(required: dict[str, bool]) -> None:
    """`# adjudicated:` records a decision; it enforces nothing."""
    assert "adjudicated:" not in required
    assert "alwaysStrict" not in required


# Reading the org's level out of the flags file.
def test_the_two_shapes_the_file_uses() -> None:
    """A bare flag and an explicit literal, and nothing else."""
    required, unreadable = tsconfig_dials.dials(
        flags("--strict", "--allowUnreachableCode false", "--noEmit true"),
    )
    assert unreadable == []
    assert required == {
        "strict": True,
        "allowUnreachableCode": False,
        "noEmit": True,
    }


def test_comments_and_blanks_are_not_dials() -> None:
    """The file is mostly prose; none of it may become a dial."""
    required, unreadable = tsconfig_dials.dials(
        flags(
            "# The strict family, which GROWS on its own",
            "",
            "--strict  # trailing reason",
            "# adjudicated: noImplicitAny — implied by --strict",
        ),
    )
    assert unreadable == []
    assert required == {"strict": True}


def test_a_value_the_check_cannot_compare_stops_it() -> None:
    """Guessing at an unknown shape would leave a dial unenforced."""
    _required, unreadable = tsconfig_dials.dials(flags("--target es2025"))
    assert unreadable == [UNCOMPARABLE]


def test_a_line_that_is_not_a_flag_stops_it() -> None:
    """A stray word must not be silently skipped, nor end the reading."""
    read = tsconfig_dials.dials(flags("strict", "--noEmit"))
    assert read == (
        {"noEmit": True},
        ["strict — not a flag"],
    )


# Comparing one resolved config against the level.
def test_a_config_at_the_level_passes() -> None:
    """Equality is the pass, for both polarities."""
    assert (
        tsconfig_dials.judge(
            {"strict": True, "skipLibCheck": False},
            {"strict": True, "skipLibCheck": False},
        )
        == []
    )


def test_an_absent_dial_fails() -> None:
    """Absent is the defect #699 is about, so absent must fail."""
    findings = tsconfig_dials.judge({}, {"strict": True})
    assert findings == [ABSENT]


def test_a_weaker_dial_fails_in_both_polarities() -> None:
    """`false` where the org wants true, and true where it wants false."""
    pairs: tuple[tuple[dict[str, object], bool, str], ...] = (
        ({"strict": False}, True, '"strict": false is weaker than the org\'s true'),
        (
            {"skipLibCheck": True},
            False,
            '"skipLibCheck": true is weaker than the org\'s false',
        ),
    )
    for stated, want, said in pairs:
        key = next(iter(stated))
        findings = tsconfig_dials.judge(stated, {key: want})
        assert findings == [said]


def test_the_live_finding_from_the_fixture(required: dict[str, bool]) -> None:
    """monumental-archive states skipLibCheck true against the org's false."""
    findings = tsconfig_dials.judge({"skipLibCheck": True}, required)
    assert any('"skipLibCheck": true is weaker' in f for f in findings)


def test_stricter_is_never_inspected() -> None:
    """A repo may name dials the org does not; the hazard is one-way."""
    assert (
        tsconfig_dials.judge(
            {"strict": True, "noImplicitAny": True, "target": "es2025"},
            {"strict": True},
        )
        == []
    )


def test_a_non_boolean_value_counts_as_weaker() -> None:
    """A dial set to something odd is not the org's level either."""
    findings = tsconfig_dials.judge({"strict": "yes"}, {"strict": True})
    assert len(findings) == 1


def test_findings_keep_the_flags_file_order() -> None:
    """The report reads in the order the org states its level."""
    findings = tsconfig_dials.judge({}, {"a": True, "b": True, "c": True})
    assert [f.split('"')[1] for f in findings] == ["a", "b", "c"]


def test_a_config_at_the_org_level_passes(
    capfd: pytest.CaptureFixture[str], required: dict[str, bool]
) -> None:
    """Built from the delivered level itself, so it cannot drift."""
    status = judged({"compilerOptions": dict(required)})
    out = capfd.readouterr().out
    assert status == 0
    assert f"{len(required)} dial(s)" in out


def test_a_stripped_config_fails_with_every_dial_named(
    capfd: pytest.CaptureFixture[str], required: dict[str, bool]
) -> None:
    """The old scaffold instruction, refused, and told what is missing."""
    status = judged({"compilerOptions": {"lib": ["es2025"], "module": "nodenext"}})
    err = capfd.readouterr().err
    assert status == 1
    for key in required:
        assert f'"{key}"' in err


def test_one_weaker_dial_fails_the_whole_config(
    capfd: pytest.CaptureFixture[str], required: dict[str, bool]
) -> None:
    """The fixture's actual state."""
    options = dict(required)
    options["skipLibCheck"] = True
    status = judged({"compilerOptions": options})
    err = capfd.readouterr().err
    assert status == 1
    assert "skipLibCheck" in err


def test_a_config_without_ts_extension_imports_fails(
    capfd: pytest.CaptureFixture[str], required: dict[str, bool]
) -> None:
    """One import form, the file on disk, so every config states it (#2107)."""
    options = dict(required)
    options.pop("allowImportingTsExtensions", None)
    status = judged({"compilerOptions": options})
    err = capfd.readouterr().err
    assert status == 1
    assert '"allowImportingTsExtensions" is absent' in err


def test_a_config_with_no_compiler_options_fails(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """Nothing stated is nothing enforced: every dial absent, with the remedy."""
    as_task(TASK)
    status = judged({}, flags("--strict"))
    assert (status, capfd.readouterr()) == (
        1,
        (
            "",
            (
                f"{TASK}: tsconfig.json does not state the org's level\n"
                f"  {ABSENT}\n"
                "  copy the dials from scaffold/tsconfig.json, or extend a config"
                " that has them —\n"
                "  stricter than the org is always allowed and is never inspected\n"
            ),
        ),
    )


def test_a_compileroptions_that_is_not_an_object_fails(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """Malformed input gets a sentence, not a traceback."""
    as_task(TASK)
    status = judged({"compilerOptions": []})
    assert (status, capfd.readouterr()) == (
        1,
        ("", f"{TASK}: tsconfig.json: compilerOptions is not an object\n"),
    )


def test_a_resolved_config_that_is_not_an_object_fails(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The shrunk example, `[]`: a sentence, not AttributeError (#1555)."""
    shapes: tuple[object, ...] = ([], 1, "x")
    for resolved in shapes:
        status = judged(resolved)
        err = capfd.readouterr().err
        assert status == 1
        assert "did not resolve to an object" in err


def test_unresolvable_json_fails(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """Output from tsc that is not JSON must not pass: the loader's words."""
    as_task(TASK)
    status = judged(None)
    assert (status, capfd.readouterr()) == (
        1,
        (
            "",
            (
                f"{TASK}: tsconfig.json: tsc did not resolve to JSON\n"
                "  Expecting property name enclosed in double quotes:"
                " line 1 column 2 (char 1)\n"
            ),
        ),
    )


def test_a_flags_file_naming_no_dial_fails(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """An empty level would silently pass every repo in the org."""
    as_task(TASK)
    level = flags("# nothing but prose")
    status = judged({"compilerOptions": {}}, level)
    assert (status, capfd.readouterr()) == (
        1,
        ("", f"{TASK}: {level} names no dial at all\n"),
    )


def test_a_flags_file_the_check_cannot_read_fails(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """Refuse rather than enforce a subset nobody chose: each line named."""
    as_task(TASK)
    level = flags("--strict", "--target es2025")
    status = judged({"compilerOptions": {"strict": True}}, level)
    assert (status, capfd.readouterr()) == (
        1,
        ("", f"{TASK}: {level} has a flag this check cannot read\n  {UNCOMPARABLE}\n"),
    )


def test_a_level_not_read_whole_judges_no_dial(
    capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """The level's refusal alone: a dial it does name is not held either."""
    as_task(TASK)
    level = flags("--strict", "--target es2025")
    status = judged({"compilerOptions": {}}, level)
    assert (status, capfd.readouterr()) == (
        1,
        ("", f"{TASK}: {level} has a flag this check cannot read\n  {UNCOMPARABLE}\n"),
    )


def test_a_broken_level_and_a_broken_config_are_both_said(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two inputs, each wrong on its own, both named in one run (#2500)."""
    status = judged(None, flags("# nothing but prose"))
    err = capfd.readouterr().err
    assert status == 1
    assert "names no dial at all" in err
    assert "tsc did not resolve to JSON" in err


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
) -> Callable[[dict[str, str]], None]:
    """Stand each row in a tracked tree of its files, as the task does.

    Returns:
        A function that plants and tracks `files`, then steps in.

    """

    def plant(files: dict[str, str]) -> None:
        as_task(TASK)
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)

    return plant


def test_no_tracked_tsconfig_is_a_skip(
    capfd: pytest.CaptureFixture[str],
    planted: Callable[[dict[str, str]], None],
    tmp_path: Path,
) -> None:
    """An untracked config is not a project."""
    planted({"README": "x\n"})
    (tmp_path / "tsconfig.json").write_text("{")
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, f"{TASK}: no tsconfig.json tracked, skipped\n", "")


def test_a_project_at_the_level_is_green(
    capfd: pytest.CaptureFixture[str],
    planted: Callable[[dict[str, str]], None],
    required: dict[str, bool],
) -> None:
    """Every dial stated: its one line, and 0 from the command itself."""
    planted({"tsconfig.json": json.dumps({"compilerOptions": required})})
    status = tsconfig_dials.main([])
    assert (status, capfd.readouterr()) == (0, (passed(), ""))


def test_a_project_below_the_level_is_named_then_counted(
    capfd: pytest.CaptureFixture[str], planted: Callable[[dict[str, str]], None]
) -> None:
    """Its own finding, then the count."""
    planted({"tsconfig.json": '{"compilerOptions": {"strict": true}}\n'})
    status = command()
    out, err = capfd.readouterr()
    lines = err.splitlines()
    assert (status, out) == (1, "")
    assert lines[0] == f"{TASK}: tsconfig.json does not state the org's level"
    said = f"{TASK}: 1 config(s) checked, at least one below the org's level"
    assert lines[-1] == said


def test_a_flags_file_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """--flags: argparse's exit 2, usage and error; the file is the belt's (#2681)."""
    with pytest.raises(SystemExit) as ended:
        tsconfig_dials.main(["--flags", "x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt tsconfig-dials [-h]",
        "belt tsconfig-dials: error: unrecognized arguments: --flags x",
    ]


def test_the_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage line and what the command holds."""
    with pytest.raises(SystemExit) as ended:
        tsconfig_dials.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:3] == [
        "usage: belt tsconfig-dials [-h]",
        "",
        "the org's TypeScript level",
    ]


@pytest.mark.parametrize(
    ("document", "said"),
    [
        pytest.param(b"[]", "tsc did not resolve to an object", id="document"),
        pytest.param(
            b'{"compilerOptions": []}', "compilerOptions is not an object", id="options"
        ),
    ],
)
def test_a_config_of_another_shape_raises_the_refusal_naming_it(
    document: bytes, said: str
) -> None:
    """The reader of a resolved config refuses it, the config the subject."""
    with pytest.raises(findings.RefusedError) as raised:
        tsconfig_dials.compiler_options("apps/a/tsconfig.json", document)
    refusal = raised.value
    assert (str(refusal), refusal.subject, refusal.status) == (
        said,
        "apps/a/tsconfig.json",
        1,
    )
