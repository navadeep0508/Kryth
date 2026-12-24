//! Automated WebSocket integration tests for KRYTH's CDP client and hybrid
//! browser primitives (including cross-origin iframe extraction & clicking).
//!
//! Spins up a real loopback WebSocket mock CDP server using `tokio-tungstenite`
//! so every test exercises the actual JSON-RPC wire protocol, `sessionId`
//! flattening, error propagation, and coordinate translation without needing
//! a live Edge/WebView2 process.

use crate::browser::cdp::{self, CdpConnection};
use crate::browser::hybrid::{
    click_frame_ref_inner, extract_frame_elements_inner, flatten_frame_tree, list_frames_inner,
    offset_frame_coords,
};
use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use std::sync::{Arc, Mutex};
use tokio::net::TcpListener;
use tokio_tungstenite::{accept_async, tungstenite::Message};

type RecordedMsg = Value;
type MockHandler = Arc<dyn Fn(&str, &Value, Option<&str>) -> Result<Value, Value> + Send + Sync>;

async fn spawn_mock_cdp(handler: MockHandler) -> (String, Arc<Mutex<Vec<RecordedMsg>>>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.expect("bind loopback");
    let addr = listener.local_addr().expect("local_addr");
    let recorded: Arc<Mutex<Vec<RecordedMsg>>> = Arc::new(Mutex::new(Vec::new()));
    let recorded_srv = Arc::clone(&recorded);

    tokio::spawn(async move {
        if let Ok((stream, _)) = listener.accept().await {
            if let Ok(ws) = accept_async(stream).await {
                let (mut sink, mut reader) = ws.split();
                while let Some(Ok(msg)) = reader.next().await {
                    if let Message::Text(text) = msg {
                        let Ok(val) = serde_json::from_str::<Value>(&text) else {
                            continue;
                        };
                        recorded_srv.lock().unwrap().push(val.clone());
                        let id = val.get("id").and_then(|v| v.as_u64()).unwrap_or(0);
                        let method = val.get("method").and_then(|v| v.as_str()).unwrap_or("");
                        let params = val.get("params").cloned().unwrap_or(json!({}));
                        let session = val.get("sessionId").and_then(|v| v.as_str());
                        let reply = match handler(method, &params, session) {
                            Ok(result) => json!({ "id": id, "result": result }),
                            Err(error) => json!({ "id": id, "error": error }),
                        };
                        let _ = sink.send(Message::Text(reply.to_string().into())).await;
                    }
                }
            }
        }
    });

    (format!("ws://{addr}"), recorded)
}

#[test]
fn flatten_frame_tree_classifies_same_and_cross_origin() {
    let tree = json!({
        "frame": { "id": "main", "url": "https://app.example.com/", "securityOrigin": "https://app.example.com" },
        "childFrames": [
            {
                "frame": { "id": "same1", "url": "https://app.example.com/embed", "securityOrigin": "https://app.example.com" },
                "childFrames": []
            },
            {
                "frame": { "id": "xo1", "url": "https://payments.other.com/checkout", "securityOrigin": "https://payments.other.com" },
                "childFrames": []
            },
            {
                "frame": { "id": "sandbox1", "url": "about:srcdoc", "securityOrigin": "null" },
                "childFrames": []
            }
        ]
    });
    let frames = flatten_frame_tree(&tree);
    assert_eq!(frames.len(), 4);
    assert_eq!(frames[0]["is_main"], true);
    assert_eq!(frames[0]["is_cross_origin"], false);
    assert_eq!(frames[1]["frame_id"], "same1");
    assert_eq!(frames[1]["is_cross_origin"], false);
    assert_eq!(frames[2]["frame_id"], "xo1");
    assert_eq!(frames[2]["is_cross_origin"], true);
    assert_eq!(frames[3]["frame_id"], "sandbox1");
    assert_eq!(frames[3]["is_cross_origin"], true);
}

#[test]
fn offset_frame_coords_maps_and_clamps_to_top_viewport() {
    // Iframe sits at (200, 100); element inside iframe is at (50, 40); top viewport is 1000x500.
    let (px, py, xn, yn) = offset_frame_coords(50.0, 40.0, 200.0, 100.0, 1000.0, 500.0);
    assert_eq!((px, py, xn, yn), (250.0, 140.0, 250, 280));

    // Out-of-bounds clamps cleanly.
    let (cx, cy, cxn, cyn) = offset_frame_coords(900.0, 900.0, 200.0, 100.0, 1000.0, 500.0);
    assert_eq!((cx, cy, cxn, cyn), (1000.0, 500.0, 1000, 1000));
}

#[tokio::test]
async fn cdp_list_frames_routes_session_and_detects_cross_origin() {
    let handler: MockHandler = Arc::new(|method, _params, session| {
        assert_eq!(session, Some("sess-tab-2"));
        assert_eq!(method, cdp::page::GET_FRAME_TREE);
        Ok(json!({
            "frameTree": {
                "frame": { "id": "main", "url": "https://a.test", "securityOrigin": "https://a.test" },
                "childFrames": [
                    { "frame": { "id": "xo-frame", "url": "https://b.test", "securityOrigin": "https://b.test" } }
                ]
            }
        }))
    });
    let (ws_url, _recorded) = spawn_mock_cdp(handler).await;
    let cdp = CdpConnection::connect(&ws_url).await.expect("connect");

    let res = list_frames_inner(&cdp, "sess-tab-2", "tab-2").await.expect("list_frames");
    assert_eq!(res["ok"], true);
    assert_eq!(res["tab_id"], "tab-2");
    assert_eq!(res["count"], 2);
    assert_eq!(res["cross_origin_count"], 1);
}

#[tokio::test]
async fn cdp_extract_frame_elements_translates_coords_via_isolated_world() {
    let handler: MockHandler = Arc::new(|method, params, session| {
        assert_eq!(session, Some("sess-xo"));
        match method {
            cdp::dom::GET_FRAME_OWNER => {
                assert_eq!(params["frameId"], "xo-1");
                Ok(json!({ "backendNodeId": 77 }))
            }
            cdp::dom::GET_BOX_MODEL => {
                assert_eq!(params["backendNodeId"], 77);
                // Frame at (200, 100), size 400x200
                Ok(json!({ "model": { "content": [200, 100, 600, 100, 600, 300, 200, 300] } }))
            }
            cdp::page::CREATE_ISOLATED_WORLD => {
                assert_eq!(params["frameId"], "xo-1");
                Ok(json!({ "executionContextId": 42 }))
            }
            cdp::runtime::EVALUATE => {
                if params.get("contextId").and_then(|v| v.as_i64()) == Some(42) {
                    Ok(json!({
                        "result": {
                            "value": {
                                "url": "https://other.test/pay",
                                "title": "Pay",
                                "generation": 1,
                                "viewport": { "width": 400, "height": 200 },
                                "elements": [
                                    { "id": "@e1", "ref": "@e1", "tag": "button", "role": "button", "label": "Pay Now", "x_norm": 500, "y_norm": 500 }
                                ]
                            }
                        }
                    }))
                } else {
                    // Top-level viewport probe
                    Ok(json!({ "result": { "value": { "w": 1000, "h": 500 } } }))
                }
            }
            other => Err(json!({ "code": -32601, "message": format!("unexpected {other}") })),
        }
    });
    let (ws_url, _recorded) = spawn_mock_cdp(handler).await;
    let cdp = CdpConnection::connect(&ws_url).await.expect("connect");

    let res = extract_frame_elements_inner(&cdp, "sess-xo", "tab-1", "xo-1")
        .await
        .expect("extract");
    assert_eq!(res["ok"], true);
    assert_eq!(res["count"], 1);
    let el = &res["elements"][0];
    // Center of 400x200 frame at (200, 100) => top_px = 400, top_py = 200 => norm (400, 400) on 1000x500
    assert_eq!(el["top_px"], 400.0);
    assert_eq!(el["top_py"], 200.0);
    assert_eq!(el["x_norm"], 400);
    assert_eq!(el["y_norm"], 400);
    assert_eq!(el["frame_id"], "xo-1");
}

#[tokio::test]
async fn cdp_extract_frame_elements_falls_back_to_vision_on_isolated_world_error() {
    let handler: MockHandler = Arc::new(|method, _params, _session| match method {
        cdp::dom::GET_FRAME_OWNER => Ok(json!({ "backendNodeId": 88 })),
        cdp::dom::GET_BOX_MODEL => Ok(json!({ "model": { "content": [10, 20, 310, 20, 310, 220, 10, 220] } })),
        cdp::runtime::EVALUATE => Ok(json!({ "result": { "value": { "w": 1280, "h": 720 } } })),
        cdp::page::CREATE_ISOLATED_WORLD => Err(json!({ "code": -32000, "message": "OOPIF blocked" })),
        other => Err(json!({ "code": -32601, "message": format!("unexpected {other}") })),
    });
    let (ws_url, _recorded) = spawn_mock_cdp(handler).await;
    let cdp = CdpConnection::connect(&ws_url).await.expect("connect");

    let res = extract_frame_elements_inner(&cdp, "sess-1", "tab-1", "oopif-9")
        .await
        .expect("fallback");
    assert_eq!(res["ok"], false);
    assert_eq!(res["needs_vision"], true);
    assert_eq!(res["code"], "FRAME_ISOLATED_WORLD_FAILED");
}

#[tokio::test]
async fn cdp_click_frame_ref_dispatches_mouse_at_offset_viewport_coords() {
    let handler: MockHandler = Arc::new(|method, params, session| {
        assert_eq!(session, Some("sess-click"));
        match method {
            cdp::dom::GET_FRAME_OWNER => Ok(json!({ "backendNodeId": 55 })),
            cdp::dom::GET_BOX_MODEL => Ok(json!({ "model": { "content": [100, 50, 500, 50, 500, 250, 100, 250] } })),
            cdp::page::CREATE_ISOLATED_WORLD => Ok(json!({ "executionContextId": 9 })),
            cdp::runtime::EVALUATE => {
                assert_eq!(params["contextId"], 9);
                Ok(json!({
                    "result": {
                        "value": { "ok": true, "id": "@e1", "tag": "button", "label": "Submit", "px": 30.0, "py": 40.0, "generation": 2 }
                    }
                }))
            }
            cdp::input::DISPATCH_MOUSE_EVENT => Ok(json!({})),
            other => Err(json!({ "code": -32601, "message": format!("unexpected {other}") })),
        }
    });
    let (ws_url, recorded) = spawn_mock_cdp(handler).await;
    let cdp = CdpConnection::connect(&ws_url).await.expect("connect");

    let res = click_frame_ref_inner(&cdp, "sess-click", "tab-1", "xo-2", "@e1", Some(2))
        .await
        .expect("click");
    assert_eq!(res["ok"], true);
    assert_eq!(res["px"], 130.0);
    assert_eq!(res["py"], 90.0);

    let msgs = recorded.lock().unwrap();
    let mouse_events: Vec<&Value> = msgs
        .iter()
        .filter(|m| m.get("method").and_then(|v| v.as_str()) == Some(cdp::input::DISPATCH_MOUSE_EVENT))
        .collect();
    assert_eq!(mouse_events.len(), 3);
    assert_eq!(mouse_events[0]["params"]["type"], "mouseMoved");
    assert_eq!(mouse_events[1]["params"]["type"], "mousePressed");
    assert_eq!(mouse_events[2]["params"]["type"], "mouseReleased");
    assert_eq!(mouse_events[1]["params"]["x"], 130.0);
    assert_eq!(mouse_events[1]["params"]["y"], 90.0);
}

#[tokio::test]
async fn cdp_multi_tab_session_isolation_preserves_session_id() {
    let handler: MockHandler = Arc::new(|_method, _params, session| {
        Ok(json!({ "echo_session": session.unwrap_or("") }))
    });
    let (ws_url, recorded) = spawn_mock_cdp(handler).await;
    let cdp = CdpConnection::connect(&ws_url).await.expect("connect");

    let r1 = cdp.send_session(cdp::runtime::EVALUATE, json!({ "expression": "1" }), "sess-tab-A").await.unwrap();
    let r2 = cdp.send_session(cdp::runtime::EVALUATE, json!({ "expression": "2" }), "sess-tab-B").await.unwrap();
    assert_eq!(r1["echo_session"], "sess-tab-A");
    assert_eq!(r2["echo_session"], "sess-tab-B");

    let msgs = recorded.lock().unwrap();
    assert_eq!(msgs[0]["sessionId"], "sess-tab-A");
    assert_eq!(msgs[1]["sessionId"], "sess-tab-B");
}

#[tokio::test]
async fn cdp_error_response_propagates_cleanly() {
    let handler: MockHandler = Arc::new(|_method, _params, _session| {
        Err(json!({ "code": -32000, "message": "Target closed" }))
    });
    let (ws_url, _recorded) = spawn_mock_cdp(handler).await;
    let cdp = CdpConnection::connect(&ws_url).await.expect("connect");

    let err = cdp.send_session(cdp::page::HANDLE_JAVASCRIPT_DIALOG, json!({ "accept": true }), "sess-dead").await.unwrap_err();
    assert!(err.contains("Target closed"), "expected error message, got: {err}");
}
