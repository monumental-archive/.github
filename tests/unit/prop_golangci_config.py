"""golangci_config.py, on a module's file nobody wrote down (#3864).

The properties of `test_golangci_config.py`'s fixed rows. What comes from
outside is the module's file, as yq decodes it, and the path its go.mod states.

- Any three parts in their form compose to the policy, filled, with each part
  in its place as written, and forbidigo on exactly where there is a pattern.
- A file with any other key is refused, each such key named once.
- Any other document is refused, or composes to the policy with bans beside it:
  no file turns a linter of the policy's off, writes over a rule of its, or
  excludes a finding of another linter than forbidigo.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import copy
import json

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, go_modules, golangci_config, tracked, workflow_yaml
from tests.support.outcome import words
from tests.support.prop_json import JSON

type Table = dict[str, object]
BANS = ["forbidigo"]
OBJECT = st.dictionaries(st.text(max_size=5), JSON, max_size=3)
# A name golangci-lint reads as it is written, and the policy has not.
NAME = st.text(max_size=6).filter(
    lambda name: name == name.lower() and "." not in name and name != "stdlib"
)
ENTRY = st.builds(
    lambda more, path: more | {"path": path, "linters": BANS},
    OBJECT,
    st.text(min_size=1, max_size=5),
)
FORBID = st.lists(JSON, max_size=3)
RULES = st.dictionaries(NAME, OBJECT, max_size=3)
ENTRIES = st.lists(ENTRY, max_size=3)
MODULE = st.text(min_size=1, max_size=8)


def file(forbid: object, rules: object, entries: object) -> Table:
    """Write a module's file that holds these three parts.

    Returns:
        The document.

    """
    return {
        "linters": {
            "settings": {"forbidigo": {"forbid": forbid}, "depguard": {"rules": rules}},
            "exclusions": {"rules": entries},
        }
    }


# Each part in its form or any value, or any document at all.
DOCUMENT: st.SearchStrategy[Table] = (
    st.builds(
        file,
        FORBID | JSON,
        RULES | st.dictionaries(st.sampled_from(["stdlib", "Stdlib", "a.b"]), JSON),
        st.lists(ENTRY | OBJECT | st.just({"path": "a", "linters": ["gosec"]})) | JSON,
    )
    | OBJECT
)


@pytest.fixture(scope="module")
def policy() -> Table:
    """Read the delivered policy, once.

    Returns:
        Its document, unfilled.

    """
    return workflow_yaml.document(golangci_config.POLICY)


def composed(policy: Table, own: Table, module: str) -> Table:
    """Compose the config of a module of this path whose file holds `own`.

    Returns:
        The document.

    """
    with pytest.MonkeyPatch.context() as at:
        at.setattr(tracked, "has", ".golangci.yml".__eq__)
        at.setattr(go_modules, "module_path", lambda _directory: module)
        files = {golangci_config.POLICY: policy, ".golangci.yml": own}
        at.setattr(workflow_yaml, "document", lambda path: copy.deepcopy(files[path]))
        document = decoded.load_json(golangci_config.module("."))
    return decoded.as_object(document, "the config")


def taken(whole: Table) -> tuple[Table, list[object]]:
    """Take a module's parts out of a composed document.

    Returns:
        What is left, forbidigo off again, and the three parts.

    """
    under = golangci_config.under
    linters = under(whole, ("linters",))
    settings = under(linters, ("settings",))
    forbid: object = []
    disabled = decoded.as_array(linters["disable"], "disable")
    assert ("forbidigo" in disabled) is ("forbidigo" not in settings)
    if "forbidigo" in settings:
        on = decoded.as_object(settings.pop("forbidigo"), "forbidigo")
        forbid = on.pop("forbid")
        assert on == {"analyze-types": True}
        assert forbid
        disabled.append("forbidigo")
    linters["disable"] = sorted(map(str, disabled))
    rules = under(settings, ("depguard", "rules"))
    own = {name: rules.pop(name) for name in list(rules) if name != "stdlib"}
    entries = decoded.as_array(under(linters, ("exclusions",))["rules"], "rules")
    added = entries[3:]
    del entries[3:]
    return whole, [forbid, own, added]


def filled(policy: Table, module: str) -> Table:
    """Fill the policy for a module with no file, as `taken` leaves one.

    Returns:
        The document.

    """
    whole = copy.deepcopy(policy)
    under = golangci_config.under
    linters = under(whole, ("linters",))
    linters["disable"] = sorted(
        map(str, decoded.as_array(linters["disable"], "disable"))
    )
    under(linters, ("settings", "wrapcheck"))["ignore-package-globs"] = [f"{module}/*"]
    settings = under(whole, ("formatters", "settings"))
    under(settings, ("gofumpt",))["module-path"] = module
    sections = ["standard", "default", f"prefix({module})"]
    under(settings, ("gci",))["sections"] = sections
    run = {"relative-path-mode": "gomod", "allow-parallel-runners": True}
    return whole | {"run": run}


@given(FORBID, RULES, ENTRIES, MODULE)
def test_any_bans_of_its_own_compose(
    policy: Table, forbid: object, rules: object, entries: object, module: str
) -> None:
    """Each as written, and the policy whole."""
    whole, own = taken(composed(policy, file(forbid, rules, entries), module))
    assert json.dumps(own) == json.dumps([forbid, rules, entries])
    assert whole == filled(policy, module)


@given(
    FORBID,
    st.lists(
        st.tuples(
            st.sampled_from([
                (),
                ("linters",),
                ("linters", "settings"),
                ("linters", "settings", "forbidigo"),
                ("linters", "exclusions"),
            ]),
            st.from_regex(r"x[a-z.]{0,4}", fullmatch=True),
        ),
        min_size=1,
        max_size=4,
        unique=True,
    ),
    JSON,
)
def test_any_other_key_is_named(
    policy: Table,
    forbid: object,
    keys: list[tuple[tuple[str, ...], str]],
    value: object,
) -> None:
    """Once each, whatever it holds and whatever part stands beside it."""
    own = file(forbid, {}, [])
    for above, key in keys:
        golangci_config.under(own, above)[key] = value
    said = words(lambda: composed(policy, own, "m"))
    assert sorted(said) == sorted(
        f"{'.'.join((*above, key))} is the org's policy — a module's .golangci.yml"
        " holds its own bans"
        for above, key in keys
    )


@given(DOCUMENT, MODULE)
@example({}, "m")
@example(file([], {}, [{"path": "a", "linters": ["gosec"]}]), "m")
def test_any_document_composes_or_is_refused(
    policy: Table, own: Table, module: str
) -> None:
    """No file weakens the policy, and none ends in a traceback."""
    documents: list[Table] = []
    refused = words(lambda: documents.append(composed(policy, own, module)))
    assert bool(refused) != bool(documents)
    for document in documents:
        whole, (_, rules, entries) = taken(document)
        assert whole == filled(policy, module)
        for name in decoded.as_object(rules, "rules"):
            assert name.lower().partition(".")[0] != "stdlib"
        for entry in decoded.as_array(entries, "rules"):
            assert decoded.as_object(entry, "an entry")["linters"] == BANS
