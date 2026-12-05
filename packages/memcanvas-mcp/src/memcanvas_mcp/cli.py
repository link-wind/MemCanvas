"""CLI entrypoint for launching the MemCanvas MCP stdio server."""

from __future__ import annotations

import argparse
from pathlib import Path

from memcanvas_mcp.server import MemCanvasMCPServer


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MemCanvas MCP Server (stdio JSON-RPC 2.0 for Claude Code / Cursor / Codex)."
    )
    parser.add_argument(
        "--workspace",
        default=str(Path.home() / ".memcanvas" / "default_workspace"),
        help="Path to the local MemCanvas workspace directory.",
    )
    parser.add_argument(
        "--actor-id",
        default="mcp_agent",
        help="Actor identifier recorded in MemCanvas audit logs.",
    )
    args = parser.parse_args()

    server = MemCanvasMCPServer.from_workspace_dir(args.workspace, actor_id=args.actor_id)
    try:
        server.run_stdio()
    finally:
        server.workspace.close()


if __name__ == "__main__":
    main()
