"""Table tests for belt/version_order.py, the order of `sort -V` (#2191)."""

from belt import version_order


def test_versions_order_by_number_not_text() -> None:
    """`key` orders as `sort -V` does: v1.9.0 before v1.10.0."""
    ordered = sorted(["v1.10.0", "v1.9.0"], key=version_order.key)
    assert ordered == ["v1.9.0", "v1.10.0"]


def test_versions_that_differ_in_text_alone_are_ordered_by_it() -> None:
    """Two pre-releases of one number do not tie: beta before rc."""
    ordered = sorted(["v1.0.0-rc.1", "v1.0.0-beta.1"], key=version_order.key)
    assert ordered == ["v1.0.0-beta.1", "v1.0.0-rc.1"]


def test_a_number_of_any_length_is_ordered() -> None:
    """A digit run longer than `int` reads is a number still, not a ValueError."""
    long = "9" * 5000
    ordered = sorted([f"v1{long}", f"v{long}", "v2"], key=version_order.key)
    assert ordered == ["v2", f"v{long}", f"v1{long}"]


def test_leading_zeros_do_not_count() -> None:
    """`v1.010` is `v1.10`, after `v1.9`; a zero is a number too."""
    assert version_order.key("v1.010") == version_order.key("v1.10")
    ordered = sorted(["v1.010", "v1.9", "v1.0"], key=version_order.key)
    assert ordered == ["v1.0", "v1.9", "v1.010"]


def test_a_digit_that_is_not_ascii_is_text() -> None:
    """`sort -V` reads 0 to 9 alone as a number."""
    assert version_order.key("v\u0663") == ["v\u0663"]
