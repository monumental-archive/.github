"""The release matrix's derivation on the canon's tracked mapping (#1848).

The unit rows (`tests/unit/release/test_matrix.py`) plan from a frozen
copy of the mapping; this row reads `docker/pgrx-base-images.toml` as
the canon tracks it, a file of the tree the package does not carry.
"""

from typing import TYPE_CHECKING

from belt.release import matrix
from tests.repo import support as repo_support

if TYPE_CHECKING:
    import pytest

TRACKED = repo_support.CANON / "docker" / "pgrx-base-images.toml"


def test_pg19_is_planned_from_the_real_mapping(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The tracked mapping serves Postgres 19 (#1848).

    The pins are read from the file itself, so a Renovate roll of
    either digest moves nothing here; what is held is that 19 has
    both images and plans a cell per architecture.
    """
    notices = (
        "::notice::will build pg19 on ubuntu-24.04\n"
        "::notice::will build pg19 on ubuntu-24.04-arm\n"
    )
    code = matrix.main(["pgrx-extension", str(TRACKED), "19"])
    out, err = capfd.readouterr()
    assert (code, err) == (0, notices)
    pins = matrix.load(TRACKED)
    build, smoke = pins.roles["build"]["19"], pins.roles["smoke"]["19"]
    images = f'"build":"{build}","smoke":"{smoke}"'
    amd = f'{{"pg":"19","arch":"amd64","runner":"ubuntu-24.04",{images}}}'
    arm = f'{{"pg":"19","arch":"arm64","runner":"ubuntu-24.04-arm",{images}}}'
    assert out == (
        f'matrix={{"include":[{amd},{arm}]}}\n'
        'expected=["19-amd64","19-arm64"]\n'
        f"floor={pins.floor}\n"
    )
