"""The ceiling on shell, wherever it lives (#1352, #1544).

One number and one counter for the two places shell lives:
`belt workflow-shell` holds a `run:` block to it, and `belt task-shell`
a mise task's file.
"""

from belt import decoded

# Shell holds at most this many lines that are neither blank nor a
# comment. Heredoc bodies count: a config file written inline is a file
# that should be tracked.
CEILING = 15


def counted(line: str) -> bool:
    """Say whether a line counts toward the ceiling.

    Returns:
        True for a line that is neither blank nor a comment.

    """
    text = line.strip()
    return bool(text) and not text.startswith("#")


def weight(source: str) -> int:
    """Count a block's lines that are neither blank nor a comment.

    Returns:
        The number the ceiling is held against.

    """
    return sum(1 for x in decoded.lines(source) if counted(x))
