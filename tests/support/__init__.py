"""The helpers both suites share (#2706), one module per subject.

`shared` is what every row may ask for and needs no canon tree for:
the environment a started process is given, the tools it runs, the
stand-ins it plants, and their protocols. A row imports it as
`support`:

    from tests.support import shared as support

Each other module holds one subject's helpers that its unit and
repository rows both use (its planted trees, sources and constants),
`tests/support/<subject>.py`. A helper two suites need lives here, and
no repository row imports a unit test file. What reads the canon as a
tree is tests/repo/support.py's alone.
"""
