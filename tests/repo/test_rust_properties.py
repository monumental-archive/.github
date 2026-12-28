"""The belt's proptest seed, read from the canon's own files (#1930, #2706).

The two `[env]` lines in mise/include/base.toml, exactly as #1930 measured
them, and the gate workflow setting no seed of its own. The command's
rows are tests/unit/test_rust_properties.py's.
"""

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

CANON = repo_support.CANON


# The gate's seed is the belt's, and nothing in the gate moves it.
def test_the_belt_env_sets_the_seed_and_no_timeout() -> None:
    """base.toml's two `[env]` lines, exactly as #1930 writes them."""
    config = decoded.load_toml((CANON / "mise" / "include" / "base.toml").read_bytes())
    env = decoded.as_object(config["env"], "env")
    assert (
        env.get("PROPTEST_RNG_SEED")
        == "{{ get_env(name='ORG_PROPERTY_SEED', default='1') }}"
    )
    assert env.get("PROPTEST_TIMEOUT") == "0"
    assert "PROPTEST_CASES" not in env


def test_the_gate_workflow_sets_no_property_seed() -> None:
    """ci.yml never sets ORG_PROPERTY_SEED, so the gate's seed is 1."""
    path = CANON / ".github" / "workflows" / "ci.yml"
    runs = "\n".join(r.text for r in workflow_yaml.runs(path))
    assert "ORG_PROPERTY_SEED" not in runs
    assert "ORG_PROPERTY_SEED" not in path.read_text()
