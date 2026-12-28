"""Ask the `rustc` on PATH about its toolchain (#3555).

Imported, never run; stdlib only.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


def sysroot(env: Mapping[str, str] | None = None) -> Path:
    """Ask the `rustc` on PATH where its toolchain is.

    `env` is the one rustc runs under (a RUSTUP_TOOLCHAIN naming the
    toolchain asked of a rustup proxy); None, this process's. A rustc
    that fails raises `subprocess.CalledProcessError`, its errors on
    stderr already.

    Returns:
        The toolchain's directory.

    """
    asked = subprocess.run(
        ["rustc", "--print", "sysroot"], env=env, stdout=subprocess.PIPE, check=True
    ).stdout
    return Path(asked.decode().strip())
