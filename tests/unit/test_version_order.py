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
