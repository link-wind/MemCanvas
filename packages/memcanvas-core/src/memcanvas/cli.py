"""Command-line entrypoint for project-local `.memcanvas/` initialization and drift checks."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from memcanvas.domain.errors import MemCanvasError
from memcanvas.engine.repo_sync import (
    analyze_canvas_drift,
    find_project_workspace,
    get_repo_status,
    init_project_workspace,
)
from memcanvas.workspace import MemCanvasWorkspace


def _print_result(data: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if "seeded_node_ids" in data:
        modules = [m["path"] for m in data["scan"]["modules"]]
        print(f"Initialized MemCanvas workspace: {data['workspace_dir']}")
        print(f"Bound repository:               {data['repo_root']}")
        print(f"Canvas:                         {data['canvas']['title']} ({data['canvas_id']})")
        print(
            f"Mode:                           {data['effective_mode']} "
            f"(seeded {len(data['seeded_node_ids'])} node(s))"
        )
        if modules:
            print(f"Modules detected:               {', '.join(modules)}")
        if data.get("gitignore_path"):
            print(f"Git ignore guard:               {data['gitignore_path']}")
        if data.get("written_guides"):
            print(f"Agent guides written:           {', '.join(data['written_guides'])}")
        print("\nNext steps:")
        print(f"  memcanvas-server --workspace {data['workspace_dir']} --dev")
        print(f"  memcanvas-mcp --workspace {data['workspace_dir']}")
    elif "canvases" in data:
        print(f"Workspace: {data['workspace_dir']}")
        if data.get("repo_root"):
            branch = f" ({data['branch']})" if data.get("branch") else ""
            print(f"Repo:      {data['repo_root']}{branch}")
        print(
            f"Drift:     {data['stale_code_ref_count']} stale, "
            f"{data['missing_code_ref_count']} missing, "
            f"{len(data.get('dirty_files') or [])} git dirty"
        )
        for cvs in data["canvases"]:
            print(f"  - {cvs['id']}: {cvs['title']} (rev={cvs['working_rev']})")
    elif "reports" in data:
        print(f"Workspace: {data['workspace_dir']}")
        for report in data["reports"]:
            status = "DRIFT" if report["has_drift"] else "OK"
            print(
                f"  - {report['canvas_id']}: {status} "
                f"(stale={len(report['stale_items'])}, "
                f"missing={len(report['missing_items'])}, "
                f"unmounted={len(report['untracked_repo_changes'])})"
            )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="memcanvas",
        description="Initialize and inspect project-local `.memcanvas/` contractual memory.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser(
        "init",
        help="Initialize `<repo>/.memcanvas/` inside an existing or new project.",
    )
    p_init.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Repository root directory to initialize (default: current directory).",
    )
    p_init.add_argument(
        "--workspace",
        default=None,
        help="Override workspace directory (default: `<repo>/.memcanvas`).",
    )
    p_init.add_argument(
        "--mode",
        choices=["auto", "new", "existing"],
        default="auto",
        help="Initialization mode (default: auto-detect).",
    )
    p_init.add_argument("--title", default=None, help="Optional initial canvas title.")
    p_init.add_argument(
        "--write-guides",
        action="store_true",
        help="Also write/update `.mcp.json` and `MEMCANVAS.md` in the repository root.",
    )
    p_init.add_argument(
        "--no-gitignore",
        action="store_true",
        help="Skip creating `.memcanvas/.gitignore`.",
    )
    p_init.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    p_status = sub.add_parser(
        "status",
        help="Show status for the nearest `.memcanvas/` workspace.",
    )
    p_status.add_argument("path", nargs="?", default=".", help="Directory inside the project.")
    p_status.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    p_drift = sub.add_parser(
        "drift",
        help="Analyze code_ref drift for canvases in the nearest `.memcanvas/` workspace.",
    )
    p_drift.add_argument("path", nargs="?", default=".", help="Directory inside the project.")
    p_drift.add_argument("--canvas-id", default=None, help="Limit drift analysis to one canvas.")
    p_drift.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            result = init_project_workspace(
                args.path,
                workspace_dir=args.workspace,
                title=args.title,
                mode=args.mode,
                write_agent_guides=args.write_guides,
                write_gitignore=not args.no_gitignore,
            )
            _print_result(result, as_json=args.as_json)
            return

        ws_dir = find_project_workspace(args.path)
        if ws_dir is None:
            print(
                f"No `.memcanvas/` workspace found at or above {Path(args.path).resolve()}. "
                "Run `memcanvas init` first.",
                file=sys.stderr,
            )
            raise SystemExit(1)

        with MemCanvasWorkspace(ws_dir / "memcanvas.db") as ws:
            canvases = ws.store.list_canvases()
            for cvs in canvases:
                if not ws.scope.has_role("human", cvs.id, "read"):
                    ws.scope.grant("human", cvs.id, "admin")
            if args.command == "status":
                status = get_repo_status(ws, ws_dir, "human")
                payload = {
                    "workspace_dir": str(ws_dir),
                    **status,
                    "canvases": [
                        {
                            "id": c.id,
                            "title": c.title,
                            "working_rev": c.working_rev,
                            "latest_version": c.latest_version,
                        }
                        for c in canvases
                    ],
                }
                _print_result(payload, as_json=args.as_json)
                return

            target_ids = [args.canvas_id] if args.canvas_id else [c.id for c in canvases]
            reports = [
                analyze_canvas_drift(ws, ws_dir, "human", cid)
                for cid in target_ids
            ]
            _print_result(
                {"workspace_dir": str(ws_dir), "reports": reports},
                as_json=args.as_json,
            )
    except MemCanvasError as exc:
        print(f"Error [{exc.code}]: {exc.message}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
