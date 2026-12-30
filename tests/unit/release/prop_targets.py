"""belt/release/targets.py's readers, on lists and tables nobody wrote down.

The properties of `test_targets.py`'s fixed rows (#3853):

- V: a list of targets reads as the same targets in every form YAML writes
  a string in (#3431).
- R: `fields` reads any string as the build does, or refuses it by name.
- R: a binary class's targets are read for any value TOML can write, each
  to its platform, or refused by name.
- R: any table of a workflow that ships gives known targets, each once, or
  is refused by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import canon_files, findings, publish_stub
from belt.release import targets
from tests.support import prop_toml, trees
from tests.support.outcome import outcome

VALUE = st.from_regex(r"[a-z0-9][a-z0-9_.,-]{0,20}", fullmatch=True)
PUBLISH = "monumental-archive/.github/.github/workflows/publish.yml@0123abcd # v1.0.0"


# One list, in every form YAML writes a string in.
FORMS = (
    "{0}",
    "'{0}'",
    '"{0}" # why',
    "\n        {0}",
    ">-\n        {0}",
    ">\n        {0}",
    "|\n        {0}",
    "|-\n        {0}",
)


@given(st.lists(VALUE, min_size=1, max_size=5), st.sampled_from(FORMS))
def test_a_list_reads_the_same_in_every_form(names: list[str], form: str) -> None:
    """The fields the build reads, whatever the style."""
    listed = ",".join(f"t-{name}" for name in names)
    text = (
        f"jobs:\n  publish:\n    uses: {PUBLISH}\n    with:\n"
        f"      binary-targets: {form.format(listed)}\n"
    )
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "release.yml"
        path.write_text(text)
        ((value,),) = [call.values() for call in publish_stub.publish_calls(path)]
    assert targets.fields(value, "w") == targets.split(listed)


@given(st.text(max_size=60))
def test_any_string_is_read_as_the_build_reads_it_or_refused(value: str) -> None:
    """A refusal, ending 2, where nothing is named or an expression is."""
    if targets.split(value) and "${{" not in value:
        assert targets.fields(value, "w") == targets.split(value)
        return
    with pytest.raises(findings.RefusedError) as refused:
        targets.fields(value, "w")
    assert refused.value.status == 2


def lists(cls: str) -> st.SearchStrategy[str]:
    """Draw a list of targets, those a class has and one it has not.

    Returns:
        The strategy.

    """
    known = [*targets.TARGETS[cls][0], "plan9-mips"]
    return st.lists(st.sampled_from(known), max_size=4).map(",".join)


@given(st.sampled_from(sorted(targets.TARGETS)), st.data())
def test_a_binary_class_builds_for_what_it_lists_or_is_refused(
    cls: str, data: st.DataObject
) -> None:
    """R, each target on the platform the class's table names."""
    value = data.draw(lists(cls) | prop_toml.VALUE)
    known, _ = targets.TARGETS[cls]
    listed = targets.split(value) if isinstance(value, str) else []
    found = outcome(lambda: targets.binary(cls, value, "w"))
    if listed and {*listed} <= {*known}:
        assert found == {target: known[target] for target in listed}
    else:
        assert str(found).startswith(f"{targets.UNREADABLE} — w")


LANGUAGES: st.SearchStrategy[targets.Language] = st.sampled_from(["rust", "go"])
TABLE = st.fixed_dictionaries(
    {
        "classes": st.lists(
            st.sampled_from([*targets.LANGUAGE, "rust-crate"]), unique=True
        ).map(",".join)
    },
    optional={
        "binary-targets": lists("rust-binary") | prop_toml.VALUE,
        "go-targets": lists("go-binary"),
        "binary-crate": st.sampled_from(["", "crates/tool"]),
    },
)
KNOWN = {
    "rust": {
        *targets.TARGETS["rust-binary"][0],
        *(arch.target for arch in targets.PGRX_ARCHES.values()),
        targets.WASM_TARGET,
    },
    "go": {*targets.TARGETS["go-binary"][0]},
}


@given(TABLE, LANGUAGES)
@example({"classes": "rust-binary,oci-image", "binary-crate": "crates/tool"}, "rust")
def test_a_table_gives_known_targets_or_is_refused(
    table: dict[str, object], language: targets.Language
) -> None:
    """R, for each language apart."""
    text = prop_toml.written({
        "default-branch": "main",
        "workflows": {"publish.yml": table},
    })
    with trees.standing({canon_files.VALUES: text}):
        found = outcome(lambda: targets.declared(language))
    if isinstance(found, findings.RefusedError):
        assert str(found)
    else:
        assert len(found) == len(set(found))
        assert set(found) <= KNOWN[language]
