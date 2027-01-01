"""Read what a publish stub hands the canon's publish.yml.

A publish stub is a workflow with a job that calls publish.yml. Every
check that reads its inputs reads them here (#3432), through the belt's
YAML parser (belt/workflow_yaml.py): `lint:badges` for the shields a
release implies, `lint:lock-platforms` for the targets it builds,
`lint:gate-surface` for the crates and Postgres majors, `lint:citation`
and `fix:citation` for the DOI it asks for, and the biome tasks for the
crate whose smoke file runs in Node (#3976). A value comes as YAML holds
it, and each check judges the ones it takes.
"""

import re
from typing import TYPE_CHECKING

from belt import workflow_yaml
from belt.decoded import is_object

if TYPE_CHECKING:
    import pathlib

# A `uses:` that names publish.yml: the canon's own, or `$/` in the canon.
PUBLISH_USES = re.compile(
    r"^(?:[\w.-]+/\.github|\$)/\.github/workflows/publish\.yml(?:@\S+)?$"
)


def inner(mapping: dict[str, object], key: str) -> dict[str, object]:
    """Take the mapping under a key.

    Returns:
        It; empty where the key is absent or holds no mapping.

    """
    value = mapping.get(key)
    return value if is_object(value) else {}


def publish_calls(path: pathlib.Path) -> list[dict[str, object]]:
    """Read the `with:` of each job in a workflow calling publish.yml.

    A file yq cannot parse is `workflow_yaml`'s refusal, naming it.

    Returns:
        One input map per calling job, each value as YAML holds it.

    """
    return [
        inner(job, "with")
        for job in workflow_yaml.jobs(workflow_yaml.document(path)).values()
        if PUBLISH_USES.match(str(job.get("uses")))
    ]
