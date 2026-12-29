"""rust_task.py's shared steps, whatever the tools they start answer.

The properties of `test_rust_task.py`'s fixed rows (#3666). The tools
answer in this process (tests/support/answering.py):

- V: a command's status, and what it printed, are given back as they came,
  under the environment it was given.
- V: a crate is compiled with the words of CLIPPY_FEATURES, else with
  `--all-features`; with cargo-fuzz's flags where it is a harness; and
  with no debugging information, whatever the caller asks for.
- V: the machine is ready exactly when macOS's SDK is named and every major
  has its Postgres; then the status is mise's own. Otherwise it is 1, no
  correction, and one finding.
- V: a compile runs once, under the caller's environment, the correction
  and its major's, unless the major cannot be had: then it never starts.
- V: the components are rustup's lines, none where it fails or is not
  pinned; and what is not text is refused by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import errno
import json
import os
import platform
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, gate_surface, pgrx_env, pinned, rust_task
from belt.cargo_env import NO_DEBUG
from tests.support.answering import Answer, Call, answering

STATUS = st.sampled_from([0, 0, 0, 1, 101, -9]) | st.integers(-64, 255)
ANSWER = st.builds(Answer, STATUS, st.binary(max_size=12))
VALUE = st.text(st.characters(codec="ascii", exclude_characters="\0"), max_size=6)
ENV = st.dictionaries(st.sampled_from(["A", "B", "C", *NO_DEBUG]), VALUE, max_size=4)
WORD = st.from_regex(r"[a-z,=-]{1,8}", fullmatch=True)
GAP = st.sampled_from([" ", "  ", "\t", "\n"])
MAJORS = st.lists(st.integers(13, 19), min_size=1, max_size=3, unique=True)


@given(ANSWER, ENV, st.none() | ENV)
def test_a_command_is_its_status_and_its_bytes(
    answer: Answer, environ: dict[str, str], given_env: dict[str, str] | None
) -> None:
    """Whatever it prints; `run` reads none of it, and gives it its environment."""
    with answering(lambda _: answer, **environ) as tools:
        assert rust_task.output(["tool", "word"]) == (answer.status, answer.out)
        assert rust_task.run(["tool", "word"], given_env) == answer.status
    assert [call.argv for call in tools.calls] == [["tool", "word"]] * 2
    own = {**os.environ, **environ}
    assert tools.calls[1].env == (own if given_env is None else given_env)


@given(st.sampled_from([errno.ENOENT, errno.ENOTDIR, errno.EACCES, errno.ENOEXEC]))
def test_a_command_that_cannot_start_is_refused_by_name(why: int) -> None:
    """Whatever the system's reason: 127 where it is not there, else 126."""

    def answer(_: Call) -> Answer:
        raise OSError(why, "planted")

    with answering(answer):
        for start in (rust_task.run, rust_task.output):
            with pytest.raises(findings.RefusedError) as refused:
                start(["tool"])
            want = 127 if why == errno.ENOENT else 126
            assert (refused.value.subject, refused.value.status) == ("tool", want)


@given(st.none() | st.lists(st.tuples(GAP, WORD), max_size=4), st.just("") | GAP)
def test_features_are_the_words_given_else_every_one(
    words: list[tuple[str, str]] | None, end: str
) -> None:
    """Split as a shell splits; unset and empty are every feature."""
    env: dict[str, str] = {}
    if words is not None:
        env["CLIPPY_FEATURES"] = "".join(gap + word for gap, word in words) + end
    with answering(lambda _: Answer(), **env):
        got = rust_task.features()
    if env.get("CLIPPY_FEATURES"):
        assert got == [word for _, word in words or []]
    else:
        assert got == ["--all-features"]


@given(environ=ENV, flags=st.none() | VALUE, harness=st.booleans())
def test_a_crate_is_built_in_the_callers_environment(
    *, environ: dict[str, str], flags: str | None, harness: bool
) -> None:
    """A harness's flags beside the caller's, and never debugging information."""
    had = {**os.environ, **environ, **({} if flags is None else {"RUSTFLAGS": flags})}
    crate = gate_surface.Crate("a", "a@1.0.0", (), "a", harness=harness)
    with answering(lambda _: Answer(), **had):
        built = rust_task.built_as(crate)
    if harness:
        added = "--cfg fuzzing"
        had["RUSTFLAGS"] = f"{flags} {added}" if flags else added
    assert built == had | NO_DEBUG


@given(
    majors=MAJORS,
    pinned_majors=st.sets(st.integers(13, 19), min_size=4),
    kernel=st.sampled_from(["Darwin", "Linux"]),
    xcrun=st.sampled_from([0, 0, 1]),
    listed=st.sampled_from([0, 0, 1, 2]),
)
def test_a_machine_is_ready_when_every_major_has_its_postgres(
    majors: list[int], pinned_majors: set[int], kernel: str, xcrun: int, listed: int
) -> None:
    """Mise's status and the SDK's correction; else 1, nothing, and a finding."""
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(platform, "system", lambda: kernel)
        listing: list[dict[str, object]] = []
        for major in pinned_majors:
            config = Path(scratch, str(major), "bin", "pg_config")
            config.parent.mkdir(parents=True)
            config.touch(0o755)
            listing.append({
                "version": f"{major}.1.0",
                "active": True,
                "installed": True,
                "install_path": str(config.parent.parent),
            })

        def answer(call: Call) -> Answer:
            if call.program == "xcrun":
                return Answer(xcrun, b"/sdk\n")
            if call.program == "pg_config":
                return Answer(out=b"-D_GNU_SOURCE\n")
            assert call.argv == ["mise", "ls", rust_task.POSTGRES, "--json"]
            return Answer(listed, json.dumps(listing).encode())

        with answering(answer, PATH="/bin") as tools:
            status, prepared = rust_task.register(majors)
    mac = kernel == "Darwin"
    ready = set(majors) <= pinned_majors and not (mac and (xcrun or listed))
    assert status == (listed if ready else 1)
    corrected = [pgrx_env.BINDGEN, pgrx_env.CFLAGS] if ready and mac else []
    assert list(prepared) == corrected
    assert bool(tools.err) is not ready


@given(
    major=st.none() | st.sampled_from(["14", "18"]),
    environ=ENV,
    prepared=ENV,
    added=st.none() | ENV,
    status=STATUS,
)
def test_a_compile_runs_at_its_major_or_not_at_all(
    major: str | None,
    environ: dict[str, str],
    prepared: dict[str, str],
    added: dict[str, str] | None,
    status: int,
) -> None:
    """Its status, under what the major adds; a major not had is 1 and a finding."""
    had = {**os.environ, **environ, **prepared, **NO_DEBUG}

    def at(asked: str, env: dict[str, str]) -> dict[str, str]:
        assert asked == major
        assert env == had
        if added is None:
            raise findings.RefusedError("no major")
        return added

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(pgrx_env, "major_env", at)
        with answering(lambda _: Answer(status), **environ) as tools:
            got = rust_task.at_major(major, ["cargo", "check"], prepared)
    if major is not None and added is None:
        assert (got, tools.calls) == (1, [])
        assert "no major" in tools.err
        return
    [call] = tools.calls
    assert (got, call.argv) == (status, ["cargo", "check"])
    assert call.env == had | ((major and added) or {})


@given(
    toolchain=st.none() | st.just("nightly"),
    pins=st.sampled_from([True, True, True, False]),
    status=STATUS,
    lines=st.lists(WORD, max_size=4),
    noise=st.sampled_from([b"", b"", b"\xff\n"]),
)
@example(toolchain=None, pins=True, status=0, lines=[], noise=b"\xff\n")
def test_components_are_rustups_lines(
    *, toolchain: str | None, pins: bool, status: int, lines: list[str], noise: bytes
) -> None:
    """Of the toolchain named; none where rustup fails, whatever it printed."""
    printed = "".join(f"{line}\n" for line in lines).encode() + noise

    def unpinned(command: str) -> str:
        raise findings.RefusedError(f"no {command}")

    with (
        answering(lambda _: Answer(status, printed, b"info")) as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        if not pins:
            patched.setattr(pinned, "toolchain", unpinned)
        if pins and status == 0 and noise:
            with pytest.raises(findings.RefusedError, match="did not print text"):
                rust_task.installed_components(toolchain)
        else:
            want = lines if pins and status == 0 else []
            assert rust_task.installed_components(toolchain) == want
    named = [] if toolchain is None else ["--toolchain", toolchain]
    asked = [["rustup", "component", "list", "--installed", *named]] if pins else []
    assert [call.argv for call in tools.calls] == asked
    assert tools.err == ""
