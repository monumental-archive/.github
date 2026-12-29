"""The release matrix's derivation on the canon's tracked mapping (#1848).

The unit rows (`tests/unit/release/test_matrix.py`) plan from a frozen
copy of the mapping; this row reads `docker/pgrx-base-images.toml` as
the canon tracks it, a file of the tree the package does not carry.
"""

from typing import TYPE_CHECKING

from belt import gate_table
from belt.release import matrix
from tests.repo import support as repo_support

if TYPE_CHECKING:
    import pytest

    from tests.support.workflow_command import Runner

TRACKED = repo_support.CANON / "docker" / "pgrx-base-images.toml"


def test_pg19_is_planned_from_the_real_mapping(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """The tracked mapping serves Postgres 19 (#1848).

    The pins are read from the file itself, so a Renovate roll of
    either digest moves nothing here, and so are the runners' images;
    what is held is that 19 has both images and plans a cell per
    architecture.
    """
    runners = gate_table.images()
    x64, arm64 = runners["linux-x64"], runners["linux-arm64"]
    notices = (
        f"::notice::will build pg19 on {x64}\n::notice::will build pg19 on {arm64}\n"
    )
    code = matrix.main(["pgrx-extension", str(TRACKED), "19"])
    out, err = runner.outputs(), capfd.readouterr().err
    assert (code, err) == (0, notices)
    pins = matrix.load(TRACKED)
    build, smoke = pins.roles["build"]["19"], pins.roles["smoke"]["19"]
    images = f'"build":"{build}","smoke":"{smoke}"'
    amd = f'{{"pg":"19","arch":"amd64","runner":"{x64}",{images}}}'
    arm = f'{{"pg":"19","arch":"arm64","runner":"{arm64}",{images}}}'
    assert out == (
        f'matrix={{"include":[{amd},{arm}]}}\n'
        'expected=["19-amd64","19-arm64"]\n'
        f"floor={pins.floor}\n"
    )
