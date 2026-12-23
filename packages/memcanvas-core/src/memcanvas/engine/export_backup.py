"""Portable canvas documents and validated workspace backups."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import stat
import unicodedata
import zipfile
import zlib
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any

from memcanvas.domain.errors import InvalidReferenceError, PermissionDeniedError
from memcanvas.domain.models import Node, NodeRef
from memcanvas.engine.repo_sync import read_workspace_meta
from memcanvas.storage.project_repo import allowed_triggers
from memcanvas.workspace import MemCanvasWorkspace

MAX_BACKUP_BYTES = 100 * 1024 * 1024
MAX_BACKUP_ENTRIES = 2000

_ROOT_FILES = {"backup_manifest.json", "memcanvas.db", "workspace.json", "MEMORY.md"}
_DATA_DIRS = {"skills", "artifacts", "corpus", "projects"}
_EXCLUDED = {"worktrees", "checkouts", "embedding_cache.sqlite3", "llm_cache"}
_SQLITE_HEADER = b"SQLite format 3\x00"
_CORE_TABLES = {
    "canvases": {"id", "title", "working_rev", "latest_version"},
    "working_nodes": {"id", "canvas_id", "kind", "title", "content"},
    "working_edges": {"id", "canvas_id", "relation", "src_ref", "dst_ref"},
    "snapshots": {"canvas_id", "version"},
    "capsules": {"id", "source_canvas_id", "source_version", "contract_json"},
}
_WINDOWS_RESERVED = re.compile(r"(?i)(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)")


def safe_download_stem(value: str, fallback: str) -> str:
    for candidate in (value, fallback):
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", candidate).strip("._-")[:80].rstrip(".")
        if stem and not _WINDOWS_RESERVED.match(stem):
            return stem
    return "memcanvas"


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _mermaid_label(value: str) -> str:
    # Mermaid uses decimal entities ("#34;") inside quoted labels.
    return re.sub(r'["\x00-\x1f\x7f&#<>`\[\]{}|\\]', lambda m: f"#{ord(m[0])};", _one_line(value))


def _table_cell(value: str) -> str:
    return _one_line(value).replace("\\", "\\\\").replace("|", "\\|")


def export_canvas_markdown(
    workspace: MemCanvasWorkspace, actor_id: str, canvas_id: str
) -> dict[str, Any]:
    """Export a coherent working revision and its active graph."""
    with workspace.store.transaction():
        canvas = workspace.canvas.get_canvas(actor_id, canvas_id)
        nodes = [
            node
            for node in workspace.canvas.list_working_nodes(actor_id, canvas_id)
            if node.status == "active"
        ]
        edges = [
            edge
            for edge in workspace.canvas.list_working_edges(actor_id, canvas_id)
            if edge.status == "active"
        ]
        active_ids = {node.id for node in nodes}
        imports = [
            (item, workspace.store.get_capsule(item.capsule_id))
            for item in workspace.store.list_canvas_imports(canvas_id)
            if item.target_node_id in active_ids
        ]

    diagram = ["flowchart LR"]
    aliases: dict[str, str] = {}

    def declare(ref: str, label: str) -> str:
        if ref not in aliases:
            alias = f"n{len(aliases) + 1}"
            aliases[ref] = alias
            diagram.append(f'  {alias}["{_mermaid_label(label)}"]')
        return aliases[ref]

    grouped: dict[str, list[Node]] = defaultdict(list)
    for node in nodes:
        ref = NodeRef(canvas_id=canvas_id, node_id=node.id).to_uri()
        declare(ref, f"{node.kind}: {node.title}")
        grouped[node.kind].append(node)

    relations = ["| Source | Relation | Target | Rationale |", "| --- | --- | --- | --- |"]
    edge_count = 0
    for edge in edges:
        refs = (NodeRef.parse(edge.src_ref), NodeRef.parse(edge.dst_ref))
        if any(
            ref.canvas_id == canvas_id and ref.version is None and ref.node_id not in active_ids
            for ref in refs
        ):
            continue
        src = declare(edge.src_ref, edge.src_ref)
        dst = declare(edge.dst_ref, edge.dst_ref)
        diagram.append(f'  {src} -->|"{_mermaid_label(edge.relation)}"| {dst}')
        cells = [edge.src_ref, edge.relation, edge.dst_ref, edge.rationale]
        relations.append("| " + " | ".join(map(_table_cell, cells)) + " |")
        edge_count += 1

    mermaid = "\n".join(diagram)
    lines = [
        f"# {_one_line(canvas.title)}",
        "",
        f"- Canvas ID: `{canvas.id}`",
        f"- Working revision (`working_rev`): {canvas.working_rev}",
        f"- Latest version (`latest_version`): {canvas.latest_version}",
        "",
        canvas.description,
        "",
        "```mermaid",
        mermaid,
        "```",
        "",
        "## Active nodes",
    ]
    for kind, group in sorted(grouped.items()):
        lines.extend(("", f"### {kind}"))
        for node in group:
            lines.extend(("", f"#### {_one_line(node.title)}", "", f"- ID: `{node.id}`"))
            if node.progress:
                lines.append(f"- Progress: {node.progress}")
            if node.source_ref:
                lines.append(f"- Source reference: {_one_line(node.source_ref)}")
            if node.attachments:
                lines.append("- Attachments")
                for attachment in node.attachments:
                    target = _one_line(attachment.uri)
                    if attachment.line_start is not None:
                        target += f":{attachment.line_start}"
                        if attachment.line_end is not None:
                            target += f"–{attachment.line_end}"
                    lines.append(f"  - {_one_line(attachment.title)} ({attachment.type}): {target}")
            if node.content:
                lines.extend(("", node.content))
    lines.extend(("", "## Active semantic relations", "", *relations))
    if imports:
        lines.extend(("", "## Imported capsule contracts"))
    for item, capsule in imports:
        contract = capsule.contract
        lines.extend(
            (
                "",
                f"### {capsule.id}",
                "",
                f"- Import node: `{item.target_node_id}`",
                f"- Source: `{capsule.source_canvas_id}@v{capsule.source_version}`",
                f"- Purpose: {_one_line(contract.purpose)}",
            )
        )
        lines.extend(f"- Claim: {_one_line(claim.statement)}" for claim in contract.key_claims)
        lines.extend(
            f"- Caveat or assumption: {_one_line(caveat.condition)}"
            for caveat in contract.caveats_and_assumptions
        )
        lines.extend(f"- Open question: {_one_line(q)}" for q in contract.open_questions)
        if contract.exported_node_ids:
            lines.append(f"- Exported nodes: {', '.join(contract.exported_node_ids)}")
        lines.extend(f"- System caveat reference: `{ref}`" for ref in capsule.system_caveat_refs)
    return {
        "canvas_id": canvas.id,
        "filename": f"{safe_download_stem(canvas.title, canvas.id)}.md",
        "markdown": "\n".join(lines).rstrip() + "\n",
        "mermaid": mermaid,
        "node_count": len(nodes),
        "edge_count": edge_count,
    }


def _excluded(name: str) -> bool:
    return name in _EXCLUDED or name.endswith((".db-wal", ".db-shm"))


def _is_regular(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def _workspace_files(workspace_dir: Path) -> Iterator[Path]:
    for path in (workspace_dir / "workspace.json", workspace_dir / "MEMORY.md"):
        if _is_regular(path):
            yield path
    for directory in sorted(_DATA_DIRS):
        root = workspace_dir / directory
        if root.is_symlink():
            continue
        for folder, subdirs, filenames in os.walk(root, followlinks=False):
            subdirs[:] = sorted(name for name in subdirs if not _excluded(name))
            for name in sorted(filenames):
                path = Path(folder) / name
                if not _excluded(name) and _is_regular(path):
                    yield path


def create_workspace_backup_zip(
    workspace: MemCanvasWorkspace,
    workspace_dir: Path,
    *,
    extra_databases: dict[str, Any] | None = None,
) -> bytes:
    """Snapshot the live database and collect portable workspace files."""
    output = io.BytesIO()
    extras = (
        extra_databases
        if extra_databases is not None
        else (getattr(workspace, "extra_backup_databases", None) or {})
    )
    with TemporaryDirectory(prefix="memcanvas-backup-") as temp:
        db_path = Path(temp) / "memcanvas.db"
        workspace.store.backup_to(db_path)
        extra_paths = {name: Path(temp) / name for name in extras}
        for name, store in extras.items():
            store.backup_to(extra_paths[name])
        files = list(_workspace_files(workspace_dir))
        manifest = {
            "version": 1,
            "created_at": datetime.now(UTC).isoformat(),
            "workspace": workspace_dir.name,
            "files": [
                "memcanvas.db",
                *extra_paths,
                *(p.relative_to(workspace_dir).as_posix() for p in files),
            ],
        }
        with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("backup_manifest.json", json.dumps(manifest, ensure_ascii=False))
            archive.write(db_path, "memcanvas.db")
            for name, path in extra_paths.items():
                archive.write(path, name)
            for path in files:
                archive.write(path, path.relative_to(workspace_dir).as_posix())
    return output.getvalue()


def _archive_members(
    archive: zipfile.ZipFile,
    max_bytes: int,
    max_entries: int,
    extra_root_files: set[str] = frozenset(),
) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    entries = archive.infolist()
    if len(entries) > max_entries or sum(item.file_size for item in entries) > max_bytes:
        raise InvalidReferenceError("Workspace backup exceeds the ZIP entry or size limit.")
    allowed_roots = _ROOT_FILES | extra_root_files

    paths: dict[str, bool] = {}
    directories: dict[str, PurePosixPath] = {}
    members = []
    for item in entries:
        name = item.orig_filename
        is_dir = item.is_dir()
        parts = (name.removesuffix("/") if is_dir else name).split("/")
        if (
            len(name.encode("utf-8")) > 4096
            or not all(parts)
            or any(
                part in {".", ".."}
                or part.endswith((".", " "))
                or _WINDOWS_RESERVED.match(part)
                or len(part.encode("utf-8")) > 255
                for part in parts
            )
            or re.search(r'[\\:\x00-\x1f\x7f<>?"|*]', name)
        ):
            raise InvalidReferenceError("Workspace backup contains an unsafe path.")
        if item.flag_bits & 1 or item.compress_type not in (
            zipfile.ZIP_STORED,
            zipfile.ZIP_DEFLATED,
        ):
            raise InvalidReferenceError("Workspace backup contains an unsupported ZIP entry.")
        mode = stat.S_IFMT(item.external_attr >> 16)
        if mode not in (0, stat.S_IFDIR if is_dir else stat.S_IFREG):
            raise PermissionDeniedError(message="Workspace backup contains a special file.")
        root = parts[0]
        if (
            root not in _DATA_DIRS
            and (root not in allowed_roots or len(parts) != 1 or is_dir)
            or root in _DATA_DIRS
            and len(parts) == 1
            and not is_dir
            or any(_excluded(part) for part in parts)
        ):
            raise InvalidReferenceError("Workspace backup contains an unsupported path.")

        path = PurePosixPath(*parts)
        key = _portable_path_key(path)
        if key in paths:
            raise InvalidReferenceError("Workspace backup contains duplicate paths.")
        paths[key] = is_dir
        members.append((item, path))
        implied = (path, *path.parents) if is_dir else path.parents
        for parent in implied:
            known = directories.setdefault(_portable_path_key(parent), parent)
            if known != parent:
                raise InvalidReferenceError("Workspace backup contains conflicting directories.")

    if any(key in directories and not is_dir for key, is_dir in paths.items()):
        raise InvalidReferenceError("Workspace backup contains conflicting paths.")
    if "memcanvas.db" not in paths:
        raise InvalidReferenceError("Workspace backup is missing memcanvas.db.")
    return members


def _portable_path_key(path: PurePosixPath) -> str:
    return unicodedata.normalize("NFC", path.as_posix()).casefold()


def _validate_database(
    path: Path,
    extra_allowed_triggers: dict[str, str] | None = None,
    extra_allowed_views: dict[str, str] | None = None,
) -> dict[str, int]:
    with path.open("rb") as stream:
        if stream.read(len(_SQLITE_HEADER)) != _SQLITE_HEADER:
            raise InvalidReferenceError("Workspace backup contains an invalid SQLite database.")
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
        objects = conn.execute("SELECT name, type, sql FROM sqlite_schema").fetchall()
        tables = {name for name, kind, _ in objects if kind == "table"}
        if not _CORE_TABLES.keys() <= tables:
            raise InvalidReferenceError("The SQLite file is not a MemCanvas database.")
        triggers = {**(extra_allowed_triggers or {}), **dict(allowed_triggers())}
        for name, kind, sql in objects:
            if kind in ("trigger", "view"):
                allowed = triggers if kind == "trigger" else (extra_allowed_views or {})
                if allowed.get(name) != " ".join((sql or "").split()):
                    raise InvalidReferenceError("The SQLite file is not a MemCanvas database.")
        for table, required_columns in _CORE_TABLES.items():
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            if not required_columns <= columns:
                raise InvalidReferenceError("The SQLite file is not a MemCanvas database.")
    with MemCanvasWorkspace(path) as workspace:
        if not workspace.store.check_integrity():
            raise InvalidReferenceError("Workspace database failed its integrity check.")
        return {
            "canvas_count": len(workspace.store.list_canvases()),
            "capsule_count": len(workspace.store.list_capsules()),
        }


@contextmanager
def stage_workspace_backup(
    zip_bytes: bytes,
    staging_parent: Path,
    *,
    max_uncompressed_bytes: int = MAX_BACKUP_BYTES,
    max_entries: int = MAX_BACKUP_ENTRIES,
    extra_allowed_triggers: dict[str, str] | None = None,
    extra_allowed_views: dict[str, str] | None = None,
    extra_root_validators: dict[str, Callable[[Path], None]] | None = None,
) -> Iterator[tuple[Path, dict[str, int]]]:
    """Extract and validate in isolation before allowing a workspace to adopt the files."""
    with TemporaryDirectory(prefix=".memcanvas-restore-", dir=staging_parent) as temp:
        staging, count = Path(temp) / "workspace", 0
        staging.mkdir()
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
                members = _archive_members(
                    archive, max_uncompressed_bytes, max_entries, set(extra_root_validators or ())
                )
                for item, path in members:
                    destination = staging.joinpath(*path.parts)
                    if item.is_dir():
                        destination.mkdir(parents=True, exist_ok=True)
                        continue
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(item) as source, destination.open("xb") as output:
                        shutil.copyfileobj(source, output)
                    count += 1
            summary = _validate_database(
                staging / "memcanvas.db", extra_allowed_triggers, extra_allowed_views
            )
            for name, validator in (extra_root_validators or {}).items():
                if (staging / name).is_file():
                    validator(staging / name)
            read_workspace_meta(staging)
        except (
            zipfile.BadZipFile,
            sqlite3.Error,
            ValueError,
            RuntimeError,
            NotImplementedError,
            EOFError,
            zlib.error,
            OSError,
        ) as exc:
            raise InvalidReferenceError("Workspace backup is invalid or corrupted.") from exc
        yield staging, {"file_count": count, **summary}


def restore_workspace_backup_zip(
    zip_bytes: bytes,
    target_dir: Path,
    *,
    max_uncompressed_bytes: int = MAX_BACKUP_BYTES,
    max_entries: int = MAX_BACKUP_ENTRIES,
    extra_allowed_triggers: dict[str, str] | None = None,
    extra_allowed_views: dict[str, str] | None = None,
    extra_root_validators: dict[str, Callable[[Path], None]] | None = None,
) -> dict[str, Any]:
    """Restore into a new workspace directory with a single rename after validation."""
    target, parent = target_dir.absolute(), target_dir.absolute().parent
    while not parent.exists():
        parent = parent.parent
    with stage_workspace_backup(
        zip_bytes,
        parent,
        max_uncompressed_bytes=max_uncompressed_bytes,
        max_entries=max_entries,
        extra_allowed_triggers=extra_allowed_triggers,
        extra_allowed_views=extra_allowed_views,
        extra_root_validators=extra_root_validators,
    ) as (staging, summary):
        if target.exists() or target.is_symlink():
            raise InvalidReferenceError("Restore target already exists.")
        target.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(target)
        return {"workspace_dir": str(target.resolve()), **summary}
