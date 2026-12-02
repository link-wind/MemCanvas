mod secrets;
mod sidecar;

use sidecar::{ServerConnectionInfo, SidecarState};
use tauri::{Manager, RunEvent};

#[tauri::command]
fn get_server_connection(state: tauri::State<'_, SidecarState>) -> ServerConnectionInfo {
    state.connection.clone()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let sidecar_state = SidecarState::start().unwrap_or_else(|err| {
        eprintln!("[MemCanvas] Sidecar startup error: {err}");
        std::process::exit(1);
    });

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(sidecar_state)
        .invoke_handler(tauri::generate_handler![
            get_server_connection,
            secrets::get_secret,
            secrets::set_secret,
        ])
        .build(tauri::generate_context!())
        .expect("error while building MemCanvas Tauri application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit | RunEvent::ExitRequested { .. }) {
            if let Some(state) = app_handle.try_state::<SidecarState>() {
                state.shutdown();
            }
        }
    });
}
