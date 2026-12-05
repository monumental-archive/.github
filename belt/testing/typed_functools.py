"""`cache`, typed: what a test file decorates with instead of functools's (#2459).

typeshed types `functools.cache` as taking `Callable[..., _T]`, so
under the belt's mypy (`disallow_any_expr`, mise/mypy.ini) the
decorator itself is an `Any` expression and reds every function it
caches, whatever the function says. tests/release/test_job_installs.py
records the same refusal. As `fixture` is (belt/testing/typed_pytest.py)
and `given` is (belt/testing/typed_hypothesis.py), `cache` is given an
exact type here instead: a ParamSpec in, the same signature out, so a
cached function is checked, and called, as written.

It caches as `functools.cache` does, on every argument, so a reader
that takes the tree it reads first keys each answer by that tree.

    from belt.testing.typed_functools import cache

    @cache
    def source(tree: Tree, name: str) -> str: ...
"""

import functools
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable


def cache[**P, R](function: Callable[P, R], /) -> Callable[P, R]:
    """Apply `functools.cache`; the signature above is its type.

    Returns:
        functools's cached wrapper, typed as the function it wraps.

    """
    # THE ONE CAST: typeshed types the wrapper's call as taking any
    # hashable arguments; the wrapper calls `function` with exactly the
    # arguments it is given, so its signature is `function`'s.
    return cast(  # pragma: no mutate -- a cast returns its value, whatever the type
        "Callable[P, R]",  # pragma: no mutate -- a cast's type is never read at run time
        functools.cache(function),
    )
