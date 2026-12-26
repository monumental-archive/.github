"""The commit scopes a repository declares: the one reader of the list.

A repository names its parts once, as ORG_COMMIT_SCOPES in its
mise.toml's `[env]`: a comma-separated list of bare lowercase names.
`belt commits` composes them into the commit lint's `allowed_scopes`,
and `belt repo-baseline` holds an `area:` label for each (#3214). Both
read the list here, so a list one refuses the other refuses, in the
same words.
"""

from __future__ import annotations

import re

from belt import findings

NAME = "ORG_COMMIT_SCOPES"
SCOPE = re.compile(r"[a-z0-9][a-z0-9-]*")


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
