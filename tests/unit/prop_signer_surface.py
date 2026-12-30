"""signer_surface.py's reconciliation, on surfaces nobody wrote down (#3667).

The properties of `test_signer_surface.py`'s fixed rows. What comes from
outside is the signer's file as `gh` gives it, the declaration, the callers
it names, and what git says of each. A caller is read by the belt's own yq.

- The allowlist is the URL-shaped arms of the signer's case statement,
  whatever stands around them.
- A declaration gives its rows in order, or a refusal that names the row.
- The command is green exactly where the allowlist, the declaration and the
  callers agree, and names each disagreement; each input that cannot be
  read is a refusal of its own, all of them said.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings, identity
from belt import signer_surface as ss
from tests.support import git_lists, prop_gh
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

WORKFLOW = "acme/signer/.github/workflows/sign.yml"
ENDPOINT = "repos/acme/signer/contents/.github/workflows/sign.yml"
TYPE = st.from_regex(r"https://[a-z]{1,3}\.dev/[a-z0-9/.]{0,4}", fullmatch=True)
# Lines of a signer that are no arm, whatever they hold.
OTHER = st.sampled_from([
    "",
    "case $TYPE in",
    "  *) exit 1 ;;",
    "  # https://not.dev/an-arm) is a comment",
    "https://not.dev/unindented) ;;",
    "  echo https://not.dev/first) ;;",
    "  build) ;; # https://not.dev/x)",
])


@given(st.lists(st.tuples(TYPE, st.integers(1, 9)) | OTHER, max_size=6))
def test_the_allowlist_is_the_arms(lines: list[tuple[str, int] | str]) -> None:
    """Each URL at the head of an indented line, up to its bracket."""
    text = "\n".join(
        line if isinstance(line, str) else f"{' ' * line[1]}{line[0]}) ;; # an arm"
        for line in lines
    )
    assert ss.allowlist(text) == {
        line[0] for line in lines if not isinstance(line, str)
    }


ROW: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"type": st.text(), "caller": st.text()}, optional={"reason": JSON}
)
TABLE: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {}, optional={"surface": st.lists(ROW, max_size=3) | st.lists(ROW | JSON) | JSON}
)


def rows_of(table: dict[str, object]) -> list[tuple[str, str]] | None:
    """Read the rows of a declaration that is one.

    Returns:
        Its rows; None where it is none.

    """
    rows: list[tuple[str, str]] = []
    listed = table.get("surface", [])
    if not decoded.is_array(listed):
        return None
    for row in listed:
        match row:
            case {"type": str(named), "caller": str(caller)}:
                rows.append((named, caller))
            case _:
                return None
    return rows


@given(TABLE)
def test_a_declaration_is_its_rows(table: dict[str, object]) -> None:
    """In file order, or the refusal that names what is none."""
    rows = outcome(lambda: ss.declared(table))
    if isinstance(rows, findings.RefusedError):
        assert str(rows).startswith("surface")
        assert rows_of(table) is None
    else:
        assert rows == rows_of(table)


@dataclass(frozen=True)
class Surface:
    """A canon tree and its signer, and what of them cannot be read."""

    arms: set[str]
    rows: list[tuple[str, str]]
    # Each caller git tracks, with the types its jobs ask for.
    callers: dict[str, list[str | None]]
    # Of the declaration, gh, the identity and the signer.
    unread: set[str]

    def disagreements(self) -> list[str]:
        """Say every way the three disagree.

        Returns:
            The lines, in any order.

        """
        types = {named for named, _ in self.rows}
        lines = [
            *(f"allowlist arm has no declared row: {t}" for t in self.arms - types),
            *(
                f"declared type is not on the signer's allowlist: {t}"
                for t in types - self.arms
            ),
        ]
        for named, caller in self.rows:
            if caller not in self.callers:
                lines.append(f"declared caller does not exist: {caller} (for {named})")
            elif named not in self.callers[caller]:
                lines.append(
                    f"declared caller {caller} does not request {named}"
                    " — dead capability"
                )
        if not self.rows:
            lines.append(
                "signing-surface.toml declares no rows — an empty declaration"
                " declares nothing"
            )
        return lines

    def plant(self, root: Path) -> None:
        """Write the tree's files."""
        security = root / "security"
        security.mkdir()
        signer = "" if "identity" in self.unread else f'signer-workflow = "{WORKFLOW}"'
        (security / "identity.toml").write_text(f'owner = "acme"\n{signer}\n')
        (root / ss.SURFACE).write_text(
            "".join(
                f"[[surface]]\ntype = {json.dumps(t)}\ncaller = {json.dumps(c)}\n"
                for t, c in self.rows
            )
        )
        for name, asked in self.callers.items():
            (root / name).write_text(calling(asked))


def calling(asked: list[str | None]) -> str:
    """Write a workflow with a job for each type, None being one that asks none.

    Returns:
        Its text.

    """
    jobs = "".join(
        f"  j{at}:\n    uses: o/signer/.github/workflows/sign.yml@v1\n"
        + (f"    with:\n      predicate-type: {named}\n" if named else "")
        for at, named in enumerate(asked)
    )
    return f"on: push\njobs:\n{jobs or '  none:\n    runs-on: x\n'}"


CALLERS = ["one.yml", "two.yml", "gone.yml"]


@st.composite
def surfaces(draw: st.DrawFn) -> Surface:
    """Draw a surface, one that agrees more often than chance would.

    Returns:
        The surface.

    """
    types = draw(st.lists(TYPE, min_size=1, max_size=3, unique=True))
    unread = draw(
        st.sampled_from([*[set[str]()] * 4, {"signer"}])
        | st.sets(st.sampled_from(["declaration", "gh", "identity", "signer"]))
    )
    if draw(st.booleans()):
        rows = [(named, draw(st.sampled_from(CALLERS[:2]))) for named in types]
        callers: dict[str, list[str | None]] = {
            name: [named for named, caller in rows if caller == name]
            for name in CALLERS[:2]
        }
        return Surface(set(types), rows, callers, unread)
    named = st.sampled_from(types)
    return Surface(
        draw(st.sets(named)),
        draw(st.lists(st.tuples(named, st.sampled_from(CALLERS)), max_size=3)),
        draw(
            st.dictionaries(
                st.sampled_from(CALLERS[:2]), st.lists(st.none() | named, max_size=2)
            )
        ),
        unread,
    )


def reconciled(root: Path, surface: Surface, signer: Answer) -> tuple[int, str, str]:
    """Run the command in a tree the surface plants.

    Returns:
        Its status and both streams.

    """
    tracked = {identity.DECLARATION, *surface.callers}
    if "declaration" not in surface.unread:
        tracked.add(ss.SURFACE)

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return git_lists.listed(call, tracked)
        assert call.argv[2] == ENDPOINT
        return signer

    environ = {"PATH": ""} if "gh" in surface.unread else {}
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(answer, real=["yq"], **environ),
    ):
        patched.setattr(identity, "ROOT", root)
        patched.chdir(root)
        return ended(ss.TAG, lambda: ss.main([]))


@given(surfaces(), st.data())
def test_every_disagreement_is_said(surface: Surface, data: st.DataObject) -> None:
    """Green where all agree; else each line, or each input left unread."""
    text = "".join(f"  {arm}) ;;\n" for arm in sorted(surface.arms)).encode()
    whole = st.just(text)
    garbled = st.just(text + b"\xff")
    signer = data.draw(
        prop_gh.failed(whole) | prop_gh.served(garbled)
        if "signer" in surface.unread
        else prop_gh.served(whole)
    )
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        surface.plant(root)
        status, out, err = reconciled(root, surface, signer)
    heads = [line for line in decoded.lines(err) if not line.startswith("  ")]
    # The signer is asked for only where there is a gh and a name to ask by.
    unasked = {"signer"} if surface.unread & {"gh", "identity"} else set[str]()
    unread = surface.unread - unasked
    if unread:
        assert (status, len(heads)) == (1, len(unread)), err
        return
    lines = surface.disagreements()
    if not lines:
        assert (status, err) == (0, "")
        assert out.startswith(f"{ss.TAG}: {len(surface.rows)} declared type(s)")
        return
    assert status == 1
    assert heads == [f"{ss.TAG}: the surface and its callers disagree:"]
    said = [line.removeprefix("  ") for line in decoded.lines(err)[1:-2]]
    assert sorted(said) == sorted(lines)


@given(st.sampled_from([0, 0, 0, 1, 128]), st.binary(max_size=30), st.binary())
def test_no_file_ends_the_command_otherwise(
    canon: int, declaration: bytes, caller: bytes
) -> None:
    """A declaration or a caller of any bytes is a verdict, or a skip off the canon."""
    named = "https://a.dev/x"
    row = f'[[surface]]\ntype = "{named}"\ncaller = "one.yml"\n'.encode()
    signer = f"  {named}) ;;\n".encode()

    def answer(call: Call) -> Answer:
        if call.program == "git":
            asked = canon if call.argv[-1] == identity.DECLARATION else 0
            return git_lists.holds(call, tracked={0: True, 1: False}.get(asked))
        return Answer(0, signer)

    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        Surface(set(), [], {}, set()).plant(root)
        (root / ss.SURFACE).write_bytes(row + declaration)
        (root / "one.yml").write_bytes(caller)
        with (
            pytest.MonkeyPatch.context() as patched,
            answering(answer, real=["yq"]),
        ):
            patched.setattr(identity, "ROOT", root)
            patched.chdir(root)
            before = findings.written()
            status, _, _ = ended(ss.TAG, lambda: ss.main([]))
    assert status == (0 if canon == 1 else 1)
    assert (findings.written() > before) == (canon != 1)
