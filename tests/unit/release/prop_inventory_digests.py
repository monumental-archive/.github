"""inventory_digests.py's step, on any digest, export and tool.

The properties of `test_inventory_digests.py`'s fixed rows (#3651), over
what each build leg left, what trivy wrote and how each tool ended:

- V: the step ends 0 only where both legs left a digest, both exports
  name the reference asked for and every tool ended 0; stele judges both exports
  after both are written, and the `subjects` output is written last.
- V: a tool that fails ends the step with its status, and nothing runs
  after it.
- R: a missing or malformed digest, and an export that is not JSON, not
  an object or names any other thing, is a refusal and writes no output.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import re
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import inventory_digests
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

DIGEST = st.from_regex(r"sha256:[0-9a-f]{64}", fullmatch=True)
# What a leg left: a digest, a digest and a newline, anything else, nothing.
LEFT = st.one_of(
    DIGEST.map(str.encode),
    DIGEST.map("{}\n".format).map(str.encode),
    st.binary(max_size=20),
    st.none(),
)
NAMED: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"name": st.from_regex(r"[a-z./]{1,8}@sha256:[0-9a-f]{4}", fullmatch=True)},
    optional={"spdxVersion": JSON},
)
SHAPED: st.SearchStrategy[object] = st.fixed_dictionaries({}, optional={"name": JSON})


def written(value: object) -> bytes:
    """Write a value as JSON.

    Returns:
        Its bytes.

    """
    return json.dumps(value).encode()


# None is trivy's own export, which names the reference it was asked for.
EXPORT = st.none() | (NAMED | SHAPED | JSON).map(written) | st.binary(max_size=12)
ENV = {"GITHUB_REPOSITORY": "Org/Repo", "GITHUB_ACTOR": "bot", "GH_TOKEN": "t"}
# Each tool the step starts, in order, and the leg it is for.
STEPS = (("docker", ""), ("trivy", "amd64"), ("trivy", "arm64"), ("stele", ""))
STATUSES = st.fixed_dictionaries({step: st.just(0) for step in STEPS}) | (
    st.fixed_dictionaries({step: st.just(0) | st.integers(1, 255) for step in STEPS})
)


def name_of(export: bytes) -> str | None:
    """Read the name an export gives.

    Returns:
        It, or None where the export is not one that names a string.

    """
    try:
        document = decoded.load_json(export)
    except decoded.UndecodableError:
        return None
    name = document.get("name") if decoded.is_object(document) else None
    return name if isinstance(name, str) else None


def leg_of(call: Call) -> str:
    """Name the leg a call is for.

    Returns:
        The architecture trivy writes for, or "" for a tool of the step's.

    """
    if call.program != "trivy":
        return ""
    return Path(call.after("--output")).name.removesuffix(".spdx.json")


class Course(NamedTuple):
    """What a step should do: the tools it runs, and how it ends."""

    programs: list[str]
    # None where it is refused.
    status: int | None


def course(
    left: dict[str, bytes | None],
    exports: dict[str, bytes | None],
    statuses: dict[tuple[str, str], int],
) -> Course:
    """Walk the step's order to the first thing that is wrong.

    Returns:
        What the step runs, and its end.

    """
    ran = ["docker"]
    if statuses["docker", ""]:
        return Course(ran, statuses["docker", ""])
    for leg in ("amd64", "arm64"):
        # The file is read as text, its trailing newlines dropped.
        text = (left[leg] or b"").decode("latin-1").rstrip("\n")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", text):
            return Course(ran, None)
        ran.append("trivy")
        export = exports[leg]
        named = export is None or name_of(export) == f"ghcr.io/org/repo@{text}"
        if statuses["trivy", leg] or not named:
            return Course(ran, statuses["trivy", leg] or None)
    return Course([*ran, "stele"], statuses["stele", ""])


@given(
    st.fixed_dictionaries({"amd64": LEFT, "arm64": LEFT}),
    st.fixed_dictionaries({"amd64": EXPORT, "arm64": EXPORT}),
    STATUSES,
)
@example(
    {"amd64": b"sha256:" + b"a" * 64, "arm64": b"sha256:" + b"b" * 64},
    {"amd64": None, "arm64": None},
    dict.fromkeys(STEPS, 0),
)
def test_a_step_ends_where_the_first_thing_is_wrong(
    left: dict[str, bytes | None],
    exports: dict[str, bytes | None],
    statuses: dict[tuple[str, str], int],
) -> None:
    """Login, each leg, then the judge: `course` walks the same order."""

    def answer(call: Call) -> Answer:
        leg = leg_of(call)
        if leg:
            export = exports[leg]
            Path(call.after("--output")).write_bytes(
                written({"name": call.argv[-1]}) if export is None else export
            )
        return Answer(statuses[call.program, leg])

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(answer, **ENV, GITHUB_OUTPUT=str(Path(tmp) / "output")) as tools,
    ):
        patched.chdir(tmp)
        Path("digests").mkdir()
        for leg, held in left.items():
            if held is not None:
                (Path("digests") / leg).write_bytes(held)
        got = outcome(lambda: inventory_digests.main([]))
        output = Path("output")
        subjects = output.read_bytes().decode() if output.exists() else None
    programs, status = course(left, exports, statuses)
    assert tools.programs() == programs
    if isinstance(got, findings.RefusedError):
        assert status is None
        assert got.annotate
    else:
        assert got == status
    if status != 0:
        assert subjects is None
        return
    digests = {leg: (held or b"").decode().rstrip("\n") for leg, held in left.items()}
    assert subjects == "subjects={}\n".format(
        ",".join(
            f"ghcr.io/org/repo@{digests[leg]}=dist/{leg}.spdx.json"
            for leg in ("amd64", "arm64")
        )
    )


@given(st.sampled_from(sorted(ENV)))
def test_an_input_not_given_runs_nothing(name: str) -> None:
    """Refused by its name before any tool that needs it."""
    env = {**ENV, name: ""}
    with answering(lambda _call: Answer(), **env) as tools:
        with pytest.raises(findings.RefusedError, match=f"^{name} must be set$"):
            inventory_digests.inventory()
        assert not tools.calls
