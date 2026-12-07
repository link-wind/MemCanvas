//! Manages the local Python `memcanvas-server` sidecar lifecycle and port handshake.

use serde::{Deserialize, Serialize};
use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{mpsc, Mutex};
use std::time::{Duration, Instant};
use uuid::Uuid;

const STARTUP_TIMEOUT: Duration = Duration::from_secs(20);
const GRACEFUL_SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(5);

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
        let workspace_root = find_python_workspace_root();

        // Priority:
        // 1. Bundled standalone sidecar binary inside .app/Contents/MacOS/ (for redistributable builds)
        // 2. Direct `.venv/bin/memcanvas-server` in local repo (Finder/Spotlight PATH-safe & instant)
        // 3. Fallback `uv run memcanvas-server` with explicit macOS Homebrew/user PATH candidates
        let mut cmd = if let Some(bin) = find_bundled_sidecar() {
            Command::new(bin)
        } else if let Some(venv_bin) = workspace_root.as_ref().and_then(find_venv_server) {
            let mut c = Command::new(venv_bin);
            if let Some(ref root) = workspace_root {
                c.current_dir(root);
            }
            c
        } else {
            let mut uv_cmd = Command::new(find_uv_binary());
            if let Some(ref root) = workspace_root {
                uv_cmd.current_dir(root);
            }
            uv_cmd.args(["run", "memcanvas-server"]);
            uv_cmd
        };

        let stderr_stdio = open_sidecar_log()
            .map(Stdio::from)
            .unwrap_or_else(Stdio::inherit);

        cmd.args([
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--sidecar",
            "--seed-demo",
            "--seed-template",
            "media_app",
            "--parent-pid",
            &parent_pid,
        ])
        .env("MEMCANVAS_AUTH_TOKEN", &session_token)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(stderr_stdio);

        let mut child = cmd
            .spawn()
            .map_err(|e| format!("Failed to spawn memcanvas-server sidecar: {e}"))?;
        let stdin_pipe = child.stdin.take();
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "Sidecar stdout pipe unavailable".to_string())?;

        let (tx, rx) = mpsc::channel::<Result<HandshakeFrame, String>>();
        // Keep draining stdout in a background daemon thread even after handshake so
        // the Python process never encounters BrokenPipeError/SIGPIPE on later writes.
        std::thread::spawn(move || {
            let mut reader = BufReader::new(stdout);
            let mut line = String::new();
            let mut sent_ready = false;
            loop {
                line.clear();
                match reader.read_line(&mut line) {
                    Ok(0) => {
                        if !sent_ready {
                            let _ = tx.send(Err(
                                "memcanvas-server exited before emitting ready handshake (see ~/.memcanvas/sidecar.log)".to_string(),
                            ));
                        }
                        break;
                    }
                    Ok(_) => {
                        if !sent_ready {
                            if let Ok(frame) = serde_json::from_str::<HandshakeFrame>(line.trim()) {
                                if frame.event == "ready" {
                                    sent_ready = true;
                                    let _ = tx.send(Ok(frame));
                                }
                            }
                        }
                    }
                    Err(e) => {
                        if !sent_ready {
                            let _ = tx.send(Err(format!("Failed reading sidecar handshake: {e}")));
                        }
                        break;
                    }
                }
            }
        });

        let handshake = match rx.recv_timeout(STARTUP_TIMEOUT) {
            Ok(Ok(frame)) => frame,
            Ok(Err(err)) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(err);
            }
            Err(_) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(format!(
                    "Timed out after {}s waiting for memcanvas-server handshake (see ~/.memcanvas/sidecar.log)",
                    STARTUP_TIMEOUT.as_secs()
                ));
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
        // Closing stdin triggers the Python stdin watchdog and a graceful WAL checkpoint.
        if let Ok(mut guard) = self._stdin_guard.lock() {
            *guard = None;
        }
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let deadline = Instant::now() + GRACEFUL_SHUTDOWN_TIMEOUT;
                let mut exited = false;
                while Instant::now() < deadline {
                    match child.try_wait() {
                        Ok(Some(_)) => {
                            exited = true;
                            break;
                        }
                        Ok(None) => std::thread::sleep(Duration::from_millis(50)),
                        Err(_) => break,
                    }
                }
                if !exited {
                    let _ = child.kill();
                    let _ = child.wait();
                }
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
    if let Ok(env_root) = std::env::var("MEMCANVAS_REPO_ROOT") {
        let p = PathBuf::from(env_root);
        if p.join("pyproject.toml").is_file() {
            return Some(p);
        }
    }
    let start = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    for ancestor in start.ancestors() {
        if ancestor.join("pyproject.toml").is_file() {
            return Some(ancestor.to_path_buf());
        }
    }
    None
}

fn find_venv_server(root: &PathBuf) -> Option<PathBuf> {
    let candidate = if cfg!(windows) {
        root.join(".venv").join("Scripts").join("memcanvas-server.exe")
    } else {
        root.join(".venv").join("bin").join("memcanvas-server")
    };
    if candidate.is_file() {
        Some(candidate)
    } else {
        None
    }
}

fn user_home_dir() -> Option<PathBuf> {
    std::env::var_os("HOME")
        .or_else(|| std::env::var_os("USERPROFILE"))
        .map(PathBuf::from)
}

fn find_uv_binary() -> PathBuf {
    let mut candidates = vec![
        PathBuf::from("/opt/homebrew/bin/uv"),
        PathBuf::from("/usr/local/bin/uv"),
    ];
    if let Some(home) = user_home_dir() {
        candidates.push(home.join(".local/bin/uv"));
        candidates.push(home.join(".cargo/bin/uv"));
    }
    for path in candidates {
        if path.is_file() {
            return path;
        }
    }
    PathBuf::from("uv")
}

fn open_sidecar_log() -> Option<fs::File> {
    let home = user_home_dir()?;
    let dir = home.join(".memcanvas");
    fs::create_dir_all(&dir).ok()?;
    OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("sidecar.log"))
        .ok()
}

fn find_bundled_sidecar() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    find_sidecar_in(exe.parent()?)
}

fn find_sidecar_in(dir: &Path) -> Option<PathBuf> {
    let unsuffixed = "memcanvas-sidecar";
    let targeted = concat!("memcanvas-sidecar-", env!("MEMCANVAS_TARGET_TRIPLE"));
    let ext = std::env::consts::EXE_SUFFIX;
    let mut locations = vec![dir.to_path_buf(), dir.join("Resources")];
    if let Some(parent) = dir.parent() {
        locations.push(parent.join("Resources"));
    }
    locations
        .into_iter()
        .flat_map(|location| {
            [
                location.join(format!("{unsuffixed}{ext}")),
                location.join(format!("{targeted}{ext}")),
                location.join(unsuffixed).join(format!("{unsuffixed}{ext}")),
                location.join(targeted).join(format!("{unsuffixed}{ext}")),
            ]
        })
        .find(|candidate| candidate.is_file())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_ready_handshake_frame() {
        let raw = r#"{"event":"ready","host":"127.0.0.1","port":48765,"protocol":1}"#;
        let frame: HandshakeFrame = serde_json::from_str(raw).expect("valid handshake json");
        assert_eq!(frame.event, "ready");
        assert_eq!(frame.host, "127.0.0.1");
        assert_eq!(frame.port, 48765);
    }

    #[test]
    fn finds_targeted_sidecar_in_bundle_resources() {
        let root = std::env::temp_dir().join(Uuid::new_v4().to_string());
        let dir = root.join("MacOS");
        let resources = root.join("Resources");
        fs::create_dir_all(&dir).expect("executable directory");
        fs::create_dir_all(&resources).expect("resources directory");
        let base = format!("memcanvas-sidecar{}", std::env::consts::EXE_SUFFIX);
        let targeted = resources.join(format!(
            "memcanvas-sidecar-{}{}",
            env!("MEMCANVAS_TARGET_TRIPLE"),
            std::env::consts::EXE_SUFFIX
        ));
        assert!(find_sidecar_in(&dir).is_none());
        fs::write(&targeted, "").expect("targeted fixture");
        assert_eq!(find_sidecar_in(&dir), Some(targeted));
        let adjacent = dir.join(base);
        fs::write(&adjacent, "").expect("adjacent fixture");
        assert_eq!(find_sidecar_in(&dir), Some(adjacent));
        fs::remove_dir_all(root).expect("remove test fixture");
    }
}
