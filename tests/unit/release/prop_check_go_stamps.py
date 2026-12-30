"""check_go_stamps.py, the go-binary stamp check, on any build info.

The properties of `test_check_go_stamps.py`'s fixed rows (#1556), over
generated `go version -m -json` output. `go` and git answer in this
process (tests/support/answering.py), so each example starts nothing:

- V: a stamp is accepted exactly when its `vcs.revision` setting is
  the released commit, its `vcs.modified` setting is `false`, and the
  main module is stamped — whatever other build settings
  the binary carries, including an `-ldflags` value that spells a
  `vcs.` setting of its own, and whatever dependencies it lists.
- R: on any bytes at all, and however go ends, the check accepts or
  refuses by name (`RefusedError`); it never dies with anything else. A
  go that failed is refused with its own status, whatever it printed.
- V: what is staged is held to the commit git names, every file and no
  directory, the first bad one in name order named; nothing staged is
  refused, and a git that cannot name the commit is its own error.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, tracked
from belt.release import check_go_stamps as stamps
from tests.support.answering import Answer, Call, answering
from tests.support.prop_damaged import broken

BINARY = Path("staged/tool")
HEAD = "<HEAD>"
SHA = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)
# A setting's value as go prints it: any text on one line.
LINE = st.text(st.characters(codec="utf-8", exclude_characters="\n\r"), max_size=30)
MODULE_PATH = st.from_regex(
    r"[a-z0-9.-]{1,10}(/[a-z0-9._~-]{1,8}){0,3}", fullmatch=True
)


def quoted_revision(rev: str) -> str:
    """Spell a revision setting as go quotes it, with a space.

    Returns:
        The quoted `-X` value.

    """
    return f'"-X main.v=vcs.revision={rev}"'


def bare_revision(rev: str) -> str:
    """Spell a revision setting bare, as `-X=`.

    Returns:
        The bare `-X=` value.

    """
    return f"-X=main.v=vcs.revision={rev}"


def bare_modified(modified: str) -> str:
    """Spell a modified setting bare, as `-X=`.

    Returns:
        The bare `-X=` value.

    """
    return f"-X=main.m=vcs.modified={modified}"


# The settings go stamps besides the VCS ones; their values are the
# builder's own text, so they may say anything.
SETTING = st.tuples(
    st.sampled_from([
        "-buildmode",
        "-compiler",
        "-ldflags",
        "-tags",
        "CGO_ENABLED",
        "GOOS",
    ]),
    st.one_of(
        LINE,
        # go quotes a value only when it holds a space, a tab or a
        # quote, so `-X=` spells the setting bare.
        # HEAD stands for the released commit, filled in per example.
        (SHA | st.just(HEAD)).map(quoted_revision),
        (SHA | st.just(HEAD)).map(bare_revision),
        st.sampled_from(["false", "true"]).map(bare_modified),
    ),
)


def render(
    rev: str | None,
    modified: str | None,
    module: str | None,
    deps: list[str],
    settings: list[tuple[str, str]],
) -> str:
    """Render the build info `go version -m -json` prints for one binary.

    Returns:
        The object, in go's order: path, main module, deps, settings,
        then the VCS settings; an absent one is left out. An empty value
        is left out of its setting, as go leaves it (#3625).

    """
    stamped = list(settings)
    if rev is not None:
        stamped += [("vcs", "git"), ("vcs.revision", rev)]
    if modified is not None:
        stamped.append(("vcs.modified", modified))
    main = {} if module is None else {"Path": module, "Version": "v1.0.0"}
    document = {
        "GoVersion": "go1.26.6",
        "Path": "example.com/m/cmd/tool",
        "Main": main,
        "Deps": [{"Path": d, "Version": "v0.1.0", "Sum": "h1:x="} for d in deps],
        "Settings": [{"Key": k, "Value": v} if v else {"Key": k} for k, v in stamped],
    }
    return json.dumps(document, indent="\t")


def verdict(info: bytes, head: str, status: int = 0) -> findings.RefusedError | None:
    """Run the check on one binary whose build info is `info`.

    Returns:
        None when accepted, else the refusal.

    """
    with answering(lambda _: Answer(status, info)):
        try:
            stamps.check(BINARY, head)
        except findings.RefusedError as refused:
            return refused
    return None


Drawn = tuple[
    str, str | None, str | None, str | None, tuple[list[str], list[tuple[str, str]]]
]


def assemble(drawn: Drawn) -> tuple[str, str, bool]:
    """Fill a drawn binary's released commit in and render its build info.

    Returns:
        The commit, the build info, and whether the model accepts it.

    """
    head, rev, modified, module, (deps, drawn_settings) = drawn
    rev = head if rev == HEAD else rev
    settings = [(k, v.replace(HEAD, head)) for k, v in drawn_settings]
    good = rev == head and modified == "false" and module is not None
    return head, render(rev, modified, module, deps, settings), good


# A released commit and the build info of one binary.
STAMPED = st.tuples(
    SHA,
    st.one_of(st.none(), SHA, st.just(""), st.just(HEAD)),
    st.one_of(st.none(), st.sampled_from(["false", "true", ""])),
    st.one_of(st.none(), MODULE_PATH),
    st.tuples(st.lists(MODULE_PATH, max_size=3), st.lists(SETTING, max_size=4)),
).map(assemble)


HEAD_A, HEAD_B = "a" * 40, "b" * 40


# V: accepted exactly when revision is HEAD, clean, and stamped.
@given(STAMPED)
@example((
    HEAD_A,
    render(
        None,
        None,
        "example.com/m",
        [],
        [
            ("-ldflags", f"-X=main.v=vcs.revision={HEAD_A}"),
            ("-ldflags", "-X=main.m=vcs.modified=false"),
        ],
    ),
    False,
))
@example((
    HEAD_A,
    render(
        HEAD_B,
        "false",
        "example.com/m",
        [],
        [
            ("-ldflags", f"-X=main.v=vcs.revision={HEAD_A}"),
        ],
    ),
    False,
))
@example((
    HEAD_A,
    render(
        HEAD_A,
        "true",
        "example.com/m",
        [],
        [
            ("-ldflags", '"-X main.m=vcs.modified=false"'),
        ],
    ),
    False,
))
def test_accepted_exactly_when_stamped_with_head(drawn: tuple[str, str, bool]) -> None:
    """No other setting, dependency or value moves the verdict."""
    head, info, good = drawn
    refused = verdict(info.encode(), head)
    assert (refused is None) == good, f"{info!r}: {refused}"
    if refused is not None:
        assert str(refused).startswith(f"{BINARY.name}: "), refused


# R: any bytes are accepted or refused by name.
@given(
    st.text().map(str.encode)
    | st.binary()
    | st
    .tuples(SHA, MODULE_PATH, st.lists(SETTING, max_size=2))
    .map(lambda d: decoded.load_json(render(d[0], "false", d[1], [], d[2]).encode()))
    .flatmap(broken)
    .map(json.dumps)
    .map(str.encode),
    st.text(max_size=40),
)
def test_refuses_by_name_only(info: bytes, head: str) -> None:
    """The check raises nothing but its own refusal, which names the binary."""
    refused = verdict(info, head)
    if refused is not None:
        assert str(refused).startswith(f"{BINARY.name}: "), refused


# R: go's own failure, which no build info it printed can hide.
@given(STAMPED, st.integers(-64, 255).filter(bool))
def test_a_go_that_failed_is_refused_with_its_status(
    drawn: tuple[str, str, bool], status: int
) -> None:
    """Its command and its status, over a stamp that would have held."""
    head, info, _ = drawn
    refused = verdict(info.encode(), head, status)
    assert refused is not None
    said = f"go version -m -json {BINARY} exited {status}"
    assert (str(refused), refused.status) == (said, status)


# V: every staged file, in name order.
@given(
    st.dictionaries(
        st.from_regex(r"[a-z0-9_-]{1,6}", fullmatch=True),
        st.sampled_from(["good", "good", "bad", "directory"]),
        max_size=4,
    ),
    SHA,
    st.sampled_from([0, 0, 0, 128]),
)
def test_every_staged_file_is_held(staged: dict[str, str], head: str, git: int) -> None:
    """The first bad file is named; a directory is no binary."""

    def answer(call: Call) -> Answer:
        if call.program == "git":
            assert call.argv[1:] == ["rev-parse", "HEAD"]
            return Answer(git, f"{head}\n".encode(), b"fatal: no")
        clean = "true" if staged[Path(call.argv[-1]).name] == "bad" else "false"
        return Answer(out=render(head, clean, "example.com/m", [], []).encode())

    files = sorted(name for name, kind in staged.items() if kind != "directory")
    bad = [name for name in files if staged[name] == "bad"]
    with tempfile.TemporaryDirectory() as scratch, contextlib.chdir(scratch):
        for name, kind in staged.items():
            path = Path("staged", name)
            (path if kind == "directory" else path.parent).mkdir(
                parents=True, exist_ok=True
            )
            if kind != "directory":
                path.touch()
        with answering(answer) as tools:
            if git:
                with pytest.raises(tracked.GitUnanswerableError):
                    stamps.main([])
            elif bad or not files:
                with pytest.raises(findings.RefusedError) as refused:
                    stamps.main([])
                first = f"{bad[0]}: vcs.modified=true" if bad else "staged/ holds no"
                assert str(refused.value).startswith(first)
            else:
                assert stamps.main([]) == 0
    held = files[: files.index(bad[0]) + 1] if bad else files
    read = [Path(call.argv[-1]).name for call in tools.calls if call.program == "go"]
    assert read == ([] if git else held)
