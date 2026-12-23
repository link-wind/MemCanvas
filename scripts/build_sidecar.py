#!/usr/bin/env python3
"""Build the standalone MemCanvas daemon with PyInstaller.

Run from the checkout with:
  `uv run --no-group research --no-dev --with pyinstaller python scripts/build_sidecar.py`
For Tauri, use `--onedir` with tauri.sidecar.macos.conf.json on macOS, or
`--tauri-triple` with tauri.sidecar.conf.json for a single-file sidecar on Windows.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "apps" / "desktop" / "src-tauri" / "binaries"
NAME = "memcanvas-sidecar"
EXE_SUFFIX = ".exe" if os.name == "nt" else ""
SMOKE_TIMEOUT = 30
HIDDEN_IMPORTS = (
    "uvicorn",
    "fastapi",
    "starlette",
    "pydantic",
    "pypdf",
    "networkx",
    "memcanvas",
    "memcanvas_mcp",
    "memcanvas_server",
)
EXCLUDED_MODULES = (
    "fastembed",
    "huggingface_hub",
    "IPython",
    "llvmlite",
    "matplotlib",
    "memcanvas_eval",
    "numba",
    "numpy",
    "onnxruntime",
    "PIL",
    "pytest",
    "scipy",
    "sklearn",
    "tkinter",
    "tokenizers",
    "umap",
)


def _ready_frame(stream, frames: queue.Queue[dict | None]) -> None:
    for line in stream:
        try:
            frame = json.loads(line)
        except ValueError:
            continue
        if (
            isinstance(frame, dict)
            and frame.get("event") == "ready"
            and frame.get("host") == "127.0.0.1"
            and type(frame.get("port")) is int
            and 0 < frame["port"] < 65536
        ):
            frames.put(frame)
            return
    frames.put(None)


def _smoke_test_mcp(binary: Path, directory: Path, env: dict[str, str]) -> None:
    mcp_log = directory / "mcp-stderr.log"
    # Round-trip a non-ASCII ID to catch Windows pipe encoding regressions.
    init_id = "初始化"
    requests = (
        json.dumps(
            {"jsonrpc": "2.0", "id": init_id, "method": "initialize", "params": {}},
            ensure_ascii=False,
        )
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        + "\n"
    )
    with mcp_log.open("wb") as stderr:
        proc = subprocess.run(
            [
                str(binary),
                "--mcp",
                "--workspace-dir",
                str(directory / "workspace"),
            ],
            input=requests,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=directory,
            env=env,
            timeout=SMOKE_TIMEOUT,
            check=False,
        )
        stderr.write(proc.stderr.encode("utf-8", errors="replace"))
    if proc.returncode != 0:
        raise RuntimeError(
            f"Sidecar --mcp exited with status {proc.returncode}.\n{proc.stderr}".rstrip()
        )
    frames = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    if len(frames) < 2:
        raise RuntimeError(f"Expected 2 MCP JSON-RPC responses, got {len(frames)}: {proc.stdout!r}")
    init_resp, list_resp = frames[0], frames[1]
    if init_resp.get("id") != init_id or "serverInfo" not in (init_resp.get("result") or {}):
        raise RuntimeError(f"Invalid MCP initialize response: {init_resp!r}")
    tools = (list_resp.get("result") or {}).get("tools") or []
    tool_names = {tool.get("name") for tool in tools if isinstance(tool, dict)}
    if "memcanvas_overview" not in tool_names or "memcanvas_mutate" not in tool_names:
        raise RuntimeError(f"Unexpected MCP tool list: {sorted(n for n in tool_names if n)}")


def smoke_test(binary: Path) -> None:
    with TemporaryDirectory(prefix="memcanvas-sidecar-smoke-") as temporary:
        directory = Path(temporary)
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("MEMCANVAS_", "PYTHON", "PYINSTALLER_", "_PYI_"))
            and key != "VIRTUAL_ENV"
        }
        if os.name == "nt":
            system_root = os.environ.get("SystemRoot", r"C:\Windows")
            env["PATH"] = os.pathsep.join((os.path.join(system_root, "System32"), system_root))
        else:
            env["PATH"] = os.defpath
        log = directory / "stderr.log"
        started = time.monotonic()
        with (
            log.open("wb") as stderr,
            subprocess.Popen(
                [
                    str(binary),
                    "--port",
                    "0",
                    "--sidecar",
                    "--parent-pid",
                    str(os.getpid()),
                    "--workspace",
                    str(directory / "workspace"),
                ],
                cwd=directory,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr,
                encoding="utf-8",
                errors="replace",
                start_new_session=os.name == "posix",
            ) as proc,
        ):
            assert proc.stdin is not None and proc.stdout is not None
            frames: queue.Queue[dict | None] = queue.Queue()
            reader = threading.Thread(target=_ready_frame, args=(proc.stdout, frames), daemon=True)
            reader.start()
            try:
                try:
                    frame = frames.get(timeout=SMOKE_TIMEOUT)
                except queue.Empty as exc:
                    raise RuntimeError(
                        f"No ready handshake within {SMOKE_TIMEOUT} seconds."
                    ) from exc
                if frame is None:
                    raise RuntimeError("Sidecar exited before sending a ready handshake.")
                print(f"Engine ready in {time.monotonic() - started:.3f}s", flush=True)
                proc.stdin.close()
                try:
                    returncode = proc.wait(timeout=5)
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError(
                        "Sidecar did not exit within 5 seconds of stdin EOF."
                    ) from exc
                if returncode != 0:
                    raise RuntimeError(f"Sidecar exited with status {returncode} after stdin EOF.")
            except RuntimeError as exc:
                if proc.poll() is None:
                    if os.name == "posix":
                        os.killpg(proc.pid, signal.SIGKILL)
                    else:
                        proc.kill()
                proc.wait()
                raise RuntimeError(f"{exc}\n{log.read_text(errors='replace')}".rstrip()) from exc
            finally:
                reader.join(timeout=1)
        _smoke_test_mcp(binary, directory, env)
    print(
        "Smoke test passed: HTTP ready handshake, --mcp stdio handshake, and clean stdin EOF exit."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Print the PyInstaller command.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--tauri-triple", help="Append the native Rust target triple to the name.")
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--onefile", dest="layout", action="store_const", const="onefile")
    layout.add_argument("--onedir", dest="layout", action="store_const", const="onedir")
    parser.set_defaults(layout="onefile")
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument(
        "--include-research",
        action="store_true",
        help="Bundle optional research/embedding packages instead of excluding them.",
    )
    args = parser.parse_args()
    if args.tauri_triple and not re.fullmatch(
        r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+){2,4}", args.tauri_triple
    ):
        parser.error("--tauri-triple must be a Rust target triple.")

    output_dir = args.output_dir.expanduser().resolve()
    name = f"{NAME}-{args.tauri_triple}" if args.tauri_triple else NAME
    with TemporaryDirectory(prefix="memcanvas-pyinstaller-") as temporary:
        build_dir = Path(temporary)
        wrapper = build_dir / "sidecar_entry.py"
        dist = build_dir / "dist"
        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(dist),
            "--workpath",
            str(build_dir / "work"),
        ]
        spec_args = [
            f"--{args.layout}",
            "--name",
            NAME,
            "--specpath",
            str(build_dir),
            "--collect-submodules",
            "uvicorn",
        ]
        for module in HIDDEN_IMPORTS:
            spec_args.extend(("--hidden-import", module))
        if args.include_research:
            # The local embedder is discovered through package entry point metadata.
            spec_args.extend(("--copy-metadata", "memcanvas-eval"))
            spec_args.extend(("--hidden-import", "memcanvas_eval.embeddings"))
        else:
            for module in EXCLUDED_MODULES:
                spec_args.extend(("--exclude-module", module))
        spec_args.append(str(wrapper))
        mac_bundle = sys.platform == "darwin" and args.layout == "onedir"
        if mac_bundle:
            # BUNDLE separates resources from signed code, retaining PyInstaller's
            # cross-links. Keep the console bootloader for MCP and parent stdin EOF.
            spec = build_dir / f"{NAME}.spec"
            makespec = [sys.executable, "-m", "PyInstaller.utils.cliutils.makespec", *spec_args]
            print(shlex.join(makespec), flush=True)
            command.append(str(spec))
        else:
            command.extend(spec_args)
        destination = output_dir / (f"{name}{EXE_SUFFIX}" if args.layout == "onefile" else name)
        print(shlex.join(command), flush=True)
        print(f"Output: {destination}", flush=True)
        if args.dry_run:
            return
        if destination.exists():
            existing_binary = destination / f"{NAME}{EXE_SUFFIX}"
            if args.layout == "onedir":
                if not (existing_binary.is_file() and (destination / "_internal").is_dir()):
                    parser.error("Output path already exists. Choose a separate --output-dir.")
            elif not destination.is_file():
                parser.error("Output path already exists. Choose a separate --output-dir.")
        wrapper.write_text(
            "import sys\n\n"
            "if len(sys.argv) > 1 and sys.argv[1] == '--mcp':\n"
            "    from memcanvas_mcp.cli import main as mcp_main\n"
            "    mcp_main(sys.argv[2:])\n"
            "else:\n"
            "    from memcanvas_server.main import main as server_main\n"
            "    server_main()\n",
            encoding="utf-8",
        )
        if mac_bundle:
            subprocess.run(makespec, check=True, cwd=ROOT)
            with spec.open("a", encoding="utf-8") as stream:
                stream.write(
                    f"\napp = BUNDLE(coll, name='{NAME}.app', "
                    "bundle_identifier='ai.memcanvas.sidecar')\n"
                )
        subprocess.run(command, check=True, cwd=ROOT)
        artifact = dist / (f"{NAME}{EXE_SUFFIX}" if args.layout == "onefile" else NAME)
        if mac_bundle:
            contents = dist / f"{NAME}.app" / "Contents"
            for directory in ("Frameworks", "Resources"):
                (contents / directory).rename(artifact / directory)
        if args.smoke_test:
            smoke_test(artifact if args.layout == "onefile" else artifact / f"{NAME}{EXE_SUFFIX}")
        output_dir.mkdir(parents=True, exist_ok=True)
        if args.layout == "onedir" and destination.is_dir():
            shutil.rmtree(destination)
        shutil.move(artifact, destination)


if __name__ == "__main__":
    main()
