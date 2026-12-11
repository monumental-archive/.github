"""The coverage tasks' in-process helpers, shared by their rows (#1331, #2706).

The coverage legs' rows plant a tree, its stub tools and the run its
suite left, then call the belt in this process: `measure_in` for
`belt coverage-measure`, `check_in` for coverage:check's one command,
`belt coverage-check`.
These are the helpers those rows share, unit and repository rows alike;
the rows that run the coverage tasks' files are
tests/repo/test_coverage_tasks.py's, and the measurement's own branches
are tests/unit/test_coverage_measure.py's.
"""
