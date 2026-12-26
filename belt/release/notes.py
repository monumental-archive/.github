"""The org's release-notes convention, stated once (docs/release.md).

`belt prepare-release` hands it to `stele derive release-plan` to write
the Release PR's changelog section, and `belt tag-release` hands it to
the same derivation to render the draft release's notes, so the two
cannot group a commit differently. A type prints only if it can cause a
release, and `docs`: those commits change the written standard, which is
what the canon's users read (#3213). The bump rules (0.x breaking bumps
minor, chore/ci/docs/style/test release nothing) are the engine's own
defaults, and its docs and tests are their spec (stele#31). A dependency
refresh that releases is a `fix` whose scope is one of the canon's
(belt/commit_scopes.py), and its scoped key lists it as Dependencies and
not as a bug fixed. Every type mapped here is one mise/committed.toml
allows (tests/unit/test_committed.py).
"""

from belt import commit_scopes

GROUPS = ",".join((
    "feat=Added",
    "fix=Fixed",
    "perf=Performance",
    "refactor=Changed",
    "docs=Documentation",
    "build=Build",
    *(f"fix({scope})=Dependencies" for scope in commit_scopes.CANON),
    "revert=Reverted",
))
ORDER = (
    "Breaking,Added,Changed,Fixed,Performance,Documentation,Build,Dependencies,Reverted"
)
