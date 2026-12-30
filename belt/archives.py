"""The belt's one way to unpack an archive (#2359).

- `extract(archive, into)`: open a gzipped tar archive, a path or its
  bytes, and extract every member under `into`, a directory it makes,
  its parents too, and requires not to be there (#3651), at the standard
  library's strictest filter, `"data"`. It refuses an absolute or
  parent-escaping path or link target and a special file, and drops
  setuid and setgid bits. It reads the stream to its end, past the
  tar's own, which is where gzip checks its length and checksum.

An archive that does not read whole, is in another compression, or
holds a member the filter refuses or the library cannot read (a name
with a NUL, a time no clock holds, a hard link to a member that is not
there, a link to itself where a directory is, #3651) raises
`findings.RefusedError`: the library's words, and the archive's path as
the subject where it was given one (#2899). No caller catches it; the
launcher writes it.

The directory is new, so what is in it is the archive's: a name that is a
file and a directory, a name under a link to itself or to nothing, one
too long or one the filesystem cannot hold (APFS refuses an unassigned
code point) is the archive's fault, and refused alike (`CONFLICTS`). Any
other error of the operating system keeps its traceback: a destination
that is already there, or that cannot be written, is not.

No caller passes another filter: an archive that needs what `"data"`
refuses is a defect in how that archive is built.

Stdlib only; a module of the belt package, imported as `from belt
import archives`.
"""

import errno
import gzip
import io
import tarfile
import zlib
from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from pathlib import Path

# What the system says of a member in a directory just made, that only
# the archive's other members or its own name can cause. EILSEQ is a name
# the filesystem cannot hold: APFS refuses an unassigned code point. ENOENT
# is a name under a link to nothing.
CONFLICTS = frozenset({
    errno.EEXIST,
    errno.EILSEQ,
    errno.EISDIR,
    errno.ELOOP,
    errno.ENAMETOOLONG,
    errno.ENOENT,
    errno.ENOTDIR,
})


def extract(archive: Path | bytes, into: Path) -> None:
    """Extract every member of a gzipped tar archive under `into`, made new.

    Raises:
        findings.RefusedError: the archive does not read whole, or holds
            a member that does not read, that the `"data"` filter refuses
            or that conflicts with another.
        OSError: `into` is already there, or cannot be made or written.

    """
    source, subject = (
        (io.BytesIO(archive), "")
        if isinstance(archive, bytes)
        else (archive, str(archive))
    )
    into.mkdir(parents=True)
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
        RecursionError,
        ValueError,
    ) as error:
        raise findings.RefusedError(str(error), subject=subject) from error
    except OSError as error:
        if error.errno not in CONFLICTS:
            raise
        raise findings.RefusedError(str(error), subject=subject) from error
