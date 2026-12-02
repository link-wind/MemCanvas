//! Manages the local Python `memcanvas-server` sidecar lifecycle and port handshake.

use serde::{Deserialize, Serialize};
use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;
use uuid::Uuid;

#[derive(Debug, Clone, Serialize)]
pub struct ServerConnectionInfo {
    pub base_url: String,
    pub token: Option<String>,
}

#[derive(Debug, Deserialize)]
struct HandshakeFrame {
    event: String,
    host: String,
    port: u16,
}

pub struct SidecarState {
    pub connection: ServerConnectionInfo,
    child: Mutex<Option<Child>>,
    /// Kept open so closing/killing Tauri triggers immediate stdin EOF on the Python watchdog.
    _stdin_guard: Mutex<Option<ChildStdin>>,
}

impl SidecarState {
    pub fn start() -> Result<Self, String> {
        // Dev override: connect straight to an externally running `uv run memcanvas-server --dev`.
        if let Ok(dev_url) = std::env::var("MEMCANVAS_DEV_SERVER_URL") {
            let token = std::env::var("MEMCANVAS_AUTH_TOKEN").ok();
            return Ok(Self {
                connection: ServerConnectionInfo {
                    base_url: dev_url,
                    token,
                },
                child: Mutex::new(None),
                _stdin_guard: Mutex::new(None),
            });
        }

        let session_token = format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
        let parent_pid = std::process::id().to_string();

        // Prefer bundled sidecar binary if present; otherwise launch via `uv run memcanvas-server`.
        let mut cmd = if let Some(bin) = find_bundled_sidecar() {
            Command::new(bin)
        } else {
            let mut uv_cmd = Command::new("uv");
            if let Some(root) = find_python_workspace_root() {
                uv_cmd.current_dir(root);
            }
            uv_cmd.args(["run", "memcanvas-server"]);
            uv_cmd
        };

        cmd.args([
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--sidecar",
            "--seed-demo",
            "--parent-pid",
            &parent_pid,
        ])
        .env("MEMCANVAS_AUTH_TOKEN", &session_token)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit());

        let mut child = cmd
            .spawn()
            .map_err(|e| format!("Failed to spawn memcanvas-server sidecar: {e}"))?;
        let stdin_pipe = child.stdin.take();
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "Sidecar stdout pipe unavailable".to_string())?;

        let mut reader = BufReader::new(stdout);
        let mut line = String::new();
        let handshake: HandshakeFrame = loop {
            line.clear();
            let n = reader
                .read_line(&mut line)
                .map_err(|e| format!("Failed reading sidecar handshake: {e}"))?;
            if n == 0 {
                return Err("memcanvas-server exited before emitting ready handshake".to_string());
            }
            if let Ok(frame) = serde_json::from_str::<HandshakeFrame>(line.trim()) {
                if frame.event == "ready" {
                    break frame;
                }
            }
        };

        Ok(Self {
            connection: ServerConnectionInfo {
                base_url: format!("http://{}:{}", handshake.host, handshake.port),
                token: Some(session_token),
            },
            child: Mutex::new(Some(child)),
            _stdin_guard: Mutex::new(stdin_pipe),
        })
    }

    pub fn shutdown(&self) {
        if let Ok(mut guard) = self._stdin_guard.lock() {
            *guard = None;
        }
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

impl Drop for SidecarState {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn find_python_workspace_root() -> Option<PathBuf> {
    let start = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    for ancestor in start.ancestors() {
        if ancestor.join("pyproject.toml").is_file() {
            return Some(ancestor.to_path_buf());
        }
    }
    None
}

fn find_bundled_sidecar() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    let candidate = dir.join(if cfg!(windows) {
        "memcanvas-sidecar.exe"
    } else {
        "memcanvas-sidecar"
    });
    if candidate.is_file() {
        Some(candidate)
    } else {
        None
    }
}
