"""The belt's one way to unpack an archive (#2359).

- `extract(archive, into)`: open a gzipped tar archive, a path or its
  bytes, and extract every member under `into` at the standard
  library's strictest filter, `"data"`. It refuses an absolute or
  parent-escaping path or link target and a special file, and drops
  setuid and setgid bits. It reads the stream to its end, past the
  tar's own, which is where gzip checks its length and checksum.

An archive that does not read whole, is in another compression, or
holds a member the filter refuses or the library cannot read (a name
with a NUL, a time no clock holds, a hard link to a member that is not
there, #3651) raises `findings.RefusedError`: the library's words, and
the archive's path as the subject where it was given one (#2899). No
caller catches it; the launcher writes it. The operating system's own
error keeps its traceback: a destination that cannot be written is not
the archive's fault.

No caller passes another filter: an archive that needs what `"data"`
refuses is a defect in how that archive is built.

Stdlib only; a module of the belt package, imported as `from belt
import archives`.
"""

import gzip
import io
import tarfile
import zlib
from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from pathlib import Path


def extract(archive: Path | bytes, into: Path) -> None:
    """Extract every member of a gzipped tar archive under `into`.

    Raises:
        findings.RefusedError: the archive does not read whole, or holds
            a member that does not read or that the `"data"` filter refuses.

    """
    source, subject = (
        (io.BytesIO(archive), "")
        if isinstance(archive, bytes)
        else (archive, str(archive))
    )
    try:
        with (
            gzip.open(source) as stream,
            tarfile.open(fileobj=stream, mode="r:") as tar,
        ):
            tar.extractall(
                into,
                filter="data",  # pragma: no mutate -- since Python 3.14 the default filter is "data"
            )
            while stream.read1():
                pass
    except (
        tarfile.TarError,
        EOFError,
        gzip.BadGzipFile,
        zlib.error,
        # tarfile's own, of a member it cannot read.
        KeyError,
        OverflowError,
        ValueError,
    ) as error:
        raise findings.RefusedError(str(error), subject=subject) from error
