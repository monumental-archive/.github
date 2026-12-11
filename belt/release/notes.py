"""The org's release-notes convention, stated once (docs/release.md).

`belt prepare-release` hands it to `stele derive release-plan` to write
the Release PR's changelog section, and `belt tag-release` hands it to
the same derivation to render the draft release's notes, so the two
cannot group a commit differently. The bump rules (0.x breaking bumps
minor, chore/ci/docs/style/test release nothing) are the engine's own
defaults, and its docs and tests are their spec (stele#31). Bare chore
is unmapped: release commits and self-pin bumps stay out of the notes,
at the recorded cost of cliff's Miscellaneous heading. Every type mapped
here is one mise/committed.toml allows (tests/unit/test_committed.py).
"""

GROUPS = (
    "feat=Added,fix=Fixed,perf=Performance,refactor=Changed"
    ",docs=Documentation,test=Testing,build=Build,ci=CI"
    ",chore(deps)=Dependencies,revert=Reverted"
)
ORDER = (
    "Breaking,Added,Changed,Fixed,Performance,Documentation"
    ",Testing,Build,CI,Dependencies,Reverted"
)
