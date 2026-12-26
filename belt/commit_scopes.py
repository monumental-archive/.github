"""The commit scopes: the canon's own, and the ones a repository declares.

A repository names its parts once, as ORG_COMMIT_SCOPES in its
mise.toml's `[env]`: a comma-separated list of bare lowercase names.
`belt commits` composes them into the commit lint's `allowed_scopes`,
and `belt repo-baseline` holds an `area:` label for each (#3214). Both
read the list here, so a list one refuses the other refuses, in the
same words.

The list names the repository's own parts. A scope the canon writes is
the canon's to allow (#3292): CANON states them, the commit lint allows
them beside the declared ones, the release notes list a `fix` of either
as a dependency, and the weekly regression report counts neither as a
bug fixed.
"""

from __future__ import annotations

import re

from belt import findings

NAME = "ORG_COMMIT_SCOPES"
SCOPE = re.compile(r"[a-z0-9][a-z0-9-]*")
# The scopes the canon writes into every repository, both on Renovate's
# commits. default.json, the org preset, sets each as a
# `semanticCommitScope`: `deps` at its top level, for every update, and
# `canon` in its first-party rule, for a bump of the org's own pins.
CANON = ("deps", "canon")


def declared(listed: str) -> list[str]:
    """Split a declared list into its scopes.

    Returns:
        Each comma-separated token, trimmed, blanks dropped.

    Raises:
        findings.RefusedError: A token is not a bare lowercase scope.

    """
    scopes = [token.strip() for token in listed.split(",") if token.strip()]
    for scope in scopes:
        if not SCOPE.fullmatch(scope):
            raise findings.RefusedError(
                f'{NAME} holds "{scope}", which is not a scope',
                [
                    (
                        "expected a comma-separated list of lowercase names,"
                        ' e.g. "derive,emit"'
                    )
                ],
            )
    return scopes
