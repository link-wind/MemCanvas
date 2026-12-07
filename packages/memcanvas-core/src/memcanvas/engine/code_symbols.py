"""Deterministic source symbols and repository-local import relationships."""

from __future__ import annotations

import ast
import io
import os
import re
import stat
import tokenize
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import BaseModel, Field

from memcanvas.engine.project_files import root_gitignore

_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs")
_LANGUAGES = dict.fromkeys(_JS_EXTENSIONS, "typescript")
_LANGUAGES.update({
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".py": "python", ".rs": "rust", ".go": "go",
})
_IGNORED_PARTS = frozenset({
    ".git", ".hg", ".svn", ".memcanvas", "node_modules", ".venv", "venv", "dist", "target", "build",
    "__pycache__", ".cache", ".next", ".nuxt", ".pytest_cache", ".ruff_cache", ".mypy_cache",
    "coverage", "vendor",
})


class SymbolDef(BaseModel):
    name: str
    kind: str
    file_path: str
    line_start: int
    line_end: int
    parent: str | None = None


class FileSymbolSummary(BaseModel):
    file_path: str
    language: str
    symbols: list[SymbolDef] = Field(default_factory=list)
    imports: list[str] = Field(default_factory=list)
    raw_imports: list[str] = Field(default_factory=list)


def _repo_path(root: Path, rel_path: str) -> Path:
    relative = Path(rel_path)
    if not rel_path or relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Expected a repository-relative path: {rel_path}")
    try:
        path = (root / relative).resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Cannot resolve repository path: {rel_path}") from exc
    if not path.is_relative_to(root):
        raise ValueError(f"Path escapes repository: {rel_path}")
    return path


def _source_candidate(
    root: Path, candidate: Path, *, directory: bool = False
) -> Path | None:
    try:
        path = candidate.resolve()
        if not path.is_relative_to(root):
            return None
        if _IGNORED_PARTS.intersection(path.relative_to(root).parts):
            return None
        exists = path.is_dir() if directory else path.is_file()
        return path if exists else None
    except (OSError, RuntimeError):
        return None


def _first_source(root: Path, candidates: Iterator[Path]) -> Iterator[Path]:
    for candidate in candidates:
        if (path := _source_candidate(root, candidate)) is not None:
            yield path
            return


def _read_bytes(root: Path, path: Path) -> bytes:
    """Open the resolved file beneath a pinned root without following replacement symlinks."""
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        return _repo_path(root, path.relative_to(root).as_posix()).read_bytes()
    nofollow = os.O_NOFOLLOW
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | nofollow
    *directories, name = path.relative_to(root).parts
    current_fd = os.open(root, directory_flags)
    try:
        for directory in directories:
            child_fd = os.open(directory, directory_flags, dir_fd=current_fd)
            os.close(current_fd)
            current_fd = child_fd
        fd = os.open(name, os.O_RDONLY | nofollow | os.O_NONBLOCK, dir_fd=current_fd)
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise OSError(f"Not a regular file: {path}")
            return source.read()
    finally:
        os.close(current_fd)


class _PythonSymbols(ast.NodeVisitor):
    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.symbols: list[SymbolDef] = []
        self.imports: list[tuple[int, str, str | None]] = []
        self.parents: list[tuple[str, str]] = []

    def _visit_symbol(
        self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef, kind: str
    ) -> None:
        parent = self.parents[-1][0] if self.parents else None
        name = f"{parent}.{node.name}" if parent else node.name
        self.symbols.append(SymbolDef(
            name=name, kind=kind, file_path=self.file_path, parent=parent,
            line_start=node.lineno, line_end=node.end_lineno or node.lineno,
        ))
        self.parents.append((name, kind))
        self.generic_visit(node)
        self.parents.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_symbol(node, "class")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        method = self.parents and self.parents[-1][1] == "class"
        self._visit_symbol(node, "method" if method else "function")

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        method = self.parents and self.parents[-1][1] == "class"
        self._visit_symbol(node, "async_method" if method else "async_function")

    def visit_Import(self, node: ast.Import) -> None:
        self.imports.extend((0, alias.name, None) for alias in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.imports.extend((node.level, node.module or "", alias.name) for alias in node.names)


def _ancestors(root: Path, path: Path) -> list[Path]:
    return [parent for parent in path.parents if parent.is_relative_to(root)]


def _python_import(
    root: Path, path: Path, level: int, module: str, member: str | None
) -> Iterator[Path]:
    ancestors = _ancestors(root, path)
    if level:
        bases = ancestors[level - 1:level]
    else:
        bases = list(
            dict.fromkeys([root, root / "src", *ancestors, *(p / "src" for p in ancestors)])
        )
    segments = module.split(".") if module else []
    targets = []
    if member and member != "*":
        targets.append([*segments, member])
    if segments or level:
        targets.append(segments)
    candidates = (
        candidate for target in targets for base in bases
        for stem in [base.joinpath(*target)]
        for candidate in (stem / "__init__.py", stem.with_suffix(".py"))
    )
    yield from _first_source(root, candidates)


def _extract_python(root: Path, path: Path, raw: bytes, summary: FileSymbolSummary) -> list[Path]:
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        tree = ast.parse(raw.decode(encoding), filename=summary.file_path)
    except (LookupError, SyntaxError, UnicodeError, ValueError):
        return []
    visitor = _PythonSymbols(summary.file_path)
    visitor.visit(tree)
    summary.symbols = visitor.symbols
    imports = []
    for level, module, member in visitor.imports:
        qualified = ".".join(filter(None, (module, member)))
        summary.raw_imports.append("." * level + qualified)
        imports.extend(_python_import(root, path, level, module, member))
    return imports


_COMMENTS_AND_STRINGS = re.compile(
    r'(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)|'
    r"""(?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\[\s\S]|[^`\\])*`)"""
)
_JS_DECLARATIONS = re.compile(
    r"^[ \t]*(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:abstract\s+)?"
    r"(?P<kind>class|interface|type|enum|(?:async\s+)?function)\s*\*?\s+"
    r"(?P<name>[\w$]+)"
    r"|^[ \t]*export\s+(?:declare\s+)?(?P<const>const)\s+(?P<binding>[\w$]+)",
    re.MULTILINE,
)
_JS_IMPORTS = re.compile(
    r"""\b(?:(?:import|export)\s+(?:[\w$*{},\s]+?\bfrom\s+)?|"""
    r"""(?:require|import)\s*\(\s*)(?P<quote>['"])(?P<path>[^'"\r\n]+)(?P=quote)"""
)
_RUST_DECLARATIONS = re.compile(
    r"^[ \t]*(?:pub(?:\([^\n)]*\))?\s+)?"
    r"(?:(?:async|unsafe|const|extern)\s+)*"
    r"(?P<kind>fn|struct|enum|trait)\s+(?P<name>\w+)"
    r"|^[ \t]*(?:unsafe\s+)?(?P<impl>impl)\b(?:\s*<[^\n]*?>)?\s+"
    r"(?:(?:\w+::)*\w+(?:<[^\n]*?>)?\s+for\s+)?(?:\w+::)*(?P<target>\w+)",
    re.MULTILINE,
)
_RUST_IMPORTS = re.compile(
    r"\buse\s+(?P<use>(?:crate|self|super)::[^;]+);|\bmod\s+(?P<mod>\w+)\s*;"
)
_GO_DECLARATIONS = re.compile(
    r"^[ \t]*(?P<kind>func|type)\s+(?:\(\s*\w+\s+\*?(?P<receiver>\w+)"
    r"(?:\[[^\]]+\])?\s*\)\s*)?(?P<name>\w+)",
    re.MULTILINE,
)
_GO_IMPORTS = re.compile(
    r'\bimport\s*(?:\((?P<group>[^)]*)\)|(?:[.\w]+\s+)?"(?P<single>[^"\n]+)")'
)


def _masked_source(text: str, *, keep_strings: bool = False) -> str:
    def mask(match: re.Match[str]) -> str:
        if keep_strings and match.lastgroup == "string":
            return match[0]
        return re.sub(r"[^\r\n]", " ", match[0])

    return _COMMENTS_AND_STRINGS.sub(mask, text)


def _brace_ends(code: str) -> dict[int, int]:
    stack: list[int] = []
    ends: dict[int, int] = {}
    for i, char in enumerate(code):
        if char == "{":
            stack.append(i)
        elif char == "}" and stack:
            ends[stack.pop()] = i
    return ends


def _definition_end(code: str, start: int, braces: dict[int, int]) -> int:
    nesting = 0
    for index in range(start, len(code)):
        char = code[index]
        if char in "([":
            nesting += 1
        elif char in ")]":
            nesting -= 1
        elif nesting == 0:
            if char == "{":
                return braces.get(index, index)
            if char == ";":
                return index
            if char == "\n":
                prefix = code[start:index].rstrip()
                rest = code[index + 1:].lstrip()
                if not prefix.endswith(("=", "=>", ",")) and not rest.startswith(("{", "where ")):
                    return index
    return max(start, len(code) - 1)


def _brace_symbols(
    code: str, file_path: str, pattern: re.Pattern[str]
) -> Iterator[SymbolDef]:
    braces = _brace_ends(code)
    for match in pattern.finditer(code):
        fields = match.groupdict()
        name = fields.get("name") or fields.get("target") or fields.get("binding")
        kind = fields.get("kind") or fields.get("impl") or "const"
        parent = fields.get("receiver")
        end = _definition_end(code, match.end(), braces)
        if kind == "const" and "=>" in code[match.end():end + 1]:
            kind = "function"
        if parent:
            name, kind = f"{parent}.{name}", "method"
        if name is not None:
            yield SymbolDef(
                name=name, kind="_".join(kind.split()), file_path=file_path, parent=parent,
                line_start=code.count("\n", 0, match.start()) + 1,
                line_end=code.count("\n", 0, end) + 1,
            )


def _javascript_import(root: Path, path: Path, specifier: str) -> Iterator[Path]:
    if not specifier.startswith(("./", "../")):
        return
    target = path.parent / specifier
    candidates = [target] if target.suffix in _JS_EXTENSIONS else []
    if target.suffix in (".js", ".jsx", ".mjs"):
        for extension in (".ts", ".tsx", ".mts"):
            candidates.append(target.with_suffix(extension))
    candidates.extend(Path(f"{target}{extension}") for extension in _JS_EXTENSIONS)
    candidates.extend(target / f"index{extension}" for extension in _JS_EXTENSIONS)
    yield from _first_source(root, iter(candidates))


def _rust_use_paths(expression: str, prefix: str = "") -> Iterator[str]:
    head, brace, tail = expression.strip().partition("{")
    if not brace:
        path = re.split(r"\s+as\s+", head, maxsplit=1)[0].strip().removesuffix("::*")
        if path:
            yield (prefix + path).removesuffix("::self")
        return
    depth = 0
    start = 0
    for index, char in enumerate(tail):
        if depth == 0 and char in ",}":
            yield from _rust_use_paths(tail[start:index], prefix + head.strip())
            start = index + 1
            if char == "}":
                return
        depth += (char == "{") - (char == "}")


def _rust_module_root(root: Path, path: Path) -> Path:
    for parent in _ancestors(root, path):
        if any(_source_candidate(root, parent / name) for name in ("lib.rs", "main.rs")):
            return parent
    return _source_candidate(root, root / "src", directory=True) or root


def _rust_module_files(base: Path) -> Iterator[Path]:
    yield base.with_suffix(".rs")
    yield base / "mod.rs"


def _rust_import(root: Path, path: Path, specifier: str, *, is_mod: bool) -> Iterator[Path]:
    local = path.parent if path.stem in {"lib", "main", "mod"} else path.with_suffix("")
    if is_mod:
        yield from _first_source(root, _rust_module_files(local / specifier))
        return
    parts = [part.strip() for part in specifier.split("::")]
    base = _rust_module_root(root, path) if parts.pop(0) == "crate" else local
    if specifier.startswith("super::"):
        base = local.parent
        while parts and parts[0] == "super":
            base = base.parent
            parts.pop(0)
    candidates = (
        file for size in range(len(parts), 0, -1)
        for file in _rust_module_files(base.joinpath(*parts[:size]))
    )
    yield from _first_source(root, candidates)


def _go_module(root: Path, path: Path) -> tuple[Path, str]:
    for parent in _ancestors(root, path):
        module_file = _source_candidate(root, parent / "go.mod")
        if module_file is not None:
            try:
                config = _read_bytes(root, module_file).decode("utf-8")
            except (OSError, UnicodeError):
                continue
            if match := re.search(r'^\s*module\s+"?([^"\s]+)', config, re.MULTILINE):
                return parent, match[1]
    return root, ""


def _go_import(
    root: Path, path: Path, specifier: str, module: tuple[Path, str]
) -> Iterator[Path]:
    module_dir, name = module
    if specifier.startswith(("./", "../")):
        target = path.parent / specifier
    elif name and specifier == name:
        target = module_dir
    elif name and specifier.startswith(f"{name}/"):
        target = module_dir / specifier.removeprefix(f"{name}/")
    elif not name:
        target = root / specifier
    else:
        return
    directory = _source_candidate(root, target, directory=True)
    if directory is not None:
        for candidate in sorted(directory.glob("*.go")):
            if not candidate.name.endswith("_test.go"):
                if resolved := _source_candidate(root, candidate):
                    yield resolved


def _extract_brace_language(
    root: Path, path: Path, text: str, summary: FileSymbolSummary
) -> list[Path]:
    language = summary.language
    code = _masked_source(text)
    imports: list[Path] = []
    if language in {"typescript", "javascript"}:
        declarations = _JS_DECLARATIONS
        for match in _JS_IMPORTS.finditer(_masked_source(text, keep_strings=True)):
            if code[match.start()].isspace():
                continue
            specifier = match["path"]
            summary.raw_imports.append(specifier)
            imports.extend(_javascript_import(root, path, specifier))
    elif language == "rust":
        declarations = _RUST_DECLARATIONS
        for match in _RUST_IMPORTS.finditer(code):
            specifiers = [match["mod"]] if match["mod"] else _rust_use_paths(match["use"])
            for specifier in specifiers:
                summary.raw_imports.append(specifier)
                imports.extend(_rust_import(root, path, specifier, is_mod=bool(match["mod"])))
    else:
        declarations = _GO_DECLARATIONS
        module = _go_module(root, path)
        for match in _GO_IMPORTS.finditer(_masked_source(text, keep_strings=True)):
            if code[match.start()].isspace():
                continue
            specifiers = [match["single"]] if match["single"] else re.findall(
                r'"([^"\n]+)"', match["group"]
            )
            for specifier in specifiers:
                summary.raw_imports.append(specifier)
                imports.extend(_go_import(root, path, specifier, module))
    summary.symbols = list(_brace_symbols(code, summary.file_path, declarations))
    return imports


def extract_file_symbols(repo_root: Path, rel_path: str) -> FileSymbolSummary:
    """Read one supported file and resolve its imports to repository-relative paths."""
    root = repo_root.resolve()
    path = _repo_path(root, rel_path)
    relative = Path(rel_path).as_posix()
    summary = FileSymbolSummary(file_path=relative, language=_LANGUAGES.get(path.suffix, "unknown"))
    if summary.language == "unknown" or _IGNORED_PARTS.intersection(path.relative_to(root).parts):
        return summary
    try:
        raw = _read_bytes(root, path)
    except OSError:
        return summary
    if summary.language == "python":
        imports = _extract_python(root, path, raw, summary)
    else:
        imports = _extract_brace_language(root, path, raw.decode("utf-8", "replace"), summary)
    summary.raw_imports = list(dict.fromkeys(summary.raw_imports))
    summary.imports = sorted({
        imported.relative_to(root).as_posix() for imported in imports if imported != path
    })
    return summary


def _ignored(path: str, patterns: Sequence[str]) -> bool:
    return bool(_IGNORED_PARTS.intersection(PurePosixPath(path).parts)) or any(
        fnmatchcase(path, pattern) or fnmatchcase(path, pattern.removeprefix("**/"))
        for glob in patterns if (pattern := glob.rstrip("/"))
    )


def _source_files(
    root: Path, patterns: Sequence[str], git_ignored: Callable[..., bool]
) -> Iterator[str]:
    for dirpath, dirs, files in os.walk(root, followlinks=False):
        directory = Path(dirpath)
        dirs[:] = sorted(
            name for name in dirs
            if not _ignored((directory / name).relative_to(root).as_posix(), patterns)
            and not git_ignored((directory / name).relative_to(root).as_posix(), directory=True)
            and not (directory / name).is_symlink()
        )
        for name in sorted(files):
            candidate = directory / name
            relative = candidate.relative_to(root).as_posix()
            if (
                candidate.suffix in _LANGUAGES
                and not _ignored(relative, patterns)
                and not git_ignored(relative)
                and not candidate.is_symlink()
                and candidate.is_file()
            ):
                yield relative


def build_repo_symbol_graph(
    repo_root: Path, *, ignored_globs: Sequence[str] | None = None, max_files: int = 500
) -> dict[str, Any]:
    """Index up to max_files source files and build adjacency in both directions."""
    if max_files < 0:
        raise ValueError("max_files must be non-negative")
    root = repo_root.resolve()
    patterns = ignored_globs or ()
    git_ignored = root_gitignore(root)
    files: dict[str, FileSymbolSummary] = {}
    truncated = False
    for relative in _source_files(root, patterns, git_ignored):
        if len(files) >= max_files:
            truncated = True
            break
        files[relative] = extract_file_symbols(root, relative)

    importers: dict[str, list[str]] = {}
    for relative, summary in sorted(files.items()):
        summary.imports = [
            target for target in summary.imports
            if not _ignored(target, patterns) and not git_ignored(target)
        ]
        for target in summary.imports:
            importers.setdefault(target, []).append(relative)
    return {
        "repo_root": str(root),
        "files": {path: summary.model_dump() for path, summary in sorted(files.items())},
        "importers": dict(sorted(importers.items())),
        "total_files_indexed": len(files),
        "total_symbols": sum(len(summary.symbols) for summary in files.values()),
        "truncated": truncated,
    }


def reverse_import_distances(
    importers: Mapping[str, list[str]], source: str, *, max_depth: int | None = None
) -> dict[str, int]:
    """Return the shortest reverse import distance from a file to each dependent file."""
    distances = {source: 0}
    pending = deque([source])
    while pending:
        path = pending.popleft()
        depth = distances[path]
        if max_depth is not None and depth >= max_depth:
            continue
        for importer in importers.get(path, ()):
            if importer not in distances:
                distances[importer] = depth + 1
                pending.append(importer)
    del distances[source]
    return distances


def query_symbol_impact(
    repo_root: Path,
    *,
    file_path: str | None = None,
    symbol_name: str | None = None,
    ignored_globs: Sequence[str] | None = None,
    max_depth: int = 2,
) -> dict[str, Any]:
    """Find exact or unqualified symbol matches and walk their reverse import edges."""
    if max_depth < 0:
        raise ValueError("max_depth must be non-negative")
    root = repo_root.resolve()
    if file_path is not None:
        file_path = _repo_path(root, file_path).relative_to(root).as_posix()
    graph = build_repo_symbol_graph(root, ignored_globs=ignored_globs)
    files = graph["files"]
    candidates = [file_path] if file_path is not None else list(files)
    matched = [
        symbol for path in candidates for symbol in files.get(path, {}).get("symbols", ())
        if symbol_name is None or symbol_name in (symbol["name"], symbol["name"].rsplit(".", 1)[-1])
    ]
    if file_path is not None:
        seeds = {file_path} if file_path in files or file_path in graph["importers"] else set()
    else:
        seeds = {symbol["file_path"] for symbol in matched} if symbol_name is not None else set()

    direct_imports = {target for seed in seeds for target in files.get(seed, {}).get("imports", ())}
    direct_importers: set[str] = set()
    transitive_importers: set[str] = set()
    for seed in seeds:
        for path, depth in reverse_import_distances(
            graph["importers"], seed, max_depth=max_depth
        ).items():
            (direct_importers if depth == 1 else transitive_importers).add(path)
    direct_importers.difference_update(seeds)
    return {
        "repo_root": graph["repo_root"],
        "file_path": file_path,
        "symbol_name": symbol_name,
        "matched_symbols": matched,
        "direct_imports": sorted(direct_imports),
        "direct_importers": sorted(direct_importers),
        "transitive_importers": sorted(transitive_importers - seeds - direct_importers),
        "affected_files": sorted(seeds | direct_importers | transitive_importers),
        "total_files_indexed": graph["total_files_indexed"],
        "total_symbols": graph["total_symbols"],
        "truncated": graph["truncated"],
    }
