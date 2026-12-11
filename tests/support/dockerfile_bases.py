"""dockerfile_bases's helpers, shared by both suites (#2706).

tests/unit/test_dockerfile_bases.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

TASK = "lint:from-digests"
PINNED = "rust:1.97-slim@sha256:" + "a" * 64
HINT = "  pin as image:tag@sha256:… — Renovate rolls tag and digest together"
