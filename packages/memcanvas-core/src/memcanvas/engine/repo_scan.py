from __future__ import annotations

import os
from collections import Counter
from contextlib import suppress
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TypedDict

from memcanvas.engine.project_files import root_gitignore

_IGNORED_DIRS = {
    ".cache",
    ".git",
    ".memcanvas",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "target",
    "workspaces",
}
_DEFAULT_IGNORED_GLOBS = [f"{name}/**" for name in sorted(_IGNORED_DIRS - {"workspaces"})]
_MANIFESTS = {"pyproject.toml", "package.json", "Cargo.toml", "go.mod", "README.md"}
_DOCUMENT_SUFFIXES = {".md", ".markdown", ".mdx", ".rst", ".txt", ".adoc"}
_ASSET_SUFFIXES = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".webp",
    ".gif",
    ".docx",
    ".xlsx",
    ".pptx",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".csv",
    ".tsv",
}
_PACKAGE_DIRS = {"apps", "crates", "packages", "services"}
_SOURCE_CONTAINERS = {"src", "lib", "app", "internal", "cmd"}
_LANGUAGES = {
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".css": "CSS",
    ".dart": "Dart",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".go": "Go",
    ".html": "HTML",
    ".java": "Java",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".kt": "Kotlin",
    ".lua": "Lua",
    ".php": "PHP",
    ".py": "Python",
    ".rb": "Ruby",
    ".rs": "Rust",
    ".scala": "Scala",
    ".sh": "Shell",
    ".sql": "SQL",
    ".svelte": "Svelte",
    ".swift": "Swift",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".vue": "Vue",
}
_ENTRY_STEMS = {"__init__", "__main__", "app", "cli", "index", "lib", "main", "server"}
_SCAN_SUFFIXES = _LANGUAGES.keys() | _DOCUMENT_SUFFIXES | _ASSET_SUFFIXES


class _ModuleScan(TypedDict):
    path: str
    entry_files: list[str]


class _RepositoryScan(TypedDict):
    manifests: list[str]
    documents: list[str]
    language_counts: dict[str, int]
    modules: list[_ModuleScan]
    root_entry_files: list[str]
    scanned_file_count: int
    truncated: bool
    is_empty_project: bool


def _is_ignored(path: str, globs: list[str]) -> bool:
    return any(fnmatchcase(path, glob) or path == glob.removesuffix("/**") for glob in globs)


def _entry_files(paths: list[str]) -> list[str]:
    return sorted(
        paths, key=lambda path: (Path(path).stem.lower() not in _ENTRY_STEMS, path.count("/"), path)
    )[:3]


def scan_repository(
    repo_root: Path,
    *,
    max_files: int = 300,
    ignored_globs: list[str] | None = None,
) -> _RepositoryScan:
    """Summarize source, document, and asset paths in a local project."""
    repo_root = repo_root.resolve()
    globs = ignored_globs or []
    git_ignored = root_gitignore(repo_root)
    files: list[str] = []
    truncated = False
    for current, dirs, names in os.walk(repo_root, followlinks=False):
        directory = Path(current)
        dirs[:] = [
            name
            for name in sorted(dirs)
            if name not in _IGNORED_DIRS
            and (directory / name).relative_to(repo_root).as_posix() != "experiments/runs"
            and not _is_ignored((directory / name).relative_to(repo_root).as_posix(), globs)
            and not git_ignored(
                (directory / name).relative_to(repo_root).as_posix(), directory=True
            )
        ]
        for name in sorted(names):
            path = directory / name
            relative = path.relative_to(repo_root).as_posix()
            if relative in {"MEMCANVAS.md", ".mcp.json"}:
                continue
            if path.is_symlink() or _is_ignored(relative, globs) or git_ignored(relative):
                continue
            if name not in _MANIFESTS and path.suffix.lower() not in _SCAN_SUFFIXES:
                continue
            with suppress(OSError, RuntimeError):
                target = path.resolve()
                if target.is_relative_to(repo_root) and target.is_file():
                    if len(files) >= max_files:
                        truncated = True
                        break
                    files.append(relative)
        if truncated:
            break

    manifests: list[str] = []
    documents: list[str] = []
    languages: Counter[str] = Counter()
    groups: dict[str, list[str]] = {}
    root_files: list[str] = []
    # Detect single-package wrappers like `src/my_pkg/api/...` so they expand to sub-modules.
    nested_source_depth: dict[str, int] = {}
    for container in _SOURCE_CONTAINERS:
        second_dirs = {
            path.split("/")[1]
            for path in files
            if path.startswith(f"{container}/")
            and len(path.split("/")) > 2
            and _LANGUAGES.get(Path(path).suffix.lower()) is not None
        }
        if len(second_dirs) == 1:
            sole = next(iter(second_dirs))
            third_dirs = {
                path.split("/")[2]
                for path in files
                if path.startswith(f"{container}/{sole}/")
                and len(path.split("/")) > 3
                and _LANGUAGES.get(Path(path).suffix.lower()) is not None
            }
            if len(third_dirs) >= 2:
                nested_source_depth[container] = 3

    for path in files:
        parts = path.split("/")
        language = _LANGUAGES.get(Path(path).suffix.lower())
        if language is None:
            if parts[-1] in _MANIFESTS:
                manifests.append(path)
            else:
                if Path(path).suffix.lower() in _DOCUMENT_SUFFIXES:
                    documents.append(path)
                continue
        else:
            languages[language] += 1
        if len(parts) == 1:
            if language is not None:
                root_files.append(path)
            continue
        if language is None and parts[-1] == "README.md":
            continue
        if parts[0] in _PACKAGE_DIRS and len(parts) > 2:
            depth = 2
        elif parts[0] in nested_source_depth and len(parts) > 3:
            depth = 3
        elif parts[0] in _SOURCE_CONTAINERS and len(parts) > 2:
            depth = 2
        else:
            depth = 1
        entries = groups.setdefault("/".join(parts[:depth]), [])
        if language is not None:
            entries.append(path)

    modules: list[_ModuleScan] = [
        {"path": path, "entry_files": _entry_files(groups[path])}
        for path in sorted(
            groups,
            key=lambda path: (
                not bool(groups[path]),
                path.split("/")[0] not in (_PACKAGE_DIRS | _SOURCE_CONTAINERS),
                path,
            ),
        )[:12]
    ]
    return {
        "manifests": manifests,
        "documents": documents,
        "language_counts": dict(sorted(languages.items())),
        "modules": modules,
        "root_entry_files": _entry_files(root_files),
        "scanned_file_count": len(files),
        "truncated": truncated,
        "is_empty_project": not files and not truncated,
    }
