"""image_notices.py's judgment, on any image and any answer of docker's.

The properties of `test_image_notices.py`'s fixed rows (#3449), over the
trees a caller's Dockerfile can leave in a directory, and over docker's
statuses and words, docker answered in process
(tests/support/answering.py):

- V: `holds_a_file` is true exactly when a regular file is somewhere in
  the tree, however many directories and links stand beside it and
  whatever a link points at.
- J: an image passes exactly when docker copied out each directory it owes
  and a file is in it. Any other is refused with each it lacks and why,
  and the container is removed whichever way it went.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt.release import image_notices
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

KIND = st.sampled_from(["file", "directory", "link to a file", "link to a directory"])
# How deep each entry stands, and what it is.
ENTRIES = st.lists(st.tuples(st.integers(0, 3), KIND), max_size=6)


def plant(entry: Path, kind: str, outside: Path) -> None:
    """Make one entry of the tree, its links pointing at real things outside it."""
    entry.parent.mkdir(parents=True, exist_ok=True)
    if kind == "file":
        entry.write_text("")
    elif kind == "directory":
        entry.mkdir()
    elif kind == "link to a file":
        entry.symlink_to(outside / "text")
    else:
        entry.symlink_to(outside)


@given(ENTRIES)
@example([])
@example([(0, "link to a directory"), (2, "link to a file"), (3, "directory")])
@example([(3, "file"), (0, "link to a file")])
def test_a_tree_holds_a_file_when_one_is_in_it(entries: list[tuple[int, str]]) -> None:
    """The answer is whether any entry planted was a file."""
    with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as other:
        outside = Path(other)
        (outside / "text").write_text("")
        for number, (depth, kind) in enumerate(entries):
            above = Path(root, *(["nested"] * depth))
            plant(above / f"{number}", kind, outside)
        held = image_notices.holds_a_file(Path(root))
    assert held == any(kind == "file" for _, kind in entries)


class Ended(NamedTuple):
    """How a docker command ended, and its words."""

    status: int
    words: str

    @property
    def why(self) -> str:
        """Say why it failed: its words, else its status."""
        return self.words.strip() or f"docker exited {self.status}"


ENDED = st.builds(
    Ended,
    status=st.sampled_from([0, 0, 0, 1]) | st.integers(1, 255),
    words=st.sampled_from(["", "\n", " Error response from daemon: é\n", "no"]),
)
REPOSITORY = st.from_regex(r"[A-Za-z0-9-]{1,6}/[A-Za-z0-9._-]{1,8}", fullmatch=True)


class Image(NamedTuple):
    """What docker answers of an image, each of its two directories apart."""

    create: Ended
    own: tuple[Ended, list[tuple[int, str]]]
    third_party: tuple[Ended, list[tuple[int, str]]]
    remove: Ended


IMAGE = st.builds(
    Image,
    create=ENDED,
    own=st.tuples(ENDED, ENTRIES),
    third_party=st.tuples(ENDED, ENTRIES),
    remove=ENDED,
)
FINE = Ended(0, "")
TEXTS = (FINE, [(0, "file")])


def refusal(head: str, lines: list[str]) -> str:
    """Spell a refusal as the step prints it.

    Returns:
        The annotation, then each line; the reasons here are ones it
        writes as they are.

    """
    return f"::error::image-notices: {head}\n" + "".join(f"  {x}\n" for x in lines)


@given(REPOSITORY, st.sampled_from(["", "crates/tool"]), IMAGE)
@example("o/r", "", Image(FINE, (Ended(1, ""), []), TEXTS, FINE))
@example("o/r", "crates/tool", Image(FINE, TEXTS, TEXTS, FINE))
def test_an_image_passes_exactly_with_the_texts_it_owes(
    repository: str, crate: str, image: Image
) -> None:
    """J: a directory docker could not copy, or with no file, is a lack."""
    root = f"/usr/share/licenses/{repository.partition('/')[2]}"
    directories = {f"{root}/LICENSES": image.own}
    if crate:
        directories[f"{root}/THIRD-PARTY-LICENSES"] = image.third_party

    def docker(call: Call) -> Answer:
        _, _, verb, *rest = call.argv
        said, out = image.create, b"c0ffee\n"
        if verb == "cp":
            said, entries = directories[rest[0].removeprefix("c0ffee:")]
            for number, (depth, kind) in enumerate(entries):
                above = Path(rest[1], *(["nested"] * depth))
                plant(above / f"{number}", kind, outside)
        if verb == "rm":
            said = image.remove
        return Answer(said.status, out, said.words.encode())

    with (
        tempfile.TemporaryDirectory() as other,
        answering(
            docker, GITHUB_REPOSITORY=repository, UNTRUSTED_BINARY_CRATE=crate
        ) as tools,
    ):
        outside = Path(other)
        (outside / "text").write_text("")
        did = ended("image-notices", lambda: image_notices.main(["an-image"]))
    lacking = {
        directory: answer.why if answer.status else "it holds no file"
        for directory, (answer, entries) in directories.items()
        if answer.status or not any(kind == "file" for _, kind in entries)
    }
    removed = [call.argv[-1] for call in tools.calls if call.argv[2] == "rm"]
    assert removed == ([] if image.create.status else ["c0ffee"])
    failed = next((a for a in (image.create, image.remove) if a.status), None)
    if failed:
        assert (did.status, did.err) == (1, refusal(failed.why, []))
    elif lacking:
        head = (
            "an-image: the image lacks licence texts it owes; its Dockerfile"
            " copies them in (docs/release.md)"
        )
        lines = [f"{directory}/: {why}" for directory, why in lacking.items()]
        assert (did.status, did.err) == (1, refusal(head, lines))
    else:
        assert did == (0, "", "")
