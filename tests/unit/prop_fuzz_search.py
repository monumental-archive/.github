"""fuzz_search.py's rule and its readers, on searches nobody wrote down.

The properties of `test_fuzz_search.py`'s fixed rows (#3168, #3664), over
drawn finds, logs, proposals and environments:

- Invariance (V): the finds `select` keeps, in the order it keeps
  them, are those the rule keeps when it measures each find alone,
  in name order, over the ones kept before it, on a figure printed
  exactly as Rust's is and rounded as Go's is.
- Refusal (R): a budget, a stage, a target and a Go duration are read, or
  refused by what they were, and never end in another exception.
- Invariance (V): a run's log is its output line by line, stamped with
  its second where asked; its last new coverage and its crash's lines are
  read out of it whatever the target printed between.
- Invariance (V): a proposal feeds the search each plain file it added,
  under one segment, that is no crash and that the corpus does not hold.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import itertools
import tempfile
import types
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, fuzz_search, tracked
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_fuzz_finds import (
    FINDS,
    GO,
    RUST,
    content,
    covered,
    one_at_a_time,
)
from tests.support.prop_log import LINE, LINES, log, text
from tests.support.workflow_command import printed

TASK = {"MISE_TASK_NAME": "audit:fuzz", "ORG_FINDINGS": ""}
VALUE = st.text(st.characters(exclude_characters="\0", exclude_categories=["Cs"]))
# The lines the target links.
LINKED = st.sampled_from([30, 900, 2000, 7000])


@given(FINDS, LINKED, st.sampled_from([RUST, GO]))
@example([{0}, {0}, {1}, {0, 1}, {2}], 30, RUST)
@example([set(), set(), set(), {1}, {2}, {3}, {4}], 7000, GO)
def test_groups_keep_what_one_at_a_time_keeps(
    finds: list[set[int]], linked: int, printed: str
) -> None:
    """The kept names are the reference's, in its order."""
    kept: list[str] = []
    named = {f"{at:02}": lines for at, lines in enumerate(finds)}
    with tempfile.TemporaryDirectory() as scratch:
        corpus = Path(scratch) / "corpus"
        candidates = [Path(scratch) / name for name in named]
        for file in candidates:
            file.write_bytes(content(named[file.name]))
        fuzz_search.select(
            "fuzz-x",
            corpus,
            lambda: format(len(covered(corpus.iterdir())) * 100 / linked, printed),
            lambda file: kept.append(file.name),
            candidates,
        )
    assert kept == one_at_a_time(named.items(), linked, printed)


@given(st.none() | st.integers(-3, 5000).map(str) | VALUE, st.integers(1, 3))
@example("1.5", 1)
@example("9" * 5000, 2)
def test_a_budget_gives_every_pass_a_second_or_is_refused(
    named: str | None, passes: int
) -> None:
    """Unset or empty is the belt's; a pass is never given none, by name."""
    try:
        whole = int(named) if named else fuzz_search.BUDGET
    except ValueError:
        whole = 0
    with answering(
        lambda _: Answer(), **({} if named is None else {"FUZZ_SECONDS": named})
    ):
        if whole < passes:
            with pytest.raises(findings.RefusedError) as refused:
                fuzz_search.budget(passes)
            assert str(refused.value) == (
                f"FUZZ_SECONDS '{named}' is no whole number of seconds that gives"
                f" each of {passes} pass(es) at least one"
            )
        else:
            assert fuzz_search.budget(passes) == whole // passes


@given(VALUE, st.none() | VALUE, VALUE)
def test_a_target_nobody_has_is_refused_by_name(
    target: str, package: str | None, what: str
) -> None:
    """The package is named where one was."""
    where = f" in '{package}'" if package else ""
    with (
        answering(
            lambda _: Answer(), **({} if package is None else {"FUZZ_PACKAGE": package})
        ),
        pytest.raises(findings.RefusedError) as refused,
    ):
        fuzz_search.unknown(target, what)
    assert (
        str(refused.value) == f"FUZZ_TARGET '{target}'{where} is no fuzz target {what}"
    )


@given(st.sampled_from([None, "", "stage", "a/b", "file", "file/below", "n" * 300]))
def test_a_stage_is_made_where_it_is_named_or_refused(named: str | None) -> None:
    """A scratch directory, said, where none is named; never another exception."""
    with tempfile.TemporaryDirectory() as root:
        Path(root, "file").touch()
        path = f"{root}/{named}" if named else named
        with (
            pytest.MonkeyPatch.context() as patched,
            answering(
                lambda _: Answer(),
                **({} if path is None else {"ORG_FUZZ_CANDIDATES": path}),
            ) as tools,
        ):
            patched.setattr(tempfile, "tempdir", root)
            if named in {"file", "file/below", "n" * 300}:
                with pytest.raises(findings.RefusedError) as refused:
                    fuzz_search.stage_dir()
                cause = refused.value.__cause__
                assert isinstance(cause, OSError)
                why = f"could not make the stage {path}: {cause.strerror}"
                assert str(refused.value) == why
                return
            stage = fuzz_search.stage_dir()
            assert stage.is_dir()
            fuzz_search.staged_under("audit:fuzz", stage)
        if named:
            assert (str(stage), tools.out) == (path, "")
        else:
            assert stage.parent == Path(root)
            assert tools.out == f"audit:fuzz: staged under {stage}\n"


@given(
    LINES,
    st.integers(-15, 255),
    st.none() | st.lists(st.floats(0, 5000), min_size=7, max_size=7),
)
@example([b"##["], 0, None)
def test_a_run_s_output_is_its_log_line_by_line(
    lines: list[bytes], status: int, steps: list[float] | None
) -> None:
    """Every line in both, whatever its bytes, after its second where stamped."""
    # The clock is read as the run starts and then once a line.
    times = [1000.0, *itertools.accumulate(steps or [], initial=1000.0)]
    clock = iter(times)
    with (
        tempfile.TemporaryDirectory() as root,
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _: Answer(status=status, out=log(lines))) as tools,
    ):
        own = types.SimpleNamespace(monotonic=lambda: next(clock))
        patched.setattr(fuzz_search, "time", own)
        kept = Path(root) / "log"
        stamped = steps is not None
        assert fuzz_search.teed(["tool"], kept, stamped=stamped) == status
        written = kept.read_text()
    said = [decoded.shown_text(line) for line in lines]
    if steps is not None:
        said = [
            f"{int(at - times[0])} {line}"
            for at, line in zip(times[1:], said, strict=False)
        ]
    # The log keeps a line as it was said; the job's own log escapes it.
    assert written == "".join(f"{line}\n" for line in said)
    assert tools.out == printed(written)


# A stamped line of a Rust search, and the second of its new coverage.
SECOND = st.integers(0, 10**6)
RUST_LINE: st.SearchStrategy[tuple[str, int | None]] = st.one_of(
    st.tuples(
        SECOND, st.integers(0, 10**9), st.sampled_from([" cov: 1", "", "\t"])
    ).map(lambda new: (f"{new[0]} #{new[1]}\tNEW{new[2]}", new[0])),
    st.tuples(SECOND, st.sampled_from(["#2\tINITED cov: 1", "#3 NEWS", "NEW #9"])).map(
        lambda other: (f"{other[0]} {other[1]}", None)
    ),
    st.tuples(SECOND, LINE.map(text)).map(lambda own: (f"{own[0]} {own[1]}", None)),
    # A number the search's clock cannot reach, as a target may print one.
    st.just((f"{'9' * 5000} #1 NEW", None)),
)


@given(st.lists(RUST_LINE))
def test_a_rust_run_s_last_new_coverage_is_its_last_new_line(
    lines: list[tuple[str, int | None]],
) -> None:
    """Its stamp, or None where no line of the search's is one."""
    seconds = [second for _, second in lines if second is not None]
    printed = "".join(f"{line}\n" for line, _ in lines)
    assert fuzz_search.last_new_rust(printed) == (seconds[-1] if seconds else None)


def printed_duration(seconds: int) -> str:
    """Print whole seconds as Go prints a duration.

    Returns:
        `9s`, `1m3s` or `1h0m0s`.

    """
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes}m{rest}s"
    return f"{minutes}m{rest}s" if minutes else f"{rest}s"


@given(SECOND, st.sampled_from(["", ".1", ".25", ".999999999"]))
def test_a_go_duration_is_its_whole_seconds(seconds: int, fraction: str) -> None:
    """As Go prints it, a fraction of its last second cut off."""
    duration = printed_duration(seconds).replace("s", f"{fraction}s")
    assert fuzz_search.seconds(duration) == seconds


@given(st.text(st.sampled_from("0123456789.hms \N{SUPERSCRIPT TWO}")) | st.text())
@example("1.2.3s")
@example("9" * 400 + "s")
def test_any_duration_is_read_or_refused_by_name(duration: str) -> None:
    """No text ends in another exception."""
    found = outcome(lambda: fuzz_search.seconds(duration))
    if isinstance(found, findings.RefusedError):
        assert str(found) == f"could not read the Go duration '{duration}'"
    else:
        assert found >= 0


# A line of a Go search: how long it has run and what it has found, or what
# the target printed.
GO_LINE: st.SearchStrategy[tuple[int, int] | str] = st.one_of(
    st.tuples(SECOND, st.integers(0, 6)),
    st.tuples(SECOND, st.integers(0, 6)),
    LINE.map(text),
    st.sampled_from([
        "fuzz: elapsed: 0s, gathering baseline coverage: 0/3 completed",
        f"fuzz: elapsed: 3s, execs: 1 (0/sec), new interesting: {'9' * 5000}",
    ]),
)


def go_lines(lines: list[tuple[int, int] | str]) -> str:
    """Write a Go search's log.

    Returns:
        The log.

    """
    return "".join(
        f"{line}\n"
        if isinstance(line, str)
        else f"fuzz: elapsed: {printed_duration(line[0])}, execs: 9 (3/sec),"
        f" new interesting: {line[1]} (total: 9)\n"
        for line in lines
    )


@given(st.lists(GO_LINE))
def test_a_go_run_s_last_new_coverage_is_its_count_s_last_rise(
    lines: list[tuple[int, int] | str],
) -> None:
    """The time of the last line whose count is above every one before it."""
    last, most = None, 0
    for line in lines:
        if not isinstance(line, str) and line[1] > most:
            last, most = line
    assert fuzz_search.last_new_go(go_lines(lines)) == last


@given(st.lists(GO_LINE), st.sampled_from(["1.2.3s", "..s", "1m2.3.4s"]))
def test_a_duration_go_never_prints_is_refused_from_the_log(
    lines: list[tuple[int, int] | str], duration: str
) -> None:
    """Named where the line would have been the last rise."""
    line = f"fuzz: elapsed: {duration}, x, new interesting: 7\n"
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_search.last_new_go(go_lines(lines) + line)
    assert str(refused.value) == f"could not read the Go duration '{duration}'"


def quote(lines: list[str], opens: list[int], closes: list[int]) -> list[str]:
    """Take what is quoted of a log, by where its lines open and close.

    Returns:
        From the first that opens to the first at or after it that closes,
        40 lines at most.

    """
    if not opens:
        return []
    start = opens[0]
    end = next((at for at in closes if at >= start), len(lines))
    return lines[start : end + 1][:40]


RUST_SAID = st.one_of(
    LINE.map(text),
    st.sampled_from([
        "thread 'x' panicked at a.rs:1:1:",
        "==7== ERROR: AddressSanitizer: x",
        "SUMMARY: AddressSanitizer: x",
        "ERROR: SUMMARY: both",
        "7 #1 NEW",
    ]),
)


@given(st.lists(RUST_SAID, max_size=60), SECOND)
@example(["ERROR: x", *["frame"] * 50], 1)
def test_a_rust_crash_is_quoted_from_its_panic_to_its_summary(
    lines: list[str], second: int
) -> None:
    """Without the stamps, and no line of another run's."""
    stamped = "".join(f"{second} {line}\n" for line in lines)
    opens = [
        at
        for at, line in enumerate(lines)
        if "panicked at" in line or "ERROR: " in line
    ]
    closes = [at for at, line in enumerate(lines) if "SUMMARY: " in line]
    assert fuzz_search.failure_lines_rust(stamped) == quote(lines, opens, closes)


GO_SAID = st.one_of(
    LINE.map(text),
    st.sampled_from([
        "--- FAIL: FuzzX (0.02s)",
        "    --- FAIL: FuzzX (0.00s)",
        "FAIL",
        "FAIL\tx.org/a\t0.1s",
    ]),
)


@given(st.lists(GO_SAID, max_size=60))
@example(["--- FAIL: x", *["frame"] * 50])
def test_a_go_failure_is_quoted_to_the_line_that_closes_it(lines: list[str]) -> None:
    """From the first `--- FAIL: ` at a line's start."""
    opens = [at for at, line in enumerate(lines) if line.startswith("--- FAIL: ")]
    closes = [at for at, line in enumerate(lines) if line.startswith("FAIL")]
    said = "".join(f"{line}\n" for line in lines)
    assert fuzz_search.failure_lines_go(said) == quote(lines, opens, closes)


@given(
    st.lists(LINE.map(text), max_size=4),
    st.sampled_from([None, "", "summary.md", "a/b/summary.md", "file/x.md", "."]),
)
@example(["::"], None)
@example(["##["], "summary.md")
def test_a_summary_is_printed_and_kept_where_it_is_named(
    lines: list[str], named: str | None
) -> None:
    """Every line printed; each in the file, or a finding that it is not."""
    with tempfile.TemporaryDirectory() as root:
        Path(root, "file").touch()
        path = f"{root}/{named}" if named else named
        given_ = {} if path is None else {"ORG_FUZZ_SUMMARY": path}
        with answering(lambda _: Answer(), **TASK, **given_) as tools:
            for line in lines:
                fuzz_search.summary(line)
        said = "".join(f"{line}\n" for line in lines)
        assert tools.out == printed(said)
        if named in {"file/x.md", "."}:
            red = f"audit:fuzz: could not write the summary to {path}\n"
            assert tools.err == red * len(lines)
        else:
            assert tools.err == ""
            if path and lines:
                assert Path(path).read_text() == said


# The names a proposal adds below the corpus, and git's mode of each. No
# upper case: a Mac's disk has one file for `A` and `a`.
PROPOSED = st.dictionaries(
    st.tuples(
        st.sampled_from(["", "", "", "crash-", "timeout-", "oom-", "sub/"]),
        st.text("ab.-_ \té", min_size=1, max_size=4),
    ).map("".join),
    st.tuples(
        st.sampled_from(["100644", "100644", "100755", "120000", "160000"]),
        st.binary(max_size=5),
    ),
    max_size=6,
)


@dataclass(frozen=True)
class Proposal:
    """What git says of origin/fuzz-corpus: how each question ends."""

    ref: int
    listing: int
    blob: int
    files: dict[str, tuple[str, bytes]]

    def answer(self, call: Call) -> Answer:
        """Answer one git command.

        Returns:
            The answer.

        """
        oids = {f"{at:040x}": name for at, name in enumerate(self.files)}
        match call.argv[1:]:
            case ["show-ref", "--exists", "refs/remotes/origin/fuzz-corpus"]:
                return Answer(status=self.ref)
            case ["diff-tree", "-r", "-z", "--diff-filter=A", *_, "--", "corpus/"]:
                fields = (
                    f":000000 {self.files[name][0]} {'0' * 40} {oid} A\0corpus/{name}\0"
                    for oid, name in oids.items()
                )
                return Answer(status=self.listing, out="".join(fields).encode())
            case ["cat-file", "blob", oid]:
                return Answer(status=self.blob, out=self.files[oids[oid]][1])
            case _:
                pytest.fail(f"git is asked something else: {call.argv}")


MOSTLY = st.sampled_from([0, 0, 0, 128])


@given(
    st.builds(
        Proposal,
        ref=st.sampled_from([0, 0, 0, 0, 2, 1, 128]),
        listing=MOSTLY,
        blob=MOSTLY,
        files=PROPOSED,
    ),
    st.sets(st.text("ab", min_size=1, max_size=2), max_size=3),
    st.sampled_from(["directory", "directory", "directory", "absent", "file"]),
)
def test_a_proposal_feeds_each_plain_file_it_added(
    proposal: Proposal, held: set[str], dest: str
) -> None:
    """Written once, over nothing held; git's refusals and the disk's by name."""
    feeds = [
        name
        for name, (mode, _) in proposal.files.items()
        if mode in {"100644", "100755"}
        and set(name) <= set("ab.-_crashtimeoutoom")
        and name not in {".", ".."}
        and not name.startswith(("crash-", "timeout-", "oom-"))
        and not (dest == "directory" and name in held)
    ]
    asks = proposal.ref == 0
    unanswered = proposal.ref not in {0, 2} or (
        asks and bool(proposal.listing or (feeds and proposal.blob))
    )
    with (
        tempfile.TemporaryDirectory() as root,
        answering(proposal.answer),
    ):
        to = Path(root) / "dest"
        if dest == "directory":
            to.mkdir()
            for name in held:
                (to / name).write_bytes(b"held")
        elif dest == "file":
            to.touch()
        if unanswered:
            with pytest.raises(tracked.GitUnanswerableError):
                fuzz_search.proposed("corpus", to)
        elif asks and feeds and dest == "file":
            with pytest.raises(findings.RefusedError) as refused:
                fuzz_search.proposed("corpus", to)
            why = f"could not write corpus/{feeds[0]} from origin/fuzz-corpus"
            assert str(refused.value) == why
        else:
            wanted = feeds if asks else []
            assert fuzz_search.proposed("corpus", to) == wanted
            written = {name: (to / name).read_bytes() for name in wanted}
            assert written == {name: proposal.files[name][1] for name in wanted}
            if dest == "directory":
                assert {file.name for file in to.iterdir()} == {*wanted, *held}
                assert all((to / name).read_bytes() == b"held" for name in held)
