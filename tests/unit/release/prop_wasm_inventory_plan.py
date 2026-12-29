"""wasm_inventory_plan.py's plan, on any answer of cargo's (#3652).

The properties of `test_wasm_inventory_plan.py`'s fixed rows, over
generated listings:

- V: a plan is written exactly when one package's manifest is the crate
  directory's, and names that package; any other count is refused, and no
  plan is left.
- R: metadata of any other shape is counted or refused by the field.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import cargo_workspace, decoded
from belt.release import wasm_inventory_plan
from tests.support.ended import Ended, ended
from tests.support.prop_cargo_metadata import NAME, WORKSPACES, Workspace
from tests.support.prop_damaged import broken
from tests.support.prop_json import JSON

CRATE_DIR = st.lists(st.sampled_from(["crates", "wasm", ".", "é x"]), min_size=1).map(
    "/".join
)
PREFIX = st.from_regex(r"[a-z-]{1,8}", fullmatch=True)


def planned(
    described: dict[str, object], crate_dir: str, prefix: str
) -> tuple[Ended, object]:
    """Run the step, a manifest path `CRATE` standing for the crate's own.

    Returns:
        How it ended, and the plan it wrote.

    """
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.chdir(scratch)
        manifest = f"{crate_dir}/Cargo.toml"
        own = str(Path(manifest).resolve())
        text = json.dumps(described).replace('"CRATE"', json.dumps(own))

        def workspace(where: tuple[str, str]) -> object:
            assert where == ("--manifest-path", str(Path(manifest)))
            return decoded.load_json(text.encode())

        patched.setattr(cargo_workspace, "workspace", workspace)
        patched.setenv("UNTRUSTED_CRATE_DIR", crate_dir)
        patched.setenv("PLAN_DOC_PREFIX", prefix)
        did = ended("plan", lambda: wasm_inventory_plan.main([]))
        plan = Path("plan/plan.json")
        return did, decoded.json_file(plan) if plan.exists() else None


@given(st.lists(st.tuples(NAME, st.booleans()), max_size=4), CRATE_DIR, PREFIX)
def test_the_plan_names_the_crate_directory_s_one_package(
    listed: list[tuple[str, bool]], crate_dir: str, prefix: str
) -> None:
    """V, against the packages listed at its manifest."""
    packages: list[object] = [
        {"name": name, "manifest_path": "CRATE" if own else "/other/Cargo.toml"}
        for name, own in listed
    ]
    did, plan = planned({"packages": packages}, crate_dir, prefix)
    names = [name for name, own in listed if own]
    if len(names) == 1:
        doc = f"{prefix}{names[0]}"
        params = {"cargoPackage": names[0]}
        assert plan == [{"class": "wasm-npm", "doc": doc, "params": params}]
        said = f"::notice::plans inventory {doc} for package {names[0]}\n"
        assert did == (0, said, "")
    else:
        assert did == (1, "", f"plan: crate-dir resolves to {len(names)} packages\n")
        assert plan is None


PACKAGE = st.fixed_dictionaries(
    {}, optional={"name": NAME | JSON, "manifest_path": st.just("CRATE") | JSON}
)


@given(
    WORKSPACES.map(Workspace.document).flatmap(broken).filter(decoded.is_object)
    | st.fixed_dictionaries({"packages": st.lists(PACKAGE | JSON, max_size=2)})
)
def test_any_metadata_is_counted_or_refused(drawn: dict[str, object]) -> None:
    """R: one refusal and no plan, or the plan."""
    did, plan = planned(drawn, "crate", "sbom-npm-")
    assert (did.status == 0) == (plan is not None)
    assert did.err.count("\n") == did.status
