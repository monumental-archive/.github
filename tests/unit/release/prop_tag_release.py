"""tag_release.py, on any history, plan and forge.

The properties of `test_tag_release.py`'s fixed rows (#3649):

- V: the last commit to write the changelog is tagged exactly when no
  release tag holds it, its plan releases, and its subject opens with the
  plan's; the draft is made, or brought up to date, before the tag, and
  the push comes last. Nothing awaiting a tag is a success.
- V: a published release of the tag, a missing upgrade path, an
  extension's version that is no `X.Y.Z`, a signer that is not there and
  a call that fails each stop the mint before the push; a push refused
  for its workflows drops the local tag.
- R: any plan and any output of git and the forge end in a status and
  the belt's words, never with another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import shutil
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, workflow_command
from belt.release import tag_release
from tests.support import answering, git_lists
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON

TASK = "tag-release"
REPO = "org/repo"
COMMIT = "a" * 40
SUBJECT = "chore: release v1.1.0"
# What the tag-mint App is told when a push would change a workflow.
REFUSED = b"remote: refusing to allow a GitHub App to create or update workflow `x`\n"
LINE = st.text(st.characters(codec="utf-8", exclude_characters="\r\n"), max_size=12)
TAG = st.builds("v{}.{}.0".format, st.integers(0, 9), st.integers(0, 9))
STATUS = st.sampled_from([0, 0, 0, 0, 1, 4])


class World(NamedTuple):
    """Every answer the step reads."""

    # What `git log` prints of the changelog's last writer.
    written: bytes = f"{COMMIT} {SUBJECT}\n".encode()
    tags: bytes = b""
    checkout: int = 0
    # What stele writes, or None where it refuses.
    plan: bytes | None = b""
    # The pgrx extensions tracked, and what the forge lists for them.
    controls: tuple[str, ...] = ()
    assets: answering.Answer = answering.Answer()
    # Whether the tree holds the script from 1.0.0 to 1.1.0.
    path: bool = True
    # `draft` of each release the tag names.
    named: answering.Answer = answering.Answer()
    written_draft: int = 0
    signer: bool = True
    sign: int = 0
    push: answering.Answer = answering.Answer()

    def answers(self) -> dict[str, answering.Answer]:
        """Say what each command answers, by the words it begins with.

        Returns:
            The answers.

        """
        return {
            "git log ": answering.Answer(0, self.written),
            "git tag --contains ": answering.Answer(0, self.tags),
            "git checkout ": answering.Answer(self.checkout),
            "stele derive release-plan ": answering.Answer(int(self.plan is None)),
            "gh api --paginate ": self.named,
            "gh api ": self.assets,
            "gh release ": answering.Answer(self.written_draft),
            "git -c ": answering.Answer(self.sign),
            "git push ": self.push,
            "git tag -d ": answering.Answer(),
        }


# The commands that change something, and what a row calls each.
STEPS = {
    "gh release create ": "create",
    "gh release edit ": "edit",
    "git -c ": "sign",
    "git push ": "push",
    "git tag -d ": "drop",
}


class Run(NamedTuple):
    """How a run ended, and what it did, in order."""

    said: Ended
    did: list[str]
    calls: list[answering.Call]


def ran(world: World) -> Run:
    """Run the step over a world.

    Returns:
        The run; what it only read is left out of `did`.

    """
    did: list[str] = []

    def answer(call: answering.Call) -> answering.Answer | None:
        if "ls-files" in call.argv:
            return git_lists.listed(call, world.controls)
        words = " ".join(call.argv)
        did.extend(step for how, step in STEPS.items() if words.startswith(how))
        if call.program == "stele" and world.plan is not None:
            Path(call.after("--out")).write_bytes(world.plan)
        answers = world.answers().items()
        return next((said for how, said in answers if words.startswith(how)), None)

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering.answering(answer, GITHUB_REPOSITORY=REPO) as tools,
    ):
        sql = Path(scratch) / "ext" / "sql"
        sql.mkdir(parents=True)
        # The graph names 1.0.0, so a release that carries it came before.
        (sql / "demo--0.9.0--1.0.0.sql").touch()
        if world.path:
            (sql / "demo--1.0.0--1.1.0.sql").touch()
        patched.chdir(scratch)
        found = "/bin/gitsign" if world.signer else None
        patched.setattr(shutil, "which", {"gitsign": found}.get)
        said = ended(TASK, lambda: tag_release.main([]))
    return Run(said, did, tools.calls)


def planned(**changed: object) -> bytes:
    """Write the plan of the release commit, with these fields changed.

    Returns:
        The document.

    """
    plan: dict[str, object] = {
        "release": True,
        "version": "1.1.0",
        "tag": "v1.1.0",
        "commit": {"subject": SUBJECT},
        "notes": "- a change",
    }
    return json.dumps({**plan, **changed}).encode()


# V: only an untagged release commit is tagged, and no other is an error.
@given(
    subject=st.just(SUBJECT) | st.just(f"{SUBJECT} (#17)") | LINE,
    tags=st.lists(TAG, max_size=2),
    release=st.booleans(),
    writer=st.booleans(),
    stele=st.sampled_from([True, True, False]),
)
@example(subject="", tags=[], release=True, writer=True, stele=True)
def test_only_the_untagged_release_commit_is_tagged(
    *, subject: str, tags: list[str], release: bool, writer: bool, stele: bool
) -> None:
    """Else one line says why nothing awaits a tag, and nothing is done."""
    run = ran(
        World(
            written=f"{COMMIT} {subject}\n".encode() if writer else b"",
            tags="".join(f"{tag}\n" for tag in tags).encode(),
            plan=planned(release=release) if stele else None,
        )
    )
    asked = writer and not tags
    if asked and not stele:
        assert (run.said.status, run.did) == (1, [])
        assert "the release plan was refused" in run.said.err
        return
    assert (run.said.status, run.said.err) == (0, "")
    if asked and release and subject.startswith(SUBJECT):
        assert run.did == ["create", "sign", "push"]
        assert run.said.out == "created draft release v1.1.0\npushed v1.1.0 (signed)\n"
        return
    assert run.did == []
    assert run.said.out.startswith("nothing awaits a tag: ")
    assert run.said.out.count("\n") == 1
    assert all(tag in run.said.out for tag in tags if writer)


ENDINGS = st.builds(
    World()._replace,
    named=st.builds(
        answering.Answer, STATUS, st.sampled_from([b"", b"true\n", b"true\nfalse\n"])
    ),
    written_draft=STATUS,
    signer=st.sampled_from([True, True, False]),
    sign=STATUS,
    push=st.builds(
        answering.Answer,
        STATUS,
        st.just(b""),
        st.binary(max_size=8) | st.binary(max_size=8).map(REFUSED.__add__),
    ),
)


# V: what each step is told, and what a failure leaves undone.
@given(ENDINGS, LINE)
def test_the_tag_comes_last(world: World, notes: str) -> None:
    """The first step that fails is the last one done, but for the clean-up."""
    drafts = world.named.out.split()
    push = world.push.status
    run = ran(world._replace(plan=planned(notes=notes)))
    verb = "edit" if drafts else "create"
    if world.named.status:
        assert (run.said.status, run.did) == (world.named.status, [])
        return
    if b"false" in drafts:
        assert (run.said.status, run.did) == (1, [])
        assert "a published release already names it" in run.said.err
        return
    told = next(call for call in run.calls if call.argv[:3] == ["gh", "release", verb])
    assert told.stdin == f"{notes}\n".encode()
    if world.written_draft:
        assert (run.said.status, run.did) == (world.written_draft, [verb])
    elif not world.signer:
        assert (run.said.status, run.did) == (1, [verb])
        assert "gitsign is not on PATH" in run.said.err
    elif world.sign:
        assert (run.said.status, run.did) == (1, [verb, "sign"])
    elif push and REFUSED in world.push.err:
        assert (run.said.status, run.did) == (1, [verb, "sign", "push", "drop"])
        assert "1.1.0 is not spent" in run.said.err
    elif push:
        assert (run.said.status, run.did) == (push, [verb, "sign", "push"])
        assert f"git push origin v1.1.0 exited {push}\n" in run.said.err
    else:
        assert (run.said.status, run.did) == (0, [verb, "sign", "push"])


class Version(NamedTuple):
    """A plan's version, and what orders it."""

    text: str
    # Its numbers; None where it is no `X.Y.Z`.
    core: tuple[int, ...] | None


NUMBERS = st.tuples(st.integers(0, 2), st.integers(0, 2), st.integers(0, 2))
SHAPED = st.builds(
    lambda core, suffix: Version(".".join(map(str, core)) + suffix, core),
    st.just((1, 1, 0)) | NUMBERS,
    st.just("") | st.builds("{}{}".format, st.sampled_from("-+"), LINE),
)
# No digit, so no part of it is a number; or a part that is none.
UNSHAPED = st.text(
    st.characters(codec="utf-8").filter(lambda c: not c.isdecimal()), min_size=1
) | st.sampled_from(["v1.1.0", "1..0", "1.1.x", "1.1.0.", "1.1.0\0"])


# V: a published predecessor with no path to this version stops the mint,
# and so does a version nothing can be said to precede.
@given(
    version=st.just(Version("1.1.0", (1, 1, 0)))
    | SHAPED
    | UNSHAPED.map(lambda text: Version(text, None)),
    controls=st.sampled_from([(), ("ext/demo.control",)]),
    listed=st.sampled_from([0, 0, 1]),
    carried=st.booleans(),
    path=st.booleans(),
)
@example(
    version=Version("1.1.0-##[", (1, 1, 0)),
    controls=("ext/demo.control",),
    listed=0,
    carried=True,
    path=False,
)
def test_an_extension_has_its_upgrade_path(
    *,
    version: Version,
    controls: tuple[str, ...],
    listed: int,
    carried: bool,
    path: bool,
) -> None:
    """Refused before anything is made; no extension asks nothing."""
    asset = b"v1.0.0\tdemo-1.0.0-pg18-linux-amd64.tar.gz\n" if carried else b""
    run = ran(
        World(
            plan=planned(version=version.text),
            controls=controls,
            assets=answering.Answer(listed, asset),
            path=path,
        )
    )
    later = version.core is not None and version.core > (1, 0, 0)
    reached = path and version.text == "1.1.0"
    if controls and listed:
        assert (run.said.status, run.did) == (1, [])
        assert "the release listing could not be read" in run.said.err
    elif controls and version.core is None:
        assert (run.said.status, run.did) == (1, [])
        assert "is not a version, X.Y.Z" in run.said.err
        assert repr(version.text).replace("%", "%25") in run.said.err
    elif controls and carried and later and not reached:
        assert (run.said.status, run.did) == (1, [])
        owed = f"no upgrade path ext/sql/demo--1.0.0--{version.text}.sql"
        assert workflow_command.plain(owed) in run.said.err
    else:
        assert (run.said.status, run.did) == (0, ["create", "sign", "push"])


PLAN: st.SearchStrategy[object] = st.fixed_dictionaries(
    {
        "release": st.sampled_from([True, True, False]) | JSON,
        "commit": st.fixed_dictionaries({"subject": st.just(SUBJECT) | JSON}) | JSON,
    },
    optional={
        "version": st.just("1.1.0") | JSON,
        "tag": st.just("v1.1.0") | JSON,
        "notes": JSON,
    },
)


# A plan of the release commit that names no tag to mint.
NO_TAG: dict[str, object] = {"release": True, "commit": {"subject": SUBJECT}}


# R: any plan is minted from, passed over or refused.
@given(PLAN | JSON)
@example(NO_TAG)
@example({**NO_TAG, "version": "1.1.0", "tag": "v1.1.0\0"})
def test_any_plan_ends_by_name(plan: object) -> None:
    """Only a plan that names its commit, its tag and its version is minted."""
    run = ran(World(plan=json.dumps(plan).encode()))
    assert run.said.status in {0, 1}
    assert bool(run.said.err) == bool(run.said.status)
    if not run.did:
        return
    document = decoded.as_object(plan, "the plan")
    assert document["release"] is True
    assert document["version"]
    assert run.calls[-1].argv[-1] == document["tag"]


# R: a field is the string there, or empty, whatever is on the way.
@given(JSON, st.lists(st.sampled_from(["a", "b"]), min_size=1, max_size=2))
def test_a_field_is_a_string_or_empty(value: object, path: list[str]) -> None:
    """As `jq -r '.a.b // ""'` reads one."""
    whole: dict[str, object] = {"a": value, "b": {"a": value}}
    assert tag_release.field(whole, "a") == (value if isinstance(value, str) else "")
    assert tag_release.field(whole, "b", "a") == tag_release.field(whole, "a")
    inner: object = whole
    for key in path:
        inner = inner.get(key) if decoded.is_object(inner) else None
    assert tag_release.field(whole, *path) == (inner if isinstance(inner, str) else "")


# R: whatever bytes an author wrote as the subject, and a tag's name holds.
@given(st.binary(max_size=20), st.binary(max_size=20))
@example(b"docs: a \xff", b"")
@example(SUBJECT.encode(), b"v\xff")
def test_any_history_ends_by_name(subject: bytes, tag: bytes) -> None:
    """Passed over, or refused where it is no text; never a tag on a guess."""
    written = f"{COMMIT} ".encode() + subject + b"\n"
    run = ran(World(written=written, tags=tag, plan=planned()))
    if run.said.status:
        assert "could not " in run.said.err
        assert "git's answer is not UTF-8" in run.said.err
        assert run.did == []
