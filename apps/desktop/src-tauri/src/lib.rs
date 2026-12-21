mod secrets;
mod sidecar;

use sidecar::{ServerConnectionInfo, SidecarState};
use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
};
use tauri::{Manager, RunEvent};

#[tauri::command]
async fn get_server_connection(app: tauri::AppHandle) -> Result<ServerConnectionInfo, String> {
    tauri::async_runtime::spawn_blocking(move || app.state::<SidecarState>().connection())
        .await
        .map_err(|err| err.to_string())?
}

#[tauri::command]
async fn restart_sidecar(app: tauri::AppHandle) -> Result<ServerConnectionInfo, String> {
    tauri::async_runtime::spawn_blocking(move || app.state::<SidecarState>().restart())
        .await
        .map_err(|err| err.to_string())?
}

fn is_safe_external_url(url: &str) -> bool {
    let trimmed = url.trim();
    (trimmed.starts_with("http://") || trimmed.starts_with("https://"))
        && !trimmed.chars().any(|c| c.is_control())
}

#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    let trimmed = url.trim();
    if !is_safe_external_url(trimmed) {
        return Err("Only http:// and https:// URLs can be opened externally".to_string());
    }
    open_with_system(trimmed)
}

fn open_with_system(target: &str) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    let status = Command::new("open").arg(target).status();
    #[cfg(target_os = "linux")]
    let status = Command::new("xdg-open").arg(target).status();
    #[cfg(target_os = "windows")]
    let status = Command::new("rundll32")
        .args(["url.dll,FileProtocolHandler", target])
        .status();

    status
        .map_err(|e| format!("Failed to open item: {e}"))
        .and_then(|s| {
            if s.success() {
                Ok(())
            } else {
                Err(format!("System opener exited with status {s}"))
            }
        })
}

fn is_workspace(path: &Path) -> bool {
    path.join("memcanvas.db").is_file() || path.join("workspace.json").is_file()
}

fn workspace_source(path: &Path) -> Option<PathBuf> {
    let bytes = fs::read(path.join("workspace.json")).ok()?;
    let meta: serde_json::Value = serde_json::from_slice(&bytes).ok()?;
    Path::new(meta["repo"]["root"].as_str()?)
        .canonicalize()
        .ok()
}

#[tauri::command]
fn find_local_workspace(
    folder: String,
    workspaces_root: Option<String>,
) -> Result<Option<PathBuf>, String> {
    let project = match folder.strip_prefix("~/") {
        Some(relative) => sidecar::user_home_dir()
            .ok_or("Home folder is unavailable")?
            .join(relative),
        None => PathBuf::from(folder),
    };
    let project = project
        .canonicalize()
        .map_err(|err| format!("Cannot open project folder: {err}"))?;
    if !project.is_dir() || project.parent().is_none() {
        return Err("Choose a local project folder.".into());
    }
    if is_workspace(&project) {
        return Ok(Some(project));
    }
    let local = project.join(".memcanvas");
    if !local.is_symlink() && is_workspace(&local) {
        return Ok(Some(local));
    }
    if let Some(root) = workspaces_root.and_then(|root| PathBuf::from(root).canonicalize().ok()) {
        if let Ok(entries) = root.read_dir() {
            for entry in entries.flatten() {
                let path = entry.path();
                if path.is_dir()
                    && !path.is_symlink()
                    && workspace_source(&path).as_ref() == Some(&project)
                {
                    return Ok(Some(path));
                }
            }
        }
    }
    Ok(None)
}

#[tauri::command]
fn open_workspace_pdf(workspace_dir: String, path: String) -> Result<(), String> {
    let workspace = PathBuf::from(workspace_dir)
        .canonicalize()
        .map_err(|e| e.to_string())?;
    let candidate = workspace
        .join(path)
        .canonicalize()
        .map_err(|e| e.to_string())?;
    let is_pdf = candidate
        .extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| ext.eq_ignore_ascii_case("pdf"));
    if !candidate.is_file()
        || !is_pdf
        || !["artifacts", "corpus"]
            .iter()
            .any(|dir| candidate.starts_with(workspace.join(dir)))
    {
        return Err("Only PDF files stored in the project can be opened.".into());
    }
    open_with_system(candidate.to_str().ok_or("Unsupported PDF path")?)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(SidecarState::default())
        .setup(|app| {
            // Start Python while the webview loads. The first IPC request shares
            // the same locked startup and receives its connection or cached error.
            let handle = app.handle().clone();
            tauri::async_runtime::spawn_blocking(move || {
                let _ = handle.state::<SidecarState>().connection();
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_server_connection,
            restart_sidecar,
            open_external_url,
            find_local_workspace,
            open_workspace_pdf,
            secrets::get_secret,
            secrets::set_secret,
        ])
        .build(tauri::generate_context!())
        .expect("error while building MemCanvas Tauri application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit) {
            if let Some(state) = app_handle.try_state::<SidecarState>() {
                state.shutdown();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::{find_local_workspace, is_safe_external_url};
    use std::fs;
    use uuid::Uuid;

    #[test]
    fn reopens_local_and_centrally_stored_workspaces() {
        let root = std::env::temp_dir().join(format!("memcanvas-project-test-{}", Uuid::new_v4()));
        let project = root.join("source");
        let workspaces = root.join("workspaces");
        let central = workspaces.join("existing");
        fs::create_dir_all(&project).unwrap();
        fs::create_dir_all(&central).unwrap();
        let discover = || {
            find_local_workspace(
                project.to_str().unwrap().into(),
                Some(workspaces.to_str().unwrap().into()),
            )
            .unwrap()
        };

        let fresh = discover();
        fs::write(
            central.join("workspace.json"),
            serde_json::json!({
                "repo": { "root": project.canonicalize().unwrap() }
            })
            .to_string(),
        )
        .unwrap();
        let central_match = discover();

        let nested = project.join(".memcanvas");
        fs::create_dir(&nested).unwrap();
        fs::write(nested.join("memcanvas.db"), []).unwrap();
        let local_match = discover();

        let expected = (
            central.canonicalize().unwrap(),
            nested.canonicalize().unwrap(),
        );
        fs::remove_dir_all(root).unwrap();
        assert_eq!(fresh, None);
        assert_eq!(central_match, Some(expected.0));
        assert_eq!(local_match, Some(expected.1));
    }

    #[test]
    fn validates_external_url_schemes() {
        assert!(is_safe_external_url("https://github.com/androidx/media"));
        assert!(is_safe_external_url("http://127.0.0.1:8765"));
        assert!(!is_safe_external_url("file:///etc/passwd"));
        assert!(!is_safe_external_url("javascript:alert(1)"));
        assert!(!is_safe_external_url("https://example.com/\nnewline"));
    }
}
