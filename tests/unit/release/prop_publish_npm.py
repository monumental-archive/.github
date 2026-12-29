"""publish_npm.py's version order and log masking, on any input.

The properties of `test_publish_npm.py`'s fixed rows (#1556):

- V: `version_key` orders as semver orders every generated
  `major.minor.patch` triple — part by part, numerically, so `9.10.0`
  sorts after `9.9.0` — and the trusted-publishing gate refuses an npm
  exactly when it sorts below 11.5.1.
- V: `masked` keeps no line naming a credential and no token-shaped
  run of 32 or more characters, whatever the log holds, and keeps at
  most the last LOG_TAIL lines.
- V: the step publishes exactly where npm is new enough, the job offers
  both halves of an OIDC endpoint, the registry has no such version and
  dist/ holds one tarball; it ends with npm's own status, and prints
  npm's masked debug log only after a publish that failed.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import publish_npm as publish
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome

PART = st.integers(0, 10**6)
TRIPLE = st.tuples(PART, PART, PART)
NEED = (11, 5, 1)
LINE = st.text(st.characters(exclude_characters="\n\r"), max_size=60)
SECRET = st.from_regex(r"[A-Za-z0-9_-]{32,48}", fullmatch=True)
CREDENTIAL = st.sampled_from([
    "Authorization",
    "authorization",
    "Bearer",
    "_authToken",
    "Set-Cookie",
    "npm-otp",
])


def spelled(triple: tuple[int, int, int]) -> str:
    """Write a triple as npm prints its version.

    Returns:
        `major.minor.patch`.

    """
    return ".".join(map(str, triple))


# V: the key's order is semver's, part by part.
@given(TRIPLE, TRIPLE)
@example((9, 10, 0), (9, 9, 0))
@example((11, 5, 1), (11, 5, 1))
def test_orders_as_semver(a: tuple[int, int, int], b: tuple[int, int, int]) -> None:
    """The keys compare as the triples do."""
    ka, kb = publish.version_key(spelled(a)), publish.version_key(spelled(b))
    assert (ka < kb) == (a < b)
    assert (ka == kb) == (a == b)


@given(TRIPLE)
@example((11, 5, 0))
@example((11, 5, 1))
@example((11, 4, 99))
def test_gate_refuses_exactly_below_the_need(have: tuple[int, int, int]) -> None:
    """The run's first check: refused iff the triple is below 11.5.1."""
    refused = publish.version_key(spelled(have)) < publish.version_key(publish.NEED)
    assert refused == (have < NEED)


# V: nothing credential-shaped survives the mask.
@given(
    st.lists(
        st.one_of(
            LINE,
            st.builds(lambda a, c, b: f"{a}{c}{b}", LINE, CREDENTIAL, LINE),
            st.builds(lambda a, t, b: f"{a} {t} {b}", LINE, SECRET, LINE),
        ),
        max_size=8,
    ),
)
def test_no_credential_survives(lines: list[str]) -> None:
    """No credential line, no 32-char token run, at most the tail."""
    kept = publish.masked("\n".join(lines))
    assert len(kept) <= publish.LOG_TAIL
    for line in kept:
        assert publish.CREDENTIAL_LINE.search(line) is None, line
        assert publish.TOKEN_SHAPED.search(line) is None, line


PACKAGE = "@acme/widget@1.2.3"
# What `npm --version` prints: a version either side of the need, or
# anything at all.
VERSION = st.one_of(
    TRIPLE.map(spelled).map(str.encode),
    st.sampled_from([b"11.5.1", b"11.5.0", b"11.17.0", b"12.0.0-pre.1", b""]),
    st.binary(max_size=8),
)
# npm's version, and the two halves of the endpoint: all well half the time.
OFFERED = st.just((b"11.17.0", "https://t", "t")) | st.tuples(
    VERSION, st.sampled_from(["", "https://t"]), st.sampled_from(["", "t"])
)
TARBALL = st.sampled_from(["w-1.2.3.tgz", "x.tgz", ".hidden.tgz", "notes.txt"])
# Where npm says its logs are: the directory they are in, or another.
LOGS = st.sampled_from([b"logs\n", b"absent\n", b"\n", b"\xff\n", b"a\0b\n"])


def said_of(log: bytes | None) -> str:
    """Write a debug log as the step prints it.

    Returns:
        Its masked lines, or "" where npm left none.

    """
    if log is None:
        return ""
    masked = publish.masked(decoded.shown_text(log))
    return "".join(f"{line}\n" for line in masked)


def debug_log(out: str) -> str | None:
    """Read back the debug log a step printed.

    Returns:
        Its lines, "" where it said there is none, or None where it said
        nothing of one.

    """
    if "::warning::npm left no debug log under " in out:
        return ""
    _, head, shown = out.partition("::group::npm debug log (masked)")
    if not head:
        return None
    return shown.partition("debug-0.log\n")[2].removesuffix("::endgroup::\n")


# V: published once, under every condition, and by no other way.
@given(
    st.just((b"11.17.0", "https://t", "t"))
    | st.tuples(
        VERSION, st.sampled_from(["", "https://t"]), st.sampled_from(["", "t"])
    ),
    st.sampled_from([0, 1, 1, 1, 254]),
    st.lists(TARBALL, max_size=2, unique=True) | st.just(["w-1.2.3.tgz"]),
    st.sampled_from([0, 1, 7]),
    st.tuples(LOGS, st.none() | st.binary(max_size=40)),
)
@example((b"11.5.1", "https://t", "t"), 1, ["x.tgz"], 7, (b"logs\n", b"npm-otp: 1\n"))
@example((b"\xff", "https://t", "t"), 1, ["x.tgz"], 0, (b"logs\n", b""))
def test_published_exactly_when_it_may_be(
    offered: tuple[bytes, str, str],
    viewed: int,
    dist: list[str],
    published: int,
    logs: tuple[bytes, bytes | None],
) -> None:
    """One `npm publish` of the one tarball, or none and the reason."""
    version, url, token = offered
    where, log = logs

    def answer(call: Call) -> Answer:
        return {
            "--version": Answer(0, version),
            "view": Answer(viewed, b"1.2.3\n"),
            "publish": Answer(published),
            "config": Answer(0, where),
        }[call.argv[1]]

    env = {
        "PIN": "node@24.11.1",
        "ACTIONS_ID_TOKEN_REQUEST_URL": url,
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": token,
    }
    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(answer, **env, HOME=tmp) as tools,
    ):
        patched.chdir(tmp)
        for folder in ("dist", "logs", ".npm/_logs"):
            Path(folder).mkdir(parents=True)
        for name in dist:
            (Path("dist") / name).write_bytes(b"")
        for folder in ("logs", ".npm/_logs"):
            if log is not None:
                (Path(folder) / "1-debug-0.log").write_bytes(log)
        status = outcome(lambda: publish.main([PACKAGE]))
        if isinstance(status, findings.RefusedError):
            assert status.annotate
        out = tools.out
    said = version.decode(errors="backslashreplace") if version.isascii() else ""
    trusted = publish.version_key(said) >= publish.version_key(publish.NEED) and bool(
        url and token
    )
    tarballs = [n for n in dist if n.endswith(".tgz") and not n.startswith(".")]
    runs = [call.argv[1:] for call in tools.calls if call.argv[1] == "publish"]
    if not trusted:
        assert isinstance(status, findings.RefusedError)
        assert not runs
    elif viewed == 0:
        assert (status, runs) == (0, [])
        assert "already on the registry" in out
    elif len(tarballs) != 1:
        assert isinstance(status, findings.RefusedError)
        assert not runs
    else:
        assert status == published
        assert runs == [
            [
                *("publish", f"./dist/{tarballs[0]}"),
                *("--provenance", "--access", "public"),
            ]
        ]
        assert debug_log(out) == (said_of(log) if published else None)
