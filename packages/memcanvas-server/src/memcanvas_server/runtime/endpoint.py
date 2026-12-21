"""Publish an AF_UNIX listener in an existing, user-private runtime directory.

Only publishers mutate the canonical name. A shutdown closes the descriptor and
leaves the entry for the next listener to reclaim atomically.
"""

from __future__ import annotations

import os
import secrets
import socket
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


def _connect(path: Path, timeout: float) -> socket.socket | None:
    peer = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        peer.settimeout(timeout)
        peer.connect(os.fspath(path))
        peer.settimeout(None)
    except (ConnectionRefusedError, FileNotFoundError):
        peer.close()
        return None
    except BaseException:
        peer.close()
        raise
    return peer


def _identity(path: Path) -> tuple[int, int]:
    entry = path.lstat()
    if not stat.S_ISSOCK(entry.st_mode):
        raise FileExistsError(f"Refusing to replace non-socket {path}")
    return entry.st_dev, entry.st_ino


def _require_dead(path: Path, timeout: float) -> None:
    peer = _connect(path, timeout)
    if peer is not None:
        peer.close()
        raise FileExistsError(f"Live listener at {path}")


@contextmanager
def _publish_lock(directory: Path):
    # Serialize cooperating publishers across the last probe and rename. Never
    # create a stale lock pathname or hold the lock for a session's lifetime.
    import fcntl

    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Endpoint:
    path: Path
    socket: socket.socket
    identity: tuple[int, int] | None = None

    @property
    def is_owner(self) -> bool:
        """Check again before admitting sessions. Drain if ownership was lost."""
        if self.identity is None or self.socket.fileno() < 0:
            return False
        try:
            return _identity(self.path) == self.identity
        except OSError:
            return False

    def close(self) -> None:
        self.socket.close()

    def __enter__(self) -> Endpoint:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def publish_endpoint(path: str | Path, *, timeout: float = 0.5) -> Endpoint:
    """Return a listening owner. Raise on a live, changed or uncertain incumbent."""
    path = Path(path).absolute()
    scratch = path.with_name(".p" + secrets.token_hex(5))
    if scratch == path:
        raise ValueError("Canonical and private endpoints must be distinct")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.bind(os.fspath(scratch))
        ours = _identity(scratch)
        try:
            listener.listen()
            with _publish_lock(path.parent):
                try:
                    os.link(scratch, path)
                except FileExistsError:
                    incumbent = _identity(path)
                    _require_dead(path, timeout)
                    if _identity(path) != incumbent:
                        raise FileExistsError(f"Endpoint changed at {path}") from None
                    _require_dead(path, timeout)
                    if _identity(path) != incumbent or _identity(scratch) != ours:
                        raise FileExistsError(f"Endpoint changed at {path}") from None
                    os.replace(scratch, path)
                if _identity(path) != ours:
                    raise FileExistsError(f"Lost endpoint ownership at {path}")
        finally:
            try:
                if _identity(scratch) == ours:
                    scratch.unlink()
            except FileNotFoundError:
                pass  # Moved by replace.
        return Endpoint(path, listener, ours)
    except BaseException:
        listener.close()
        raise


def connect_or_acquire(path: str | Path, *, timeout: float = 0.5) -> Endpoint:
    """Return a connected client, or publish a listener if the endpoint is dead."""
    path = Path(path).absolute()
    peer = _connect(path, timeout)
    if peer is not None:
        return Endpoint(path, peer)
    try:
        return publish_endpoint(path, timeout=timeout)
    except FileExistsError:
        # A concurrent publisher may have won the exclusive link.
        peer = _connect(path, timeout)
        if peer is None:
            raise
        return Endpoint(path, peer)
