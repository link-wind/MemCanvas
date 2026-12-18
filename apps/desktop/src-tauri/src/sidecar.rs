//! Manages the local Python `memcanvas-server` sidecar lifecycle and port handshake.

use serde::{Deserialize, Serialize};
use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader};
#[cfg(unix)]
use std::os::unix::process::CommandExt;
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{mpsc, Mutex};
use std::time::{Duration, Instant};
use uuid::Uuid;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const STARTUP_TIMEOUT: Duration = Duration::from_secs(30);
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
    protocol: u8,
}

#[derive(Default)]
pub struct SidecarState {
    slot: Mutex<SidecarSlot>,
}

#[derive(Default)]
enum SidecarSlot {
    #[default]
    New,
    Running(Sidecar),
    Failed(String),
}

impl SidecarState {
    pub fn connection(&self) -> Result<ServerConnectionInfo, String> {
        let mut slot = self.slot.lock().map_err(|err| err.to_string())?;
        match &mut *slot {
            SidecarSlot::New => Self::replace(&mut slot, Sidecar::start),
            SidecarSlot::Running(sidecar) => {
                if let Some(child) = &mut sidecar.child {
                    if child.try_wait().map_err(|err| err.to_string())?.is_some() {
                        return Err("The MemCanvas engine has exited.".into());
                    }
                }
                Ok(sidecar.connection.clone())
            }
            SidecarSlot::Failed(error) => Err(error.clone()),
        }
    }

    pub fn restart(&self) -> Result<ServerConnectionInfo, String> {
        self.restart_with(Sidecar::start)
    }

    fn restart_with(
        &self,
        start: impl FnOnce() -> Result<Sidecar, String>,
    ) -> Result<ServerConnectionInfo, String> {
        let mut slot = self.slot.lock().map_err(|err| err.to_string())?;
        Self::replace(&mut slot, start)
    }

    fn replace(
        slot: &mut SidecarSlot,
        start: impl FnOnce() -> Result<Sidecar, String>,
    ) -> Result<ServerConnectionInfo, String> {
        // Drop the old process before a replacement can acquire the workspace database.
        *slot = SidecarSlot::New;
        match start() {
            Ok(sidecar) => {
                let connection = sidecar.connection.clone();
                *slot = SidecarSlot::Running(sidecar);
                Ok(connection)
            }
            Err(error) => {
                *slot = SidecarSlot::Failed(error.clone());
                Err(error)
            }
        }
    }

    pub fn shutdown(&self) {
        if let Ok(mut slot) = self.slot.lock() {
            *slot = SidecarSlot::Failed("The desktop application is shutting down.".into());
        }
    }
}

struct Sidecar {
    connection: ServerConnectionInfo,
    child: Option<Child>,
    /// Kept open so closing/killing Tauri triggers immediate stdin EOF on the Python watchdog.
    stdin_guard: Option<ChildStdin>,
}

impl Sidecar {
    fn start() -> Result<Self, String> {
        #[cfg(debug_assertions)]
        if let Ok(dev_url) = std::env::var("MEMCANVAS_DEV_SERVER_URL") {
            return Ok(Self {
                connection: ServerConnectionInfo {
                    base_url: dev_url,
                    token: std::env::var("MEMCANVAS_AUTH_TOKEN").ok(),
                },
                child: None,
                stdin_guard: None,
            });
        }

        let session_token = format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
        let parent_pid = std::process::id().to_string();
        let mut cmd = if let Some(bin) = find_bundled_sidecar() {
            Command::new(bin)
        } else {
            #[cfg(debug_assertions)]
            {
                development_command()?
            }
            #[cfg(not(debug_assertions))]
            return Err("The bundled MemCanvas engine binary is missing.".into());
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
            "--parent-pid",
            &parent_pid,
        ])
        .stderr(stderr_stdio);
        Self::spawn(cmd, session_token)
    }

    fn spawn(mut cmd: Command, session_token: String) -> Result<Self, String> {
        // PyInstaller and uv may launch a child of their own.
        #[cfg(unix)]
        cmd.process_group(0);
        #[cfg(windows)]
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd.env("MEMCANVAS_AUTH_TOKEN", &session_token)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped());
        let mut child = cmd
            .spawn()
            .map_err(|e| format!("Failed to spawn memcanvas-server sidecar: {e}"))?;
        let stdin_pipe = child.stdin.take();
        let Some(stdout) = child.stdout.take() else {
            terminate(&mut child);
            return Err("Sidecar stdout pipe unavailable".into());
        };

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
            Ok(Ok(frame))
                if frame.host == "127.0.0.1" && frame.port != 0 && frame.protocol == 1 =>
            {
                frame
            }
            Ok(Ok(_)) => {
                terminate(&mut child);
                return Err("The MemCanvas engine returned an invalid ready handshake.".into());
            }
            Ok(Err(err)) => {
                terminate(&mut child);
                return Err(err);
            }
            Err(_) => {
                terminate(&mut child);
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
            child: Some(child),
            stdin_guard: stdin_pipe,
        })
    }
}

impl Drop for Sidecar {
    fn drop(&mut self) {
        // Closing stdin triggers the Python stdin watchdog and a graceful WAL checkpoint.
        self.stdin_guard.take();
        if let Some(mut child) = self.child.take() {
            let deadline = Instant::now() + GRACEFUL_SHUTDOWN_TIMEOUT;
            while Instant::now() < deadline {
                match child.try_wait() {
                    Ok(None) => std::thread::sleep(Duration::from_millis(50)),
                    _ => break,
                }
            }
            terminate(&mut child);
        }
    }
}

fn terminate(child: &mut Child) {
    #[cfg(unix)]
    // The child owns a separate process group created by spawn().
    unsafe {
        libc::kill(-(child.id() as libc::pid_t), libc::SIGKILL);
    }
    #[cfg(windows)]
    if matches!(child.try_wait(), Ok(None)) {
        let _ = Command::new("taskkill")
            .creation_flags(CREATE_NO_WINDOW)
            .args(["/PID", &child.id().to_string(), "/T", "/F"])
            .status();
    }
    let _ = child.kill();
    let _ = child.wait();
}

#[cfg(debug_assertions)]
fn development_command() -> Result<Command, String> {
    let root = find_python_workspace_root().ok_or("Cannot locate the development workspace.")?;
    let mut cmd = if let Some(venv_bin) = find_venv_server(&root) {
        Command::new(venv_bin)
    } else {
        let mut uv = Command::new(find_uv_binary());
        uv.args(["run", "memcanvas-server"]);
        uv
    };
    cmd.current_dir(root);
    Ok(cmd)
}

#[cfg(debug_assertions)]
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

#[cfg(debug_assertions)]
fn find_venv_server(root: &Path) -> Option<PathBuf> {
    let candidate = if cfg!(windows) {
        root.join(".venv")
            .join("Scripts")
            .join("memcanvas-server.exe")
    } else {
        root.join(".venv").join("bin").join("memcanvas-server")
    };
    if candidate.is_file() {
        Some(candidate)
    } else {
        None
    }
}

pub(crate) fn user_home_dir() -> Option<PathBuf> {
    std::env::var_os("HOME")
        .or_else(|| std::env::var_os("USERPROFILE"))
        .map(PathBuf::from)
}

#[cfg(debug_assertions)]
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

    #[cfg(unix)]
    #[test]
    fn restart_reaps_previous_process_and_publishes_new_connection() {
        fn fixture(port: u16, token: &str) -> Result<Sidecar, String> {
            let mut cmd = Command::new("/bin/sh");
            cmd.args([
                "-c",
                r#"printf '{"event":"ready","host":"127.0.0.1","port":%s,"protocol":1}\n' "$1"; read -r line"#,
                "sidecar-fixture",
                &port.to_string(),
            ]);
            Sidecar::spawn(cmd, token.into())
        }

        let state = SidecarState::default();
        let first = state.restart_with(|| fixture(40001, "first")).unwrap();
        let previous_pid = match &*state.slot.lock().unwrap() {
            SidecarSlot::Running(instance) => instance.child.as_ref().unwrap().id(),
            _ => panic!("expected a running sidecar"),
        };
        let second = state
            .restart_with(|| {
                let alive = unsafe { libc::kill(previous_pid as libc::pid_t, 0) } == 0;
                assert!(!alive);
                fixture(40002, "second")
            })
            .unwrap();
        assert_ne!(first.base_url, second.base_url);
        assert_ne!(first.token, second.token);
        assert_eq!(state.connection().unwrap().token, second.token);
        assert!(state
            .restart_with(|| Err("handshake failed".into()))
            .is_err());
        assert_eq!(state.connection().unwrap_err(), "handshake failed");
        assert!(state.restart_with(|| fixture(40003, "third")).is_ok());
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
