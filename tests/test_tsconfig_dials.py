"""Table tests for the tsconfig dial floor (#699).

One row per branch of each guard, both directions: a config that states
the org's level and the nearest one that does not. The org's level itself
is read from the DELIVERED `mise/tsc-flags.txt` rather than a copy, so a
dial added to that file is covered the moment it lands — which is the
whole point of deriving the comparison from it.

Mutation-checked: each test was run against a deliberately broken helper
and observed to fail. A floor check that admits a weaker config looks
exactly like a floor check that works.
"""

import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, tsconfig_dials
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

FLAGS_FILE = support.MISE / "tsc-flags.txt"
TASK = "lint:tsconfig-dials"
ABSENT = (
    '"strict" is absent — the belt forces it for tsc, but every other'
    " type-aware tool reads this file and would not"
)
UNCOMPARABLE = (
    "--target es2025 — a value this check cannot compare; teach it the shape"
    " rather than letting the dial go unenforced"
)
REQUIRED, UNREADABLE = tsconfig_dials.dials(FLAGS_FILE)
# What a row expects when nothing is unreadable or nothing is found.
NONE: list[str] = []


def flags(*lines: str) -> Path:
    """Write a flags file into a temporary tree.

    Returns:
        Its path.

    """
    path = Path(tempfile.mkdtemp()) / "tsc-flags.txt"
    path.write_text("\n".join(lines) + "\n")
    return path


# The file the org actually ships must be comparable as it stands.
def test_every_flag_is_readable() -> None:
    """A flag this check cannot compare is a dial nobody enforces."""
    assert UNREADABLE == NONE


def test_the_level_is_not_empty() -> None:
    """An empty level would pass every config in the org."""
    assert REQUIRED


@pytest.mark.parametrize(
    "want", [pytest.param(want, id=key) for key, want in REQUIRED.items()]
)
def test_every_dial_is_a_boolean(*, want: bool) -> None:
    """The comparison is boolean; a non-boolean would need new law."""
    assert isinstance(want, bool)


def test_the_inverted_dials_are_required_false() -> None:
    """`--allowUnreachableCode false` must demand false, not true."""
    assert REQUIRED["allowUnreachableCode"] is False
    assert REQUIRED["allowUnusedLabels"] is False
    assert REQUIRED["skipLibCheck"] is False


def test_a_bare_flag_is_required_true() -> None:
    """The ordinary shape."""
    assert REQUIRED["strict"] is True
    assert REQUIRED["noUncheckedIndexedAccess"] is True


def test_declaration_is_required() -> None:
    """TS5069: isolatedDeclarations cannot be set without it."""
    assert "declaration" in REQUIRED
    assert "isolatedDeclarations" in REQUIRED


def test_adjudicated_lines_are_not_dials() -> None:
    """`# adjudicated:` records a decision; it enforces nothing."""
    assert "adjudicated:" not in REQUIRED
    assert "alwaysStrict" not in REQUIRED


# Reading the org's level out of the flags file.
def test_the_two_shapes_the_file_uses() -> None:
    """A bare flag and an explicit literal, and nothing else."""
    required, unreadable = tsconfig_dials.dials(
        flags("--strict", "--allowUnreachableCode false", "--noEmit true"),
    )
    assert unreadable == NONE
    want: dict[str, bool] = {
        "strict": True,
        "allowUnreachableCode": False,
        "noEmit": True,
    }
    assert required == want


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
    assert unreadable == NONE
    want: dict[str, bool] = {"strict": True}
    assert required == want


def test_a_value_the_check_cannot_compare_stops_it() -> None:
    """Guessing at an unknown shape would leave a dial unenforced."""
    _required, unreadable = tsconfig_dials.dials(flags("--target es2025"))
    assert unreadable == [UNCOMPARABLE]


def test_a_line_that_is_not_a_flag_stops_it() -> None:
    """A stray word must not be silently skipped, nor end the reading."""
    read = tsconfig_dials.dials(flags("strict", "--noEmit"))
    want: tuple[dict[str, bool], list[str]] = (
        {"noEmit": True},
        ["strict — not a flag"],
    )
    assert read == want


# Comparing one resolved config against the level.
def test_a_config_at_the_level_passes() -> None:
    """Equality is the pass, for both polarities."""
    assert (
        tsconfig_dials.judge(
            {"strict": True, "skipLibCheck": False},
            {"strict": True, "skipLibCheck": False},
        )
        == NONE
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


def test_the_live_finding_from_the_fixture() -> None:
    """monumental-archive states skipLibCheck true against the org's false."""
    findings = tsconfig_dials.judge({"skipLibCheck": True}, REQUIRED)
    assert any('"skipLibCheck": true is weaker' in f for f in findings)


def test_stricter_is_never_inspected() -> None:
    """A repo may name dials the org does not; the hazard is one-way."""
    assert (
        tsconfig_dials.judge(
            {"strict": True, "noImplicitAny": True, "target": "es2025"},
            {"strict": True},
        )
        == NONE
    )


def test_a_non_boolean_value_counts_as_weaker() -> None:
    """A dial set to something odd is not the org's level either."""
    findings = tsconfig_dials.judge({"strict": "yes"}, {"strict": True})
    assert len(findings) == 1


def test_findings_keep_the_flags_file_order() -> None:
    """The report reads in the order the org states its level."""
    findings = tsconfig_dials.judge({}, {"a": True, "b": True, "c": True})
    keys: list[str] = [f.split('"')[1] for f in findings]
    want: list[str] = ["a", "b", "c"]
    assert keys == want


# One resolved config, as tsc printed it, judged.
def judged(doc: object, flags_file: Path = FLAGS_FILE) -> int:
    """Judge one document as `main` judges each config it resolves.

    Returns:
        The status; None judges a truncated document.

    """
    document = json.dumps(doc).encode() if doc is not None else b"{"
    return tsconfig_dials.check(flags_file, "tsconfig.json", document)


def test_a_config_at_the_org_level_passes(capfd: pytest.CaptureFixture[str]) -> None:
    """Built from the delivered level itself, so it cannot drift."""
    status = judged({"compilerOptions": dict(REQUIRED)})
    out = capfd.readouterr().out
    assert status == 0
    assert f"{len(REQUIRED)} dial(s)" in out


def test_the_scaffold_stub_passes_its_own_check(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A scaffold that fails the org's gate is worse than none."""
    stub = decoded.load_json(
        (support.CANON / "scaffold" / "tsconfig.json").read_bytes()
    )
    status = judged(stub)
    err = capfd.readouterr().err
    assert status == 0, err


def test_a_stripped_config_fails_with_every_dial_named(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The old scaffold instruction, refused, and told what is missing."""
    status = judged({"compilerOptions": {"lib": ["es2025"], "module": "nodenext"}})
    err = capfd.readouterr().err
    assert status == 1
    for key in REQUIRED:
        assert f'"{key}"' in err


def test_one_weaker_dial_fails_the_whole_config(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The fixture's actual state."""
    options = dict(REQUIRED)
    options["skipLibCheck"] = True
    status = judged({"compilerOptions": options})
    err = capfd.readouterr().err
    assert status == 1
    assert "skipLibCheck" in err


def test_a_config_without_ts_extension_imports_fails(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One import form, the file on disk, so every config states it (#2107)."""
    options = dict(REQUIRED)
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


def test_a_broken_level_and_a_broken_config_are_both_said(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two inputs, each wrong on its own, both named in one run (#2500)."""
    status = judged(None, flags("# nothing but prose"))
    err = capfd.readouterr().err
    assert status == 1
    assert "names no dial at all" in err
    assert "tsc did not resolve to JSON" in err


# The command: every tracked project, resolved and judged (#2191).
SCAFFOLD = (support.CANON / "scaffold" / "tsconfig.json").read_text()
# A config tsc refuses: the scaffold's, with one option tsc does not know.
UNKNOWN = SCAFFOLD.replace(
    '"compilerOptions": {', '"compilerOptions": {\n    "nonsense": true,', 1
)
PASSED = f"tsconfig-dials: tsconfig.json: {len(REQUIRED)} dial(s) at the org's level\n"


@fixture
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


def command() -> int:
    """Run the command as the task file does.

    Returns:
        Its status.

    """
    return tsconfig_dials.main([])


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


def test_tsc_missing_is_a_finding(
    capfd: pytest.CaptureFixture[str],
    planted: Callable[[dict[str, str]], None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Named, before any config is read."""
    planted({"tsconfig.json": SCAFFOLD})
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "nothing"))
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (1, "", f"{TASK}: tsc missing from the belt\n")


def test_every_project_at_the_level_passes(
    capfd: pytest.CaptureFixture[str], planted: Callable[[dict[str, str]], None]
) -> None:
    """One line per project, nothing on stderr."""
    planted({"tsconfig.json": SCAFFOLD, "apps/a/tsconfig.json": SCAFFOLD})
    status = command()
    out, err = capfd.readouterr()
    nested = PASSED.replace("tsconfig.json", "apps/a/tsconfig.json")
    assert (status, err) == (0, "")
    assert sorted(out.splitlines(keepends=True)) == sorted([PASSED, nested])


def test_a_refused_project_does_not_stop_the_others(
    capfd: pytest.CaptureFixture[str], planted: Callable[[dict[str, str]], None]
) -> None:
    """The refusal, the other's pass, then the count: red."""
    planted({"tsconfig.json": SCAFFOLD, "apps/a/tsconfig.json": UNKNOWN})
    status = command()
    out, err = capfd.readouterr()
    lines = err.splitlines()
    assert status == 1
    assert out == PASSED
    assert lines[0] == f"{TASK}: apps/a/tsconfig.json does not resolve"
    assert "error TS5023: Unknown compiler option 'nonsense'" in lines[1]
    said = f"{TASK}: 2 config(s) checked, at least one below the org's level"
    assert lines[-1] == said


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
