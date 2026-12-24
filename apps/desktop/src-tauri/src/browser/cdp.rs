//! Chrome DevTools Protocol (CDP) client — one persistent connection to the
//! KRYTH-managed Edge instance.
//!
//! Design notes:
//! - The WebSocket is split: the sink half lives behind a mutex so any task
//!   can send commands while the stream half is drained by a dedicated reader
//!   task (the previous implementation took the writer and dropped the sink,
//!   which made simultaneous send/receive impossible).
//! - Responses are routed to per-command oneshot channels by id.
//! - Events are routed to a single handler callback together with the CDP
//!   session id they belong to (flatten mode: `sessionId` on every message).

use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, RwLock};
use std::time::Duration;
use tokio::net::TcpStream;
use tokio::sync::{oneshot, Mutex};
use tokio_tungstenite::{connect_async, tungstenite::Message, MaybeTlsStream, WebSocketStream};
use tracing::warn;

type WsStream = WebSocketStream<MaybeTlsStream<TcpStream>>;
type WsSink = futures_util::stream::SplitSink<WsStream, Message>;
type WsReader = futures_util::stream::SplitStream<WsStream>;

/// Handler invoked for every CDP event: `(method, params, session_id)`.
pub type CdpEventHandler = Arc<dyn Fn(&str, &Value, Option<&str>) + Send + Sync>;

/// A live CDP connection. Cheap to clone; all clones share one socket.
pub struct CdpConnection {
    sink: Mutex<WsSink>,
    pending: Mutex<HashMap<u64, oneshot::Sender<Result<Value, String>>>>,
    next_id: AtomicU64,
    handler: RwLock<Option<CdpEventHandler>>,
    connected: AtomicBool,
    ws_url: String,
}

impl CdpConnection {
    /// Connect to a CDP WebSocket endpoint and start the reader task.
    pub async fn connect(ws_url: &str) -> Result<Arc<CdpConnection>, String> {
        let (ws, _) = connect_async(ws_url)
            .await
            .map_err(|e| format!("CDP WebSocket connect failed: {e}"))?;
        let (sink, reader) = ws.split();

        let conn = Arc::new(CdpConnection {
            sink: Mutex::new(sink),
            pending: Mutex::new(HashMap::new()),
            next_id: AtomicU64::new(1),
            handler: RwLock::new(None),
            connected: AtomicBool::new(true),
            ws_url: ws_url.to_string(),
        });

        let reader_conn = Arc::clone(&conn);
        tokio::spawn(async move {
            read_loop(reader, reader_conn).await;
        });

        Ok(conn)
    }

    /// Install the event handler (replaces any previous one).
    pub fn set_handler(&self, handler: CdpEventHandler) {
        if let Ok(mut slot) = self.handler.write() {
            *slot = Some(handler);
        }
    }

    /// True while the socket is believed to be alive.
    pub fn is_connected(&self) -> bool {
        self.connected.load(Ordering::SeqCst)
    }

    /// The WebSocket URL this connection was established with.
    pub fn ws_url(&self) -> &str {
        &self.ws_url
    }

    /// Send a browser-level CDP command and await its result.
    pub async fn send(&self, method: &str, params: Value) -> Result<Value, String> {
        self.send_inner(method, params, None).await
    }

    /// Send a CDP command on a specific (flattened) session.
    pub async fn send_session(
        &self,
        method: &str,
        params: Value,
        session_id: &str,
    ) -> Result<Value, String> {
        self.send_inner(method, params, Some(session_id)).await
    }

    async fn send_inner(
        &self,
        method: &str,
        params: Value,
        session_id: Option<&str>,
    ) -> Result<Value, String> {
        if !self.is_connected() {
            return Err(format!("CDP connection closed (while sending {method})"));
        }

        let id = self.next_id.fetch_add(1, Ordering::SeqCst);
        let (tx, rx) = oneshot::channel();
        self.pending.lock().await.insert(id, tx);

        let mut message = json!({ "id": id, "method": method, "params": params });
        if let Some(sid) = session_id {
            message["sessionId"] = json!(sid);
        }
        let payload = serde_json::to_string(&message).map_err(|e| e.to_string())?;

        if let Err(err) = self
            .sink
            .lock()
            .await
            .send(Message::Text(payload.into()))
            .await
        {
            self.pending.lock().await.remove(&id);
            return Err(format!("CDP send failed for {method}: {err}"));
        }

        match tokio::time::timeout(Duration::from_secs(30), rx).await {
            Ok(Ok(result)) => result,
            Ok(Err(_)) => Err(format!("CDP response channel closed for {method}")),
            Err(_) => {
                self.pending.lock().await.remove(&id);
                Err(format!("CDP command timed out: {method}"))
            }
        }
    }
}

/// Drain the socket, resolving pending commands and forwarding events.
async fn read_loop(mut reader: WsReader, conn: Arc<CdpConnection>) {
    while let Some(message) = reader.next().await {
        match message {
            Ok(Message::Text(text)) => route_text(&text, &conn).await,
            Ok(Message::Close(frame)) => {
                warn!("CDP socket closed: {frame:?}");
                break;
            }
            Err(err) => {
                warn!("CDP socket error: {err}");
                break;
            }
            _ => {}
        }
    }

    conn.connected.store(false, Ordering::SeqCst);
    let mut pending = conn.pending.lock().await;
    for (_, tx) in pending.drain() {
        let _ = tx.send(Err("CDP connection closed".to_string()));
    }
}

async fn route_text(text: &str, conn: &Arc<CdpConnection>) {
    let Ok(value) = serde_json::from_str::<Value>(text) else {
        return;
    };

    // Command response (has "id").
    if let Some(id) = value.get("id").and_then(|v| v.as_u64()) {
        let result = match value.get("error") {
            Some(error) => Err(format!("CDP error: {error}")),
            None => Ok(value.get("result").cloned().unwrap_or(Value::Null)),
        };
        let waiter = conn.pending.lock().await.remove(&id);
        if let Some(tx) = waiter {
            let _ = tx.send(result);
        }
        return;
    }

    // Event (has "method").
    if let Some(method) = value.get("method").and_then(|m| m.as_str()) {
        let params = value.get("params").cloned().unwrap_or(Value::Null);
        let session = value
            .get("sessionId")
            .and_then(|s| s.as_str())
            .map(|s| s.to_string());
        let handler = conn.handler.read().ok().and_then(|slot| slot.clone());
        if let Some(handler) = handler {
            handler(method, &params, session.as_deref());
        }
    }
}

// ============================================================================
// CDP domain names used by the browser runtime.
// ============================================================================

pub mod dom {
    pub const QUERY_SELECTOR: &str = "DOM.querySelector";
    pub const QUERY_SELECTOR_ALL: &str = "DOM.querySelectorAll";
    pub const GET_OUTER_HTML: &str = "DOM.getOuterHTML";
    pub const GET_ATTRIBUTES: &str = "DOM.getAttributes";
    pub const GET_DOCUMENT: &str = "DOM.getDocument";
    pub const ENABLE: &str = "DOM.enable";
    pub const GET_BOX_MODEL: &str = "DOM.getBoxModel";
    pub const RESOLVE_NODE: &str = "DOM.resolveNode";
    pub const DESCRIBE_NODE: &str = "DOM.describeNode";
    pub const GET_FRAME_OWNER: &str = "DOM.getFrameOwner";
}

pub mod input {
    pub const DISPATCH_MOUSE_EVENT: &str = "Input.dispatchMouseEvent";
    pub const DISPATCH_KEY_EVENT: &str = "Input.dispatchKeyEvent";
    pub const INSERT_TEXT: &str = "Input.insertText";
}

pub mod page {
    pub const ENABLE: &str = "Page.enable";
    pub const NAVIGATE: &str = "Page.navigate";
    pub const RELOAD: &str = "Page.reload";
    pub const STOP_LOADING: &str = "Page.stopLoading";
    pub const GET_NAVIGATION_HISTORY: &str = "Page.getNavigationHistory";
    pub const NAVIGATE_TO_HISTORY_ENTRY: &str = "Page.navigateToHistoryEntry";
    pub const FRAME_NAVIGATED: &str = "Page.frameNavigated";
    pub const NAVIGATED_WITHIN_DOCUMENT: &str = "Page.navigatedWithinDocument";
    pub const LOAD_EVENT_FIRED: &str = "Page.loadEventFired";
    pub const CAPTURE_SCREENSHOT: &str = "Page.captureScreenshot";
    pub const GET_LAYOUT_METRICS: &str = "Page.getLayoutMetrics";
    pub const ADD_SCRIPT_TO_EVALUATE_ON_NEW_DOCUMENT: &str = "Page.addScriptToEvaluateOnNewDocument";
    pub const HANDLE_JAVASCRIPT_DIALOG: &str = "Page.handleJavaScriptDialog";
    pub const GET_FRAME_TREE: &str = "Page.getFrameTree";
    pub const CREATE_ISOLATED_WORLD: &str = "Page.createIsolatedWorld";
}

pub mod network {
    pub const GET_COOKIES: &str = "Network.getCookies";
    pub const SET_COOKIES: &str = "Network.setCookies";
    pub const DELETE_COOKIES: &str = "Network.deleteCookies";
}

pub mod storage {
    pub const GET_DOM_STORAGE_ITEMS: &str = "Storage.getDOMStorageItems";
    pub const SET_DOM_STORAGE_ITEM: &str = "Storage.setDOMStorageItem";
    pub const REMOVE_DOM_STORAGE_ITEM: &str = "Storage.removeDOMStorageItem";
}

pub mod target {
    pub const CREATE_TARGET: &str = "Target.createTarget";
    pub const CLOSE_TARGET: &str = "Target.closeTarget";
    pub const ACTIVATE_TARGET: &str = "Target.activateTarget";
    pub const GET_TARGETS: &str = "Target.getTargets";
    pub const SET_AUTO_ATTACH: &str = "Target.setAutoAttach";
    pub const ATTACH_TO_TARGET: &str = "Target.attachToTarget";
    pub const ATTACHED_EVENT: &str = "Target.attachedToTarget";
    pub const CREATED_EVENT: &str = "Target.targetCreated";
    pub const DESTROYED_EVENT: &str = "Target.targetDestroyed";
    pub const INFO_CHANGED_EVENT: &str = "Target.targetInfoChanged";
    pub const CRASHED_EVENT: &str = "Target.targetCrashed";
    pub const DETACHED_EVENT: &str = "Target.detachedFromTarget";
}

pub mod runtime {
    pub const EVALUATE: &str = "Runtime.evaluate";
    pub const CALL_FUNCTION_ON: &str = "Runtime.callFunctionOn";
    pub const GET_PROPERTIES: &str = "Runtime.getProperties";
    pub const ENABLE: &str = "Runtime.enable";
}

pub mod accessibility {
    pub const ENABLE: &str = "Accessibility.enable";
    pub const GET_FULL_AX_TREE: &str = "Accessibility.getFullAXTree";
}

pub mod dom_snapshot {
    pub const CAPTURE_SNAPSHOT: &str = "DOMSnapshot.captureSnapshot";
}
