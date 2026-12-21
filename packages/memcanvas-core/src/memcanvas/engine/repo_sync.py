"""Workspace repository binding, deterministic canvas seeding, and code drift sync."""

from .repo_binding import (
    RepoBindingConfig,
    bind_workspace_repo,
    read_workspace_meta,
    write_workspace_meta,
)
from .repo_diff import inspect_git_diff, inspect_git_status
from .repo_drift import analyze_canvas_drift, refresh_canvas_code_refs
from .repo_files import _inspection_path, checkout_reference, inspect_repo_files
from .repo_git import _is_git_repo, checkout_environment
from .repo_onboarding import _infer_blueprint_zone, _resolve_mcp_command
from .repo_references import get_repo_status, trace_bound_canvas_node_impact
from .repo_scan import scan_repository
from .repo_seed import init_canvas_from_repo
from .repo_workspace import (
    PROJECT_WORKSPACE_DIRNAME,
    ensure_project_workspace_gitignore,
    find_bound_workspace,
    find_git_repo_root,
    find_project_workspace,
    init_project_workspace,
    resolve_isolated_repo_workspace,
)

__all__ = [
    "PROJECT_WORKSPACE_DIRNAME",
    "RepoBindingConfig",
    "_infer_blueprint_zone",
    "_inspection_path",
    "_is_git_repo",
    "_resolve_mcp_command",
    "analyze_canvas_drift",
    "bind_workspace_repo",
    "checkout_environment",
    "checkout_reference",
    "ensure_project_workspace_gitignore",
    "find_bound_workspace",
    "find_git_repo_root",
    "find_project_workspace",
    "get_repo_status",
    "init_canvas_from_repo",
    "init_project_workspace",
    "inspect_git_diff",
    "inspect_git_status",
    "inspect_repo_files",
    "read_workspace_meta",
    "refresh_canvas_code_refs",
    "resolve_isolated_repo_workspace",
    "scan_repository",
    "trace_bound_canvas_node_impact",
    "write_workspace_meta",
]
