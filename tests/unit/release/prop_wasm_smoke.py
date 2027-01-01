"""wasm_smoke.py on any crate directory, package and endings (#3962).

The properties of `test_wasm_smoke.py`'s fixed rows. npm, node and the
smoke file are answered in process (tests/support/answering.py); git is
real.

- R: a crate is refused exactly when git tracks no smoke file in it, and
  the refusal names the file.
- S: npm, node and the smoke file run in that order, each only where the
  one before ended well, and the first to fail gives its status. The file
  is given what node printed, whatever it is.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import subprocess
import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt.release import wasm_smoke
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

# A directory's name as a repository writes one.
PART = st.from_regex(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,8}", fullmatch=True)
CRATE = st.lists(PART, max_size=3).map(lambda parts: "/".join(parts) or ".")
PACKAGE = st.from_regex(r"(@[a-z0-9-]{1,8}/)?[a-z0-9][a-z0-9_-]{0,8}", fullmatch=True)
# What node can print: a path is any text with no NUL.
PRINTED = st.text(st.characters(codec="utf-8", exclude_characters="\0"), min_size=1)
STATUS = st.sampled_from([0, 0, 0]) | st.integers(1, 255)


def smoke_of(crate: str) -> str:
    """Spell a crate's smoke file as git tracks it.

    Returns:
        Its path from the repository's top.

    """
    return "tests/smoke.mjs" if crate == "." else f"{crate}/tests/smoke.mjs"


# R: the crate's own tracked file is the one asked for.
@given(crate=CRATE, other=CRATE, on_disk=st.booleans())
@example(crate="a", other=".", on_disk=True)
def test_refused_exactly_where_no_smoke_file_is_tracked(
    *, crate: str, other: str, on_disk: bool
) -> None:
    """Another crate's file, or an untracked one, is not it."""
    smoke, tracked = smoke_of(crate), smoke_of(other)
    beside = {smoke: ""} if on_disk and smoke != tracked else {}
    with (
        trees.standing({tracked: ""}, untracked=beside),
        answering(lambda _: None, real=["git"], UNTRUSTED_CRATE_DIR=crate),
    ):
        did = ended("wasm-smoke", lambda: wasm_smoke.main([]))
    if smoke == tracked:
        assert did == (0, "", "")
    else:
        assert (did.status, did.out) == (1, "")
        assert did.err.startswith(f"::error::wasm-smoke: {smoke}: not tracked: ")
        assert did.err.count("::error::") == 1


# S: the three run in order, as far as the first that fails.
@given(CRATE, PACKAGE, PRINTED, st.tuples(STATUS, STATUS, STATUS))
@example("c", "p", "/x/node_modules/p/p.js", (0, 0, 1))
def test_the_first_to_fail_gives_the_status(
    crate: str, package: str, printed: str, statuses: tuple[int, int, int]
) -> None:
    """Each is started as documented, and none after a failure."""
    install, entry, smoke = statuses
    with tempfile.TemporaryDirectory() as tmp:
        tarball = Path(tmp).resolve() / "p.tgz"

        def answer(call: Call) -> Answer:
            if call.program == "npm":
                assert call.argv[-1] == str(tarball)
                return Answer(install)
            if "--eval" in call.argv:
                assert call.argv[-1] == package
                return Answer(entry, printed.encode())
            assert call.argv == ["node", smoke_of(crate), printed]
            return Answer(smoke)

        ending = 0
        with answering(answer) as tools:
            try:
                wasm_smoke.run(tarball, package, crate)
            except subprocess.CalledProcessError as failed:
                ending = failed.returncode
    first = next((at for at, status in enumerate(statuses) if status), 2)
    assert ending == statuses[first]
    assert tools.programs() == ["npm", "node", "node"][: first + 1]
    if first:
        prefix = tools.calls[0].after("--prefix")
        assert (tools.calls[0].cwd, tools.calls[1].cwd) == (None, prefix)
