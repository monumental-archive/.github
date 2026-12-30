"""std_replacements.py, on any scan of any workspaces.

The properties of `test_std_replacements.py`'s fixed rows (#3665), over
generated cargo-deny lines, cargo and cargo-deny answered in this process:

- Conservation (C): each diagnostic of severity `error` that names a
  replaced crate is a finding and
  each ERROR log line a refusal, in order, wherever they stand among
  lines of any other kind.
- Refusal (R): output that is not lines of that shape is refused on the
  lock, and never ends in a traceback.
- Conservation (C): every workspace is walked past a red one, and the
  command is red exactly when one was.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import errno
import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, deny_config, findings, rust_workspaces, std_replacements
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON

TASK = "audit:std-replacements"
LOCK = "a/Cargo.lock"
# A line's type, its severity or level, its message, and its code.
type Line = tuple[str, str, str, str]
LEVELS = {
    "diagnostic": ["error", "warning", "note", "ERROR"],
    "log": ["ERROR", "INFO", "WARN", "error"],
    "summary": ["error", "ERROR"],
    "other": ["error", "ERROR"],
}
LINE: st.SearchStrategy[Line] = st.sampled_from(sorted(LEVELS)).flatmap(
    lambda kind: st.tuples(
        st.just(kind),
        st.sampled_from(LEVELS[kind]),
        st.text(min_size=1),
        st.sampled_from([std_replacements.CODE, std_replacements.CODE, "duplicate"]),
    )
)
LINES = st.lists(LINE, max_size=6)
# A scan cargo-deny finished ends with its summary.
FINISHED = LINES.map(lambda lines: [*lines, ("summary", "error", "x", "")])
# Why cargo-deny could not be started.
UNSTARTED = st.sampled_from([FileNotFoundError, NotADirectoryError])
STATUS = st.just(0) | st.integers(min_value=-15, max_value=255)


def scan(lines: list[Line]) -> bytes:
    """Write these lines as cargo-deny does.

    Returns:
        Its standard error.

    """
    return "".join(
        json.dumps({
            "type": kind,
            "fields": {
                "severity": level,
                "level": level,
                "message": message,
                "code": code,
            },
        })
        + "\n"
        for kind, level, message, code in lines
    ).encode()


def read(lines: list[Line]) -> std_replacements.Scan:
    """Say what the reader owes for these.

    Returns:
        The messages of each kind it judges by, and whether a summary came.

    """
    return std_replacements.Scan(
        tuple(
            m
            for kind, level, m, code in lines
            if (kind, level, code) == ("diagnostic", "error", std_replacements.CODE)
        ),
        tuple(m for kind, level, m, _ in lines if (kind, level) == ("log", "ERROR")),
        any(kind == "summary" for kind, *_ in lines),
    )


@given(LINES)
def test_each_line_is_read_by_its_kind(lines: list[Line]) -> None:
    """Only the two kinds judge, and only at their own level."""
    assert std_replacements.decode(scan(lines)) == read(lines)


@given(FINISHED | LINES)
def test_a_scan_is_judged_only_where_it_finished(lines: list[Line]) -> None:
    """An error cargo-deny logged, then no summary, refuse it on the lock."""
    want = read(lines)
    if want.finished and not want.errors:
        assert std_replacements.judged(scan(lines), LOCK) == want.found
        return
    with pytest.raises(findings.RefusedError) as refused:
        std_replacements.judged(scan(lines), LOCK)
    said = "logged an error" if want.errors else "wrote no summary"
    assert str(refused.value).startswith(f"cargo-deny {said}")
    assert refused.value.subject == LOCK
    assert bool(refused.value.detail) == any(decoded.lines(e) for e in want.errors)


@given(
    LINES,
    st.one_of(
        JSON.map(lambda value: json.dumps(value).encode()),
        # 0xff starts no JSON.
        st.binary().map(lambda some: b"\xff" + some),
    ),
)
def test_any_other_line_refuses_the_scan(lines: list[Line], other: bytes) -> None:
    """On the lock, whatever good lines stand before it."""
    with pytest.raises(findings.RefusedError) as refused:
        std_replacements.judged(scan(lines) + other, LOCK)
    assert str(refused.value).startswith("the output is not cargo-deny's JSON: ")
    assert refused.value.subject == LOCK


@given(
    st.sampled_from([[], ["Cargo.lock"]]),
    st.dictionaries(
        st.sampled_from(["Cargo.toml", "a/Cargo.toml", "b/c/Cargo.toml"]),
        st.tuples(STATUS, FINISHED | LINES | st.binary() | UNSTARTED),
        min_size=1,
    ),
)
def test_every_workspace_is_walked(
    locks: list[str], roots: dict[str, tuple[int, list[Line] | bytes | type[OSError]]]
) -> None:
    """Red for a fetch that failed, a scan that judged nothing or a finding."""

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return git_lists.listed(call, locks)
        fetched, said = roots[call.after("--manifest-path")]
        if call.program == "cargo":
            return Answer(fetched)
        if isinstance(said, type):
            raise said(errno.ENOENT, "gone")
        # cargo-deny's own status is never the verdict.
        return Answer(err=said if isinstance(said, bytes) else scan(said))

    with answering(answer) as tools, pytest.MonkeyPatch.context() as patched:
        patched.setattr(rust_workspaces, "resolved", lambda: list(roots))
        patched.setattr(deny_config, "targets", list)
        patched.setattr(deny_config, "repository", lambda _root, _built: b"")
        got = ended(TASK, lambda: std_replacements.main([]))
    if not locks:
        assert got == (0, f"{TASK}: no Cargo.lock tracked, skipped\n", "")
        return
    judged: dict[str, int] = {}
    red = False
    for manifest, (fetched, said) in roots.items():
        verdict = read(said) if isinstance(said, list) else None
        if fetched or verdict is None or verdict.errors or not verdict.finished:
            red = True
            continue
        judged[manifest.replace(".toml", ".lock")] = len(verdict.found)
    assert got.status == int(red or any(judged.values()))
    assert got.out == "".join(
        f"{TASK}: {lock}: {count} replaced crate(s)\n" for lock, count in judged.items()
    )
    assert tools.programs().count("cargo") == len(roots)
