"""The one request the belt makes of GitHub's REST API over HTTPS (#3908).

    answered("DELETE", f"repos/{repo}/actions/caches/{id}", token=token)

Most of the belt asks GitHub through `gh`. A command asks here where `gh`
cannot serve it: one that reads a body `gh api` refuses, or that acts on the
status of the answer. The address is GITHUB_API_URL, a runner's own, or
https://api.github.com where it is unset or empty, and the API's version is
stated. The token is the caller's to read, so each refuses a missing one in
its own words.

Imported, never run; stdlib only.
"""

import os

from belt import typed_std

ANSWER_SECONDS = 60


def answered(method: str, path: str, *, token: str) -> typed_std.Answer:
    """Ask GitHub's API one thing, and read its whole answer.

    What no whole answer came of, and what HTTP cannot ask, are the refusals
    of `typed_std`.

    Returns:
        The answer, whatever its status.

    """
    api = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    request = typed_std.request(
        f"{api}/{path}",
        headers={
            "Accept": "application/vnd.github+json",  # pragma: no mutate -- urllib's add_header capitalises a header's name, so no request tells its case; the value is asserted by test_github_is_asked_as_its_api_is
            "X-GitHub-Api-Version": "2022-11-28",  # pragma: no mutate -- urllib's add_header capitalises a header's name, so no request tells its case; the value is asserted by test_github_is_asked_as_its_api_is
        },
        method=method,
    )
    # Unredirected: the token goes to the API, never to the host a log or
    # another answer is kept on.
    request.add_unredirected_header(
        "Authorization",  # pragma: no mutate -- urllib sends a header's name in title case, whatever case it is given
        f"Bearer {token}",
    )
    return typed_std.answered(request, timeout=ANSWER_SECONDS)
