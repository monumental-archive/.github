"""inventory_plan.py, one pgrx cell's inventory plan, on any manifest.

The properties of `test_inventory_plan.py`'s fixed rows (#1556),
over generated crate manifests, majors and document prefixes:

- V: the plan keeps the crate's own package name — the identity the
  purl is minted from — whatever the class's document prefix: the
  `cargoPackage` and the artifact name are the same under every
  prefix, and only the document name carries the prefix, once, in
  front.
- R: on any TOML manifest, whatever its `[package]` holds, the step
  writes a plan or refuses by name (exit 1, one `::error::` line); it
  never dies with anything else.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded
from belt.release.pgrx import inventory_plan as inventory
from tests.support import prop_toml
from tests.support.ended import ended

CRATE = st.from_regex(r"[A-Za-z][A-Za-z0-9_-]{0,15}", fullmatch=True)
MAJOR = st.integers(10, 99).map(str)
PREFIX = st.text(max_size=12)
# A `[package]` with any of the two keys the reader takes.
PACKAGE: st.SearchStrategy[object] = st.dictionaries(
    st.sampled_from(["name", "version"]), prop_toml.VALUE, max_size=2
)


# V: the prefix names the document, never the package.
@given(CRATE, MAJOR, PREFIX.filter(bool), PREFIX.filter(bool))
@example("edtf-pg", "16", "pgrx-extension:", "x-")
def test_prefix_moves_only_the_document(
    crate: str, major: str, one: str, other: str
) -> None:
    """Package and artifact equal under both; doc is prefix + artifact."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "Cargo.toml").write_text(
            f"[package]\nname = {prop_toml.inline(crate)}\n"
        )
        entries = [inventory.cell(Path(tmp), major, p).entry() for p in (one, other)]
    for prefix, entry in zip((one, other), entries, strict=True):
        params = decoded.as_object(entry["params"], "params")
        assert params["cargoPackage"] == crate
        assert entry["artifact"] == f"{crate}-pg{major}"
        assert entry["doc"] == f"{prefix}{crate}-pg{major}"
    undocumented = [{k: v for k, v in entry.items() if k != "doc"} for entry in entries]
    assert undocumented[0] == undocumented[1]


# R: any TOML manifest is planned or refused by name.
@given(
    st.one_of(PACKAGE, prop_toml.VALUE),
    MAJOR,
)
@example(1, "16")
@example("edtf", "16")
def test_plans_or_refuses(package: object, major: str) -> None:
    """Exit 0 with a plan, or 1 with one error line and no plan."""
    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
    ):
        (Path(tmp) / "crate").mkdir()
        manifest = f"package = {prop_toml.inline(package)}\n"
        (Path(tmp) / "crate" / "Cargo.toml").write_text(manifest)
        patched.setenv("PLAN_DOC_PREFIX", "p:")
        patched.chdir(tmp)
        said = ended("inventory_plan.py", lambda: inventory.main(["crate", major]))
        written = Path(tmp) / "plan" / "plan.json"
        plan = decoded.load_json(written.read_bytes()) if written.is_file() else None
    if said.status == 0:
        assert isinstance(plan, list)
    else:
        assert (said.status, said.out, plan) == (1, "", None)
        assert said.err.startswith("::error::inventory_plan.py: "), said
        assert said.err.count("::error::") == 1, said
