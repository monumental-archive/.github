"""dockerfile_bases.py's reading, on Dockerfiles nobody wrote down.

The properties of `test_dockerfile_bases.py`'s fixed rows (#3658):

- Invariance (V): `words` gives back the words a line was made of,
  whatever blanks stand between and around them.
- Invariance (V): over a Dockerfile drawn line by line, the bases are the
  references of its FROM lines, in order, less `scratch` and the stages
  the file declares anywhere, however the line is blanked and cased and
  with its `--platform` or without.
- Refusal (R): a FROM line with no reference, and a path that is no
  file, end 2 by name, never in an empty list.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import dockerfile_bases as db
from tests.support import trees
from tests.support.ended import ended

# What Docker reads as a blank inside a line.
BLANK = st.text(" \t\v\f\r", min_size=1, max_size=3)
LEAD = st.text(" \t\v\f\r", max_size=2)
WORD = st.text(
    st.characters(codec="ascii", categories=["L", "N", "P"]), min_size=1, max_size=6
)
STAGES = ("build", "b.1")
# A no-break space is no blank to Docker, so the last names no stage.
REFS = (
    "rust:1",
    "alpine@sha256:0f",
    "$BASE",
    "scratch",
    "SCRATCH",
    *STAGES,
    "a\xa0AS\xa0build",
)
OTHERS = (
    b"RUN echo FROM x",
    b"FROMAGE x",
    b"# FROM x",
    b"",
    b"FROM",
    b"RUN echo a\rFROM z",
    b"COPY --from=build /\xff /",
)


def draw_from(draw: st.DrawFn) -> tuple[bytes, str | None, str | None]:
    """Draw one FROM line.

    Returns:
        The line, its reference and the stage it names; None for each it
        lacks.

    """
    ref = draw(st.none() | st.sampled_from(REFS))
    stage = None if ref is None else draw(st.none() | st.sampled_from(STAGES))
    said = [draw(st.sampled_from(["FROM", "from", "From"]))]
    if draw(st.booleans()):
        said.append("--platform=linux/amd64")
    if ref is not None:
        said.append(ref)
    if stage is not None:
        said += [draw(st.sampled_from(["AS", "as", "As"])), stage]
    line = draw(LEAD) + "".join(word + draw(BLANK) for word in said)
    return line.encode(), ref, stage


Line = tuple[bytes, str | None, str | None]
FROM = st.composite(draw_from)()
OTHER = st.sampled_from(OTHERS).map(lambda line: (line, "scratch", None))


@given(LEAD, st.lists(st.tuples(WORD, BLANK), max_size=6))
def test_the_words_a_line_was_made_of(lead: str, drawn: list[tuple[str, str]]) -> None:
    """Every blank separates, and none is a word's."""
    line = lead + "".join(word + blank for word, blank in drawn)
    assert db.words(line) == [word for word, _ in drawn]


@given(
    st.none() | st.lists(st.one_of(FROM, OTHER), max_size=6),
    st.sampled_from([b"\n", b"\r\n"]),
)
@example(None, b"\n")
@example([(b"\f FROM a", "a", None)], b"\n")
@example([(b"RUN echo a\rFROM z", "scratch", None)], b"\n")
@example([("FROM a\xa0AS\xa0build".encode(), "a\xa0AS\xa0build", None)], b"\n")
@example([(b"FROM build", "build", None), (b"FROM a AS build", "a", "build")], b"\n")
def test_exactly_the_external_bases(lines: list[Line] | None, end: bytes) -> None:
    """In file order, or a refusal ending 2."""
    files = (
        {} if lines is None else {"Dockerfile": end.join(line for line, *_ in lines)}
    )
    with trees.standing(files):
        ran = ended("x", lambda: db.main(["Dockerfile"]))
    if lines is None:
        assert (ran.status, ran.out) == (2, "")
        assert ran.err.startswith("x: Dockerfile is not readable")
    elif any(ref is None for _, ref, _ in lines):
        assert (ran.status, ran.out) == (2, "")
        assert ran.err.startswith("x: Dockerfile: a FROM line names no image: ")
    else:
        stages = {stage for *_, stage in lines}
        external = [
            ref
            for _, ref, _ in lines
            if ref is not None and ref.lower() != "scratch" and ref not in stages
        ]
        assert ran == (0, "".join(f"{ref}\n" for ref in external), "")
