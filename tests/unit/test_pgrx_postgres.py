"""Table tests for the gate's Postgres provisioning (#813).

One row per branch of each guard, both directions: the major that must
resolve to a `pg_config` and the nearest one that must not. The row that
matters most is the missing pin — a gate that tested four majors while
the publish path shipped five would look exactly like a gate that tested
five, which is the silence this issue exists to end.

`resolved` is called as its callers call it, with the bytes `mise ls
--json` printed.
"""

import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, pgrx_postgres

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:pg-clippy"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def install(version: str, *, nested: bool = True, empty: bool = False) -> str:
    """Lay out one installed package on disk.

    Nested is the shape measured on both platforms: the archive unpacks
    to `postgresql-<version>-<triple>/` with no top-level `bin/`.

    Returns:
        The install path, as `mise ls --json` reports it.

    """
    root = Path(tempfile.mkdtemp()) / version
    where = root / f"postgresql-{version}-aarch64-apple-darwin" if nested else root
    if not empty:
        (where / "bin").mkdir(parents=True)
        (where / "bin" / "pg_config").write_text("#!/bin/sh\n")
    else:
        root.mkdir(parents=True, exist_ok=True)
    return str(root)


def entry(
    version: str,
    *,
    active: bool = True,
    installed: bool = True,
    **kwargs: bool,
) -> dict[str, object]:
    """Build one entry of `mise ls <pkg> --json`.

    Returns:
        The entry, in the shape measured on mise 2026.8.3.

    """
    return {
        "version": version,
        "active": active,
        "installed": installed,
        "install_path": install(version, **kwargs),
    }


def one(raw: dict[str, object]) -> pgrx_postgres.Entry:
    """Decode one raw entry the way the check decodes its listing.

    Returns:
        The typed entry.

    """
    [decoded_entry] = pgrx_postgres.entries([raw])
    return decoded_entry


def test_an_entry_missing_its_fields_reads_as_empty_and_false() -> None:
    """No version or path is empty text, and no flag is false."""
    assert pgrx_postgres.entries([{}]) == [
        pgrx_postgres.Entry(
            version="", active=False, installed=False, install_path=None
        )
    ]


# Reading the pins. Mutation: count inactive entries as pinned.
def test_an_active_installed_pin_counts() -> None:
    """The ordinary state after `mise install`."""
    found, absent = pgrx_postgres.pinned(pgrx_postgres.entries([entry("18.6.0")]))
    want = [18]
    majors = sorted(found)
    assert majors == want
    assert absent == []


def test_a_package_installed_by_hand_is_not_a_pin() -> None:
    """It would pass on this laptop and be absent in CI; the pins after it count."""
    found, _absent = pgrx_postgres.pinned(
        pgrx_postgres.entries([entry("18.6.0", active=False), entry("17.11.0")])
    )
    assert sorted(found) == [17]


def test_a_declared_pin_not_installed_is_held_apart() -> None:
    """The remedy is `mise install`, not an edit to mise.pgrx.toml."""
    found, absent = pgrx_postgres.pinned(
        pgrx_postgres.entries([entry("18.6.0", installed=False)])
    )
    assert found == {}
    want = ["18.6.0"]
    assert absent == want


def test_the_major_is_the_leading_component() -> None:
    """14.24.0 serves pg14; the patch is the repo's to choose."""
    found, _absent = pgrx_postgres.pinned(
        pgrx_postgres.entries([entry("14.24.0"), entry("17.11.0")])
    )
    want = [14, 17]
    majors = sorted(found)
    assert majors == want


def test_a_version_with_no_numeric_major_is_not_a_postgres() -> None:
    """Refuse rather than guess at a shape the package does not use."""
    found, _absent = pgrx_postgres.pinned(
        pgrx_postgres.entries([entry("latest"), entry("18.6.0")])
    )
    assert sorted(found) == [18]


def test_a_non_ascii_digit_is_not_a_major() -> None:
    """`²` passes str.isdigit, and int() refuses it (#1555)."""
    found, _absent = pgrx_postgres.pinned(
        pgrx_postgres.entries([entry("²"), entry("\u0661\u0667.1.0")])
    )
    assert found == {}


# More digits than int() takes: a ValueError where a major was read (#3666).
TOO_LONG = "9" * 4301


@pytest.mark.parametrize("head", [TOO_LONG, "214749"])
def test_a_number_no_major_can_be_is_refused(head: str) -> None:
    """By a version's reader and by the pins'; 214748 is the largest there can be."""
    version = f"{head}.1"
    pin: dict[str, object] = {"version": version, "active": True, "installed": True}
    for read in (
        lambda: pgrx_postgres.major_of(version),
        lambda: pgrx_postgres.pinned(pgrx_postgres.entries([pin])),
    ):
        with pytest.raises(decoded.UndecodableError) as refused:
            read()
        assert str(refused.value) == f"{version!r} names no Postgres major"
    assert pgrx_postgres.major_of("214748.1") == 214_748


def test_an_install_path_no_path_can_be_is_refused() -> None:
    """A NUL: named by its place, never a ValueError where it is looked in (#3666)."""
    with pytest.raises(decoded.UndecodableError) as refused:
        one({"install_path": "/a\0b"})
    assert str(refused.value) == "listing[0].install_path is not a path"


# Finding pg_config. Mutation: look only at the top-level bin/.
def test_the_nested_layout_both_platforms_use() -> None:
    """postgresql-<version>-<triple>/bin/pg_config."""
    found = pgrx_postgres.pg_config(one(entry("18.6.0")))
    assert found is not None
    assert str(found).endswith("/bin/pg_config")


def test_a_top_level_bin_is_taken_too() -> None:
    """Not assumed away: a future asset may unpack flat."""
    assert pgrx_postgres.pg_config(one(entry("18.6.0", nested=False))) is not None


def test_an_install_with_no_pg_config_is_not_served() -> None:
    """A broken install is a finding, not a silently skipped major."""
    assert pgrx_postgres.pg_config(one(entry("18.6.0", empty=True))) is None


def test_an_entry_with_no_install_path_is_not_served() -> None:
    """Mise names none: nothing is looked for, in the working directory neither."""
    assert pgrx_postgres.pg_config(one({"version": "18.6.0"})) is None


def test_an_install_path_that_does_not_exist_is_not_served() -> None:
    """Mise can report a path a `rm -rf` has since removed."""
    assert pgrx_postgres.pg_config(one({"install_path": "/nope/18.6.0"})) is None


# The plan. Mutation: give paths alongside findings.
def test_every_declared_major_resolves() -> None:
    """Edtf's own shape, five majors pinned: each one's pg_config, in order."""
    versions = ("14.24.0", "15.19.0", "16.15.0", "17.11.0", "18.6.0")
    listing = [entry(v) for v in versions]
    configs, findings = pgrx_postgres.plan(
        [14, 15, 16, 17, 18], pgrx_postgres.entries(listing)
    )
    assert findings == []
    assert [config.parent.parent.name.split("-")[1] for config in configs] == list(
        versions
    )


def test_every_major_the_plan_cannot_serve_is_named_with_the_remedy() -> None:
    """Each missing or broken major, in order, then the pin and what is absent.

    No paths at all: a partial plan would test some majors and report
    success.
    """
    listing = [
        entry("15.19.0", empty=True),
        entry("17.11.0"),
        entry("13.22.0", installed=False),
        entry("12.1.0", installed=False),
    ]
    configs, findings = pgrx_postgres.plan(
        [14, 15, 16, 17], pgrx_postgres.entries(listing)
    )
    assert configs == []
    assert findings == [
        "pg14 is declared by the crate's features and no Postgres 14.x is pinned",
        (
            "pg15 is pinned at 15.19.0 and that install carries no"
            " bin/pg_config — reinstall it"
        ),
        "pg16 is declared by the crate's features and no Postgres 16.x is pinned",
        "pin them in this repository's mise.pgrx.toml, beside cargo-pgrx:",
        '  "aqua:theseus-rs/postgresql-binaries" = ["18.6.0", "17.11.0", ...]',
        (
            "  a major the crate declares and the gate cannot test is"
            " a major the release is the first to try"
        ),
        "  (13.22.0, 12.1.0 is pinned but not installed)",
    ]


def test_a_pin_the_crate_does_not_declare_is_not_a_finding() -> None:
    """A spare pin is waste, never a wrong answer."""
    listing = [entry("18.6.0"), entry("14.24.0")]
    _configs, findings = pgrx_postgres.plan([18], pgrx_postgres.entries(listing))
    assert findings == []


# The whole check, as its callers make it: the majors and the listing's
# bytes. Mutation: treat an empty --majors as success.
PIN = "`mise ls aqua:theseus-rs/postgresql-binaries`"


def listed(document: object) -> bytes:
    """Spell a listing as `mise ls --json` prints it.

    Returns:
        Its bytes.

    """
    return json.dumps(document).encode()


def test_a_served_major_gives_its_pg_config(capfd: pytest.CaptureFixture[str]) -> None:
    """What pgrx_env.postgres reads to find the pg_config it clones."""
    pinned = entry("18.6.0")
    configs = pgrx_postgres.resolved("18", listed([pinned]))
    config = Path(str(pinned["install_path"])) / (
        "postgresql-18.6.0-aarch64-apple-darwin/bin/pg_config"
    )
    assert (configs, *capfd.readouterr()) == ([config], "", "")


@pytest.mark.parametrize("majors", ["\u00b2", "", " , "])
def test_majors_that_name_no_major_are_red(
    majors: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """`²`, nothing or only commas: refused by name, never a ValueError (#1555)."""
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_postgres.resolved(majors, listed([entry("18.6.0")]))
    assert str(refused.value) == f"{majors!r} names no Postgres major"
    assert capfd.readouterr() == ("", "")


def test_a_number_asked_for_that_no_major_can_be_is_refused() -> None:
    """In the words of what was asked (#3666)."""
    with pytest.raises(decoded.UndecodableError) as refused:
        pgrx_postgres.resolved("18,214749", listed([entry("18.6.0")]))
    assert str(refused.value) == "'18,214749' names no Postgres major"


def test_a_missing_pin_is_red_with_no_paths() -> None:
    """The finding and the plan's reasons under it, and no paths."""
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_postgres.resolved("17,18", listed([entry("18.6.0")]))
    assert str(refused.value) == (
        "the crate declares a major this repository does not pin"
    )
    assert refused.value.detail[0] == (
        "pg17 is declared by the crate's features and no Postgres 17.x is pinned"
    )


def test_a_listing_of_the_wrong_shape_is_red_by_where() -> None:
    """Not a list, or an entry not an object: named, never a crash."""
    cases: tuple[tuple[object, str], ...] = (
        ({"version": "18.6.0"}, "the listing is not a list"),
        (["18.6.0"], "listing[0] is not an object"),
    )
    for listing, where in cases:
        with pytest.raises(findings.RefusedError) as refused:
            pgrx_postgres.resolved("18", listed(listing))
        assert (refused.value.subject, str(refused.value)) == (PIN, where)


@pytest.mark.parametrize(
    ("listing", "reason"),
    [
        (
            b"{",
            (
                "Expecting property name enclosed in double quotes:"
                " line 1 column 2 (char 1)"
            ),
        ),
        (b"\xff[]", "not UTF-8: byte 0 cannot be decoded"),
    ],
    ids=["truncated", "not utf-8"],
)
def test_a_listing_that_is_not_json_is_red(listing: bytes, reason: str) -> None:
    """No listing is not the same as no pins: the reader's reason under it."""
    with pytest.raises(findings.RefusedError) as refused:
        pgrx_postgres.resolved("18", listing)
    assert (str(refused.value), refused.value.detail) == (
        f"{PIN} did not give JSON",
        (reason,),
    )


@pytest.mark.parametrize(
    ("version", "major"), [("18.7.0", 18), ("17", 17), ("100.1", 100)]
)
def test_a_versions_major_is_its_first_number(version: str, major: int) -> None:
    """The number before the first dot, or the whole of one with none."""
    assert pgrx_postgres.major_of(version) == major


@pytest.mark.parametrize("version", ["", "latest", ".7", "015.1", "0.1", "-18", "²"])
def test_a_version_with_no_major_is_refused(version: str) -> None:
    """No canonical number in front: named as written, never guessed."""
    with pytest.raises(decoded.UndecodableError) as refused:
        pgrx_postgres.major_of(version)
    assert str(refused.value) == f"{version!r} names no Postgres major"


CELL = pgrx_postgres.PACKAGE


@pytest.mark.parametrize(
    ("plan", "majors"),
    [
        ("[]", []),
        (f'{{"include":[{{"{CELL}":"19.0.0"}},{{"{CELL}":"17.12.0"}}]}}\n', [19, 17]),
    ],
)
def test_the_plan_is_read_as_mise_printed_it(plan: str, majors: list[int]) -> None:
    """A major per cell, in the plan's order; the empty list is none."""
    assert pgrx_postgres.planned(plan) == majors


@pytest.mark.parametrize(
    ("plan", "why"),
    [
        ('["18"]', "the plan is not an object"),
        ("{}", "include is not a list"),
        ('{"include":["18"]}', "a cell is not an object"),
        ('{"include":[{"node":"20"}]}', f"{CELL} is not a string"),
        (f'{{"include":[{{"{CELL}":"lts"}}]}}', "'lts' names no Postgres major"),
    ],
)
def test_a_plan_of_another_shape_is_refused(plan: str, why: str) -> None:
    """Each part of the shape, by name."""
    with pytest.raises(decoded.UndecodableError) as refused:
        pgrx_postgres.planned(plan)
    assert str(refused.value) == why
