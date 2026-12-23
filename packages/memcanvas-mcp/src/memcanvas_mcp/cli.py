"""CLI entrypoint for launching the MemCanvas MCP stdio server."""

from __future__ import annotations

import argparse
import os
import sys
from io import TextIOWrapper
from pathlib import Path
from typing import Literal

from memcanvas.engine.repo_sync import (
    bind_workspace_repo,
    find_bound_workspace,
    find_git_repo_root,
    find_project_workspace,
    read_workspace_meta,
    resolve_isolated_repo_workspace,
)

from memcanvas_mcp.server import MemCanvasMCPServer


def resolve_default_workspace(
    cwd: Path | None = None,
    *,
    workspaces_root: Path | None = None,
) -> Path:
    """Resolve the active workspace for `cwd` without polluting default_workspace.

    Resolution order:
    1. Co-located `<project>/.memcanvas/` walking upward from `cwd`.
    2. Existing workspace under `~/.memcanvas/*` whose `workspace.json` `repo.root` encloses `cwd`.
    3. Deterministic isolated workspace `~/.memcanvas/<repo-slug>` if `cwd` is inside a Git repo.
    4. Fallback `~/.memcanvas/default_workspace` for non-repository directories.
    """
    start = (cwd or Path.cwd()).expanduser().resolve()
    root = (
        workspaces_root.expanduser().resolve()
        if workspaces_root is not None
        else Path(
            os.environ.get("MEMCANVAS_WORKSPACES_ROOT") or (Path.home() / ".memcanvas")
        ).expanduser().resolve()
    )

    local = find_project_workspace(start)
    if local is not None:
        return local

    bound = find_bound_workspace(start, workspaces_root=root)
    if bound is not None:
        return bound

    repo_root = find_git_repo_root(start)
    if repo_root is not None:
        return resolve_isolated_repo_workspace(repo_root, workspaces_root=root)

    return root / "default_workspace"


def main(argv: list[str] | None = None) -> None:
    # MCP stdio uses UTF-8 even when Windows gives redirected pipes a legacy code page.
    for stream in (sys.stdin, sys.stdout):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="MemCanvas MCP Server (stdio JSON-RPC 2.0 for Claude Code / Cursor / Codex)."
    )
    parser.add_argument(
        "--workspace", "--workspace-dir",
        default=None,
        help=(
            "Path to the local MemCanvas workspace directory "
            "(defaults to nearest `.memcanvas/`, bound `~/.memcanvas/<repo>`, "
            "or `~/.memcanvas/default_workspace`)."
        ),
    )
    parser.add_argument(
        "--actor-id",
        default="mcp_agent",
        help="Actor identifier recorded in MemCanvas audit logs.",
    )
    parser.add_argument(
        "--profile",
        choices=("full", "slim"),
        default=os.environ.get("MEMCANVAS_MCP_PROFILE", "full"),
        help=(
            "Tool exposure profile: 'full' (10 compact tools) or 'slim' "
            "(5 core tools for minimal prompt overhead)."
        ),
    )
    args = parser.parse_args(argv)
    profile: Literal["full", "slim"] = "slim" if args.profile == "slim" else "full"

    if args.workspace:
        workspace_dir = Path(args.workspace).expanduser().resolve()
    else:
        cwd = Path.cwd().resolve()
        workspace_dir = resolve_default_workspace(cwd)
        # If auto-isolated for a Git repo and not yet bound, persist repo binding cleanly.
        repo_root = find_git_repo_root(cwd)
        if repo_root is not None:
            workspace_dir.mkdir(parents=True, exist_ok=True)
            meta = read_workspace_meta(workspace_dir)
            if not (isinstance(meta.get("repo"), dict) and meta["repo"].get("root")):
                try:
                    bind_workspace_repo(workspace_dir, repo_root, allow_any_repo=True)
                except Exception:
                    pass

    server = MemCanvasMCPServer.from_workspace_dir(
        workspace_dir,
        actor_id=args.actor_id,
        profile=profile,
    )
    try:
        server.run_stdio()
    finally:
        server.workspace.close()


if __name__ == "__main__":
    main()
