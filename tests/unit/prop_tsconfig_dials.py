"""tsconfig_dials.py's level check, on configs nobody wrote down.

The properties of `test_tsconfig_dials.py`'s fixed rows (#1548), over
generated flag files and resolved configs:

- Round trip (T): a level written as tsc-flags.txt lines (a bare flag
  for on, `--flag false` for the undefined-default dials, comments and
  blank lines between) reads back as the same level.
- Invariance (V): a config stating the level, in any key order and
  with any other keys beside it, has no finding; removing a dial or
  flipping it is exactly one finding, naming that dial. A dial stated as
  any other JSON value is weaker: 1 is not true.
- Refusal (R): whatever tsc's resolved config holds, `check`, ended as
  the launcher ends it, answers 0 or 1 with its own sentence, never a
  traceback (#1555: a top-level array raised AttributeError).
- Conservation (C): the command judges every tracked config past a red
  one, and is red exactly when tsc refused one or one is below the level
  (#3665).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import shutil
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import tsconfig_dials
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON

TASK = "lint:tsconfig-dials"
KEY = st.from_regex(r"[a-z][A-Za-z]{0,15}", fullmatch=True)
LEVEL = st.dictionaries(KEY, st.booleans(), min_size=1, max_size=8)
OTHER: st.SearchStrategy[dict[str, object]] = st.dictionaries(
    st.from_regex(r"_[A-Za-z]{0,8}", fullmatch=True),  # never a KEY
    st.one_of(st.booleans(), st.integers(), st.text(max_size=5)),
    max_size=4,
)


def draw_flags_file(draw: st.DrawFn, level: dict[str, bool]) -> str:
    """Write a level as tsc-flags.txt lines.

    Returns:
        The file's text.

    """
    lines: list[str] = []
    for key, on in level.items():
        lines.append(draw(st.sampled_from(["", "# a note", "   "])))
        flag = f"--{key}" if on else f"--{key} false"
        lines.append(flag + draw(st.sampled_from(["", "  # why", " "])))
    return "\n".join(lines) + "\n"


flags_file = st.composite(draw_flags_file)


# The flag file is the level.
@given(st.data(), LEVEL)
def test_flags_read_back(data: st.DataObject, level: dict[str, bool]) -> None:
    """Every dial, with its value, and nothing unreadable."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "tsc-flags.txt"
        path.write_text(data.draw(flags_file(level)))
        required, unreadable = tsconfig_dials.dials(path)
    assert required == level
    assert unreadable == []


@given(
    LEVEL | st.just({}),
    st.lists(st.tuples(KEY, st.sampled_from(["", "x", "true false"]))),
)
def test_a_line_of_another_shape_stops_the_check(
    level: dict[str, bool], others: list[tuple[str, str]]
) -> None:
    """Each line that is no dial is named; a file of no dial is refused."""
    good = [f"--{key} {json.dumps(on)}" for key, on in level.items()]
    bad = [f"--{key} {value}" if value else key for key, value in others]
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "tsc-flags.txt"
        path.write_text("\n".join([*bad, *good]))
        required, unreadable = tsconfig_dials.dials(path)
        document = json.dumps({"compilerOptions": level}).encode()
        said = ended(TASK, lambda: tsconfig_dials.check(path, "t", document))
    assert required == level
    assert [line.partition(" — ")[0] for line in unreadable] == bad
    assert said.status == int(bool(bad) or not level)


# A stated level passes; a weaker one is named.
@given(st.data(), LEVEL, OTHER)
def test_stated_level_in_any_order_passes(
    data: st.DataObject, level: dict[str, bool], other: dict[str, object]
) -> None:
    """Key order and other keys change nothing."""
    pairs: list[tuple[str, object]] = [*level.items(), *other.items()]
    items = data.draw(st.permutations(pairs))
    assert tsconfig_dials.judge(dict(items), level) == []


@given(st.data(), LEVEL, st.sampled_from(["drop", "flip"]))
def test_one_weaker_dial_is_one_finding(
    data: st.DataObject, level: dict[str, bool], how: str
) -> None:
    """Absent or flipped, it is named, once."""
    key = data.draw(st.sampled_from(sorted(level)))
    stated: dict[str, object] = dict(level)
    if how == "drop":
        del stated[key]
    else:
        stated[key] = not stated[key]
    found = tsconfig_dials.judge(stated, level)
    assert len(found) == 1
    assert found[0].startswith(f'"{key}"')


OPTIONS: st.SearchStrategy[dict[str, object]] = st.dictionaries(KEY, JSON)
RESOLVED: st.SearchStrategy[object] = st.one_of(
    JSON,
    st.fixed_dictionaries({"compilerOptions": JSON}),
    st.fixed_dictionaries({"compilerOptions": OPTIONS}),
)


@given(LEVEL, st.data(), JSON)
@example({"strict": True}, None, 1)
@example({"strict": False}, None, 0.0)
def test_only_the_dial_s_own_value_is_the_level(
    level: dict[str, bool], data: st.DataObject | None, value: object
) -> None:
    """Whatever else a config states there is one finding."""
    keys = sorted(level)
    key = keys[0] if data is None else data.draw(st.sampled_from(keys))
    found = tsconfig_dials.judge({**level, key: value}, level)
    assert len(found) == int(value is not level[key])


# Any resolved config is judged, never a traceback.
@given(RESOLVED)
@example([])
def test_check_answers_any_config(resolved: object) -> None:
    """0, or 1 with the reason on stderr."""
    with tempfile.TemporaryDirectory() as scratch:
        flags = Path(scratch) / "tsc-flags.txt"
        flags.write_text("--strict\n--exactOptionalPropertyTypes false\n")
        document = json.dumps(resolved).encode()
        said = ended(TASK, lambda: tsconfig_dials.check(flags, "t", document))
    assert said.status in {0, 1}
    if said.status:
        assert f"{TASK}: " in said.err


@given(
    st.sampled_from(["tsc", None]),
    LEVEL,
    st.dictionaries(
        st.sampled_from(["tsconfig.json", "a/tsconfig.json", "é d/tsconfig.json"]),
        st.tuples(
            st.just(0) | st.integers(min_value=-15, max_value=255),
            st.just(0) | st.integers(min_value=-15, max_value=255),
            st.sampled_from(["level", "level", "below", "text"]),
        ),
    ),
)
def test_every_tracked_config_is_judged(
    compiler: str | None,
    level: dict[str, bool],
    configs: dict[str, tuple[int, int, str]],
) -> None:
    """No config is a skip, and no tsc is refused before any is read."""
    first = next(iter(level))
    documents = {
        "level": json.dumps({"compilerOptions": level}).encode(),
        "below": json.dumps({"compilerOptions": {**level, first: None}}).encode(),
        "text": b"error",
    }

    def answer(call: Call) -> Answer:
        if call.program == "git":
            # What names an environment's file is the refusal's detail.
            if "--error-unmatch" in call.argv:
                return Answer(1)
            return Answer(out="".join(f"{name}\0" for name in configs).encode())
        if "--showConfig" in call.argv:
            shown, _, said = configs[call.after("-p")]
            return Answer(shown, documents[said])
        stub = json.loads(Path(call.after("-p")).read_bytes())
        name = str(Path(stub["extends"]).relative_to(Path.cwd()))
        return Answer(configs[name][1])

    with (
        tempfile.TemporaryDirectory() as scratch,
        answering(answer),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(shutil, "which", lambda _: compiler)
        patched.setattr(tsconfig_dials, "MISE", Path(scratch))
        lines = [f"--{key}{'' if on else ' false'}\n" for key, on in level.items()]
        (Path(scratch) / "tsc-flags.txt").write_text("".join(lines))
        said = ended(TASK, lambda: tsconfig_dials.main([]))
    if not configs:
        assert said == (0, f"{TASK}: no tsconfig.json tracked, skipped\n", "")
        return
    if compiler is None:
        assert (said.status, said.out) == (1, "")
        assert said.err.startswith(f"{TASK}: tsc missing from the belt\n")
        return
    good = [name for name, answers in configs.items() if answers == (0, 0, "level")]
    assert said.out == "".join(
        f"tsconfig-dials: {name}: {len(level)} dial(s) at the org's level\n"
        for name in good
    )
    assert said.status == int(len(good) < len(configs))
    counted = f"{TASK}: {len(configs)} config(s) checked, at least one below"
    assert (counted in said.err) == (len(good) < len(configs))
