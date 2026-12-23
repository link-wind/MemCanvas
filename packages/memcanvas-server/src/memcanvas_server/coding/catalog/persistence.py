"""Optional per-user catalog cache. No workspace inputs select this path."""

import json
import os
import re
import sqlite3
import stat
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from ..instances import config_dir
from .identity import SCHEMA_VERSION, Identity
from .models import MAX_MODELS, AgentModelCatalogEntry, AgentModelOption

_ROW = 512 * 1024
_TOTAL = 16 * 1024 * 1024
_SIDECARS = ("-journal", "-wal", "-shm")
_CREATE = """CREATE TABLE IF NOT EXISTS catalog(
 cache_key TEXT PRIMARY KEY, input_stamp TEXT NOT NULL, verifiable INTEGER NOT NULL,
 schema_version INTEGER NOT NULL, metadata BLOB NOT NULL)"""
_PRIVATE = re.compile(
    r"@|(?:^|[\s\"'=])(?:/[a-z0-9._-]+/|[a-z]:[\\/]|~[/\\])|bearer\s|sk-[a-z0-9_-]{12,}|"
    r"traceback \(most recent|(?:token|api[_-]?key|password)\s*[:=]",
    re.I,
)


class Metadata(BaseModel):
    models: list[AgentModelOption] = Field(min_length=1, max_length=MAX_MODELS)
    configured_model: str | None
    configured_effort: str | None
    updated_at: str


def _path():
    value = os.getenv("MEMCANVAS_MODEL_CACHE_PATH")
    if value is not None and not value.strip():
        return None
    path = (
        Path(value).expanduser()
        if value
        else config_dir() / "model-catalog-v2.sqlite3"
    )
    if not path.is_absolute() or ".." in path.parts or path.parent == Path(path.anchor):
        return None
    for ancestor in reversed(path.parents):
        if ancestor.is_symlink():
            # Darwin's system aliases are also used for temporary directories.
            if sys.platform != "darwin" or str(ancestor) not in ("/var", "/tmp"):
                return None
            if ancestor.resolve() != Path("/private") / ancestor.name:
                return None
    return path


def _secure(path, directory=False):
    info = path.lstat()
    if directory:
        if not stat.S_ISDIR(info.st_mode) or path == Path(path.anchor):
            raise OSError
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError
    if os.name == "posix":
        if info.st_uid != os.getuid() or info.st_mode & stat.S_ISVTX:
            raise OSError
        mode = 0o700 if directory else 0o600
        if stat.S_IMODE(info.st_mode) != mode:
            path.chmod(mode, follow_symlinks=False)
    return info


def _prepare(path, write):
    if write:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _secure(path.parent, True)
    for suffix in _SIDECARS:
        try:
            info = _secure(Path(str(path) + suffix))
            if suffix == "-wal" and info.st_size > _TOTAL:
                raise OSError
        except FileNotFoundError:
            pass
    try:
        return _secure(path)
    except FileNotFoundError:
        if not write:
            raise
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        return _secure(path)


def _access(identity, raw=None, *, delete=False):
    write = raw is not None or delete
    for attempt in range(3):
        try:
            path = _path()
            if path is None:
                return
            info = _prepare(path, write)
            if info.st_size > _TOTAL * 2:
                return
            with closing(sqlite3.connect(path, timeout=0.12 if write else 0)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _ROW + 4096)
                if not write:
                    return db.execute(
                        "SELECT metadata FROM catalog WHERE cache_key=? AND input_stamp=? "
                        "AND verifiable=1 AND schema_version=? AND length(metadata)<=?",
                        (identity.cache_key, identity.input_stamp, SCHEMA_VERSION, _ROW),
                    ).fetchone()
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA wal_autocheckpoint=256")
                db.execute("PRAGMA journal_size_limit=1048576")
                db.execute("PRAGMA max_page_count=8192")
                with db:
                    db.execute(_CREATE)
                    if delete:
                        db.execute("DELETE FROM catalog WHERE cache_key=?", (identity.cache_key,))
                        return
                    db.execute(
                        "INSERT OR REPLACE INTO catalog VALUES(?,?,?,?,?)",
                        (
                            identity.cache_key,
                            identity.input_stamp,
                            identity.verifiable,
                            SCHEMA_VERSION,
                            raw,
                        ),
                    )
                    db.execute(
                        "DELETE FROM catalog WHERE rowid IN (SELECT rowid FROM ("
                        "SELECT rowid, sum(length(metadata)+256) OVER (ORDER BY rowid DESC) "
                        "AS total FROM catalog) WHERE total>?)",
                        (_TOTAL,),
                    )
            return
        except sqlite3.DatabaseError as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            if write and code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                time.sleep(0.01)
                continue
            if code not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB) or attempt:
                return
            # Never quarantine a replacement created by a concurrent writer.
            if not os.path.samestat(info, _secure(path)):
                return
            suffix = f".corrupt-{time.time_ns()}"
            for extra in (*_SIDECARS, ""):
                item = Path(str(path) + extra)
                if item.exists():
                    _secure(item)
                    item.rename(str(item) + suffix)


def load(identity: Identity) -> Metadata | None:
    if not identity.verifiable:
        return None
    try:
        row = _access(identity)
        if row:
            metadata = Metadata.model_validate_json(row[0])
            if datetime.fromisoformat(metadata.updated_at).tzinfo:
                return metadata
    except (OSError, ValueError, TypeError, RuntimeError, NotImplementedError):
        pass
    return None


def save(identity: Identity, entry: AgentModelCatalogEntry, sensitive=()):
    try:
        if entry.status != "ready" or entry.source != "live" or not entry.models:
            _access(identity, delete=True)
            return
        data = entry.model_dump(mode="json", include=set(Metadata.model_fields))
        raw = json.dumps(data, ensure_ascii=False).encode()
        # Compare escaped text, including quotes and backslashes in provider values.
        values = (json.dumps(v, ensure_ascii=False).encode() for v in sensitive if v)
        if (
            len(raw) > _ROW
            or _PRIVATE.search(raw.decode())
            or any((v if len(v) < 8 else v[1:-1]) in raw for v in values)
        ):
            return
        _access(identity, raw)
    except (OSError, ValueError, RuntimeError, TypeError, NotImplementedError):
        pass
