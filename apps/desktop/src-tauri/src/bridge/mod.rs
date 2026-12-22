use futures_util::{SinkExt, StreamExt};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc,
};
use std::time::Duration;
use tauri::ipc::Channel;
use tauri::AppHandle;
use tokio::sync::{mpsc, Mutex};
use tokio_tungstenite::connect_async_with_config;
use tokio_tungstenite::tungstenite::{
    client::IntoClientRequest,
    handshake::client::Request,
    http::header::HeaderValue,
    protocol::{Message, WebSocketConfig},
};

use crate::sidecar;
use crate::AppState;

const MAX_FRAME_BYTES: usize = 8 * 1024 * 1024;
// A single bridge command payload must not be so large that it can exhaust the
// desktop or bridge process memory. The Python bridge also caps inbound frames.
const MAX_BRIDGE_PAYLOAD_BYTES: usize = 4 * 1024 * 1024;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);

fn authenticated_request(port: u16, service_token: &str) -> Result<Request, String> {
    let mut request = format!("ws://127.0.0.1:{port}/ws")
        .into_client_request()
        .map_err(|error| format!("Invalid local bridge URL: {error}"))?;
    let token = HeaderValue::from_str(service_token)
        .map_err(|_| "Bridge service token is not a valid HTTP header value".to_string())?;
    request.headers_mut().insert("x-kryth-service-token", token);
    Ok(request)
}

#[derive(Debug, Deserialize)]
pub struct BridgeCommand {
    #[serde(rename = "type")]
    pub kind: String,
    #[serde(default)]
    pub id: Option<String>,
    #[serde(default)]
    pub payload: Option<Map<String, Value>>,
}

impl BridgeCommand {
    fn to_wire_value(&self) -> Result<Value, String> {
        let kind = self.kind.trim();
        if kind.is_empty() {
            return Err("Bridge command type cannot be empty".to_string());
        }
        // Bound the payload so an oversized forged command cannot exhaust
        // memory before it even reaches the Python bridge.
        let payload_json = serde_json::to_string(self.payload.as_ref().unwrap_or(&Map::new()))
            .map_err(|e| format!("Could not encode bridge payload: {e}"))?;
        if payload_json.len() > MAX_BRIDGE_PAYLOAD_BYTES {
            return Err(format!(
                "Bridge command payload is too large ({} bytes, max {})",
                payload_json.len(),
                MAX_BRIDGE_PAYLOAD_BYTES
            ));
        }
        // Validate the request id when one is supplied: non-empty and sane.
        if let Some(id) = &self.id {
            if id.is_empty() || id.len() > 128 {
                return Err(
                    "Bridge command id must be non-empty and at most 128 characters".to_string(),
                );
            }
        }
        Ok(json!({
            "protocol": "1.0",
            "type": kind,
            "id": self.id.clone().unwrap_or_else(|| uuid::Uuid::new_v4().to_string()),
            "payload": self.payload.clone().unwrap_or_default(),
        }))
    }
}

#[derive(Debug, Clone, Serialize)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum BridgeTransportMessage {
    Event { event: Value },
    Disconnected { reason: String },
}

pub trait BridgeEventSink: Send + Sync + 'static {
    fn send(&self, message: BridgeTransportMessage) -> Result<(), String>;
}

impl BridgeEventSink for Channel<BridgeTransportMessage> {
    fn send(&self, message: BridgeTransportMessage) -> Result<(), String> {
        Channel::send(self, message).map_err(|error| error.to_string())
    }
}

struct ActiveConnection {
    outgoing: mpsc::Sender<Message>,
    reader: tokio::task::JoinHandle<()>,
    writer: tokio::task::JoinHandle<()>,
    notify_disconnected: Option<Box<dyn FnOnce(&str) + Send>>,
}

#[derive(Default)]
pub struct BridgeConnectionManager {
    lifecycle: Mutex<()>,
    active: Mutex<Option<ActiveConnection>>,
    app: Mutex<Option<AppHandle>>,
    app_state: Mutex<Option<Arc<AppState>>>,
}

impl BridgeConnectionManager {
    pub async fn connect(
        &self,
        data_root: &str,
        events: Channel<BridgeTransportMessage>,
        app: AppHandle,
        app_state: Arc<AppState>,
    ) -> Result<(), String> {
        self.connect_with_context(data_root, events, Some(app), Some(app_state))
            .await
    }

    pub async fn connect_with_sink<S: BridgeEventSink>(
        &self,
        data_root: &str,
        events: S,
    ) -> Result<(), String> {
        self.connect_with_context(data_root, events, None, None)
            .await
    }

    async fn connect_with_context<S: BridgeEventSink>(
        &self,
        data_root: &str,
        events: S,
        app: Option<AppHandle>,
        app_state: Option<Arc<AppState>>,
    ) -> Result<(), String> {
        let _lifecycle = self.lifecycle.lock().await;
        self.disconnect_inner(false).await;
        *self.app.lock().await = app;
        *self.app_state.lock().await = app_state;
        let discovery = sidecar::read_discovery(data_root)?;
        let request = authenticated_request(discovery.port, &discovery.token)?;

        let config = WebSocketConfig::default()
            .max_message_size(Some(MAX_FRAME_BYTES))
            .max_frame_size(Some(MAX_FRAME_BYTES));
        let (socket, _) = tokio::time::timeout(
            CONNECT_TIMEOUT,
            connect_async_with_config(request, Some(config), false),
        )
        .await
        .map_err(|_| "Timed out connecting to the KRYTH bridge".to_string())?
        .map_err(|error| format!("Failed to connect to the KRYTH bridge: {error}"))?;

        let (mut sink, mut stream) = socket.split();
        let (outgoing, mut outgoing_rx) = mpsc::channel::<Message>(64);
        let writer = tokio::spawn(async move {
            while let Some(message) = outgoing_rx.recv().await {
                let closing = matches!(message, Message::Close(_));
                if sink.send(message).await.is_err() || closing {
                    break;
                }
            }
            let _ = sink.close().await;
        });

        let events = Arc::new(events);
        let disconnected_sent = Arc::new(AtomicBool::new(false));
        let reader_events = Arc::clone(&events);
        let reader_sent = Arc::clone(&disconnected_sent);
        let event_sender = outgoing.clone();
        let reader = tokio::spawn(async move {
            let mut keepalive = tokio::time::interval(Duration::from_secs(15));
            keepalive.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
            // Skip immediate first tick
            keepalive.tick().await;
            let reason = loop {
                let next_frame = tokio::select! {
                    _ = keepalive.tick() => {
                        if event_sender.send(Message::Ping(Vec::new().into())).await.is_err() {
                            break "Bridge connection writer closed".to_string();
                        }
                        continue;
                    }
                    item = stream.next() => item,
                };
                match next_frame {
                    Some(Ok(Message::Text(text))) => {
                        match serde_json::from_str::<Value>(text.as_ref()) {
                            Ok(value) => {
                                // Browser action requests are handled once by the
                                // desktop frontend (krythStore -> dispatchNativeBrowserAction),
                                // which sends browser_action_response back over this
                                // socket. Executing them here too would duplicate
                                // navigation/clicks.
                                if valid_event(&value) {
                                    if reader_events
                                        .send(BridgeTransportMessage::Event { event: value })
                                        .is_err()
                                    {
                                        break "Desktop event receiver closed".to_string();
                                    }
                                } else {
                                    break "Bridge sent an invalid event frame".to_string();
                                }
                            }
                            _ => break "Bridge sent an invalid event frame".to_string(),
                        }
                    }
                    Some(Ok(Message::Ping(payload))) => {
                        if event_sender.send(Message::Pong(payload)).await.is_err() {
                            break "Bridge connection writer closed".to_string();
                        }
                    }
                    Some(Ok(Message::Close(_))) | None => {
                        break "Bridge connection closed".to_string();
                    }
                    Some(Ok(Message::Binary(_))) => {
                        break "Bridge sent an unsupported binary frame".to_string();
                    }
                    Some(Ok(Message::Pong(_))) => {}
                    Some(Err(err)) => break format!("Bridge connection failed: {err}"),
                    Some(Ok(_)) => break "Bridge sent an unsupported frame".to_string(),
                }
            };
            let _ = event_sender.send(Message::Close(None)).await;
            if !reader_sent.swap(true, Ordering::SeqCst) {
                let _ = reader_events.send(BridgeTransportMessage::Disconnected { reason });
            }
        });

        let notifier_events = Arc::clone(&events);
        let notifier_sent = Arc::clone(&disconnected_sent);
        let notify_disconnected: Box<dyn FnOnce(&str) + Send> = Box::new(move |reason: &str| {
            if !notifier_sent.swap(true, Ordering::SeqCst) {
                let _ = notifier_events.send(BridgeTransportMessage::Disconnected {
                    reason: reason.to_string(),
                });
            }
        });

        *self.active.lock().await = Some(ActiveConnection {
            outgoing,
            reader,
            writer,
            notify_disconnected: Some(notify_disconnected),
        });
        Ok(())
    }

    pub async fn send(&self, command: BridgeCommand) -> Result<(), String> {
        let payload = command.to_wire_value()?;
        let encoded = serde_json::to_string(&payload)
            .map_err(|error| format!("Could not encode bridge command: {error}"))?;
        let active = self.active.lock().await;
        let connection = active
            .as_ref()
            .ok_or_else(|| "Not connected to the KRYTH bridge".to_string())?;
        connection
            .outgoing
            .send(Message::Text(encoded.into()))
            .await
            .map_err(|_| "KRYTH bridge connection is closed".to_string())
    }

    pub async fn disconnect(&self) {
        let _lifecycle = self.lifecycle.lock().await;
        self.disconnect_inner(true).await;
    }

    async fn disconnect_inner(&self, notify_disconnect: bool) {
        let Some(mut connection) = self.active.lock().await.take() else {
            return;
        };
        // Clear stored app/app_state so stale references are not reused.
        *self.app.lock().await = None;
        *self.app_state.lock().await = None;
        let _ = connection.outgoing.send(Message::Close(None)).await;
        connection.reader.abort();
        if notify_disconnect {
            if let Some(notify) = connection.notify_disconnected.take() {
                notify("Bridge connection closed");
            }
        }
        let mut writer = connection.writer;
        if tokio::time::timeout(Duration::from_secs(1), &mut writer)
            .await
            .is_err()
        {
            writer.abort();
        }
    }
}

fn valid_event(event: &Value) -> bool {
    event.is_object()
        && event.get("type").and_then(Value::as_str).is_some()
        && event.get("data").map(Value::is_object).unwrap_or(true)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn command_envelope_matches_python_bridge_protocol() {
        let command: BridgeCommand = serde_json::from_value(json!({
            "type": "submit_prompt",
            "id": "req-1",
            "payload": {"message": "hello"}
        }))
        .unwrap();
        let wire = command.to_wire_value().unwrap();
        assert_eq!(wire["protocol"], "1.0");
        assert_eq!(wire["type"], "submit_prompt");
        assert_eq!(wire["id"], "req-1");
        assert_eq!(wire["payload"]["message"], "hello");
    }

    #[test]
    fn generated_command_id_is_present_and_payload_defaults_to_object() {
        let command: BridgeCommand = serde_json::from_value(json!({"type": "interrupt"})).unwrap();
        let wire = command.to_wire_value().unwrap();
        assert!(wire["id"].as_str().is_some_and(|id| !id.is_empty()));
        assert_eq!(wire["payload"], json!({}));
    }

    #[test]
    fn rejects_empty_command_and_invalid_event_shapes() {
        let command: BridgeCommand = serde_json::from_value(json!({"type": " "})).unwrap();
        assert!(command.to_wire_value().is_err());
        assert!(!valid_event(&json!({"data": {}})));
        assert!(!valid_event(&json!({"type": "text_delta", "data": []})));
        assert!(valid_event(
            &json!({"type": "text_delta", "data": {"content": "x"}})
        ));
    }

    #[test]
    fn rejects_oversized_bridge_command_payload() {
        let mut huge = Map::new();
        huge.insert(
            "data".to_string(),
            Value::String("x".repeat(MAX_BRIDGE_PAYLOAD_BYTES + 1)),
        );
        let command: BridgeCommand = serde_json::from_value(json!({
            "type": "submit_prompt",
            "payload": huge
        }))
        .unwrap();
        assert!(command.to_wire_value().is_err());
    }

    #[test]
    fn rejects_invalid_bridge_command_request_id() {
        let command: BridgeCommand = serde_json::from_value(json!({
            "type": "submit_prompt",
            "id": "",
        }))
        .unwrap();
        assert!(command.to_wire_value().is_err());

        let command: BridgeCommand = serde_json::from_value(json!({
            "type": "submit_prompt",
            "id": "x".repeat(129),
        }))
        .unwrap();
        assert!(command.to_wire_value().is_err());

        let command: BridgeCommand = serde_json::from_value(json!({
            "type": "submit_prompt",
            "id": "valid-id-123",
        }))
        .unwrap();
        assert!(command.to_wire_value().is_ok());
    }

    #[test]
    fn authentication_token_is_sent_in_header_and_never_in_url() {
        let request = authenticated_request(54321, "test-secret").unwrap();
        assert_eq!(request.uri().to_string(), "ws://127.0.0.1:54321/ws");
        assert_eq!(request.headers()["x-kryth-service-token"], "test-secret");
        assert!(request.headers().get("origin").is_none());
        assert!(!request.uri().to_string().contains("test-secret"));
    }

    #[test]
    fn renderer_transport_event_does_not_have_a_credential_field() {
        let message = BridgeTransportMessage::Event {
            event: json!({"type": "session_ready", "data": {}}),
        };
        let encoded = serde_json::to_value(message).unwrap();
        assert!(encoded.get("token").is_none());
        assert_eq!(encoded["kind"], "event");
    }

    impl BridgeEventSink for mpsc::UnboundedSender<BridgeTransportMessage> {
        fn send(&self, message: BridgeTransportMessage) -> Result<(), String> {
            self.send(message)
                .map_err(|_| "Test event receiver closed".to_string())
        }
    }

    struct DisposableSidecar {
        child: std::process::Child,
        data_root: std::path::PathBuf,
    }

    impl Drop for DisposableSidecar {
        fn drop(&mut self) {
            let pid = self.child.id();
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                let _ = std::process::Command::new("taskkill")
                    .args(["/PID", &pid.to_string(), "/T", "/F"])
                    .creation_flags(0x08000000)
                    .output();
            }
            #[cfg(not(windows))]
            {
                let _ = std::process::Command::new("kill")
                    .args(["-KILL", &pid.to_string()])
                    .output();
            }
            let _ = self.child.kill();
            let _ = self.child.wait();
            let _ = std::fs::remove_dir_all(&self.data_root);
        }
    }

    async fn recv_event_type(
        rx: &mut mpsc::UnboundedReceiver<BridgeTransportMessage>,
        expected_type: &str,
    ) -> Value {
        let deadline = tokio::time::Instant::now() + Duration::from_secs(10);
        loop {
            let remaining = deadline.saturating_duration_since(tokio::time::Instant::now());
            assert!(
                !remaining.is_zero(),
                "Timed out waiting for event '{expected_type}'"
            );
            let msg = tokio::time::timeout(remaining, rx.recv())
                .await
                .expect("Timed out receiving bridge transport message")
                .expect("Bridge transport channel closed unexpectedly");
            match msg {
                BridgeTransportMessage::Event { event } => {
                    if event.get("type").and_then(Value::as_str) == Some(expected_type) {
                        return event;
                    }
                }
                BridgeTransportMessage::Disconnected { reason } => {
                    panic!("Bridge disconnected while waiting for '{expected_type}': {reason}");
                }
            }
        }
    }

    #[tokio::test]
    async fn disconnect_notifies_active_sink_once() {
        let manager = BridgeConnectionManager::default();
        let (tx, mut rx) = mpsc::unbounded_channel();
        let (outgoing, _outgoing_rx) = mpsc::channel::<Message>(4);
        let reader = tokio::spawn(async {
            tokio::time::sleep(Duration::from_secs(60)).await;
        });
        let writer = tokio::spawn(async {});
        let sent = Arc::new(AtomicBool::new(false));
        let notifier_sent = Arc::clone(&sent);
        let notifier_tx = tx.clone();
        *manager.active.lock().await = Some(ActiveConnection {
            outgoing,
            reader,
            writer,
            notify_disconnected: Some(Box::new(move |reason: &str| {
                if !notifier_sent.swap(true, Ordering::SeqCst) {
                    let _ = notifier_tx.send(BridgeTransportMessage::Disconnected {
                        reason: reason.to_string(),
                    });
                }
            })),
        });

        manager.disconnect().await;
        let msg = tokio::time::timeout(Duration::from_secs(1), rx.recv())
            .await
            .expect("Expected Disconnected message after disconnect()")
            .expect("Channel closed unexpectedly");
        assert!(matches!(msg, BridgeTransportMessage::Disconnected { .. }));
        assert!(rx.try_recv().is_err());
    }

    #[tokio::test]
    async fn live_python_sidecar_auth_streaming_disconnect_and_reconnect() {
        let repo_root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .parent()
            .unwrap()
            .parent()
            .unwrap()
            .to_path_buf();
        let data_root =
            std::env::temp_dir().join(format!("kryth-live-bridge-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&data_root).unwrap();
        let data_root_str = data_root.to_string_lossy().to_string();

        let mut python_cmd = std::process::Command::new("python");
        python_cmd
            .args([
                "-m",
                "kryth.bridge",
                "--ws",
                "--gui-launch",
                "--cwd",
                repo_root.to_string_lossy().as_ref(),
                "--data-root",
                &data_root_str,
            ])
            .current_dir(&repo_root)
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            python_cmd.creation_flags(0x08000000);
        }
        let child = python_cmd
            .spawn()
            .expect("Failed to spawn python -m kryth.bridge");

        let pid = child.id();
        let _guard = DisposableSidecar {
            child,
            data_root: data_root.clone(),
        };

        let stderr_lines = std::sync::Arc::new(std::sync::Mutex::new(Vec::new()));
        let discovery =
            sidecar::SidecarManager::wait_for_health(&data_root_str, Some(pid), stderr_lines)
                .await
                .expect("Sidecar failed /health check");
        assert!(!discovery.token.is_empty());
        assert_eq!(discovery.protocol, "1.0");

        // Wrong token must be rejected by the authenticated WebSocket endpoint.
        let bad_req = authenticated_request(discovery.port, "wrong-token").unwrap();
        assert!(
            connect_async_with_config(bad_req, None, false)
                .await
                .is_err(),
            "Bridge must reject invalid x-kryth-service-token"
        );

        let manager = BridgeConnectionManager::default();
        let (tx1, mut rx1) = mpsc::unbounded_channel();
        manager
            .connect_with_sink(&data_root_str, tx1)
            .await
            .expect("Failed to connect authenticated WebSocket");

        let ready1 = recv_event_type(&mut rx1, "session_ready").await;
        assert_eq!(ready1["protocol"], "1.0");
        assert!(ready1["data"]["service_epoch"].as_str().is_some());

        manager
            .send(BridgeCommand {
                kind: "get_session_history".to_string(),
                id: Some("test-hist-1".to_string()),
                payload: Some(serde_json::from_value(json!({"page": 0, "page_size": 5})).unwrap()),
            })
            .await
            .expect("Failed to send get_session_history");

        let history = recv_event_type(&mut rx1, "command_result").await;
        assert_eq!(history["request_id"], "test-hist-1");
        assert_eq!(history["data"]["command"], "get_session_history");
        assert_eq!(history["data"]["ok"], true);

        manager.disconnect().await;

        let (tx2, mut rx2) = mpsc::unbounded_channel();
        manager
            .connect_with_sink(&data_root_str, tx2)
            .await
            .expect("Failed to reconnect authenticated WebSocket");

        let ready2 = recv_event_type(&mut rx2, "session_ready").await;
        assert_eq!(ready2["protocol"], "1.0");

        // Killing the sidecar while connected must surface Disconnected on the transport channel.
        sidecar::SidecarManager::stop(pid)
            .await
            .expect("Failed to stop sidecar");
        assert!(!sidecar::SidecarManager::is_process_alive(pid));
        let disconnect_msg = tokio::time::timeout(Duration::from_secs(5), rx2.recv())
            .await
            .expect("Timed out waiting for Disconnected after sidecar termination")
            .expect("Transport channel closed without Disconnected message");
        assert!(
            matches!(disconnect_msg, BridgeTransportMessage::Disconnected { .. }),
            "Expected Disconnected after sidecar termination, got: {disconnect_msg:?}"
        );
        manager.disconnect().await;
        sidecar::cleanup_discovery(&data_root_str);
        assert!(!sidecar::discovery_path(&data_root_str).exists());
    }
}
