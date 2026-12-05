"""The belt's one way to unpack an archive (#2359).

- `extract(archive, into)`: open a tar archive, a path or its bytes,
  with transparent compression, and extract every member under `into`
  at the standard library's strictest filter, `"data"`. It refuses an
  absolute or parent-escaping path or link target and a special file,
  and drops setuid and setgid bits; a refusal raises the
  `tarfile.TarError` subclass that names it.

No caller passes another filter: an archive that needs what `"data"`
refuses is a defect in how that archive is built.

Stdlib only; a module of the belt package, imported as `from belt
import archives`.
"""

import io
import tarfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def extract(archive: Path | bytes, into: Path) -> None:
    """Extract every member of a tar archive under `into`.

    An archive that cannot be read, or a member the `"data"` filter
    refuses, ends in tarfile's own `TarError`, raised through.
    """
    name, fileobj = (
        (None, io.BytesIO(archive)) if isinstance(archive, bytes) else (archive, None)
    )
    with tarfile.open(name, fileobj=fileobj) as tar:
        tar.extractall(
            into,
            filter="data",  # pragma: no mutate -- since Python 3.14 the default filter is "data"
        )
