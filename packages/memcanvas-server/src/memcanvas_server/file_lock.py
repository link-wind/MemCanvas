"""Cross-process locks released when the caller closes the lock file."""

import errno
import os
import time
from typing import BinaryIO


def lock_exclusive(file: BinaryIO, *, blocking: bool = True) -> None:
    if os.name != "nt":
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        return

    import msvcrt

    # All writers lock the same byte, even for an empty file. LK_LOCK gives
    # up after ten retries, so retry contention ourselves for blocking imports.
    file.seek(0)
    while True:
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as exc:
            if exc.errno != errno.EACCES:
                raise
            if not blocking:
                raise BlockingIOError(errno.EAGAIN, "File already locked") from exc
            time.sleep(0.05)
