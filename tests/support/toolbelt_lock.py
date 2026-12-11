"""toolbelt_lock's helpers, shared by both suites (#2706).

tests/unit/test_toolbelt_lock.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

TASK = "lint:toolbelt-lock"
CONFIG = """\
[tools]
node = "26.5.1"
"aqua:rust-lang/rust" = [
  { version = "1.97.1", components = "clippy" },
  "nightly-2026-11-01",
]
"""
LOCK = """\
[[tools.node]]
version = "26.5.1"
backend = "core:node"

[[tools."aqua:rust-lang/rust"]]
version = "1.97.1"

[[tools."aqua:rust-lang/rust"]]
version = "nightly-2026-11-01"
"""
