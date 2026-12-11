"""tsconfig's helpers, shared by both suites (#2706).

tests/unit/test_tsconfig.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

from belt import decoded

# What every accepted row's document states.
STRICT = True


def options(shown: bytes) -> dict[str, object]:
    """Read a resolved document's compiler options.

    Returns:
        The `compilerOptions` table tsc printed.

    """
    document = decoded.as_object(decoded.load_json(shown), "resolved")
    return decoded.as_object(document["compilerOptions"], "compilerOptions")
