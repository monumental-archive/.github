"""fuzz_measure.py's figure, on tools' answers nobody wrote down.

The properties of `test_fuzz_search.py`'s fixed measurement rows (#3664),
over drawn logs, exports, toolchains and cargo's accounts:

- Invariance (V): a step's whole output is in its log, and its last 40
  lines are printed exactly when it fails.
- Refusal (R): a toolchain is the first host rustc names and the llvm-cov
  kept for it, or is refused; a build directory is under the one cargo
  names, or is refused.
- Invariance (V): a figure is the share of lines covered, as each
  language prints it. A step that fails, an export or a report of another
  shape, a count of no line and a total that is no share are refused,
  never a figure; and a replay leaves fuzz/coverage as it found it.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, fuzz_measure, gate_cache_key
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON
from tests.support.prop_log import LINE, LINES, log, text
from tests.support.workflow_command import printed

STATUS = st.sampled_from([0, 0, 0, 1, 101])
READS_NOTHING = (
    "measurement that reads nothing must not decide what the search keeps",
)


@given(st.integers(0, 3), LINE, st.integers(0, 90), LINES)
@example(1, b"::", 1, [])
@example(1, b"##[", 1, [])
def test_a_failed_step_prints_its_last_lines(
    status: int, line: bytes, count: int, lines: list[bytes]
) -> None:
    """Nothing when it passes; the log holds every byte either way."""
    said = [*[line] * count, *lines]
    with (
        tempfile.TemporaryDirectory() as root,
        answering(lambda _: Answer(status=status, out=log(said))) as tools,
    ):
        kept = Path(root) / "log"
        assert fuzz_measure.logged(kept, ["tool"]) is (status == 0)
        assert kept.read_bytes() == log(said)
    tail = said[-40:] if status else []
    assert (tools.out, tools.err) == ("", printed(decoded.shown_text(log(tail))))


INTEGER = st.integers() | st.integers(0, 100)
TOTAL: st.SearchStrategy[object] = st.one_of(INTEGER, INTEGER, JSON)


def holding(
    key: str, inner: st.SearchStrategy[object]
) -> st.SearchStrategy[dict[str, object]]:
    """Draw an object whose one known field is mostly there.

    Returns:
        The strategy.

    """
    whole: dict[str, st.SearchStrategy[object]] = {key: inner}
    return st.one_of(
        st.fixed_dictionaries(whole),
        st.fixed_dictionaries(whole, optional={"other": JSON}),
        st.fixed_dictionaries({}, optional={key: JSON}),
    )


COUNTS: st.SearchStrategy[object] = st.fixed_dictionaries({
    "count": TOTAL,
    "covered": TOTAL,
}) | st.fixed_dictionaries({}, optional={"count": TOTAL, "covered": TOTAL})
EXPORT: st.SearchStrategy[object] = st.one_of(
    holding(
        "data",
        st.lists(holding("totals", holding("lines", COUNTS)) | JSON, max_size=2),
    ),
    JSON,
)


def totals(export: object) -> tuple[int, int] | None:
    """Read an export's totals, as llvm-cov writes them.

    Returns:
        The count and the covered; None where a field is missing or of
        another kind.

    """
    match export:
        case {
            "data": [{"totals": {"lines": {"count": count, "covered": covered}}}, *_]
        }:
            if type(count) is int and type(covered) is int:
                return count, covered
            return None
        case _:
            return None


def parsed(exported: bytes) -> object:
    """Read an export as JSON.

    Returns:
        The document; None where it is none.

    """
    document = outcome(lambda: decoded.load_json(exported))
    return None if isinstance(document, findings.RefusedError) else document


HOST = st.from_regex(r"[a-z0-9_]{1,6}(-[a-z0-9]{1,5}){0,3}", fullmatch=True)
VERBOSE = st.lists(
    st.one_of(
        LINE.map(text),
        HOST.map("host: {}".format),
        st.just("host: "),
        st.just("release: 1.99.1"),
        st.just("binary: rustc"),
    ),
    max_size=5,
)


@given(VERBOSE, st.sets(HOST, max_size=2), STATUS, STATUS)
@example(["host: a", "host: b"], {"a"}, 0, 0)
def test_a_toolchain_is_its_first_host_s(
    verbose: list[str], kept: set[str], version: int, sysroot: int
) -> None:
    """llvm-cov where the first host's tools are kept, or a refusal."""
    named = [line.removeprefix("host: ") for line in verbose if line[:6] == "host: "]
    said = "".join(f"{line}\n" for line in verbose)
    host = next(iter(named), "")
    with tempfile.TemporaryDirectory() as root:
        tools = {name: Path(root, "lib/rustlib", name, "bin/llvm-cov") for name in kept}
        for tool in tools.values():
            tool.parent.mkdir(parents=True)
            tool.touch(0o755)

        def answer(call: Call) -> Answer:
            if call.argv[1:] == ["-vV"]:
                return Answer(status=version, out=said.encode())
            assert call.argv[1:] == ["--print", "sysroot"]
            return Answer(status=sysroot, out=f"{root}\n".encode())

        with answering(answer):
            if version or (host not in kept and not sysroot):
                with pytest.raises(findings.RefusedError):
                    fuzz_measure.toolchain()
            elif sysroot:
                with pytest.raises(subprocess.CalledProcessError):
                    fuzz_measure.toolchain()
            else:
                assert fuzz_measure.toolchain() == fuzz_measure.Toolchain(
                    said, host, tools[host]
                )


@given(
    st.one_of(
        st.text().map(lambda named: {"target_directory": named}),
        JSON.map(lambda named: {"target_directory": named}),
        JSON,
    ),
    STATUS,
    st.sampled_from(["release: 1.99.1\n", "rustc\n"]),
)
def test_a_build_directory_is_under_the_one_cargo_names(
    account: object,
    status: int,
    release: str,
) -> None:
    """Named for the compiler; nothing cargo could not name is built into."""
    tools = fuzz_measure.Toolchain(release, "h", Path("llvm-cov"))
    named = account.get("target_directory") if decoded.is_object(account) else None
    printed = Answer(status=status, out=json.dumps(account).encode())
    with answering(lambda _: printed):
        no_path = not isinstance(named, str) or "\0" in named or Path(named) == Path()
        if status or release == "rustc\n" or no_path:
            with pytest.raises(findings.RefusedError):
                fuzz_measure.build_dir(tools)
        else:
            digest = gate_cache_key.directory_digest(release)
            assert isinstance(named, str)
            assert fuzz_measure.build_dir(tools) == Path(named, f"coverage-{digest}")


@dataclass(frozen=True)
class Replay:
    """One Rust measurement: the tree it runs in, and what its tools answer."""

    seeds: int
    # A fuzz/coverage from before, with raw profiles of the target's.
    before: bool
    status: int
    said: list[bytes]
    exporting: int
    export: bytes

    def refusal(self) -> tuple[str, tuple[str, ...]] | None:
        """Say why it gives no figure.

        Returns:
            The refusal's message and its detail; None where it is one.

        """
        read = totals(parsed(self.export))
        if not self.seeds:
            why = "fuzz target 't' has no committed corpus — a"
            return why, (f"{READS_NOTHING[0]} (lint:fuzz-build names the remedy)",)
        if self.status:
            why = "cargo fuzz coverage failed replaying the committed corpus (above)"
            return why, ()
        if read is None:
            return "llvm-cov's export could not be read: ", ()
        count, covered = read
        if count <= 0:
            why = f"llvm-cov counted no tracked line (count '{count}') — a"
            return why, READS_NOTHING
        if not 0 <= covered <= count:
            return f"llvm-cov covered {covered} of {count} tracked line(s)", ()
        return None


def exported(count: int, covered: int) -> bytes:
    """Write an export with these totals, as llvm-cov does.

    Returns:
        The JSON.

    """
    lines = {"count": count, "covered": covered}
    return json.dumps({"data": [{"totals": {"lines": lines}}]}).encode()


REPLAY = st.builds(
    Replay,
    seeds=st.sampled_from([0, 1, 1, 2]),
    before=st.booleans(),
    status=STATUS,
    said=LINES,
    exporting=STATUS,
    export=st.one_of(
        st.tuples(st.integers(0, 300), st.integers(0, 300)).map(
            lambda pair: exported(*pair)
        ),
        EXPORT.map(lambda export: json.dumps(export).encode()),
        st.binary(),
    ),
)


@given(REPLAY)
@example(
    Replay(
        seeds=1,
        before=False,
        status=0,
        said=[],
        exporting=0,
        export=exported(1, 10**400),
    )
)
def test_a_rust_figure_is_the_share_covered_or_a_refusal(replay: Replay) -> None:
    """Covered over count, exact; and the tree as it was, whatever happened."""
    tree = {"fuzz/fuzz_targets/t.rs": "", "src/a.rs": "", "src/b.txt": ""}

    def answer(call: Call) -> Answer:
        match call.argv:
            case ["cargo", "metadata", *_]:
                return Answer(out=json.dumps({"target_directory": "/built"}).encode())
            case ["cargo", "fuzz", "coverage", *_, "t", "corpus"]:
                Path("fuzz/coverage/t").mkdir(parents=True, exist_ok=True)
                return Answer(status=replay.status, out=log(replay.said))
            case ["llvm-cov", "export", "-summary-only", _, _, source]:
                assert source == str(Path.cwd() / "src/a.rs")
                return Answer(status=replay.exporting, out=replay.export)
            case _:
                pytest.fail(f"asked something else: {call.argv}")

    toolchain = fuzz_measure.Toolchain("release: 1.99.1\n", "h", Path("llvm-cov"))
    with (
        trees.standing(tree),
        answering(answer, real=["git"]) as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(fuzz_measure, "toolchain", lambda: toolchain)
        Path("corpus/deep").mkdir(parents=True)
        for seed in range(replay.seeds):
            Path("corpus/deep", str(seed)).touch()
        if replay.before:
            Path("fuzz/coverage/t/raw").mkdir(parents=True)
        ran = bool(replay.seeds)
        refusal = replay.refusal()
        if ran and not replay.status and replay.exporting:
            with pytest.raises(subprocess.CalledProcessError):
                fuzz_measure.rust("leg", "t", Path("corpus"), Path("log"))
        elif refusal is not None:
            with pytest.raises(findings.RefusedError) as refused:
                fuzz_measure.rust("leg", "t", Path("corpus"), Path("log"))
            why, detail = refusal
            assert str(refused.value).startswith(f"leg: {why}")
            assert refused.value.detail == detail
        else:
            read = totals(parsed(replay.export))
            assert read is not None
            figure = fuzz_measure.rust("leg", "t", Path("corpus"), Path("log"))
            assert figure == format(read[1] * 100 / read[0], ".16g")
        assert Path("fuzz/coverage").exists() is replay.before
        assert Path("fuzz/coverage/t/raw").exists() is (replay.before and not ran)
    assert bool(tools.err) is bool(ran and replay.status and replay.said)


IMPORT = st.from_regex(r"x\.org(/[a-z]{1,3}){0,2}", fullmatch=True)
PERCENT = st.integers(0, 1000).map(lambda tenths: f"{tenths / 10:.1f}")
# How go closes its report; and lines that are nearly its total.
CLOSING = st.one_of(
    PERCENT.map(lambda pct: f"total:\t\t\t(statements)\t\t{pct}%"),
    PERCENT.map(lambda pct: f"total:\t\t\t(statements)\t\t{pct}%"),
    st.sampled_from([
        "",
        "total:\t(statements)",
        "total:\t(statements)\tnan%",
        "total:\t(statements)\t1.2.3%",
        "total:\t(statements)\t%",
        "x.org/a.go:1:\ttotal:\t9.0%",
    ]),
)


@given(
    st.sampled_from([(".", "."), (".", "a/b"), ("a", "a"), ("a", "a/b")]),
    st.tuples(STATUS, st.lists(IMPORT | st.just(""), max_size=3)),
    st.tuples(STATUS, LINES),
    st.tuples(STATUS, LINES, CLOSING),
)
@example((".", "."), (0, ["x.org"]), (0, []), (0, [b"\xff"], "total: (s) 7.5%"))
def test_a_go_figure_is_the_profile_s_total_or_a_refusal(
    place: tuple[str, str],
    deps: tuple[int, list[str]],
    replay: tuple[int, list[bytes]],
    cover: tuple[int, list[bytes], str],
) -> None:
    """Go's own percent, of a report that ended well, in the target's module."""
    module, package = place
    rel = {("a", "a/b"): "./b", (".", "a/b"): "./a/b"}.get(place, "./.")
    imports = [path for path in deps[1] if path]

    def answer(call: Call) -> Answer:
        assert call.cwd == module
        match call.argv[1:3]:
            case ["list", "-deps"]:
                assert call.argv[-1] == rel
                return Answer(status=deps[0], out=log(map(str.encode, deps[1])))
            case ["test", "-count=1"]:
                assert call.argv[-1] == rel
                assert call.after("-coverpkg") == ",".join(imports)
                assert call.after("-run") == "^FuzzA$"
                return Answer(status=replay[0], out=log(replay[1]))
            case _:
                return Answer(status=cover[0], out=log([*cover[1], cover[2].encode()]))

    garbled = "\ufffd" in text(log(cover[1])) and not cover[0]
    total = re.fullmatch(r"total:\s+\(s\w*\)\s+([0-9]+\.[0-9])%", cover[2])
    wrong = {
        "go list named no package of the module": not imports,
        "FuzzA's seed corpus failed under measurement (above)": bool(replay[0]),
        "not UTF-8: byte": garbled,
        "could not read a total from the Go profile": bool(cover[0]) or total is None,
    }
    why = next((words for words in wrong if wrong[words]), None)
    with (
        tempfile.TemporaryDirectory() as root,
        contextlib.chdir(root),
        answering(answer),
    ):
        Path(module).mkdir(exist_ok=True)

        def figure() -> str:
            return fuzz_measure.go("leg", module, package, "FuzzA", Path("log"))

        if deps[0]:
            with pytest.raises(subprocess.CalledProcessError):
                figure()
        elif why:
            with pytest.raises(findings.RefusedError, match=re.escape(why)):
                figure()
        else:
            assert total is not None
            assert figure() == total[1]
