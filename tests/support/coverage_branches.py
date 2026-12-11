"""coverage_branches's helpers, shared by both suites (#2706).

tests/unit/test_coverage_branches.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

TASK = "audit:coverage-branches"
SKIP = "audit:coverage-branches: no rust-branches line in .coverage-floor, skipped\n"
# The rust leg's floor, measured 82.0 minus the band; the branch line
# beside it, measured 72.0 minus the band. Both hold to the derived-state
# law, each a floor of its own (#2143).
MAIN = """\
# band: 2
# derived: v1.0.0
# legs: rust
# rust measured: 82.0
rust 80.0
"""
BRANCH = """\
# rust-branches measured: 72.0
rust-branches 70.0
"""
