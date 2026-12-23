"""Sidecar CLI entrypoint with ephemeral port handshake and orphan-process watchdog."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import uvicorn

from memcanvas_server.app import create_app

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def validate_server_security(
    host: str, auth_token: str | None, *, allow_insecure_no_auth: bool = False
) -> None:
    """Require bearer auth for non-loopback binds unless explicitly opted out."""
    if host not in _LOOPBACK_HOSTS and not auth_token and not allow_insecure_no_auth:
        raise ValueError(
            f"Binding to {host!r} requires MEMCANVAS_AUTH_TOKEN. "
            "Use --allow-insecure-no-auth or MEMCANVAS_ALLOW_INSECURE_NO_AUTH=1 "
            "only on an isolated network."
        )


def _is_process_alive(pid: int) -> bool:
    """Probe without sending a signal. On Windows os.kill(pid, 0) is destructive."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        SYNCHRONIZE = 0x00100000
        PROCESS_QUERY_INFORMATION = 0x0400
        ERROR_ACCESS_DENIED = 5
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        # HANDLE is pointer-sized, unlike ctypes' default c_int return type.
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, wintypes.LPDWORD)
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        for access in (PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, PROCESS_QUERY_INFORMATION):
            handle = kernel32.OpenProcess(access, False, pid)
            if handle:
                break
            if kernel32.GetLastError() == ERROR_ACCESS_DENIED:
                return True
        else:
            return False
        try:
            code = wintypes.DWORD()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and (
                code.value == STILL_ACTIVE
            )
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _start_orphan_watchdog(
    parent_pid: int | None, watch_stdin: bool, shutdown: Callable[[], None]
) -> None:
    """Exit cleanly if the parent Tauri process dies or closes the stdin pipe."""
    if watch_stdin:

        def _stdin_monitor() -> None:
            try:
                while sys.stdin.read(1):
                    pass
            except Exception:
                pass
            shutdown()

        threading.Thread(target=_stdin_monitor, daemon=True, name="stdin-watchdog").start()

    if parent_pid is not None and parent_pid > 1:

        def _pid_monitor() -> None:
            while True:
                time.sleep(2.0)
                if not _is_process_alive(parent_pid):
                    shutdown()
                    return

        threading.Thread(target=_pid_monitor, daemon=True, name="pid-watchdog").start()


class HandshakeServer(uvicorn.Server):
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started and not self.should_exit:
            frame = {
                "event": "ready",
                "host": self.config.host,
                "port": self.config.port,
                "protocol": 1,
            }
            print(json.dumps(frame), flush=True)


def main() -> None:
    if sys.argv[1:2] == ["--mcp-stdio"]:
        from memcanvas_server.coding.host_mcp_wire import exec_stdio

        return exec_stdio(sys.argv[2])
    if sys.argv[1:2] == ["--mcp"]:
        from memcanvas_mcp.cli import main as mcp_main

        return mcp_main(sys.argv[2:])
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
        "--allow-insecure-no-auth",
        action="store_true",
        help="Allow non-loopback binds without bearer auth on an isolated network.",
    )
    parser.add_argument(
        "--allow-any-workspace",
        action="store_true",
        help="Allow switching outside the workspace root (enabled in sidecar mode).",
    )
    parser.add_argument(
        "--workspaces-root",
        default=os.environ.get("MEMCANVAS_WORKSPACES_ROOT") or None,
        help="Root directory for workspace switching. Defaults to the initial workspace's parent.",
    )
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
    try:
        validate_server_security(
            args.host,
            auth_token,
            allow_insecure_no_auth=(
                args.allow_insecure_no_auth or _env_flag("MEMCANVAS_ALLOW_INSECURE_NO_AUTH")
            ),
        )
    except ValueError as exc:
        parser.exit(2, f"{parser.prog}: error: {exc}\n")
    allow_any_workspace = (
        args.sidecar
        or args.allow_any_workspace
        or _env_flag("MEMCANVAS_ALLOW_ANY_WORKSPACE")
        or (
            args.dev
            and args.host in _LOOPBACK_HOSTS
            and args.workspaces_root is None
        )
    )
    app = create_app(
        args.workspace,
        auth_token=auth_token,
        auto_seed_demo=args.dev or args.seed_demo or _env_flag("MEMCANVAS_SEED_DEMO"),
        demo_template=args.seed_template,
        web_dist_dir=args.web_dist,
        workspaces_root=args.workspaces_root,
        allow_any_workspace=allow_any_workspace,
    )

    family = socket.AF_INET6 if ":" in args.host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((args.host, args.port))
    bound_port = int(sock.getsockname()[1])
    sock.listen(128)

    config = uvicorn.Config(
        app,
        host=args.host,
        port=bound_port,
        log_level="warning" if args.sidecar else "info",
    )
    server = HandshakeServer(config)
    if args.sidecar or args.parent_pid is not None:
        _start_orphan_watchdog(
            args.parent_pid, watch_stdin=args.sidecar,
            shutdown=lambda: setattr(server, "should_exit", True),
        )
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
