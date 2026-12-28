"""notices_rust.py's walk of cargo's graph, on any graph.

The property of `test_notices_rust.py`'s rows (#3446), over generated
graphs, cycles through a test's or a build script's dependency included.

- W: the crates of an artifact are the least set that holds the packages
  shipped and every normal dependency of what it holds: nothing in it is
  reached another way, and nothing that is reached is left out. Each is
  the workspace's own or another's, as cargo says, once.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import given
from hypothesis import strategies as st

from belt.release import notices_rust

KIND = st.sampled_from([None, "build", "dev"])


@given(st.data())
def test_the_crates_carried_are_the_ones_reached(draws: st.DataObject) -> None:
    """W, against the set grown until it stops."""
    names = [f"crate{i}" for i in range(draws.draw(st.integers(1, 7)))]
    kinds = st.lists(KIND, min_size=1, max_size=3)
    edges = draws.draw(
        st.fixed_dictionaries({
            name: st.dictionaries(st.sampled_from(names), kinds) for name in names
        })
    )
    members = draws.draw(st.lists(st.sampled_from(names), min_size=1, unique=True))
    shipped = draws.draw(st.lists(st.sampled_from(members), unique=True))
    document: dict[str, object] = {
        "packages": [
            {"id": f"{n}-id", "name": n, "version": "1", "manifest_path": n}
            for n in names
        ],
        "workspace_members": [f"{n}-id" for n in members],
        "resolve": {
            "nodes": [
                {
                    "id": f"{n}-id",
                    "deps": [
                        {"pkg": f"{on}-id", "dep_kinds": [{"kind": k} for k in ks]}
                        for on, ks in edges[n].items()
                    ],
                }
                for n in names
            ]
        },
    }
    want = set(shipped)
    for _ in names:
        want |= {on for n in want for on, ks in edges[n].items() if None in ks}
    compiled = notices_rust.compiled_in(document, shipped)
    assert [c.name for c in compiled.ours] == [
        n for n in names if n in want and n in members
    ]
    assert [c.name for c in compiled.others] == [
        n for n in names if n in want and n not in members
    ]
