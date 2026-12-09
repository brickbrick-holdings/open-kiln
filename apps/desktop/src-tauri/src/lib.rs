use rand::{rngs::OsRng, RngCore};
use serde::Serialize;
use std::{
    collections::VecDeque,
    net::TcpListener,
    sync::Mutex,
    time::{Duration, Instant},
};
use tauri::{Manager, RunEvent, State};
use tauri_plugin_shell::{
    process::{CommandChild, CommandEvent},
    ShellExt,
};

#[derive(Clone, Serialize)]
struct Connection {
    base_url: String,
    token: String,
    mcp_executable: String,
}

#[derive(Default)]
struct EngineState {
    child: Mutex<Option<CommandChild>>,
    result: Mutex<Option<Result<Connection, String>>>,
    diagnostics: Mutex<VecDeque<String>>,
}

#[tauri::command]
async fn connection(state: State<'_, EngineState>) -> Result<Connection, String> {
    // The web UI may ask while PyInstaller is still unpacking its runtime.
    for _ in 0..320 {
        if let Some(result) = state
            .result
            .lock()
            .map_err(|_| "Engine state unavailable")?
            .clone()
        {
            return result;
        }
        tokio::time::sleep(Duration::from_millis(250)).await;
    }
    Err("The local engine did not become ready. Close Open Kiln and try again.".into())
}

fn stop_engine(state: &EngineState) {
    if let Ok(mut child) = state.child.lock() {
        if let Some(child) = child.take() {
            let _ = child.kill();
        }
    }
}

fn write_connection(directory: &std::path::Path, connection: &Connection) -> Result<(), String> {
    use std::io::Write;
    let dest = directory.join("mcp-connection.json");
    // Single-instance app. Replace a stale descriptor from an unclean shutdown.
    if dest.exists() {
        std::fs::remove_file(&dest).map_err(|e| e.to_string())?;
    }
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let temporary = directory.join(format!("mcp-{}.tmp", OsRng.next_u64()));
    let mut file = options.open(&temporary).map_err(|e| e.to_string())?;
    let write = serde_json::to_vec(connection).map_err(|e| e.to_string())?;
    let result = file.write_all(&write).and_then(|_| file.sync_all());
    drop(file);
    if let Err(err) = result.and_then(|_| std::fs::rename(&temporary, &dest)) {
        let _ = std::fs::remove_file(temporary);
        return Err(err.to_string());
    }
    Ok(())
}

fn fail(app: &tauri::AppHandle, message: String) {
    let state = app.state::<EngineState>();
    let details = state
        .diagnostics
        .lock()
        .map(|lines| lines.iter().cloned().collect::<Vec<_>>().join("\n"))
        .unwrap_or_default();
    if let Ok(mut result) = state.result.lock() {
        *result = Some(Err(if details.is_empty() {
            message
        } else {
            format!("{message}\n\n{details}")
        }));
    };
}

async fn start_engine(app: tauri::AppHandle) -> Result<(), String> {
    let data_dir = app
        .path()
        .app_data_dir()
        .map_err(|e| format!("Cannot locate application data: {e}"))?;
    std::fs::create_dir_all(&data_dir)
        .map_err(|e| format!("Cannot create {}: {e}", data_dir.display()))?;
    // Release immediately before spawning. The token and authenticated readiness
    // check ensure a port race cannot silently connect us to another service.
    let socket =
        TcpListener::bind("127.0.0.1:0").map_err(|e| format!("Cannot reserve local port: {e}"))?;
    let port = socket.local_addr().map_err(|e| e.to_string())?.port();
    let mut token_bytes = [0u8; 32];
    OsRng.fill_bytes(&mut token_bytes);
    let token: String = token_bytes
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect();
    let base_url = format!("http://127.0.0.1:{port}");
    let command = app
        .shell()
        .sidecar("open-kiln-engine")
        .map_err(|e| format!("Bundled engine is unavailable. Reinstall Open Kiln: {e}"))?
        .args([
            "--host",
            "127.0.0.1",
            "--port",
            &port.to_string(),
            "--data-dir",
        ])
        .arg(&data_dir)
        .env("OPEN_KILN_TOKEN", &token)
        .env("OPEN_KILN_DATA_DIR", &data_dir)
        .env("OPEN_KILN_WEB_DIR", "")
        .current_dir(&data_dir)
        .set_process_group(true)
        .kill_on_drop(true);
    drop(socket);
    let (mut events, child) = command
        .spawn()
        .map_err(|e| format!("Cannot start bundled engine: {e}"))?;
    *app.state::<EngineState>()
        .child
        .lock()
        .map_err(|_| "Engine state unavailable")? = Some(child);
    let event_app = app.clone();
    let redact_token = token.clone();
    tauri::async_runtime::spawn(async move {
        while let Some(event) = events.recv().await {
            match event {
                CommandEvent::Stderr(bytes) | CommandEvent::Stdout(bytes) => {
                    let line = String::from_utf8_lossy(&bytes).replace(&redact_token, "[redacted]");
                    let state = event_app.state::<EngineState>();
                    if let Ok(mut lines) = state.diagnostics.lock() {
                        lines.push_back(line.chars().take(1200).collect());
                        while lines.len() > 12 {
                            lines.pop_front();
                        }
                    };
                }
                CommandEvent::Terminated(payload) => {
                    fail(
                        &event_app,
                        format!(
                            "The local engine stopped (exit {:?}). Close Open Kiln and reopen it.",
                            payload.code
                        ),
                    );
                    break;
                }
                CommandEvent::Error(error) => {
                    fail(
                        &event_app,
                        format!("The local engine could not run: {error}"),
                    );
                    break;
                }
                _ => {}
            }
        }
    });
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(2))
        .no_proxy()
        .build()
        .map_err(|e| e.to_string())?;
    let deadline = Instant::now() + Duration::from_secs(60);
    while Instant::now() < deadline {
        if let Some(Err(error)) = app
            .state::<EngineState>()
            .result
            .lock()
            .map_err(|_| "Engine state unavailable")?
            .clone()
        {
            return Err(error);
        }
        let health = client
            .get(format!("{base_url}/api/v1/health"))
            .bearer_auth(&token)
            .send()
            .await;
        if matches!(health, Ok(response) if response.status().is_success()) {
            let authorized = client
                .get(format!("{base_url}/api/v1/workspaces"))
                .bearer_auth(&token)
                .send()
                .await;
            let unauthorized = client
                .get(format!("{base_url}/api/v1/workspaces"))
                .send()
                .await;
            if matches!(authorized, Ok(response) if response.status().is_success())
                && matches!(unauthorized, Ok(response) if response.status().as_u16() == 401)
            {
                let mut bridge = std::env::current_exe().map_err(|e| e.to_string())?;
                bridge.set_file_name(format!("open-kiln-engine{}", std::env::consts::EXE_SUFFIX));
                let connection = Connection {
                    base_url,
                    token,
                    mcp_executable: bridge.to_string_lossy().into_owned(),
                };
                write_connection(&data_dir, &connection)?;
                *app.state::<EngineState>()
                    .result
                    .lock()
                    .map_err(|_| "Engine state unavailable")? = Some(Ok(connection));
                return Ok(());
            }
        }
        tokio::time::sleep(Duration::from_millis(250)).await;
    }
    Err("The bundled engine did not pass its authenticated readiness check within 60 seconds. Check available disk space and reopen Open Kiln.".into())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_shell::init())
        .manage(EngineState::default())
        .invoke_handler(tauri::generate_handler![connection])
        .setup(|app| {
            let handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                if let Err(error) = start_engine(handle.clone()).await {
                    fail(&handle, error);
                    stop_engine(&handle.state::<EngineState>());
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Unable to initialize the Open Kiln desktop window");
    app.run(|handle, event| {
        if matches!(event, RunEvent::Exit | RunEvent::ExitRequested { .. }) {
            stop_engine(&handle.state::<EngineState>());
            if let Ok(directory) = handle.path().app_data_dir() {
                let _ = std::fs::remove_file(directory.join("mcp-connection.json"));
            }
        }
    });
}
