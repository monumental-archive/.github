"""Join the policy's planned SBOM obligations to the legs that produce them.

Org canon — the mechanism half of #833. `slsa/policy.json` declares,
per evidence class, the inventory documents a release owes:
`assetPrefixes` entries carrying `"planned": true`. The build legs are what
produce them, each emitting an inventory plan naming its class and the
document it will become. Nothing joined the two before a release ran.

`rust-crate` declared `sbom-cargo-` from machinery 1.42.0 and no leg ever
emitted a plan for it. Forty canon releases went by; the first repository
to declare the class in anger (edtf v1.3.1) refused pre-publish, correctly,
in `stele assert plans`. The obligation table and the emitting legs are two
committed files with one inconsistent row between them — no runner and no
release was needed to see it, only something that looked.

This is that look, and it is bidirectional, because the defect reads three
ways:

  * a class declares a planned prefix and nothing produces it (#833);
  * a leg emits plans under a prefix its class never declared;
  * one side is renamed and the other is not.

WHY A MARKER RATHER THAN A DERIVATION. Two of the five producers state
their class inline (`class: "wasm-npm"` in the jq that writes the plan);
two hand it to `belt rust-build` as `PLAN_CLASS`; and the fifth —
`oci-image-crate` — deliberately does NOT state its class in the leg at
all. #843 put that name in exactly one place, `publish.yml`'s guard, so the
leg is GIVEN the class it plans under and a leg that picked its own name
would be that rule stated twice. Deriving the class from each leg would
therefore mean tracing an input through a call site through a job output —
a small compiler, and a fragile one.

So the class↔prefix pair is DECLARED, in a marker beside the place the
class name is written:

    # plan-producer: <class> <prefix>

and the declaration is held to the two facts around it. Against the policy:
the class must exist and must declare that prefix as planned, and every
planned obligation must have a marker. Against the workflows: the set of
prefixes markers claim must equal the set of prefixes the legs actually
emit, so a marker cannot outlive its producer and a producer cannot arrive
without one. A marker is only ever a name for something both files already
say.

Deterministic: two sets of tracked files, no network, no runner. The
command reads them itself: the tracked policy, and the tracked
build-*.yml legs and publish.yml. With no policy tracked it skips
(#2706). An input that does not read, and a join that disagrees, are
each a `findings.RefusedError`, for the launcher to write.
"""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

from belt import (
    decoded,
    findings,
    run_values,
    stele_findings,
    tracked,
    typed_std,
    workflow_yaml,
)
from belt.publish_stub import inner
from belt.skipped import skipped

NAME = "plan-producers"
# The legs that produce plans, and the orchestrator that guards them.
WORKFLOWS = (".github/workflows/build-*.yml", ".github/workflows/publish.yml")

# The declaration this check joins on. A line comment, so it reads the same
# in a YAML comment and inside a `run:` block's bash.
MARKER = re.compile(r"^\s*#\s*plan-producer:(?P<rest>.*)$")

# The two ways a leg states the document prefix it will emit under. Both
# are the real emission, never a comment about one: the variable of a
# step's `env` that `belt rust-build` reads, one word, so an expression
# states none; and the jq of a `run` that writes `plan.json`.
ENV_PREFIX = re.compile(r"\S+")
JQ_DOC = re.compile(r"""doc:\s*\(\s*(?P<quote>["'])(?P<prefix>[^"']*)(?P=quote)""")

# The third: a leg that has stele write its plan (stele#396, #1371)
# names its class on the command line, and stele names the documents
# under that class's planned prefix in this same policy — so the prefix
# is read from the policy, never restated in the leg, and producer and
# obligation cannot drift apart by construction.
STELE_PLAN = re.compile(
    r"\bstele\s+derive\s+inventory-plan\b.*?--class\s+(?P<klass>[A-Za-z0-9_.-]+)"
)

# A leg that hands its plan to the sbom job names the artifact in a
# step's `with.name`. `pattern` is the DOWNLOAD side and deliberately not
# read: publish.yml fetches `sbom-plan-*` and emits nothing.
PLAN_UPLOAD = "sbom-plan-"

# A marker states a class and a prefix, and nothing else: a line carrying
# more or fewer words is a marker nobody can read.
MARKER_WORDS = 2


@dataclass(frozen=True)
class Policy:
    """The policy, as this check reads it."""

    classes: frozenset[str]  # every evidence class it declares
    planned: frozenset[tuple[str, str]]  # (class, prefix) planned obligations


@dataclass(frozen=True)
class Leg:
    """One workflow, as this check reads it.

    `comments` is the lines that are all comment, `stated` every other
    word the file holds: its keys, its values and the comments that end
    a line.
    """

    steps: list[dict[str, object]]
    commands: list[str]
    comments: list[str]
    stated: list[str]


def leg(path: Path) -> Leg:
    """Read one workflow through the belt's parser.

    A file yq cannot parse is `workflow_yaml`'s refusal, naming it.

    Returns:
        What the check holds of it.

    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    remarks = workflow_yaml.remarks(path)
    return Leg(
        steps=[step for job in jobs.values() for step in workflow_yaml.steps(job)],
        commands=[run.text for run in run_values.runs(path)],
        comments=[
            line if line.startswith("#") else f"# {line}"
            for remark in remarks
            for line in (*remark.head, *remark.foot)
        ],
        stated=[
            *(scalar.text for scalar in workflow_yaml.scalars(path)),
            *(remark.beside for remark in remarks),
        ],
    )


def _entry(value: object, where: str) -> tuple[str, bool]:
    """Decode one `assetPrefixes` entry.

    Returns:
        Its prefix ("" when it states none) and whether it is planned.

    Raises:
        UndecodableError: the entry, its prefix or its flag is wrongly shaped.

    """
    entry = decoded.as_object(value, where)
    prefix = decoded.as_str(entry.get("prefix", ""), f"{where}.prefix")
    planned = entry.get("planned", False)
    if not isinstance(planned, bool):
        raise decoded.UndecodableError(f"{where}.planned is not a boolean")
    return prefix, planned


def read_policy(value: object) -> Policy:
    """Decode the policy into the classes and obligations it declares.

    Args:
        value: the decoded `slsa/policy.json`.

    Returns:
        The policy. Only `planned` entries are obligations: an
        `assetPrefixes` row without it is an asset some other leg
        attaches, not a document a plan produces.

    A field this check reads that has the wrong shape raises
    `UndecodableError`, named by its path in the document.

    """
    doc = decoded.as_object(value, "the policy")
    evidence = decoded.as_object(doc.get("evidence", {}), "evidence")
    classes = decoded.as_object(evidence.get("classes", {}), "evidence.classes")
    planned: set[tuple[str, str]] = set()
    for name, raw in classes.items():
        where = f"evidence.classes.{name}"
        body = decoded.as_object(raw, where)
        rows = decoded.as_array(body.get("assetPrefixes", []), f"{where}.assetPrefixes")
        for i, row in enumerate(rows):
            prefix, flag = _entry(row, f"{where}.assetPrefixes[{i}]")
            if flag and prefix:
                planned.add((name, prefix))
    return Policy(frozenset(classes), frozenset(planned))


def markers(leg: Leg) -> tuple[list[tuple[str, str]], list[str]]:
    """Read the plan-producer markers out of one leg.

    Args:
        leg: the workflow.

    Returns:
        The (class, prefix) pairs declared, and one complaint per marker
        line that does not carry exactly those two words. A marker nobody
        can read is a producer nobody joined, so it is refused rather than
        skipped.

    """
    pairs: list[tuple[str, str]] = []
    malformed: list[str] = []
    for line in leg.comments:
        found = MARKER.match(line)
        if not found:
            continue
        words = typed_std.required(found, "rest").split()
        if len(words) != MARKER_WORDS:
            malformed.append(line.strip())
            continue
        pairs.append((words[0], words[1]))
    return pairs, malformed


def emitted(leg: Leg, policy: Policy) -> set[str]:
    """Read the document prefixes one leg actually emits under.

    Args:
        leg: the workflow.
        policy: the decoded policy, which names the prefix a
            stele-written plan is emitted under.

    Returns:
        Every prefix named by the three emission idioms.

    """
    stated = [inner(step, "env").get("PLAN_DOC_PREFIX") for step in leg.steps]
    env = {
        value
        for value in stated
        if isinstance(value, str) and ENV_PREFIX.fullmatch(value)
    }
    jq = {
        typed_std.required(hit, "prefix")
        for command in leg.commands
        for hit in JQ_DOC.finditer(command)
    }
    called = {
        typed_std.required(hit, "klass")
        for command in leg.commands
        for hit in STELE_PLAN.finditer(command)
    }
    stele = {prefix for klass, prefix in policy.planned if klass in called}
    return env | jq | stele


def uploads_plan(leg: Leg) -> bool:
    """Report whether the leg uploads an inventory plan artifact.

    Args:
        leg: the workflow.

    Returns:
        True when some step ships an `sbom-plan-*` artifact. The
        fail-closed half: such a leg must state a prefix this check can
        read, or a new producer arrives invisible to the join.

    """
    return any(
        str(inner(step, "with").get("name")).startswith(PLAN_UPLOAD)
        for step in leg.steps
    )


def states(leg: Leg, klass: str) -> bool:
    """Say whether a leg names a class anywhere but in a marker.

    Args:
        leg: the workflow.
        klass: the evidence class.

    Returns:
        True when it does: a marker is not its own evidence that the
        class belongs to the file it sits in.

    """
    said = (line for line in leg.comments if not MARKER.match(line))
    return any(klass in text for text in (*leg.stated, *said))


class Claims:
    """What the markers, once judged against the policy, actually claim."""

    def __init__(self) -> None:
        """Start with nothing claimed."""
        self.pairs: set[tuple[str, str]] = set()
        self.prefixes: dict[str, str] = {}

    def add(self, path: str, klass: str, prefix: str) -> None:
        """Record one surviving marker.

        Args:
            path: the file the marker sits in.
            klass: the evidence class it declares a producer for.
            prefix: the document prefix that producer emits under.

        """
        self.pairs.add((klass, prefix))
        self.prefixes.setdefault(prefix, path)


def claims(policy: Policy, files: dict[str, Leg]) -> tuple[Claims, list[str]]:
    """Read the markers and hold each to the policy it names.

    Args:
        policy: the decoded policy.
        files: each workflow by its path.

    Returns:
        What the surviving markers claim, and one finding per marker the
        policy does not bear out. A marker that fails here claims
        nothing: it must not go on to satisfy the obligation it misnames.

    """
    found: list[str] = []
    claimed = Claims()

    for path in sorted(files):
        pairs, malformed = markers(files[path])
        found.extend(
            f"{path}: marker {line!r} is not `# plan-producer: <class> <prefix>`"
            for line in malformed
        )
        for klass, prefix in pairs:
            if klass not in policy.classes:
                found.append(
                    f"{path}: marker names class {klass!r}, which "
                    f"{stele_findings.POLICY} does not declare",
                )
            elif (klass, prefix) not in policy.planned:
                found.append(
                    f"{path}: marker claims prefix {prefix!r} for class "
                    f"{klass!r}, which declares no such planned obligation",
                )
            elif not states(files[path], klass):
                found.append(
                    f"{path}: marker names class {klass!r}, which this file "
                    f"never states — the marker belongs where the class "
                    f"name is written",
                )
            else:
                claimed.add(path, klass, prefix)

    return claimed, found


def production(
    policy: Policy, files: dict[str, Leg]
) -> tuple[dict[str, str], list[str]]:
    """Read the prefixes the legs actually emit under.

    Args:
        policy: the decoded policy, for stele-written plans.
        files: each workflow by its path.

    Returns:
        Each emitted prefix mapped to the file emitting it, and one
        finding per file that ships a plan whose prefix cannot be read.

    """
    found: list[str] = []
    produced: dict[str, str] = {}

    for path in sorted(files):
        prefixes = emitted(files[path], policy)
        for prefix in sorted(prefixes):
            produced.setdefault(prefix, path)
        if uploads_plan(files[path]) and not prefixes:
            found.append(
                f"{path}: uploads an sbom-plan artifact and states no "
                f"document prefix this check can read — state it as "
                f"`PLAN_DOC_PREFIX:`, as the leading literal of `doc:`, or "
                f"through `stele derive inventory-plan --class` for a class "
                f"that declares a planned prefix",
            )

    return produced, found


def judge(policy: Policy, files: dict[str, Leg]) -> list[str]:
    """Join the policy's planned obligations to the workflows' producers.

    Args:
        policy: the decoded policy.
        files: each workflow by its path.

    Returns:
        One finding per broken join, in a stable order.

    """
    claimed, found = claims(policy, files)
    produced, upload_findings = production(policy, files)

    found.extend(
        f"class {klass!r} declares the planned obligation {prefix!r} and no "
        f"workflow declares itself its producer — a release declaring the "
        f"class refuses pre-publish in `stele assert plans`"
        for klass, prefix in sorted(policy.planned - claimed.pairs)
    )
    found.extend(upload_findings)
    found.extend(
        f"{produced[prefix]}: emits plans under {prefix!r} and no "
        f"`# plan-producer:` marker claims it for a class"
        for prefix in sorted(set(produced) - set(claimed.prefixes))
    )
    found.extend(
        f"{claimed.prefixes[prefix]}: a marker claims {prefix!r} and no "
        f"workflow emits a document under it — the producer was renamed "
        f"or removed on one side only"
        for prefix in sorted(set(claimed.prefixes) - set(produced))
    )

    return found


def loaded(policy: str) -> Policy:
    """Read the policy file and decode it.

    Returns:
        The classes and obligations it declares.

    Raises:
        RefusedError: it does not read as JSON, or a field it holds is
            wrongly shaped, named by the file.

    """
    try:
        document = decoded.json_file(Path(policy))
    except (OSError, decoded.UndecodableError) as bad:
        raise findings.RefusedError(
            "does not read as JSON", [str(bad)], subject=policy
        ) from bad
    try:
        return read_policy(document)
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject=policy) from bad


def read(policy: str, workflows: list[str]) -> tuple[Policy, dict[str, Leg]]:
    """Read the policy and every workflow, refusing each that does not read.

    The join needs the policy and every workflow: a file it could not
    read would show as a missing producer. So every input that does
    not read is refused, each by name, and red once (#2500).

    Returns:
        The decoded policy, and each workflow by its path.

    Raises:
        ExceptionGroup: a refusal per input that does not read, the
            policy's first.

    """
    unread: list[findings.RefusedError] = []
    files: dict[str, Leg] = {}
    for path in workflows:
        try:
            files[path] = leg(Path(path))
        except decoded.UndecodableError as bad:
            unread.append(
                findings.RefusedError("does not read", [str(bad)], subject=path)
            )
    try:
        decoded_policy = loaded(policy)
    except findings.RefusedError as refused:
        raise ExceptionGroup("the join's inputs", [refused, *unread]) from None
    if unread:
        raise ExceptionGroup("the join's inputs", unread)
    return decoded_policy, files


def main(argv: list[str]) -> int:
    """Run the check over the tracked policy and workflows.

    Returns:
        0 when every planned obligation has its producer and every
        producer its obligation, or with the skip line when no policy
        is tracked.

    Raises:
        RefusedError: the obligations and their producers disagree.

    """
    argparse.ArgumentParser(
        prog="belt plan-producers", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has(stele_findings.POLICY):
        return skipped("no committed policy")
    policy, files = read(stele_findings.POLICY, tracked.tracked(*WORKFLOWS))

    if not policy.planned:
        print(f"{NAME}: the policy declares no planned obligations, nothing to join")
        return 0

    found = judge(policy, files)
    if found:
        raise findings.RefusedError(
            "the planned obligations and their producers disagree",
            [
                *found,
                (
                    "a planned obligation is a document some build leg must emit an "
                    "inventory plan for;"
                ),
                (
                    "declare the producer with `# plan-producer: <class> <prefix>` "
                    "beside the class name."
                ),
            ],
        )

    print(
        f"{NAME}: {len(policy.planned)} planned obligation(s) joined to their "
        f"producers across {len(files)} workflow(s)",
    )
    return 0
