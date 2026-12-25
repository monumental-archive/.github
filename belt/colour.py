r"""The colour codes in a tool's output, and the one pattern that finds them.

A tool told to colour its output (`CARGO_TERM_COLOR=always`, a runner
that forces it) puts ANSI escapes between and inside the words. A reader
of that output takes them out first, `COLOUR.sub("", text)`:

- belt/rust_lint.py, before it reads rustc's reports out of clippy's;
- belt/standing_issue.py, before it quotes a line of a job's log.

`COLOUR` matches a whole control sequence: `ESC [`, its parameters and
intermediates, and the byte that ends it. That is every colour, and the
cursor and erase codes a progress line adds.

Imported, never run; stdlib only.
"""

import re

COLOUR = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
