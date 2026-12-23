"""Table tests for the declaration/producer join (#833).

#650's law: one row per guard branch, both directions where there are two,
and a planted failure measured rather than reasoned about. The guards here
ARE the mechanism — a join that passes when a class has no producer is
exactly the silence that let `rust-crate` owe an SBOM document nothing
emitted for forty releases.

The rows on the delivered tree itself (the canon's own policy and its own
workflows must join clean as they stand, so a class added to
`slsa/policy.json` without a producer reds a row too, not only the
gate) are tests/repo/test_plan_producers.py's. The command's rows plant a
tracked tree, stand in it, and call `main` ended as the launcher ends it.

Mutation-checked: each planted row was run against a helper with the
corresponding check removed and observed to pass, which is the failure it
is written to catch.
"""

import json
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, stele_findings
from belt import plan_producers as pp

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:plan-producers"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


POLICY = stele_findings.POLICY

# The smallest policy carrying the shape under test: one class owing one
# planned document, one owing an unplanned asset, one owing nothing.
POLICY_DOC = {
    "evidence": {
        "classes": {
            "rust-crate": {
                "bundles": ["attestations-crates.intoto.jsonl"],
                "assetPrefixes": [
                    {"prefix": "sbom-cargo-", "owedFrom": "1.42.0", "planned": True},
                ],
            },
            "pgrx-extension": {
                "bundles": ["attestations-extensions.intoto.jsonl"],
                "assetPrefixes": [
                    {"prefix": "attestations-extimg-pg"},
                    {"prefix": "sbom-pgrx-", "owedFrom": "1.42.0", "planned": True},
                ],
            },
            "source-archive": {"bundles": ["attestations-source.intoto.jsonl"]},
        },
    },
}

# POLICY_DOC as the check reads it: every declared class, and only the
# planned obligations.
POLICY_UNDER_TEST = pp.Policy(
    frozenset({"rust-crate", "pgrx-extension", "source-archive"}),
    frozenset({("rust-crate", "sbom-cargo-"), ("pgrx-extension", "sbom-pgrx-")}),
)

CRATE_LEG = """\
name: build-rust-crate
# plan-producer: rust-crate sbom-cargo-
jobs:
  build:
    steps:
      - run: |
          jq -n '[{class: "rust-crate", doc: ("sbom-cargo-" + . + "-crate")}]'
      - uses: actions/upload-artifact@0000000000000000000000000000000000000000
        with:
          name: sbom-plan-crate
"""

PGRX_LEG = """\
name: build-pgrx-extension
# plan-producer: pgrx-extension sbom-pgrx-
jobs:
  build:
    steps:
      - run: |
          jq -n '[{class: "pgrx-extension", doc: ("sbom-pgrx-" + $pkg)}]'
      - uses: actions/upload-artifact@0000000000000000000000000000000000000000
        with:
          name: sbom-plan-extension
"""


def tree(**files: str) -> dict[str, str]:
    """Name a planted set of workflow files.

    Args:
        **files: file stem to contents.

    Returns:
        The mapping `judge` reads, with workflow-shaped paths.

    """
    return {f".github/workflows/{k}.yml": v for k, v in files.items()}


def crate(leg: str) -> dict[str, str]:
    """Plant a mutated crate leg beside an untouched pgrx one.

    Args:
        leg: the `build-rust-crate.yml` under test.

    Returns:
        The two-file tree every mutation row judges.

    """
    return tree(**{"build-rust-crate": leg, "build-pgrx-extension": PGRX_LEG})


WHOLE = crate(CRATE_LEG)


# The three directions the defect reads, planted both ways.
def test_the_whole_tree_passes() -> None:
    """The green direction, so every red row below means something."""
    assert pp.judge(POLICY_UNDER_TEST, WHOLE) == []


def test_a_class_with_no_producer_is_named() -> None:
    """#833 itself: the declaration stands and the leg is gone."""
    gone = tree(**{"build-pgrx-extension": PGRX_LEG})
    findings = pp.judge(POLICY_UNDER_TEST, gone)
    assert len(findings) == 1
    assert "rust-crate" in findings[0]
    assert "sbom-cargo-" in findings[0]


def test_the_emission_alone_does_not_satisfy_the_class() -> None:
    """A leg that emits the prefix but claims it for nobody."""
    leg = CRATE_LEG.replace("# plan-producer: rust-crate sbom-cargo-\n", "")
    findings = pp.judge(POLICY_UNDER_TEST, crate(leg))
    assert findings == [
        (
            "class 'rust-crate' declares the planned obligation 'sbom-cargo-' and"
            " no workflow declares itself its producer — a release declaring the"
            " class refuses pre-publish in `stele assert plans`"
        ),
        (
            ".github/workflows/build-rust-crate.yml: emits plans under"
            " 'sbom-cargo-' and no `# plan-producer:` marker claims it for a class"
        ),
    ]


def test_a_sibling_producer_does_not_satisfy_the_obligation() -> None:
    """The prefix is shared; the join is the class, never the prefix."""
    leg = CRATE_LEG.replace("rust-crate", "rust-binary")
    findings = pp.judge(
        POLICY_UNDER_TEST,
        tree(**{"build-rust-binary": leg, "build-pgrx-extension": PGRX_LEG}),
    )
    assert any("rust-crate" in f and "sbom-cargo-" in f for f in findings)


def test_a_marker_for_an_undeclared_class_is_refused() -> None:
    """A producer for a class the policy never heard of."""
    leg = CRATE_LEG.replace(
        "# plan-producer: rust-crate sbom-cargo-",
        "# plan-producer: rust-crate-next sbom-cargo-",
    )
    findings = pp.judge(POLICY_UNDER_TEST, crate(leg))
    assert findings == [
        (
            ".github/workflows/build-rust-crate.yml: marker names class"
            " 'rust-crate-next', which slsa/policy.json does not declare"
        ),
        (
            "class 'rust-crate' declares the planned obligation 'sbom-cargo-' and"
            " no workflow declares itself its producer — a release declaring the"
            " class refuses pre-publish in `stele assert plans`"
        ),
        (
            ".github/workflows/build-rust-crate.yml: emits plans under"
            " 'sbom-cargo-' and no `# plan-producer:` marker claims it for a class"
        ),
    ]


def test_a_prefix_the_class_never_declared_is_refused() -> None:
    """Drift on the producer side."""
    leg = CRATE_LEG.replace(
        "# plan-producer: rust-crate sbom-cargo-",
        "# plan-producer: rust-crate sbom-crates-",
    )
    findings = pp.judge(POLICY_UNDER_TEST, crate(leg))
    assert findings == [
        (
            ".github/workflows/build-rust-crate.yml: marker claims prefix"
            " 'sbom-crates-' for class 'rust-crate', which declares no such planned"
            " obligation"
        ),
        (
            "class 'rust-crate' declares the planned obligation 'sbom-cargo-' and"
            " no workflow declares itself its producer — a release declaring the"
            " class refuses pre-publish in `stele assert plans`"
        ),
        (
            ".github/workflows/build-rust-crate.yml: emits plans under"
            " 'sbom-cargo-' and no `# plan-producer:` marker claims it for a class"
        ),
    ]


def test_a_rename_on_the_policy_side_only_is_refused() -> None:
    """The same drift, arrived at from the other file."""
    policy = decoded.load_json(json.dumps(POLICY_DOC).encode())
    evidence = decoded.as_object(
        decoded.as_object(policy, "policy")["evidence"], "evidence"
    )
    classes = decoded.as_object(evidence["classes"], "classes")
    crate_class = decoded.as_object(classes["rust-crate"], "rust-crate")
    prefixes = decoded.as_array(crate_class["assetPrefixes"], "assetPrefixes")
    entry = decoded.as_object(prefixes[0], "assetPrefixes[0]")
    entry["prefix"] = "sbom-crates-"
    findings = pp.judge(pp.read_policy(policy), WHOLE)
    assert any("no such planned obligation" in f for f in findings)
    assert any("sbom-crates-" in f for f in findings)


def test_a_marker_no_leg_emits_is_refused() -> None:
    """A producer removed under a marker nobody deleted."""
    leg = "\n".join(
        line
        for line in CRATE_LEG.splitlines()
        if "sbom-cargo-" not in line or "plan-producer" in line
    )
    findings = pp.judge(POLICY_UNDER_TEST, crate(leg))
    assert findings == [
        (
            ".github/workflows/build-rust-crate.yml: uploads an sbom-plan artifact"
            " and states no document prefix this check can read — state it as"
            " `PLAN_DOC_PREFIX:`, as the leading literal of `doc:`, or through"
            " `stele derive inventory-plan --class` for a class that declares a"
            " planned prefix"
        ),
        (
            ".github/workflows/build-rust-crate.yml: a marker claims 'sbom-cargo-'"
            " and no workflow emits a document under it — the producer was"
            " renamed or removed on one side only"
        ),
    ]


def test_a_plan_upload_with_no_readable_prefix_is_refused() -> None:
    """Fail-closed: a new producer cannot arrive invisible."""
    leg = "\n".join(
        line for line in CRATE_LEG.splitlines() if "sbom-cargo-" not in line
    )
    findings = pp.judge(POLICY_UNDER_TEST, crate(leg))
    assert any("states no document prefix" in f for f in findings)


def test_a_marker_away_from_its_class_is_refused() -> None:
    """The marker belongs where the class name is written."""
    leg = PGRX_LEG + "# plan-producer: rust-crate sbom-cargo-\n"
    findings = pp.judge(POLICY_UNDER_TEST, tree(**{"build-pgrx-extension": leg}))
    assert findings == [
        (
            ".github/workflows/build-pgrx-extension.yml: marker names class"
            " 'rust-crate', which this file never states — the marker belongs where"
            " the class name is written"
        ),
        (
            "class 'rust-crate' declares the planned obligation 'sbom-cargo-' and"
            " no workflow declares itself its producer — a release declaring the"
            " class refuses pre-publish in `stele assert plans`"
        ),
    ]


def test_a_malformed_marker_is_refused() -> None:
    """A marker nobody can read is a join nobody made."""
    leg = CRATE_LEG.replace(
        "# plan-producer: rust-crate sbom-cargo-",
        "# plan-producer: rust-crate",
    )
    findings = pp.judge(POLICY_UNDER_TEST, crate(leg))
    assert (
        ".github/workflows/build-rust-crate.yml: marker"
        " '# plan-producer: rust-crate' is not `# plan-producer: <class> <prefix>`"
    ) in findings


def test_a_malformed_marker_does_not_hide_the_next() -> None:
    """Each marker is read on its own: one nobody can read stops nothing."""
    text = "  # plan-producer: a\n# plan-producer: b sbom-b-\n"
    assert pp.markers(text) == ([("b", "sbom-b-")], ["# plan-producer: a"])


# The two emission idioms and the marker, read off real shapes.
def test_the_env_idiom_is_read() -> None:
    """`belt rust-build`'s caller states the prefix as env."""
    env = "          PLAN_DOC_PREFIX: sbom-image-\n"
    want = {"sbom-image-"}
    assert pp.emitted(env, POLICY_UNDER_TEST) == want


def test_a_quoted_env_value_is_read() -> None:
    """YAML quoting is not a second prefix."""
    want = {"sbom-npm-"}
    env = '  PLAN_DOC_PREFIX: "sbom-npm-"\n'
    assert pp.emitted(env, POLICY_UNDER_TEST) == want


def test_a_quoted_env_value_keeps_its_own_letters() -> None:
    """Only the quotes are taken off the value, never a letter at its edge."""
    env = "  PLAN_DOC_PREFIX: 'XML-'\n"
    assert pp.emitted(env, POLICY_UNDER_TEST) == {"XML-"}


def test_the_jq_idiom_is_read() -> None:
    """The inline emitters build the document name in jq."""
    want = {"sbom-npm-"}
    jq = '  | map({class: "wasm-npm", doc: ("sbom-npm-" + .),\n'
    assert pp.emitted(jq, POLICY_UNDER_TEST) == want


def test_the_stele_idiom_is_read_from_the_policy() -> None:
    """A stele-written plan emits under its class's planned prefix."""
    call = "  stele derive inventory-plan --class rust-crate --policy p.json \\\n"
    want = {"sbom-cargo-"}
    assert pp.emitted(call, POLICY_UNDER_TEST) == want


def test_a_leg_whose_plan_stele_writes_joins_clean() -> None:
    """The join reads the prefix from the policy: the leg never states it."""
    leg = (
        "name: build-rust-crate\n"
        "# plan-producer: rust-crate sbom-cargo-\n"
        "      - run: stele derive inventory-plan --class rust-crate\n"
        "          name: sbom-plan-crate\n"
    )
    assert pp.judge(POLICY_UNDER_TEST, crate(leg)) == []


def test_a_stele_plan_for_a_class_planning_nothing_is_refused() -> None:
    """Fail-closed: a class with no planned prefix names no document."""
    leg = (
        "name: build-source\n"
        "# plan-producer: source-archive sbom-src-\n"
        "      - run: stele derive inventory-plan --class source-archive\n"
        "          name: sbom-plan-src\n"
    )
    planted = {**WHOLE, **tree(**{"build-source": leg})}
    findings = pp.judge(POLICY_UNDER_TEST, planted)
    assert any("states no document prefix" in f for f in findings)


def test_prose_about_a_prefix_is_not_an_emission() -> None:
    """A comment naming a document must not count as producing one."""
    prose = "          # `sbom-image-*` document, the second nothing\n"
    assert pp.emitted(prose, POLICY_UNDER_TEST) == set()


def test_a_download_pattern_is_not_an_upload() -> None:
    """publish.yml fetches the plans and emits none."""
    assert not pp.uploads_plan("          pattern: sbom-plan-*\n")


def test_an_upload_is_an_upload() -> None:
    """The producing half of the same string."""
    up = "          name: sbom-plan-binary-${{ matrix.target }}\n"
    assert pp.uploads_plan(up)


def test_a_marker_is_not_its_own_evidence() -> None:
    """The placement tie reads the file without its markers."""
    parked = "name: build-oci-image\n# plan-producer: rust-crate sbom-cargo-\nend\n"
    assert pp.strip_markers(parked) == "name: build-oci-image\nend"


# The exits, which are what the gate actually reads.
def test_a_policy_with_no_planned_obligations_is_nothing_to_join() -> None:
    """An adopter's policy that plans nothing is not a defect."""
    empty = {"evidence": {"classes": {"source-archive": {"bundles": ["a"]}}}}
    want = pp.Policy(frozenset({"source-archive"}), frozenset())
    assert pp.read_policy(empty) == want


class Tree:
    """A planted repository the row stands in; the command's verdict on it."""

    def __init__(
        self,
        root: Path,
        track: support.Track,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Hold the tree, its tracker and the row's capture."""
        self.root = root
        self.track = track
        self.capfd = capfd

    def plant(self, files: dict[str, str]) -> None:
        """Write files by their paths from the tree's top, and track the tree."""
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.track(self.root)

    def policy(self, doc: object) -> None:
        """Plant the policy, `doc` as JSON."""
        self.plant({POLICY: json.dumps(doc)})

    def unread(self, *names: str) -> None:
        """Take tracked files off the disk, so they do not read."""
        for name in names:
            (self.root / name).unlink()

    def judged(self) -> tuple[int, str, str]:
        """Call the command, ended as the launcher ends it.

        Returns:
            Its status, stdout and stderr.

        """
        status = launcher.ended(lambda: pp.main([]))
        out, err = self.capfd.readouterr()
        return status, out, err


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Tree:
    """Give a row an empty repository to stand in.

    Returns:
        The row's tree.

    """
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    return Tree(tmp_path, track, capfd)


def test_no_policy_tracked_is_the_task_s_skip(planted: Tree) -> None:
    """No tracked policy: the skip by name, the workflows unread."""
    planted.plant({**WHOLE, "policy.json": json.dumps(POLICY_DOC)})
    assert planted.judged() == (
        0,
        "lint:plan-producers: no committed policy, skipped\n",
        "",
    )


def test_an_unreadable_policy_is_this_checks_own_input(planted: Tree) -> None:
    """A tracked policy that will not read stops the check, loudly."""
    planted.policy(POLICY_DOC)
    planted.unread(POLICY)
    status, out, err = planted.judged()
    assert (status, out) == (1, "")
    assert err == (
        f"{TASK}: {POLICY} does not read as JSON\n"
        f"  [Errno 2] No such file or directory: '{POLICY}'\n"
    )


# Every field the check reads, wrongly shaped, and its refusal.
WRONG_SHAPES: list[tuple[object, str]] = [
    ([], "the policy is not an object"),
    ({"evidence": []}, "evidence is not an object"),
    ({"evidence": {"classes": 1}}, "evidence.classes is not an object"),
    (
        {"evidence": {"classes": {"x": []}}},
        "evidence.classes.x is not an object",
    ),
    (
        {"evidence": {"classes": {"x": {"assetPrefixes": {}}}}},
        "evidence.classes.x.assetPrefixes is not a list",
    ),
    (
        {"evidence": {"classes": {"x": {"assetPrefixes": ["p"]}}}},
        "evidence.classes.x.assetPrefixes[0] is not an object",
    ),
    (
        {"evidence": {"classes": {"x": {"assetPrefixes": [{"prefix": 1}]}}}},
        "evidence.classes.x.assetPrefixes[0].prefix is not a string",
    ),
    (
        {
            "evidence": {
                "classes": {"x": {"assetPrefixes": [{"prefix": "p", "planned": 1}]}}
            }
        },
        "evidence.classes.x.assetPrefixes[0].planned is not a boolean",
    ),
]


# A policy field of the wrong shape is refused by its path.
@pytest.mark.parametrize(("doc", "message"), WRONG_SHAPES)
def test_each_wrong_shape_names_its_field(doc: object, message: str) -> None:
    """Every field the check reads, wrongly shaped in turn."""
    with pytest.raises(decoded.UndecodableError) as cm:
        pp.read_policy(doc)
    assert str(cm.value) == message


def test_a_planned_entry_with_no_prefix_owes_nothing() -> None:
    """A prefix is a document's name: an entry stating none plans none."""
    doc = {"evidence": {"classes": {"x": {"assetPrefixes": [{"planned": True}]}}}}
    assert pp.read_policy(doc) == pp.Policy(frozenset({"x"}), frozenset())


@pytest.mark.parametrize("doc", [{}, {"evidence": {}}])
def test_a_policy_with_no_classes_declares_none(doc: object) -> None:
    """No evidence, or evidence with no classes: nothing declared."""
    assert pp.read_policy(doc) == pp.Policy(frozenset(), frozenset())


def test_the_fixture_decodes() -> None:
    """Classes are every declared class; obligations only the planned."""
    assert pp.read_policy(POLICY_DOC) == POLICY_UNDER_TEST


def test_main_refuses_a_wrongly_shaped_policy(planted: Tree) -> None:
    """The refusal reaches the exit, by file and field."""
    planted.policy({"evidence": {"classes": []}})
    assert planted.judged() == (
        1,
        "",
        f"{TASK}: {POLICY}: evidence.classes is not an object\n",
    )


def test_a_wrongly_shaped_policy_raises_the_refusal_by_file(planted: Tree) -> None:
    """The field's words, the policy as the subject, status 1."""
    planted.policy({"evidence": {"classes": []}})
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        pp.main([])
    assert raised.value.message == "the join's inputs"
    [refused] = raised.value.exceptions
    assert isinstance(refused, findings.RefusedError)
    assert (str(refused), refused.subject, refused.status) == (
        "evidence.classes is not an object",
        POLICY,
        1,
    )


def test_main_refuses_a_duplicate_key_as_json(planted: Tree) -> None:
    """The strict loader's refusal keeps the check's own words."""
    planted.plant({POLICY: '{"evidence": {}, "evidence": {}}'})
    assert planted.judged() == (
        1,
        "",
        f'{TASK}: {POLICY} does not read as JSON\n  duplicate key "evidence"\n',
    )


def test_every_unreadable_input_is_said(planted: Tree) -> None:
    """A bad policy does not hide the workflows that do not read either."""
    first = ".github/workflows/build-first.yml"
    second = ".github/workflows/build-second.yml"
    planted.plant({first: "", second: ""})
    planted.policy({"evidence": {"classes": []}})
    planted.unread(first, second)
    assert planted.judged() == (
        1,
        "",
        (
            f"{TASK}: {POLICY}: evidence.classes is not an object\n"
            f"{TASK}: {first} does not read\n"
            f"  [Errno 2] No such file or directory: '{first}'\n"
            f"{TASK}: {second} does not read\n"
            f"  [Errno 2] No such file or directory: '{second}'\n"
        ),
    )


def test_main_joins_the_planted_tree_clean(planted: Tree) -> None:
    """Every obligation produced: 0, and the join counted on stdout."""
    planted.policy(POLICY_DOC)
    planted.plant(WHOLE)
    assert planted.judged() == (
        0,
        (
            "plan-producers: 2 planned obligation(s) joined to their producers"
            " across 2 workflow(s)\n"
        ),
        "",
    )


def test_only_the_legs_and_publish_yml_are_read(planted: Tree) -> None:
    """A tracked workflow that is neither a build leg nor publish.yml is not joined."""
    planted.policy(POLICY_DOC)
    planted.plant({
        **WHOLE,
        ".github/workflows/publish.yml": "name: publish\n",
        ".github/workflows/release.yml": "# plan-producer: rust-crate sbom-x-\n",
    })
    assert planted.judged() == (
        0,
        (
            "plan-producers: 2 planned obligation(s) joined to their producers"
            " across 3 workflow(s)\n"
        ),
        "",
    )


def test_main_with_a_readable_policy_is_red_on_an_unreadable_workflow(
    planted: Tree,
) -> None:
    """The policy reads; a workflow that does not is red, and no join runs."""
    missing = ".github/workflows/build-missing.yml"
    planted.policy(POLICY_DOC)
    planted.plant({**WHOLE, missing: ""})
    planted.unread(missing)
    assert planted.judged() == (
        1,
        "",
        (
            f"{TASK}: {missing} does not read\n"
            f"  [Errno 2] No such file or directory: '{missing}'\n"
        ),
    )


def test_an_unreadable_workflow_raises_its_refusal(planted: Tree) -> None:
    """The policy reads: the group holds the workflow's refusal alone."""
    missing = ".github/workflows/build-missing.yml"
    planted.policy(POLICY_DOC)
    planted.plant({missing: ""})
    planted.unread(missing)
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        pp.main([])
    assert raised.value.message == "the join's inputs"
    [refused] = raised.value.exceptions
    assert str(refused) == f"{missing} does not read"


def test_main_says_every_broken_join_once(planted: Tree) -> None:
    """A class with no producer: 1, one finding, each break in its detail."""
    planted.policy(POLICY_DOC)
    planted.plant(tree(**{"build-pgrx-extension": PGRX_LEG}))
    assert planted.judged() == (
        1,
        "",
        (
            f"{TASK}: the planned obligations and their producers disagree\n"
            "  class 'rust-crate' declares the planned obligation 'sbom-cargo-' and"
            " no workflow declares itself its producer — a release declaring the"
            " class refuses pre-publish in `stele assert plans`\n"
            "  a planned obligation is a document some build leg must emit an"
            " inventory plan for;\n"
            "  declare the producer with `# plan-producer: <class> <prefix>` beside"
            " the class name.\n"
        ),
    )


def test_main_with_nothing_planned_has_nothing_to_join(planted: Tree) -> None:
    """A policy that plans nothing: 0, said, whatever the workflows hold."""
    planted.policy({"evidence": {"classes": {"source-archive": {"bundles": ["a"]}}}})
    planted.plant(WHOLE)
    assert planted.judged() == (
        0,
        "plan-producers: the policy declares no planned obligations, nothing to join\n",
        "",
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command reads its own files: a path named is argparse's error."""
    with pytest.raises(SystemExit) as done:
        pp.main(["--policy", POLICY])
    assert done.value.code == 2
    assert capfd.readouterr().err.splitlines()[-1] == (
        f"belt plan-producers: error: unrecognized arguments: --policy {POLICY}"
    )


def test_help_names_the_command_and_its_inputs(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help`: the usage, the description, and no argument but help."""
    monkeypatch.setenv("COLUMNS", "80")
    with pytest.raises(SystemExit) as done:
        pp.main(["--help"])
    assert done.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith(
        "usage: belt plan-producers [-h]\n"
        "\n"
        "Join the policy's planned SBOM obligations to the legs that produce"
        " them. Org\n"
    )
    assert out.endswith("options:\n  -h, --help  show this help message and exit\n")
