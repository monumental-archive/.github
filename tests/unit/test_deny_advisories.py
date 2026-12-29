"""A Rust advisory decision is written once (#1926).

`belt/deny_advisories.py`'s `refusals`, which `lint:deny`
(belt/deny_lint.py) calls in the gate over a tracked deny.toml and
writes: an `[advisories] ignore` entry that names an advisory, a bare
string or a table with `id`, is refused, named, with the remedy; an
entry keyed by `crate` (a yanked version) is green, and so are an
empty array and no `[advisories]` table. Each red row writes the
refusals as lint:deny does and asserts the exact message.
`test_a_bare_id_is_red_by_name` fails before #1926, when there was no
such rule. `audit:deny`'s half, the decisions read, is
test_deny_audit.py; the scaffold's row is tests/repo/'s.
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings
from belt import deny_advisories as da

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

ADVISORY = "RUSTSEC-2021-0127"


def refused(*advisories: str) -> str:
    """Spell the helper's exact stderr for `advisories`, in order.

    Returns:
        The text.

    """
    return "".join(
        f"lint:deny: {advisory}: an advisory ignore in deny.toml\n"
        "  delete the entry: the decision is the canon's security/vex/ file\n"
        "  for that advisory and package version, which audit:deny reads\n"
        for advisory in advisories
    )


@pytest.fixture
def deny(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env: support.Env
) -> Callable[[str | None], None]:
    """Write a row's deny.toml and step into its tree, as lint:deny runs.

    Returns:
        A function that writes `text` (None writes an empty file).

    """

    def write(text: str | None) -> None:
        (tmp_path / "deny.toml").write_text(text or "")
        environ = env(MISE_TASK_NAME="lint:deny", ORG_FINDINGS="")
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(tmp_path)

    return write


def written(config: str) -> list[findings.RefusedError]:
    """Write the file's refusals, as lint:deny does.

    Returns:
        The refusals, in order.

    """
    said = da.refusals(config)
    for refusal in said:
        refusal.write()
    return said


# An advisory ignore is red by name; a crate ignore and none are green.
def assert_red(
    text: str,
    *advisories: str,
    capfd: pytest.CaptureFixture[str],
    deny: Callable[[str | None], None],
) -> None:
    """Assert one refusal per advisory, written as exactly the message naming it."""
    deny(text)
    said = written("deny.toml")
    out, err = capfd.readouterr()
    assert [refusal.subject for refusal in said] == list(advisories), out + err
    assert err == refused(*advisories)
    assert not out


def assert_green(
    text: str, *, capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """Assert no refusal and nothing said."""
    deny(text)
    assert written("deny.toml") == []
    assert capfd.readouterr() == ("", "")


def test_a_bare_id_is_red_by_name(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """`ignore = ["RUSTSEC-…"]`, edtf's and release-lab's shape."""
    assert_red(
        f'[advisories]\nignore = ["{ADVISORY}"]\n', ADVISORY, capfd=capfd, deny=deny
    )


def test_a_table_with_an_id_is_red(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """The scaffold's old commented shape, written out."""
    assert_red(
        f'[advisories]\nignore = [{{ id = "{ADVISORY}", reason = "x" }}]\n',
        ADVISORY,
        capfd=capfd,
        deny=deny,
    )


def test_every_advisory_is_named(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """Two entries, both named, in the file's order; a crate between."""
    assert_red(
        "[advisories]\nignore = [\n"
        '  "RUSTSEC-2026-0543",\n'
        '  { crate = "a@1.0.0", reason = "x" },\n'
        '  { id = "RUSTSEC-2026-0542", reason = "x" },\n'
        "]\n",
        "RUSTSEC-2026-0543",
        "RUSTSEC-2026-0542",
        capfd=capfd,
        deny=deny,
    )


def test_a_crate_entry_is_green(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """A yanked version names no advisory, so no decision could stand for it."""
    assert_green(
        '[advisories]\nignore = [{ crate = "a@1.0.0", reason = "x" }]\n',
        capfd=capfd,
        deny=deny,
    )


def test_an_empty_array_is_green(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """`ignore = []` keeps nothing."""
    assert_green("[advisories]\nignore = []\n", capfd=capfd, deny=deny)


def test_no_advisories_table_is_green(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """A deny.toml with no `[advisories]` keeps nothing."""
    assert_green('[bans]\nwildcards = "deny"\n', capfd=capfd, deny=deny)


def test_an_ignore_that_is_not_an_array_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """A shape cargo-deny would refuse is never read as no ignore."""
    deny('[advisories]\nignore = "x"\n')
    assert [
        (str(each), each.subject, each.status) for each in da.refusals("deny.toml")
    ] == [("advisories.ignore is not a list", "deny.toml", 1)]
    assert capfd.readouterr() == ("", "")


def test_an_advisories_that_is_not_a_table_is_refused_by_name(
    capfd: pytest.CaptureFixture[str], deny: Callable[[str | None], None]
) -> None:
    """`advisories = "x"` is named as the key it is (#1872)."""
    deny('advisories = "x"\n')
    assert [
        (str(each), each.subject, each.status) for each in da.refusals("deny.toml")
    ] == [("advisories is not an object", "deny.toml", 1)]
    assert capfd.readouterr() == ("", "")


def test_a_file_not_utf8_is_refused_by_name(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    deny: Callable[[str | None], None],
) -> None:
    """Bytes that are not UTF-8 are decoded's refusal, never a traceback.

    Fails before #1872, when the file was read as text and the decode
    error escaped the reader.
    """
    deny(None)
    (tmp_path / "deny.toml").write_bytes(b"[advisories]\nignore = ['\xff']\n")
    assert [
        (str(each), each.subject, each.status) for each in da.refusals("deny.toml")
    ] == [("not UTF-8: byte 24 cannot be decoded", "deny.toml", 1)]
    assert capfd.readouterr() == ("", "")


def test_each_finding_is_recorded(
    capfd: pytest.CaptureFixture[str], env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ORG_FINDINGS set: one record per advisory, through findings.py."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "deny.toml"
        text = f'[advisories]\nignore = ["{ADVISORY}"]\n'
        path.write_text(text)
        records = Path(tmp) / "findings.jsonl"
        environ = env(MISE_TASK_NAME="lint:deny", ORG_FINDINGS=str(records))
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(tmp)
        said = written("deny.toml")
        _out, _err = capfd.readouterr()
        lines = records.read_bytes().splitlines()
    assert len(said) == 1
    detail = [line.strip() for line in refused(ADVISORY).splitlines()[1:]]
    got = [decoded.load_json(line) for line in lines]
    assert got == [
        {
            "v": 1,
            "task": "lint:deny",
            "subject": ADVISORY,
            "message": "an advisory ignore in deny.toml",
            "detail": detail,
        }
    ]


def test_a_file_gone_from_disk_is_refused_by_name(
    tmp_path: Path, deny: Callable[[str | None], None]
) -> None:
    """Tracked, then deleted: the reader's refusal, never a traceback (#3712)."""
    deny(None)
    (tmp_path / "deny.toml").unlink()
    assert [(str(each), each.subject) for each in da.refusals("deny.toml")] == [
        ("[Errno 2] No such file or directory: 'deny.toml'", "deny.toml")
    ]
