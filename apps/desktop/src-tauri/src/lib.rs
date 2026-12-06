mod secrets;
mod sidecar;

use sidecar::{ServerConnectionInfo, SidecarState};
use std::process::Command;
use tauri::{Manager, RunEvent};

#[tauri::command]
fn get_server_connection(state: tauri::State<'_, SidecarState>) -> ServerConnectionInfo {
    state.connection.clone()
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
    #[cfg(target_os = "macos")]
    let status = Command::new("open").arg(trimmed).status();
    #[cfg(target_os = "linux")]
    let status = Command::new("xdg-open").arg(trimmed).status();
    #[cfg(target_os = "windows")]
    let status = Command::new("rundll32")
        .args(["url.dll,FileProtocolHandler", trimmed])
        .status();

    status
        .map_err(|e| format!("Failed to open browser: {e}"))
        .and_then(|s| {
            if s.success() {
                Ok(())
            } else {
                Err(format!("Browser opener exited with status {s}"))
            }
        })
}

#[cfg(target_os = "macos")]
fn show_startup_error_alert(message: &str) {
    let escaped = message.replace('\\', "\\\\").replace('"', "\\\"");
    let script = format!(
        "display alert \"MemCanvas Startup Error\" message \"{escaped}\" as critical"
    );
    let _ = Command::new("osascript").args(["-e", &script]).status();
}

#[cfg(not(target_os = "macos"))]
fn show_startup_error_alert(_message: &str) {}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let sidecar_state = SidecarState::start().unwrap_or_else(|err| {
        eprintln!("[MemCanvas] Sidecar startup error: {err}");
        show_startup_error_alert(&err);
        std::process::exit(1);
    });

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(sidecar_state)
        .invoke_handler(tauri::generate_handler![
            get_server_connection,
            open_external_url,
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
    use super::is_safe_external_url;

    #[test]
    fn validates_external_url_schemes() {
        assert!(is_safe_external_url("https://github.com/androidx/media"));
        assert!(is_safe_external_url("http://127.0.0.1:8765"));
        assert!(!is_safe_external_url("file:///etc/passwd"));
        assert!(!is_safe_external_url("javascript:alert(1)"));
        assert!(!is_safe_external_url("https://example.com/\nnewline"));
    }
}
