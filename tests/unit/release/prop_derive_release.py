"""derive_release.py's two derivations, whatever stele prints and exits.

The properties of `test_derive_release.py`'s fixed rows (#3651), over
stele's output, its status and the step's inputs:

- T: every line stele prints is an output of the step, whole, exactly
  when it begins `facts=` or `epoch=`, and is printed otherwise; nothing
  is written when stele failed, and its status is the step's.
- V: the VEX step names its documents by the basename, or by the
  repository where none is stated, a leading dot dropped, and ends with
  stele's status.
- R: an input the step needs and is not given is a refusal, before stele
  runs.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import itertools
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, workflow_command
from belt.release import derive_release
from tests.support.answering import Answer, answering
from tests.support.outcome import outcome
from tests.support.workflow_command import read_back

# What a variable of the environment can hold.
VALUE = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=8)
SLUG = st.from_regex(r"[A-Za-z0-9-]{1,6}/[A-Za-z0-9._-]{1,8}", fullmatch=True)
STATUS = st.just(0) | st.integers(1, 255)
# A line of stele's: every character but the one that ends it, and the CR
# that is part of an end before one, which JSON escapes.
LINE = st.builds(
    "{}{}".format,
    st.sampled_from(["facts=", "epoch=", "licence: ", " facts=", ""]),
    st.text(
        st.sampled_from("\x85\u2028\x0c")
        | st.characters(codec="utf-8", exclude_characters="\n\r"),
        max_size=12,
    ),
)
GIVEN = st.fixed_dictionaries({
    "VERSION": VALUE,
    "IMAGE_TITLE": VALUE,
    "IMAGE_DESCRIPTION": VALUE,
    "GITHUB_REPOSITORY": SLUG,
    "GITHUB_SERVER_URL": VALUE,
})
VEX = st.fixed_dictionaries(
    {"VERSION": VALUE, "GITHUB_REPOSITORY": SLUG, "SBOM_CREATED": VALUE},
    optional={"SBOM_BASENAME": VALUE},
)


def lacking(env: dict[str, str], *names: str) -> bool:
    """Say whether an input that is never empty is not given.

    Returns:
        True where one is.

    """
    return any(not env[name] for name in names)


# T: each line goes to one place, whole.
@given(GIVEN, st.lists(LINE, max_size=5), STATUS)
@example(
    {
        "VERSION": "--description",
        "IMAGE_TITLE": "--title",
        "IMAGE_DESCRIPTION": "",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SERVER_URL": "--title",
    },
    [],
    0,
)
@example(
    {
        "VERSION": "1",
        "IMAGE_TITLE": "",
        "IMAGE_DESCRIPTION": "",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SERVER_URL": "https://h",
    },
    ['facts={"d":"a\x85b"}'],
    0,
)
def test_each_line_is_an_output_or_is_printed(
    env: dict[str, str], lines: list[str], status: int
) -> None:
    """The outputs in stele's order, the rest to the log; none of a name twice."""
    stated = [line for line in lines if line.startswith(("facts=", "epoch="))]
    names = [line.partition("=")[0] for line in stated]
    said = "".join(f"{line}\n" for line in lines).encode()
    with (
        tempfile.TemporaryDirectory() as tmp,
        answering(lambda _call: Answer(status, said)) as tools,
    ):
        output = Path(tmp) / "output"
        output.write_bytes(b"")
        given_env = {**env, "GITHUB_OUTPUT": str(output)}
        if lacking(env, "VERSION", "GITHUB_SERVER_URL"):
            with pytest.raises(findings.RefusedError, match="must be set"):
                derive_release.facts(given_env)
            assert not tools.calls
            return
        if not status and len({*names}) < len(names):
            with pytest.raises(findings.RefusedError, match="twice"):
                derive_release.facts(given_env)
            assert not output.read_bytes()
            return
        assert derive_release.facts(given_env) == status
        written, printed = output.read_bytes().decode(), tools.out
    (call,) = tools.calls
    # A value drawn can be an option's own name, so each is read beside its own.
    assert {
        ("--title", env["IMAGE_TITLE"]),
        ("--description", env["IMAGE_DESCRIPTION"]),
    } <= {*itertools.pairwise(call.argv)}
    others = [line for line in lines if line not in stated]
    if status:
        stated = others = []
    outputs = [tuple(line.split("=", 1)) for line in stated]
    assert read_back(written) == outputs
    assert printed == "".join(f"{workflow_command.plain(line)}\n" for line in others)


@given(st.binary())
def test_any_bytes_are_routed_or_refused(said: bytes) -> None:
    """Bytes that are not text are the belt's refusal."""
    env = {
        "VERSION": "1",
        "IMAGE_TITLE": "",
        "IMAGE_DESCRIPTION": "",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SERVER_URL": "https://h",
    }
    with (
        tempfile.TemporaryDirectory() as tmp,
        answering(lambda _call: Answer(0, said)),
    ):
        env["GITHUB_OUTPUT"] = str(Path(tmp) / "output")
        got = outcome(lambda: derive_release.facts(env))
    if isinstance(got, findings.RefusedError):
        assert str(got).startswith("not UTF-8")
    else:
        assert got == 0


# V: the documents' names, and stele's status.
@given(VEX, STATUS)
@example(
    {"VERSION": "1", "GITHUB_REPOSITORY": "o/r", "SBOM_CREATED": "--out"},
    0,
)
def test_the_vex_is_named_by_the_basename_or_the_repository(
    env: dict[str, str], status: int
) -> None:
    """One call of stele, its documents under one name."""
    with answering(lambda _call: Answer(status), **env) as tools:
        if lacking(env, "VERSION", "SBOM_CREATED"):
            with pytest.raises(findings.RefusedError, match="must be set"):
                derive_release.main(["vex"])
            assert not tools.calls
            return
        assert derive_release.main(["vex"]) == status
    (call,) = tools.calls
    named = env.get("SBOM_BASENAME") or env["GITHUB_REPOSITORY"].split("/")[1]
    base = f"dist/{named.removeprefix('.')}-{env['VERSION']}"
    # A value drawn can be an option's own name, so each is read beside its own.
    assert {
        ("--release-view", f"{base}.spdx.json"),
        ("--out", f"{base}.vex.openvex.json"),
        ("--repo", env["GITHUB_REPOSITORY"]),
        ("--released", env["SBOM_CREATED"]),
    } <= {*itertools.pairwise(call.argv)}
