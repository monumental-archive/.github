"""Join the policy's planned SBOM obligations to the legs that produce them.

Org canon — the mechanism half of #833. `slsa/assert-policy.json` declares,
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
command reads them itself: the tracked assert policy, and the tracked
build-*.yml legs and publish.yml. With no policy tracked it skips
(#2706). An input that does not read, and a join that disagrees, are
each a `findings.RefusedError`, for the launcher to write.
"""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

from belt import decoded, findings, tracked, typed_std
from belt.skipped import skipped

NAME = "plan-producers"
POLICY = "slsa/assert-policy.json"
# The legs that produce plans, and the orchestrator that guards them.
WORKFLOWS = (".github/workflows/build-*.yml", ".github/workflows/publish.yml")

# The declaration this check joins on. A line comment, so it reads the same
# in a YAML comment and inside a `run:` block's bash.
MARKER = re.compile(r"^\s*#\s*plan-producer:(?P<rest>.*)$")

# The two ways a leg states the document prefix it will emit under. Both
# are the real emission, never a comment about one: the env var
# `belt rust-build` reads, and the jq that writes `plan.json`.
ENV_PREFIX = re.compile(r"^\s*PLAN_DOC_PREFIX:\s*(?P<prefix>\S+)\s*$")
JQ_DOC = re.compile(r"""doc:\s*\(\s*(?P<quote>["'])(?P<prefix>[^"']*)(?P=quote)""")

# The third: a leg that has stele write its plan (stele#396, #1371)
# names its class on the command line, and stele names the documents
# under that class's planned prefix in this same policy — so the prefix
# is read from the policy, never restated in the leg, and producer and
# obligation cannot drift apart by construction.
STELE_PLAN = re.compile(
    r"\bstele\s+derive\s+inventory-plan\b.*?--class\s+(?P<klass>[A-Za-z0-9_.-]+)"
)

# A leg that hands its plan to the sbom job. `pattern:` is the DOWNLOAD
# side and deliberately not matched — publish.yml fetches `sbom-plan-*`
# and emits nothing.
PLAN_UPLOAD = re.compile(r"^\s*name:\s*sbom-plan-")

# A marker states a class and a prefix, and nothing else: a line carrying
# more or fewer words is a marker nobody can read.
MARKER_WORDS = 2


@dataclass(frozen=True)
class Policy:
    """The assert policy, as this check reads it."""

    classes: frozenset[str]  # every evidence class it declares
    planned: frozenset[tuple[str, str]]  # (class, prefix) planned obligations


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
    """Decode the assert policy into the classes and obligations it declares.

    Args:
        value: the decoded `slsa/assert-policy.json`.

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


def obligations(policy: Policy) -> set[tuple[str, str]]:
    """Read the planned obligations out of the assert policy.

    Args:
        policy: the decoded assert policy.

    Returns:
        Every (class, prefix) pair the policy declares as planned.

    """
    return set(policy.planned)


def markers(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Read the plan-producer markers out of one file.

    Args:
        text: the file's contents.

    Returns:
        The (class, prefix) pairs declared, and one complaint per marker
        line that does not carry exactly those two words. A marker nobody
        can read is a producer nobody joined, so it is refused rather than
        skipped.

    """
    pairs: list[tuple[str, str]] = []
    malformed: list[str] = []
    for line in text.splitlines():
        found = MARKER.match(line)
        if not found:
            continue
        words = typed_std.required(found, "rest").split()
        if len(words) != MARKER_WORDS:
            malformed.append(line.strip())
            continue
        pairs.append((words[0], words[1]))
    return pairs, malformed


def emitted(text: str, policy: Policy | None = None) -> set[str]:
    """Read the document prefixes one file's legs actually emit under.

    Args:
        text: the file's contents.
        policy: the decoded assert policy, which names the prefix a
            stele-written plan is emitted under; without it a stele call
            emits nothing this reader can name.

    Returns:
        Every prefix named by the three emission idioms.

    """
    env: set[str] = set()
    jq: set[str] = set()
    called: set[str] = set()
    for line in text.splitlines():
        found = ENV_PREFIX.match(line)
        if found:
            env.add(typed_std.required(found, "prefix").strip("\"'"))
        jq.update(typed_std.required(hit, "prefix") for hit in JQ_DOC.finditer(line))
        called.update(
            typed_std.required(hit, "klass") for hit in STELE_PLAN.finditer(line)
        )
    planned = obligations(policy) if policy is not None else set()
    stele = {prefix for klass, prefix in planned if klass in called}
    return env | jq | stele


def uploads_plan(text: str) -> bool:
    """Report whether the file uploads an inventory plan artifact.

    Args:
        text: the file's contents.

    Returns:
        True when some step ships an `sbom-plan-*` artifact. The
        fail-closed half: such a file must state a prefix this check can
        read, or a new producer arrives invisible to the join.

    """
    return any(PLAN_UPLOAD.match(line) for line in text.splitlines())


def strip_markers(text: str) -> str:
    """Drop the marker lines, leaving what the file says on its own.

    Args:
        text: the file's contents.

    Returns:
        The same text without its marker lines, so a marker cannot be its
        own evidence that the class belongs to the file it sits in.

    """
    return "\n".join(line for line in text.splitlines() if not MARKER.match(line))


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


def claims(policy: Policy, files: dict[str, str]) -> tuple[Claims, list[str]]:
    """Read the markers and hold each to the policy it names.

    Args:
        policy: the decoded assert policy.
        files: workflow path to contents.

    Returns:
        What the surviving markers claim, and one finding per marker the
        policy does not bear out. A marker that fails here claims
        nothing: it must not go on to satisfy the obligation it misnames.

    """
    found: list[str] = []
    declared = obligations(policy)
    classes = policy.classes
    claimed = Claims()

    for path in sorted(files):
        text = files[path]
        pairs, malformed = markers(text)
        found.extend(
            f"{path}: marker {line!r} is not `# plan-producer: <class> <prefix>`"
            for line in malformed
        )
        body = strip_markers(text)
        for klass, prefix in pairs:
            if klass not in classes:
                found.append(
                    f"{path}: marker names class {klass!r}, which "
                    f"slsa/assert-policy.json does not declare",
                )
            elif (klass, prefix) not in declared:
                found.append(
                    f"{path}: marker claims prefix {prefix!r} for class "
                    f"{klass!r}, which declares no such planned obligation",
                )
            elif klass not in body:
                found.append(
                    f"{path}: marker names class {klass!r}, which this file "
                    f"never states — the marker belongs where the class "
                    f"name is written",
                )
            else:
                claimed.add(path, klass, prefix)

    return claimed, found


def production(
    policy: Policy, files: dict[str, str]
) -> tuple[dict[str, str], list[str]]:
    """Read the prefixes the legs actually emit under.

    Args:
        policy: the decoded assert policy, for stele-written plans.
        files: workflow path to contents.

    Returns:
        Each emitted prefix mapped to the file emitting it, and one
        finding per file that ships a plan whose prefix cannot be read.

    """
    found: list[str] = []
    produced: dict[str, str] = {}

    for path in sorted(files):
        text = files[path]
        prefixes = emitted(text, policy)
        for prefix in sorted(prefixes):
            produced.setdefault(prefix, path)
        if uploads_plan(text) and not prefixes:
            found.append(
                f"{path}: uploads an sbom-plan artifact and states no "
                f"document prefix this check can read — state it as "
                f"`PLAN_DOC_PREFIX:`, as the leading literal of `doc:`, or "
                f"through `stele derive inventory-plan --class` for a class "
                f"that declares a planned prefix",
            )

    return produced, found


def judge(policy: Policy, files: dict[str, str]) -> list[str]:
    """Join the policy's planned obligations to the workflows' producers.

    Args:
        policy: the decoded assert policy.
        files: workflow path to contents.

    Returns:
        One finding per broken join, in a stable order.

    """
    claimed, found = claims(policy, files)
    produced, upload_findings = production(policy, files)

    found.extend(
        f"class {klass!r} declares the planned obligation {prefix!r} and no "
        f"workflow declares itself its producer — a release declaring the "
        f"class refuses pre-publish in `stele assert plans`"
        for klass, prefix in sorted(obligations(policy) - claimed.pairs)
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
        document = decoded.load_json(Path(policy).read_bytes())
    except (OSError, decoded.UndecodableError) as bad:
        raise findings.RefusedError(
            f"{policy} does not read as JSON", [str(bad)]
        ) from bad
    try:
        return read_policy(document)
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject=policy) from bad


def read(policy: str, workflows: list[str]) -> tuple[Policy, dict[str, str]]:
    """Read the policy and every workflow, refusing each that does not read.

    The join needs the policy and every workflow: a file it could not
    read would show as a missing producer. So every input that does
    not read is refused, each by name, and red once (#2500).

    Returns:
        The decoded policy, and each workflow's text by its path.

    Raises:
        ExceptionGroup: a refusal per input that does not read, the
            policy's first.

    """
    unread: list[findings.RefusedError] = []
    files: dict[str, str] = {}
    for path in workflows:
        try:
            files[path] = decoded.load_text(Path(path).read_bytes())
        except OSError as bad:
            unread.append(findings.RefusedError(f"{path} does not read", [str(bad)]))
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
    argparse.ArgumentParser(prog="belt plan-producers", description=__doc__).parse_args(
        argv
    )
    if not tracked.has(POLICY):
        return skipped("no committed assert policy")
    policy, files = read(POLICY, tracked.tracked(*WORKFLOWS))

    declared = obligations(policy)
    if not declared:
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
        f"{NAME}: {len(declared)} planned obligation(s) joined to their "
        f"producers across {len(files)} workflow(s)",
    )
    return 0
