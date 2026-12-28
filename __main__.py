"""The belt's one launcher (#2177, #2743): the tree is the application.

Every belt Python command is run one way, from the pinned tree:

    python -I <tree> <command> [<argument>…]

which a repository's task or a workflow's step spells `mise run belt --
<command> [<argument>…]` (mise/tasks/belt, #3459). Python runs a
directory by its top-level `__main__.py` and puts that directory first
on the path, so `belt` resolves from the tree the gate
stub pins, with no path code. `-I` keeps out PYTHONPATH, the user's
site directory and the caller's working directory, so nothing in a
consumer's environment can shadow the package or a standard-library
module. The dispatch is belt/launcher.py's.
"""

import sys

from belt.launcher import launch

sys.exit(launch(sys.argv[1:]))
