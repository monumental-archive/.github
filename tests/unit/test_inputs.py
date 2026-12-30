"""The one reader of a command's inputs (#2909).

`required` and `stated` are called in process on the environment and on
a mapping handed to them: what each returns, and the refusal each
raises, whose words are `sentence`'s. `repository` takes a name apart
(#3723); `prop_inputs.py` holds it on any text.
"""

from typing import TYPE_CHECKING, Protocol

import pytest

from belt import findings, inputs

if TYPE_CHECKING:
    from collections.abc import Mapping

NAME = "PLAN_DOC_PREFIX"
WHY = "the step states it"
STATUS = 3


class Read(Protocol):
    """What `required` and `stated` both are."""

    def __call__(
        self,
        name: str,
        why: str = ...,
        *,
        env: Mapping[str, str] | None = ...,
        annotate: bool = ...,
        status: int = ...,
    ) -> str:
        """Read one input."""
        ...


@pytest.mark.parametrize(
    ("read", "value"),
    [(inputs.required, None), (inputs.required, ""), (inputs.stated, None)],
)
def test_an_input_not_set_is_refused_in_the_one_sentence(
    read: Read, value: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unset for both, empty for `required`: the name, the reason, the ending."""
    if value is None:
        monkeypatch.delenv(NAME, raising=False)
    else:
        monkeypatch.setenv(NAME, value)
    with pytest.raises(findings.RefusedError) as refused:
        read(NAME, WHY, annotate=True, status=STATUS)
    error = refused.value
    assert (str(error), error.subject, error.detail) == (
        f"{NAME} must be set ({WHY})",
        "",
        (),
    )
    assert (error.annotate, error.status) == (True, STATUS)


@pytest.mark.parametrize("read", [inputs.required, inputs.stated])
def test_a_refusal_given_no_more_than_the_name(
    read: Read, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No reason leaves no brackets; the ending is 1, not annotated."""
    monkeypatch.delenv(NAME, raising=False)
    with pytest.raises(findings.RefusedError) as refused:
        read(NAME)
    error = refused.value
    assert (str(error), error.annotate, error.status) == (
        f"{NAME} must be set",
        False,
        1,
    )


@pytest.mark.parametrize("read", [inputs.required, inputs.stated])
def test_an_input_set_is_its_value(read: Read, monkeypatch: pytest.MonkeyPatch) -> None:
    """The value as the step wrote it, its spaces kept."""
    monkeypatch.setenv(NAME, " sbom-npm- ")
    assert read(NAME, WHY) == " sbom-npm- "


def test_an_input_stated_blank_is_blank(monkeypatch: pytest.MonkeyPatch) -> None:
    """`stated` refuses a name not set, never a value that is empty."""
    monkeypatch.setenv(NAME, "")
    assert not inputs.stated(NAME, WHY)


@pytest.mark.parametrize("read", [inputs.required, inputs.stated])
def test_a_mapping_given_is_the_one_read(
    read: Read, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The environment is not consulted, even where the mapping is empty."""
    monkeypatch.setenv(NAME, "the environment's")
    assert read(NAME, env={NAME: "the mapping's"}) == "the mapping's"
    with pytest.raises(findings.RefusedError, match=f"^{NAME} must be set$"):
        read(NAME, env={})


def test_a_repository_is_its_two_halves() -> None:
    """The owner, then the name."""
    assert inputs.repository("o/n") == inputs.Repository(owner="o", name="n")


@pytest.mark.parametrize("text", ["", "/", "o", "o/", "/n", "o/n/x", "o//n", "o/n/"])
def test_a_text_that_is_not_two_halves_is_refused_by_name(text: str) -> None:
    """The text is in the refusal, which ends 1 and is not annotated."""
    with pytest.raises(findings.RefusedError) as refused:
        inputs.repository(text)
    error = refused.value
    assert (str(error), error.annotate, error.status) == (
        f"'{text}' is not a repository's owner/name",
        False,
        1,
    )


def test_a_repository_refused_is_annotated_where_the_step_asks() -> None:
    """As the step's other refusals are."""
    with pytest.raises(findings.RefusedError) as refused:
        inputs.repository("o", annotate=True)
    assert refused.value.annotate
