"""Sidecar CLI entrypoint with ephemeral port handshake and orphan-process watchdog."""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn

from memcanvas_server.app import create_app


def _start_orphan_watchdog(parent_pid: int | None, watch_stdin: bool) -> None:
    """Exit cleanly if the parent Tauri process dies or closes the stdin pipe."""
    if watch_stdin:

        def _stdin_monitor() -> None:
            try:
                while sys.stdin.read(1):
                    pass
            except Exception:
                pass
            os.kill(os.getpid(), signal.SIGTERM)

        threading.Thread(target=_stdin_monitor, daemon=True, name="stdin-watchdog").start()

    if parent_pid is not None and parent_pid > 1:

        def _pid_monitor() -> None:
            while True:
                time.sleep(2.0)
                try:
                    os.kill(parent_pid, 0)
                except OSError:
                    os.kill(os.getpid(), signal.SIGTERM)
                    return

        threading.Thread(target=_pid_monitor, daemon=True, name="pid-watchdog").start()


def main() -> None:
    parser = argparse.ArgumentParser(description="MemCanvas FastAPI local server / Tauri sidecar.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765, help="Use 0 for OS-assigned free port.")
    parser.add_argument(
        "--workspace",
        default=str(Path.home() / ".memcanvas" / "default_workspace"),
        help="Local workspace directory containing memcanvas.db and corpus/.",
    )
    parser.add_argument("--parent-pid", type=int, default=None)
    parser.add_argument("--sidecar", action="store_true", help="Enable stdin EOF orphan watchdog.")
    parser.add_argument("--dev", action="store_true", help="Disable bearer auth & auto-seed demo.")
    parser.add_argument("--seed-demo", action="store_true", help="Auto-seed demo canvas if empty.")
    parser.add_argument(
        "--seed-template",
        choices=["scientific", "media_app"],
        default="scientific",
        help="Demo template used when --seed-demo initializes an empty workspace.",
    )
    parser.add_argument(
        "--web-dist",
        default=os.environ.get("MEMCANVAS_WEB_DIST"),
        help="Optional path to built apps/desktop/dist directory to serve Web UI on the same port.",
    )
    args = parser.parse_args()

    auth_token = None if args.dev else os.environ.get("MEMCANVAS_AUTH_TOKEN")
    if auth_token is None and args.host not in {"127.0.0.1", "localhost", "::1"}:
        print(
            "[MemCanvas WARNING] Binding non-loopback host without MEMCANVAS_AUTH_TOKEN. "
            "Set MEMCANVAS_AUTH_TOKEN before exposing this port beyond localhost.",
            file=sys.stderr,
            flush=True,
        )
    if args.sidecar or args.parent_pid is not None:
        _start_orphan_watchdog(args.parent_pid, watch_stdin=args.sidecar)

    app = create_app(
        args.workspace,
        auth_token=auth_token,
        auto_seed_demo=args.dev or args.seed_demo,
        demo_template=args.seed_template,
        web_dist_dir=args.web_dist,
    )

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((args.host, args.port))
    bound_port = int(sock.getsockname()[1])
    sock.listen(128)

    # Emit single-line JSON readiness handshake for Tauri Rust sidecar launcher.
    handshake = json.dumps({"event": "ready", "host": args.host, "port": bound_port, "protocol": 1})
    print(handshake, flush=True)

    config = uvicorn.Config(
        app,
        host=args.host,
        port=bound_port,
        log_level="warning" if args.sidecar else "info",
    )
    server = uvicorn.Server(config)
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
