"""security_release.py's five questions, on any answers to them.

The properties of `test_security_release.py`'s fixed rows (#3649):

- V: a release is merged exactly when every question is answered yes,
  each answer drawn; the first no is the one said, and an issue is
  opened only where a person has to act, was asked for, and none is open.
- V: `compare` puts a finding with the remedied ones exactly when the
  tree no longer resolves its package, and leaves out one of an
  ecosystem the tree does not resolve.
- R: any plan, pull request, report, lockfile and tool output is decided
  on or refused in the belt's words, never with another exception, and a
  run that decides nothing never says to merge.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from itertools import starmap
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, workflow_command
from belt.release import security_release
from belt.release.security_release import Package
from tests.support import answering, prop_gh
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON
from tests.support.workflow_command import read_back

TASK = "security-release"
REPO = "org/tool"
SUPPORTED = "tool@v1.0.0"
SUBJECT = "chore: release v1.0.1"
NAME = st.from_regex(r"[a-z][a-z0-9_-]{0,5}", fullmatch=True)
VERSION = st.sampled_from(["1.0.0", "1.0.1", "2.0.0"])
MODULE = st.sampled_from(["golang.org/x/Net", "example.com/a", "example.com/B"])


def no_nul(printed_: bytes) -> bytes:
    """Take the NULs out of a log.

    The issue that quotes it is filed by an argument to `gh`, and no
    argument holds one.

    Returns:
        The rest.

    """
    return printed_.replace(b"\0", b"")


LOG = st.binary(max_size=8).map(no_nul)


class Tree(NamedTuple):
    """What the tree being released resolves, and what a scan found."""

    crates: list[tuple[str, str]] | None
    modules: list[tuple[str, str]] | None

    @property
    def resolves(self) -> set[Package]:
        """What it resolves, as a finding names each."""
        found = {Package("crates.io", f"{n}@{v}") for n, v in self.crates or []}
        if self.modules is not None:
            found |= {Package("Go", f"{n.lower()}@v{v}") for n, v in self.modules}
            found.add(Package("Go", "stdlib@v1.27.4"))
        return found


class World(NamedTuple):
    """Every answer the decision reads, as each tool prints it."""

    plan: bytes
    pulls: answering.Answer
    report: answering.Answer
    lock: bytes | None = None
    modules: answering.Answer | None = None
    deny: answering.Answer = answering.Answer()
    vulns: answering.Answer = answering.Answer()
    issues: answering.Answer = answering.Answer(0, b"[]")
    created: int = 0
    files: bool = False
    # PLAN, where the step before wrote a plan; blank where it wrote none.
    planned: bool = True
    policy: bytes = b'{"blastRadius": {"canary": 1}}'
    # Whether the run has a file for its outputs.
    stated: bool = True

    def answers(self) -> dict[str, answering.Answer]:
        """Say what each command answers, by the words it begins with.

        Returns:
            The answers.

        """
        tracks = "git ls-files --error-unmatch -- "
        return {
            "gh pr list ": self.pulls,
            "gh issue list ": self.issues,
            "gh issue create ": answering.Answer(self.created),
            "gh issue close ": answering.Answer(),
            "stele assert blast-radius ": self.report,
            f"{tracks}go.mod": answering.Answer(int(self.modules is None)),
            f"{tracks}Cargo.lock": answering.Answer(int(self.lock is None)),
            "go list ": self.modules or answering.Answer(1),
            "go env ": answering.Answer(0, b"go1.27.4\n"),
            "mise run audit:deny": self.deny,
            "mise run audit:go-vulns": self.vulns,
        }


class Run(NamedTuple):
    """How a run ended, what it stated, and the issues it opened and closed."""

    said: Ended
    outputs: dict[str, str]
    opened: list[str]
    closed: list[str]


def ran(world: World) -> Run:
    """Run the decision over a world.

    Returns:
        The run, its outputs as a runner reads the file.

    """
    opened: list[str] = []
    closed: list[str] = []

    def answer(call: answering.Call) -> answering.Answer | None:
        words = " ".join(call.argv)
        if words.startswith("gh issue create "):
            opened.append(call.after("--body"))
        if words.startswith("gh issue close "):
            closed.append(call.after("close"))
        answers = world.answers().items()
        return next((said for how, said in answers if words.startswith(how)), None)

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering.answering(answer),
    ):
        root = Path(scratch)
        (root / "slsa").mkdir()
        (root / "slsa" / "policy.json").write_bytes(world.policy)
        (root / "plan.json").write_bytes(world.plan)
        if world.lock is not None:
            (root / "Cargo.lock").write_bytes(world.lock)
        patched.chdir(root)
        patched.setattr(security_release, "ROOT", root)
        patched.setenv("PLAN", str(root / "plan.json") if world.planned else "")
        patched.setenv("GITHUB_SERVER_URL", "https://github.com")
        patched.setenv("GITHUB_RUN_ID", "300")
        patched.setenv("GITHUB_REPOSITORY", REPO)
        patched.setenv("GITHUB_OUTPUT", str(root / "outputs") if world.stated else "")
        patched.setenv("FILE_ISSUE", "true" if world.files else "")
        said = ended(TASK, lambda: security_release.main([]))
        outputs = root / "outputs"
        stated = outputs.read_bytes().decode() if outputs.exists() else ""
    return Run(said, dict(read_back(stated)), opened, closed)


def printed(value: object, status: int = 0) -> answering.Answer:
    """Print a document as a tool does.

    Returns:
        The answer.

    """
    return answering.Answer(status, json.dumps(value).encode())


def issues(*titles: str) -> answering.Answer:
    """List open issues, numbered from 1, as `gh issue list` does.

    Returns:
        The answer.

    """
    return printed([
        {"number": number, "title": title, "body": "", "labels": []}
        for number, title in enumerate(titles, 1)
    ])


def planned(**changed: object) -> bytes:
    """Write a plan a machine may release, with these fields changed.

    Returns:
        The document.

    """
    plan: dict[str, object] = {
        "release": True,
        "commit": {"subject": SUBJECT},
        "branch": {"name": "release/next"},
        "bump": {"requested": "patch"},
    }
    return json.dumps({**plan, **changed}).encode()


def pull(**changed: object) -> dict[str, object]:
    """Describe the Release PR that may merge, with these fields changed.

    Returns:
        The pull request.

    """
    fields: dict[str, object] = {
        "number": 7,
        "title": SUBJECT,
        "labels": [],
        "mergeStateStatus": "CLEAN",
    }
    return {**fields, **changed}


def reported(findings_: list[object], *, hit: bool = True) -> dict[str, object]:
    """Write stele's report over the supported release and a stranger.

    Returns:
        The report.

    """
    affected = f"other@v9.0.0 {SUPPORTED}" if hit else "other@v9.0.0"
    facts = {
        "supportedReleases": f"tool-kit@v3.0.0 {SUPPORTED}",
        "supportedReleasesAffected": affected,
    }
    return {
        "facts": [{"name": name, "value": value} for name, value in facts.items()],
        "findings": findings_,
    }


def found(ecosystem: str, package: str) -> dict[str, object]:
    """Write one finding of the supported release, as stele does.

    Returns:
        The finding.

    """
    return {
        "subject": SUPPORTED,
        "assertion": f"ADV-1:{package}",
        "detail": f"ADV-1 affects {package} ({ecosystem})",
    }


def locked(crates: list[tuple[str, str]]) -> bytes:
    """Write a Cargo.lock over these packages.

    Returns:
        The lockfile.

    """
    tables = [f'[[package]]\nname = "{n}"\nversion = "{v}"\n' for n, v in crates]
    return "\n".join(tables).encode()


CRATES = st.lists(st.tuples(NAME, VERSION), max_size=4, unique=True)
MODULES = st.lists(st.tuples(MODULE, VERSION), max_size=3, unique=True)
TREE = st.builds(Tree, st.none() | CRATES, st.none() | MODULES)
FOUND = st.one_of(
    st.tuples(st.just("crates.io"), st.builds("{}@{}".format, NAME, VERSION)),
    st.tuples(
        st.just("Go"), st.builds("{}@v{}".format, MODULE.map(str.lower), VERSION)
    ),
    st.tuples(st.just("Debian:13"), st.just("libssl3@3.5.1-1")),
)


def draw_scan(draw: st.DrawFn) -> tuple[Tree, list[tuple[str, str]]]:
    """Draw a tree, and findings that name some of what it resolves.

    Returns:
        The tree, and each finding's ecosystem and package.

    """
    tree = draw(TREE)
    resolved = sorted((each.ecosystem, each.package) for each in tree.resolves)
    one = FOUND | st.sampled_from(resolved) if resolved else FOUND
    return tree, draw(st.lists(one, max_size=4))


SCAN = st.composite(draw_scan)()


def scanned(tree: Tree, seen: list[tuple[str, str]]) -> World:
    """Lay out a world that says yes to all but what the scan decides.

    Returns:
        The world.

    """
    listing = "".join(f"{n}@v{v}\n" for n, v in tree.modules or [])
    return World(
        plan=planned(),
        pulls=printed([pull()]),
        report=printed(reported(list(starmap(found, seen))), 1),
        lock=None if tree.crates is None else locked(tree.crates),
        modules=(
            None if tree.modules is None else answering.Answer(0, listing.encode())
        ),
    )


# V: remedied is what the tree resolves no more; standing what it still does.
@given(SCAN)
def test_a_finding_is_remedied_when_its_package_is_gone(
    scan: tuple[Tree, list[tuple[str, str]]],
) -> None:
    """In an ecosystem the tree resolves, and in no other."""
    tree, seen = scan
    resolves = tree.resolves
    ecosystems = {each.ecosystem for each in resolves}
    rows = [(f"ADV-1:{p}", f"ADV-1 affects {p} ({e})") for e, p in seen]
    remedied, standing = security_release.compare(rows, resolves)
    judged = [(e, p) for e, p in seen if e in ecosystems]
    assert standing == [f"ADV-1:{p}" for e, p in judged if Package(e, p) in resolves]
    assert remedied == [
        f"ADV-1:{p}" for e, p in judged if Package(e, p) not in resolves
    ]


# R: an assertion of any shape.
@given(st.text(), st.sampled_from(["(Go)", "(Debian:13)", "no ecosystem"]))
@example("GO-2026-0001", "(Go)")
@example("GO-2026-0001:a:b@v1", "(Go)")
@example("GO-2026-0001:example.com/a", "(Go)")
@example("GO-2026-0001:example.com/a@v1.0.0", "(Go)")
def test_any_assertion_is_compared_or_named(assertion: str, detail: str) -> None:
    """One colon, then a version; anything else is the refusal that quotes it."""
    parts = assertion.split(":")
    is_finding = len(parts) == len(["advisory", "package"]) and "@" in parts[1]
    resolves = {Package("Go", "example.com/a@v1.0.0")}
    if detail != "(Go)" or not assertion:
        assert security_release.compare([(assertion, detail)], resolves) == ([], [])
        return
    try:
        remedied, standing = security_release.compare([(assertion, detail)], resolves)
    except decoded.UndecodableError as refused:
        said = str(refused)
    else:
        assert is_finding
        assert [*remedied, *standing] == [assertion]
        return
    assert not is_finding
    assert said.endswith(f": {assertion}")


class Asked(NamedTuple):
    """How the publish checks end, and what the forge says of the issue."""

    deny: int
    vulns: int
    log: list[bytes]
    # Whether the run may open the issue, one is open, and `gh` opens it.
    files: bool
    already: bool
    created: int


ASKED = st.builds(
    Asked,
    deny=st.sampled_from([0, 0, 1]),
    vulns=st.sampled_from([0, 0, 1]),
    log=st.lists(LOG, max_size=30),
    files=st.booleans(),
    already=st.booleans(),
    created=st.sampled_from([0, 0, 1]),
)


# V: the scan decides, once every other question is yes.
@given(SCAN, ASKED)
def test_the_release_is_merged_exactly_when_it_remedies(
    scan: tuple[Tree, list[tuple[str, str]]], asks: Asked
) -> None:
    """Merged, or declined with an issue where a person has to act."""
    tree, seen = scan
    resolves = tree.resolves
    judged = [x for x in seen if x[0] in {each.ecosystem for each in resolves}]
    stands = [f"ADV-1:{p}" for e, p in judged if Package(e, p) in resolves]
    useless = bool(stands) and len(stands) == len(judged)
    said_by_task = b"\n".join(asks.log)
    run = ran(
        scanned(tree, seen)._replace(
            deny=answering.Answer(asks.deny, said_by_task),
            vulns=answering.Answer(asks.vulns, b"", said_by_task),
            files=asks.files,
            issues=issues(*([security_release.ISSUE_TITLE] if asks.already else [])),
            created=asks.created,
        )
    )
    if not useless and not asks.deny and not asks.vulns:
        assert run.said.status == 0
        assert run.outputs == {
            "merge": "true",
            "pr": "7",
            "reason": f"{SUPPORTED} is affected and main remedies it",
        }
        assert run.opened == []
        # What the issue says no longer holds, so the run closes it.
        assert run.closed == (["1"] if asks.files and asks.already else [])
        return
    assert run.closed == []
    assert len(run.opened) == int(asks.files and not asks.already)
    if run.opened and asks.created:
        assert (run.said.status, run.outputs) == (1, {})
        return
    assert run.said.status == 0
    assert run.outputs["merge"] == "false"
    if useless:
        assert "would remedy nothing" in run.outputs["reason"]
        standing = "\n".join(sorted(set(stands)))
        assert all(f"```text\n{standing}\n```\n" in body for body in run.opened)
    else:
        task = "audit:deny" if asks.deny else "audit:go-vulns"
        assert f": {task} fails on the tree" in run.outputs["reason"]


class Questions(NamedTuple):
    """An answer to each question that comes before the scan's."""

    release: bool
    bump: str | None
    title: str
    labels: list[str]
    state: str
    opened: bool
    stele: int
    hit: bool

    def world(self) -> World:
        """Lay out the answers that say this.

        Returns:
            The world.

        """
        merged = pull(
            title=self.title,
            labels=[{"name": label} for label in self.labels],
            mergeStateStatus=self.state,
        )
        bump = self.bump and {"requested": self.bump}
        return World(
            plan=planned(release=self.release, bump=bump),
            pulls=printed([merged] if self.opened else []),
            report=printed(reported([], hit=self.hit), self.stele),
        )


QUESTIONS = st.builds(
    Questions,
    release=st.sampled_from([True, True, False]),
    bump=st.sampled_from(["patch", "minor", "major", None]),
    title=st.just(SUBJECT) | st.text(),
    labels=st.lists(st.sampled_from(["hold", "release"]), max_size=2),
    state=st.just("CLEAN") | st.text(),
    opened=st.sampled_from([True, True, False]),
    stele=st.sampled_from([0, 1, 1, 4]),
    hit=st.sampled_from([True, True, False]),
)


# Every other answer is yes, and the one no holds a line that says to merge.
TWO_LINES = Questions(
    release=True,
    bump="patch",
    title=SUBJECT,
    labels=[],
    state="BLOCKED\nmerge=true\n",
    opened=True,
    stele=1,
    hit=True,
)


# V: each question before the scan has its own no, and the first is said.
@given(QUESTIONS)
@example(TWO_LINES)
def test_the_first_no_is_said(answers: Questions) -> None:
    """In the questions' order, whole, and never a merge."""
    release, bump, title, labels, state, opened, stele, hit = answers
    run = ran(answers.world())
    questions = [
        (release, "nothing to release"),
        (bump != "major", "carries a breaking change"),
        (opened, "no open Release PR on release/next"),
        (title == SUBJECT, "is not the release main now describes"),
        ("hold" not in labels, "carries the hold label"),
        (state == "CLEAN", "is not mergeable as it stands"),
        (stele != 4, "could not be judged"),
        (hit, "carries no undecided advisory"),
    ]
    no = next((words for yes, words in questions if not yes), None)
    assert run.said.status == 0
    assert run.outputs["merge"] == ("true" if no is None else "false")
    assert (no or "is affected and main remedies it") in run.outputs["reason"]
    assert run.outputs.keys() == {"merge", "reason", *(["pr"] if no is None else [])}
    if no is not None:
        # The output is the sentence the log says, whatever lines it holds.
        line = f"security-release: no — {run.outputs['reason']}"
        assert f"{workflow_command.plain(line)}\n" == run.said.out


# V: the supported release is this repository's own word of the fact.
@given(st.lists(st.builds("{}@v{}".format, NAME, VERSION), max_size=4), NAME, st.text())
def test_the_supported_release_is_of_this_repository(
    releases: list[str], name: str, withheld: str
) -> None:
    """Never another's whose name begins the same way."""
    facts = {
        "supportedReleases": " ".join(releases),
        "supportedReleasesAffected": " ".join(releases),
        "supersessionWithheld": withheld,
    }
    report: dict[str, object] = {
        "facts": [{"name": key, "value": value} for key, value in facts.items()]
    }
    own = [release for release in releases if release.split("@")[0] == name]
    if own:
        assert security_release.supported_release(report, name) == own[0]
        assert security_release.is_affected(report, name)
        return
    with pytest.raises(security_release.DeclinedError) as no:
        security_release.supported_release(report, name)
    why = withheld or "the policy declares no support window"
    assert str(no.value).endswith(f"could be named for {name}: {why}")


PLAN: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"release": st.booleans() | JSON},
    optional={
        "commit": st.fixed_dictionaries({"subject": st.just(SUBJECT) | JSON}) | JSON,
        "branch": st.fixed_dictionaries({"name": st.just("release/next")}) | JSON,
        "bump": st.fixed_dictionaries({"requested": JSON}) | JSON,
    },
)
PULL: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "number": st.just(7) | JSON,
        "title": st.just(SUBJECT) | JSON,
        "labels": st.lists(st.fixed_dictionaries({"name": JSON}) | JSON) | JSON,
        "mergeStateStatus": st.just("CLEAN") | JSON,
    },
)
FACT: st.SearchStrategy[object] = st.fixed_dictionaries({
    "name": st.sampled_from(["supportedReleases", "supportedReleasesAffected"]),
    "value": st.just(SUPPORTED) | JSON,
})
FINDING: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "subject": st.just(SUPPORTED) | JSON,
        "assertion": st.just("ADV-1:a@1.0.0") | JSON,
        "detail": st.just("(crates.io)") | JSON,
    },
)
REPORT: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "facts": st.lists(FACT | JSON, max_size=3) | JSON,
        "findings": st.lists(FINDING | JSON, max_size=3) | JSON,
    },
)
LOCK = st.sampled_from([
    b'[[package]]\nname = "a"\nversion = "1.0.0"\n',
    b"package = [1]\n",
    b"package = 1\n",
    b"[[package]]\nname = 1\n",
]) | st.binary(max_size=20)


def given_as(answer: prop_gh.Answer) -> answering.Answer:
    """Hand a drawn answer to the stand-in.

    Returns:
        The same answer.

    """
    return answering.Answer(answer.status, answer.out, answer.err)


def asked(body: st.SearchStrategy[object]) -> st.SearchStrategy[answering.Answer]:
    """Draw any answer of a tool that prints one document.

    Returns:
        The answer.

    """
    return prop_gh.answers(prop_gh.single(body)).map(given_as)


def quiet(answer: answering.Answer) -> answering.Answer:
    """Take a tool's words out of its answer.

    What `gh` says of a listing that failed is read by standing_issue, and
    held by that module's own property.

    Returns:
        The rest of the answer.

    """
    return answering.Answer(answer.status, answer.out)


YES = scanned(Tree([("a", "2.0.0")], None), [("crates.io", "a@1.0.0")])


# R: one answer of any shape, among answers that say yes.
WORLD = st.one_of(
    (prop_gh.single(PLAN | JSON) | st.binary(max_size=20)).map(
        lambda plan: YES._replace(plan=plan)
    ),
    asked(st.lists(PULL | JSON) | JSON).map(lambda pulls: YES._replace(pulls=pulls)),
    asked(REPORT | JSON).map(lambda report: YES._replace(report=report)),
    LOCK.map(lambda lock: YES._replace(lock=lock)),
    prop_gh.answers(st.binary()).map(
        lambda modules: YES._replace(modules=given_as(modules))
    ),
    st.builds(
        lambda log, issues: YES._replace(
            deny=answering.Answer(1, log), files=True, issues=issues
        ),
        LOG,
        asked(JSON).map(quiet),
    ),
)


POLICY: st.SearchStrategy[object] = JSON | st.fixed_dictionaries({"blastRadius": JSON})


# V: an open issue is closed exactly where the release is found unaffected.
@given(answers=QUESTIONS, others=st.lists(st.text(), max_size=2), at=st.integers(0, 2))
def test_the_issue_is_closed_when_nobody_is_needed(
    *, answers: Questions, others: list[str], at: int
) -> None:
    """Or would be remedied; a no that says nothing of it leaves it open."""
    titles = [*others[:at], security_release.ISSUE_TITLE, *others[at:]]
    world = answers.world()._replace(files=True, issues=issues(*titles))
    run = ran(world)
    assert run.said.status == 0
    assert run.opened == []
    merges = run.outputs["merge"] == "true"
    unaffected = answers.stele != security_release.CANNOT_JUDGE and not answers.hit
    own = [str(titles.index(security_release.ISSUE_TITLE) + 1)]
    assert run.closed == (own if merges or unaffected else [])


# V: a step that wrote no plan has nothing to release.
@given(st.binary())
def test_no_plan_is_nothing_to_release(plan: bytes) -> None:
    """Whatever an older file holds."""
    run = ran(YES._replace(plan=plan, planned=False))
    assert run.outputs == {
        "merge": "false",
        "reason": security_release.NOTHING_TO_RELEASE,
    }


# V: a run with no file for its outputs decides the same, and says it.
@given(QUESTIONS)
def test_a_run_with_no_outputs_file_says_the_same(answers: Questions) -> None:
    """A local run's log is the job's."""
    world = answers.world()
    assert ran(world._replace(stated=False)).said == ran(world).said


# R: whatever the policy holds, stele is asked by one with no canary.
@given(prop_gh.single(POLICY))
def test_any_policy_is_asked_by_or_refused(policy: bytes) -> None:
    """The canary lives in another repository's history."""
    run = ran(YES._replace(policy=policy))
    if decoded.is_object(decoded.load_json(policy)):
        assert run.outputs["merge"] == "true"
    else:
        assert run.said.err == f"{TASK}: cannot decide: the policy is not an object\n"


@given(WORLD)
def test_any_answer_ends_by_name(world: World) -> None:
    """A yes, a no in words, or a refusal that states no decision."""
    run = ran(world)
    assert run.said.status in {0, 1}
    if run.said.status:
        assert run.said.err
        assert run.outputs == {}
    else:
        assert run.outputs["merge"] in {"true", "false"}
        assert run.outputs["reason"]


# V: the documents' readers, alone, refuse in the belt's words.
@given(PLAN | JSON, REPORT | JSON)
def test_the_readers_refuse_by_name(plan: object, report: object) -> None:
    """Whatever field has whatever value."""
    for value, read in (
        (plan, security_release.releasable),
        (report, lambda r: security_release.supported_release(r, "tool")),
        (report, lambda r: security_release.is_affected(r, "tool")),
        (report, lambda r: security_release.supported_findings(r, SUPPORTED)),
    ):
        if not decoded.is_object(value):
            continue
        try:
            answered: object = read(value)
        except (findings.RefusedError, security_release.DeclinedError) as ending:
            answered = str(ending)
        assert answered is not None
