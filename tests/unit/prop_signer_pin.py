"""signer_pin.py, the one statement of the signer, on any tree of workflows.

The properties of `test_signer_pin.py`'s fixed rows (#3655), over generated
workflows. The lint reads a workflow line by line and not as YAML, so a
workflow here is lines: what it judges (a reference to the signer, a digest
written by hand, a read of the pin file), what comes near each, and any
text around them, whichever way its lines end.

- V: the findings are the ones the tree holds, in order, and no others:
  each hand-written digest by its line, the pin file where git tracks it,
  each workflow that reads it outside a comment, and every reference where
  they are not one. With none, the digest they agree on is named, or that
  there is none.
- R: a workflow that is not UTF-8, or is tracked and gone from the disk, is
  refused by name with every other such, and nothing is judged.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import identity, signer_pin
from tests.support import planted
from tests.support import shared as support

TASK = "lint:signer-pin"
FLOWS = ".github/workflows"
DIGEST = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)
BLANK = st.sampled_from([" ", "\t", "  ", "\v", "\f "])
# Text of one line that opens no comment.
WORD = st.text(st.characters(codec="utf-8", exclude_characters="\r\n#"), max_size=6)
# What a line is made of: what the lint judges, and what comes near it.
KINDS = (
    "literal",
    "literal, no blank",
    "literal, short",
    "read",
    "read, near",
    "signer",
    "signer, short",
    "signer, near",
    "comment",
    "text",
)


class Piece(NamedTuple):
    """Part of a line: which of KINDS it is, the digest in it, and its text."""

    kind: str
    digest: str
    text: str


class Flow(NamedTuple):
    """One workflow: its lines, its bytes, and whether it is still on disk."""

    lines: list[list[Piece]]
    content: bytes
    gone: bool

    def unread(self) -> bool:
        """Say whether the workflow cannot be read.

        Returns:
            True for one gone from the disk, or not UTF-8.

        """
        return self.gone or self.content.endswith(b"\xff")


def signer() -> str:
    """Name the signer's workflow, as the canon declares it.

    Returns:
        Its path, the ref left off.

    """
    return identity.field("signer-workflow")


def draw_piece(draw: st.DrawFn, digests: list[str]) -> Piece:
    """Write one piece of a line.

    Returns:
        The piece.

    """
    kind = draw(st.sampled_from(KINDS))
    digest = draw(st.sampled_from(digests))
    named = signer()
    text = {
        "literal": f"--signer-digest{draw(BLANK)}{digest}",
        "literal, no blank": f"--signer-digest={digest}",
        "literal, short": f"--signer-digest {digest[:39]}",
        "read": "security/signer.pin",
        "read, near": "security/signer-pin",
        "signer": f"{named}@{digest}",
        "signer, short": f"{named}@{digest[:39]}",
        "signer, near": f"{named.replace('.github', '-github')}@{digest}",
        "comment": "#",
        "text": "",
    }[kind]
    return Piece(kind, digest, f"{draw(WORD)}{text} {draw(WORD)}")


def draw_flow(draw: st.DrawFn, digests: list[str]) -> Flow:
    """Write one workflow.

    Returns:
        The workflow.

    """
    lines = [
        [draw_piece(draw, digests) for _ in range(draw(st.integers(0, 2)))]
        for _ in range(draw(st.integers(0, 3)))
    ]
    end = draw(st.sampled_from(["\n", "\r\n", "\r"]))
    text = end.join("".join(piece.text for piece in line) for line in lines)
    text += draw(st.sampled_from([end, ""]))
    # Most of the trees are read, or the judging is seldom reached.
    state = draw(st.sampled_from(["read"] * 6 + ["not UTF-8", "gone"]))
    content = text.encode() + (b"\xff" if state == "not UTF-8" else b"")
    return Flow(lines, content, state == "gone")


def draw_flows(draw: st.DrawFn) -> dict[str, Flow]:
    """Write a tree's workflows, their digests from a pool of two.

    Returns:
        Each by its path, in git's order.

    """
    digests = draw(st.lists(DIGEST, min_size=1, max_size=2))
    names = draw(st.sets(st.sampled_from(["a.yml", "b.yaml", "c/d.yml"])))
    return {f"{FLOWS}/{name}": draw_flow(draw, digests) for name in sorted(names)}


flows = st.composite(draw_flows)


def literals(tree: dict[str, Flow]) -> list[str]:
    """Name the lines that hold a digest written by hand, as `grep -n` does.

    Returns:
        `[file:]line:text` for each, the file where there are several.

    """
    return [
        f"{f'{name}:' if len(tree) > 1 else ''}{number}:"
        + "".join(piece.text for piece in line)
        for name, flow in tree.items()
        for number, line in enumerate(flow.lines, 1)
        if any(piece.kind == "literal" for piece in line)
    ]


def reads(line: list[Piece]) -> bool:
    """Say whether a line reads the pin file outside a comment.

    Returns:
        True when the file is named before any `#`.

    """
    kinds = [piece.kind for piece in line]
    return "read" in kinds and "comment" not in kinds[: kinds.index("read")]


@pytest.fixture(scope="module")
def repository(
    tmp_path_factory: pytest.TempPathFactory, env: support.Env
) -> planted.Repository:
    """Give the module one repository.

    Returns:
        It, holding nothing.

    """
    return planted.Repository(tmp_path_factory.mktemp("signer-pin"), env)


# V and R: the findings are the tree's, or each unread workflow's.
@given(flows(), st.sampled_from(["tracked", "untracked", "absent"]))
def test_the_findings_are_what_the_tree_holds(
    repository: planted.Repository, tree: dict[str, Flow], pin_file: str
) -> None:
    """Every finding and its lines, in order; else the digest, or the skip."""
    files: dict[str, bytes | str] = {name: flow.content for name, flow in tree.items()}
    pin: dict[str, bytes | str] = {signer_pin.PIN_FILE: b"x\n"}
    repository.hold(
        files | (pin if pin_file == "tracked" else {}),
        untracked=pin if pin_file == "untracked" else {},
        gone=[name for name, flow in tree.items() if flow.gone],
    )
    ran = repository.run(TASK, lambda: signer_pin.main([]))
    if not tree:
        assert ran == (0, f"{TASK}: no workflows, skipped\n", [])
        return
    unread = [name for name, flow in tree.items() if flow.unread()]
    if unread:
        assert (ran.status, ran.out) == (2, "")
        assert [each.subject for each in ran.found] == unread
        return
    pinned = sorted({
        f"{signer()}@{piece.digest}"
        for flow in tree.values()
        for line in flow.lines
        for piece in line
        if piece.kind == "signer"
    })
    reading = [name for name, flow in tree.items() if any(map(reads, flow.lines))]
    held = [
        ("hand-written --signer-digest", literals(tree)),
        ("security/signer.pin exists", ["the uses:"] if pin_file == "tracked" else []),
        ("workflows read security/signer.pin", reading),
        ("sign.yml pinned at more than one", pinned if len(pinned) > 1 else []),
    ]
    want = [(message, lines) for message, lines in held if lines]
    assert len(ran.found) == len(want), ran.found
    for found, (message, lines) in zip(ran.found, want, strict=True):
        assert found.message.startswith(message)
        named = zip(found.detail[: len(lines)], lines, strict=True)
        assert all(detail.startswith(line) for detail, line in named)
    if want:
        assert (ran.status, ran.out) == (1, "")
    elif pinned:
        digest = pinned[0].partition("@")[2]
        agreed = f"{TASK}: all signer references agree on {digest}\n"
        assert (ran.status, ran.out) == (0, agreed)
    else:
        assert (ran.status, ran.out) == (0, f"{TASK}: no signer references, skipped\n")
