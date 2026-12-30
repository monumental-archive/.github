"""What a fixer gives its tool where the run may use no network (#3753).

mise's own switch for that is `MISE_OFFLINE`, and a task meets it as mise
did: lint:scaffold-assembly sets it for the fixers it runs in the gate, and
a person may in a clone. A tool that can make a request has a switch of its
own, which the fixer that starts it hands on:

    env = os.environ | offline.given(offline.GO)

`given` is empty where the run is not offline, so the tool runs as ever.
What the tool can do from what the machine already holds, it still does;
what needs a request fails in the tool's own words.

Imported, never run; stdlib only.
"""

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

# The words mise reads as on, in any case. It starts no task under a word
# that is neither on nor off (measured, 2026.12.20).
ON = frozenset({"1", "true", "yes"})
# cargo's own, which every command cargo starts inherits.
CARGO = {"CARGO_NET_OFFLINE": "true"}
# go's module proxy off, with no module let past it: one GOPRIVATE names is
# otherwise fetched from its origin. And no checksum database, which go asks
# at sum.golang.org, proxy or none, of a module it holds and go.sum does not
# (both measured, go 1.27.5).
GO = {"GOPROXY": "off", "GONOPROXY": "none", "GOSUMDB": "off"}


def asked() -> bool:
    """Say whether this run is one mise was told to keep off the network.

    Returns:
        True where the switch is on.

    """
    return "MISE_OFFLINE" in os.environ and os.environ["MISE_OFFLINE"].lower() in ON


def given(switch: Mapping[str, str]) -> Mapping[str, str]:
    """Take a tool's own switch, CARGO or GO, where the run is offline.

    Returns:
        The switch; nothing where the run is not offline.

    """
    return switch if asked() else {}
