"""The belt's one way to unpack an archive (#2359).

- `extract(archive, into)`: open a gzipped tar archive, a path or its
  bytes, and extract every member under `into`, a directory it makes,
  its parents too, and requires not to be there (#3651), at the standard
  library's strictest filter, `"data"`. It refuses an absolute or
  parent-escaping path or link target and a special file, and drops
  setuid and setgid bits. It reads the stream to its end, past the
  tar's own, which is where gzip checks its length and checksum.

An archive that does not read whole, is in another compression, or
holds a member the filter, the library or the system refuses raises
`findings.RefusedError`: the words of whichever refused, and the
archive's path as the subject where it was given one (#2899). No caller
catches it; the launcher writes it.

The directory is made before any member is read, so one that is already
there, or that cannot be made, keeps the system's own error. After that
every error of the system is a member's or the archive file's own, and
refused (#3651), but the machine's: no space, a failed device, no
handles, no memory (`MACHINE`). Those keep their traceback.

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

# What the system says of itself, whatever the archive holds: a closed list.
MACHINE = frozenset({
    errno.ENOSPC,
    errno.EDQUOT,
    errno.EIO,
    errno.EMFILE,
    errno.ENFILE,
    errno.ENOMEM,
})


def extract(archive: Path | bytes, into: Path) -> None:
    """Extract every member of a gzipped tar archive under `into`, made new.

    Raises:
        findings.RefusedError: the archive does not read whole, or holds
            a member that does not read, that the `"data"` filter refuses
            or that the system does.
        OSError: `into` is already there or cannot be made, or the machine
            failed.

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
    except OSError as error:
        if error.errno in MACHINE:
            raise
        raise findings.RefusedError(str(error), subject=subject) from error
    except (
        tarfile.TarError,
        EOFError,
        zlib.error,
        # tarfile's own, of a member it cannot read.
        KeyError,
        OverflowError,
        RecursionError,
        ValueError,
    ) as error:
        raise findings.RefusedError(str(error), subject=subject) from error
