"""CLI entrypoint for launching the MemCanvas MCP stdio server."""

from __future__ import annotations

import argparse
from pathlib import Path

from memcanvas.engine.repo_sync import find_project_workspace

from memcanvas_mcp.server import MemCanvasMCPServer


def resolve_default_workspace(cwd: Path | None = None) -> Path:
    found = find_project_workspace(cwd or Path.cwd())
    if found is not None:
        return found
    return Path.home() / ".memcanvas" / "default_workspace"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="MemCanvas MCP Server (stdio JSON-RPC 2.0 for Claude Code / Cursor / Codex)."
    )
    parser.add_argument(
        "--workspace",
        default=None,
        help=(
            "Path to the local MemCanvas workspace directory "
            "(defaults to nearest `.memcanvas/` or `~/.memcanvas/default_workspace`)."
        ),
    )
    parser.add_argument(
        "--actor-id",
        default="mcp_agent",
        help="Actor identifier recorded in MemCanvas audit logs.",
    )
    args = parser.parse_args(argv)
    workspace_dir = Path(args.workspace) if args.workspace else resolve_default_workspace()

    server = MemCanvasMCPServer.from_workspace_dir(workspace_dir, actor_id=args.actor_id)
    try:
        server.run_stdio()
    finally:
        server.workspace.close()


if __name__ == "__main__":
    main()
