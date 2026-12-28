"""check_go_stamps.py, the go-binary stamp check, on any build info.

The properties of `test_check_go_stamps.py`'s fixed rows (#1556), over
generated `go version -m -json` output. The one reader's run of `go`
(belt/go_toolchain.py, #2332) is replaced in-process by the row's text,
so each example costs no subprocess:

- V: a stamp is accepted exactly when its `vcs.revision` setting is
  the released commit, its `vcs.modified` setting is `false`, and the
  main module is stamped — whatever other build settings
  the binary carries, including an `-ldflags` value that spells a
  `vcs.` setting of its own, and whatever dependencies it lists.
- R: on any text at all, the check accepts or refuses by name
  (`RefusedError`); it never dies with anything else.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import subprocess
from pathlib import Path
from unittest import mock

from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, pinned
from belt.release import check_go_stamps as stamps

BINARY = Path("staged/tool")
HEAD = "<HEAD>"
SHA = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)
# A setting's value as go prints it: any text on one line.
LINE = st.text(st.characters(exclude_characters="\n\r"), max_size=30)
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
        then the VCS settings; an absent one is left out.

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
        "Settings": [{"Key": k, "Value": v} for k, v in stamped],
    }
    return json.dumps(document, indent="\t")


def verdict(info: str, head: str) -> str | None:
    """Run the check on one binary whose build info is `info`.

    Returns:
        None when accepted, else the refusal's message.

    """

    def answered(
        argv: list[str], *, stdout: int, env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[bytes]:
        del stdout, env
        return subprocess.CompletedProcess(argv, 0, info.encode())

    with (
        mock.patch.object(subprocess, "run", answered),
        mock.patch.object(pinned, "toolchain", str),
    ):
        try:
            stamps.check(BINARY, head)
        except findings.RefusedError as refused:
            return str(refused)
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
    refused = verdict(info, head)
    assert (refused is None) == good, f"{info!r}: {refused}"
    if refused is not None:
        assert refused.startswith(f"{BINARY.name}: "), refused


# R: any text is accepted or refused by name.
@given(st.text(), st.text(max_size=40))
def test_refuses_by_name_only(info: str, head: str) -> None:
    """The check raises nothing but its own refusal, which names the binary."""
    refused = verdict(info, head)
    if refused is not None:
        assert refused.startswith(f"{BINARY.name}: "), refused
