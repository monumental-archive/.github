"""Compose what golangci-lint reads: the org's policy, and a module's own bans (#3864).

The policy is the org's, mise/golangci-org.yml, delivered and never copied. A
Go module's `.golangci.yml`, tracked beside its go.mod, holds the rules that are
its own and nothing else, and a module with none has no file. It may hold PARTS:

- `linters.settings.forbidigo.forbid`, patterns of its own. The policy has
  forbidigo off. Where a module states a pattern it is on for that module, with
  `analyze-types`, and with those patterns alone.
- `linters.settings.depguard.rules`, each a rule of its own, whole, under a name
  the policy does not hold. golangci-lint reads a key in lower case and splits it
  at each dot, so `Stdlib` and `stdlib.files` both write over the policy's
  `stdlib` (measured, 2.16.0). A name it would read as another is refused.
- `linters.exclusions.rules`, entries that name forbidigo alone and a `path`: a
  module's own ban says where it does not apply.

Any other key is the org's, and is refused by name before golangci-lint starts.
What a pattern, a rule or an entry says past that is golangci-lint's to judge.

golangci-lint reads one file, so each task that starts it hands it what `module`
composes, written outside the tree. That is JSON, which golangci-lint reads too.
How a run behaves is the belt's, in the config's `run` table, and never the
policy's: a path in the config is held to the module's directory
(`relative-path-mode`), and a run takes no lock (`allow-parallel-runners`).
golangci-lint's own is one for a whole machine, so two checkouts linted at once
would meet on it (#3995).

The readers here start no tool but git, yq and go.

Imported, never run; stdlib only.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, go_modules, tracked, workflow_yaml
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Iterator

type Table = dict[str, object]
# The keys down to a value, from the top of the file.
type At = tuple[str, ...]

POLICY = MISE / "golangci-org.yml"
# The policy's one value to fill: the module path go.mod states.
HOLE = "<module-path>"
NAME = ".golangci.yml"
# The linter a module may turn on, for bans of its own.
BANS = "forbidigo"
FORBID: At = ("linters", "settings", BANS, "forbid")
RULES: At = ("linters", "settings", "depguard", "rules")
EXCLUSIONS: At = ("linters", "exclusions", "rules")
# What a module's file may hold.
PARTS = (FORBID, RULES, EXCLUSIONS)
REMEDY = "delete it: the policy is changed in the canon's mise/golangci-org.yml"


def held(table: Table, above: At = ()) -> Iterator[tuple[At, object]]:
    """Walk what a module's file holds: each part, and each other key.

    Yields:
        The keys down to it and its value, in the file's order.

    """
    for key, value in table.items():
        at = (*above, key)
        if (
            decoded.is_object(value)
            and at not in PARTS
            and any(part[: len(at)] == at for part in PARTS)
        ):
            yield from held(value, at)
        else:
            yield at, value


def under(table: Table, at: At) -> Table:
    """Find the table the policy has at some keys.

    Returns:
        The table itself, to read or to write in.

    """
    for key in at:
        table = decoded.as_object(table[key], key)
    return table


def policy(module: str) -> Table:
    """Read the policy, filled for the module of this path.

    Returns:
        The document, a new one each time.

    """
    text = json.dumps(workflow_yaml.document(POLICY))
    filled = decoded.load_json(text.replace(HOLE, json.dumps(module)[1:-1]).encode())
    return decoded.as_object(
        filled,
        "the policy",  # pragma: no mutate -- a filled mapping is always a mapping
    )


def own_rules(rules: object, taken: Table) -> Table:
    """Read a module's depguard rules, beside those the policy has `taken`.

    Returns:
        Each rule by its name.

    Raises:
        UndecodableError: a rule is not whole, or has a name that is the
            policy's or that golangci-lint reads as another.

    """
    where = ".".join(RULES)
    found = decoded.as_object(rules, where)
    for name, rule in found.items():
        decoded.as_object(rule, f"{where}.{name}")
        if name in taken:
            raise decoded.UndecodableError(
                f"{where}.{name} is the org's rule — give this one another name"
            )
        if name != name.lower() or "." in name:
            raise decoded.UndecodableError(
                f"{where}.{name} is a name golangci-lint reads as another: it is"
                " to be in lower case, with no dot"
            )
    return found


def own_exclusions(entries: object) -> list[object]:
    """Read where a module's own ban does not apply.

    Returns:
        The entries.

    Raises:
        UndecodableError: an entry names another linter, or no path.

    """
    where = ".".join(EXCLUSIONS)
    found = decoded.as_array(entries, where)
    for at, each in enumerate(found):
        entry = decoded.as_object(each, f"{where}[{at}]")
        if entry.get("linters") != [BANS]:
            raise decoded.UndecodableError(
                f"{where}[{at}] is to name {BANS} alone in its `linters`: no other"
                " linter's finding is excluded by a module"
            )
        if not decoded.as_str(entry.get("path"), f"{where}[{at}].path"):
            raise decoded.UndecodableError(f"{where}[{at}].path is empty")
    return found


def joined(whole: Table, own: dict[At, object]) -> None:
    """Join a module's parts, each by its keys, into the policy.

    A part of another shape is refused by `decoded`'s readers, `own_rules` or
    `own_exclusions`, naming it.
    """
    linters = under(whole, ("linters",))
    if bans := decoded.as_array(own.get(FORBID, []), ".".join(FORBID)):
        disabled = decoded.as_array(
            linters["disable"],
            "disable",  # pragma: no mutate -- the delivered policy's is always a list
        )
        linters["disable"] = [name for name in disabled if name != BANS]
        under(linters, ("settings",))[BANS] = {"analyze-types": True, "forbid": bans}
    rules = under(whole, RULES)
    rules.update(own_rules(own.get(RULES, {}), rules))
    exclusions = under(whole, EXCLUSIONS[:-1])
    decoded.as_array(
        exclusions["rules"],
        "rules",  # pragma: no mutate -- the delivered policy's is always a list
    ).extend(own_exclusions(own.get(EXCLUSIONS, [])))


def module(directory: str) -> bytes:
    """Compose the config of the module in this directory.

    A go.mod that go cannot read is `go_modules.module_path`'s refusal.

    Returns:
        The document.

    Raises:
        findings.RefusedError: the module's file does not read, or a part of
            it is not in the form PARTS names; on the file.
        ExceptionGroup: it holds keys that are the org's, a refusal for
            each.

    """
    whole = policy(go_modules.module_path(directory))
    whole["run"] = {"relative-path-mode": "gomod", "allow-parallel-runners": True}
    config = Path(directory, NAME).as_posix()
    if tracked.has(config):
        own = dict(held(workflow_yaml.document(config)))
        if foreign := [".".join(at) for at in own if at not in PARTS]:
            raise ExceptionGroup(
                f"{config} holds the org's policy",
                [
                    findings.RefusedError(
                        f"{key} is the org's policy — a module's {NAME} holds its"
                        " own bans",
                        [REMEDY],
                        subject=config,
                    )
                    for key in foreign
                ],
            )
        try:
            joined(whole, own)
        except decoded.UndecodableError as bad:
            raise findings.RefusedError(str(bad), subject=config) from bad
    return json.dumps(whole).encode()
