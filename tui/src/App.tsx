import { useKeyboard, useRenderer, useTerminalDimensions } from "@opentui/react";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import type { KrythBridgeClient } from "./bridge/client.ts";
import { APPROVAL_OPTIONS, ApprovalPrompt } from "./components/ApprovalPrompt.tsx";
import { ConversationView } from "./components/ConversationView.tsx";
import { Header } from "./components/Header.tsx";
import { ModalOverlay } from "./components/ModalOverlay.tsx";
import { PlanPanel } from "./components/PlanPanel.tsx";
import { PromptInput } from "./components/PromptInput.tsx";
import { StatusBar } from "./components/StatusBar.tsx";
import type {
  ApprovalActionValue,
  CheckpointListItem,
  McpClientItem,
  ProviderListItem,
  SessionListItem,
  ToolInfoItem,
} from "./protocol/types.ts";
import { INITIAL_STATE, appReducer } from "./state/reducer.ts";
import { THEME, createMonochromeSyntaxStyle } from "./theme/monochrome.ts";

export interface AppProps {
  client: KrythBridgeClient;
  onExit?: () => void;
}

export function App({ client, onExit }: AppProps) {
  const renderer = useRenderer();
  const { width } = useTerminalDimensions();
  const syntaxStyle = useMemo(() => createMonochromeSyntaxStyle(renderer), [renderer]);

  const [state, dispatch] = useReducer(appReducer, INITIAL_STATE);
  const [approvalSelection, setApprovalSelection] = useState(0);
  const [approvalExpanded, setApprovalExpanded] = useState(false);
  const [prefill, setPrefill] = useState<string | null>(null);
  const lastCtrlCRef = useRef(0);

  const performExit = useCallback(async () => {
    await client.shutdown();
    if (onExit) {
      onExit();
    } else {
      renderer.destroy();
    }
  }, [client, onExit, renderer]);

  useEffect(() => {
    const offEvent = client.onEvent((event) => {
      dispatch({ type: "bridge_event", event });
    });
    const offExit = client.onExit((code) => {
      if (code !== null && code !== 0) {
        dispatch({
          type: "local_notice",
          level: "error",
          text: `Python backend exited unexpectedly (code ${code})`,
        });
      }
    });
    return () => {
      offEvent();
      offExit();
    };
  }, [client]);

  useEffect(() => {
    if (state.pendingApproval) {
      setApprovalSelection(0);
      setApprovalExpanded(false);
    }
  }, [state.pendingApproval?.request_id]);

  const sendApprovalDecision = useCallback(
    (action: ApprovalActionValue) => {
      if (!state.pendingApproval) return;
      client.send("approval_response", {
        request_id: state.pendingApproval.request_id,
        action,
      });
    },
    [client, state.pendingApproval],
  );

  useKeyboard((key) => {
    if (state.pendingApproval) {
      key.preventDefault();
      if (key.name === "up") {
        setApprovalSelection((i) => Math.max(0, i - 1));
        return;
      }
      if (key.name === "down") {
        setApprovalSelection((i) => Math.min(APPROVAL_OPTIONS.length - 1, i + 1));
        return;
      }
      if (key.ctrl && key.name === "o") {
        setApprovalExpanded((v) => !v);
        return;
      }
      if (key.name === "return" || key.name === "kpenter") {
        const chosen = APPROVAL_OPTIONS[approvalSelection]?.action ?? "allow_once";
        sendApprovalDecision(chosen);
        return;
      }
      if (key.name === "y") {
        sendApprovalDecision("allow_once");
        return;
      }
      if (key.name === "a") {
        sendApprovalDecision("allow_session");
        return;
      }
      if (key.name === "n") {
        sendApprovalDecision("reject");
        return;
      }
      if (key.name === "escape") {
        sendApprovalDecision("cancel");
        return;
      }
      if (key.ctrl && key.name === "c") {
        sendApprovalDecision("cancel");
        client.send("interrupt");
        return;
      }
      return;
    }

    if (key.ctrl && key.name === "c") {
      key.preventDefault();
      const now = Date.now();
      if (state.agentState !== "idle") {
        if (now - lastCtrlCRef.current < 1200) {
          void performExit();
          return;
        }
        lastCtrlCRef.current = now;
        client.send("interrupt");
        dispatch({
          type: "local_notice",
          level: "warning",
          text: "Interrupt requested. Press Ctrl+C again within 1s to exit KRYTH.",
        });
        return;
      }
      void performExit();
      return;
    }

    if (state.modal) {
      return;
    }

    if (key.name === "escape" && state.agentState !== "idle") {
      key.preventDefault();
      client.send("interrupt");
      return;
    }

    if (key.ctrl && key.name === "o") {
      key.preventDefault();
      dispatch({ type: "toggle_details" });
      return;
    }

    if ((key.name === "tab" && key.shift) || key.name === "backtab") {
      key.preventDefault();
      client.send("set_mode", { cycle: true });
      return;
    }

    if (key.ctrl && key.name === "p") {
      key.preventDefault();
      setPrefill("/");
      return;
    }

    if (key.ctrl && key.name === "d" && state.agentState === "idle") {
      key.preventDefault();
      void performExit();
    }
  });

  const handleSlashCommand = useCallback(
    async (raw: string) => {
      const parts = raw.trim().split(/\s+/);
      const cmd = (parts[0] || "").replace(/^\//, "").toLowerCase();
      const args = parts.slice(1);

      if (cmd === "exit" || cmd === "quit") {
        await performExit();
        return;
      }

      if (cmd === "help") {
        dispatch({ type: "open_modal", modal: { kind: "help" } });
        return;
      }

      if (cmd === "diff") {
        dispatch({ type: "toggle_diff_view" });
        dispatch({
          type: "local_notice",
          level: "info",
          text: `Diff view set to ${state.diffViewMode === "unified" ? "split" : "unified"}`,
        });
        return;
      }

      if (cmd === "clear") {
        const res = await client.request("clear_session");
        if (!res.data.ok) {
          dispatch({
            type: "local_notice",
            level: "error",
            text: String(res.data.message || "Failed to clear session"),
          });
        }
        return;
      }

      if (cmd === "sessions") {
        const all = args[0]?.toLowerCase() === "all";
        const res = await client.request("list_sessions", { all });
        if (res.data.ok) {
          const items = ((res.data.data as Record<string, unknown>)?.sessions ||
            []) as SessionListItem[];
          dispatch({
            type: "open_modal",
            modal: { kind: "sessions", items, allProjects: all },
          });
        }
        return;
      }

      if (cmd === "resume") {
        if (args[0]) {
          const res = await client.request("resume_session", { session_id: args[0] });
          if (!res.data.ok) {
            dispatch({
              type: "local_notice",
              level: "error",
              text: String(res.data.message || "Failed to resume session"),
            });
          }
          return;
        }
        const res = await client.request("list_sessions", { all: false });
        if (res.data.ok) {
          const items = ((res.data.data as Record<string, unknown>)?.sessions ||
            []) as SessionListItem[];
          dispatch({
            type: "open_modal",
            modal: { kind: "sessions", items, allProjects: false },
          });
        }
        return;
      }

      if (cmd === "checkpoint" || cmd === "save") {
        const label = args.join(" ").trim() || undefined;
        const res = await client.request("save_checkpoint", { label });
        if (!res.data.ok) {
          dispatch({
            type: "local_notice",
            level: "warning",
            text: String(res.data.message || "Could not save checkpoint"),
          });
        }
        return;
      }

      if (cmd === "checkpoints") {
        const res = await client.request("list_checkpoints");
        if (res.data.ok) {
          const items = ((res.data.data as Record<string, unknown>)?.checkpoints ||
            []) as CheckpointListItem[];
          dispatch({ type: "open_modal", modal: { kind: "checkpoints", items } });
        }
        return;
      }

      if (cmd === "rewind") {
        if (args[0]) {
          const res = await client.request("rewind_checkpoint", { checkpoint_id: args[0] });
          if (!res.data.ok) {
            dispatch({
              type: "local_notice",
              level: "error",
              text: String(res.data.message || "Rewind failed"),
            });
          }
          return;
        }
        const res = await client.request("list_checkpoints");
        if (res.data.ok) {
          const items = ((res.data.data as Record<string, unknown>)?.checkpoints ||
            []) as CheckpointListItem[];
          dispatch({ type: "open_modal", modal: { kind: "checkpoints", items } });
        }
        return;
      }

      if (cmd === "compact") {
        const instructions = args.join(" ").trim() || undefined;
        dispatch({ type: "local_notice", level: "info", text: "Compacting conversation context..." });
        const res = await client.request("compact_context", { instructions }, 60000);
        if (!res.data.ok) {
          dispatch({
            type: "local_notice",
            level: "error",
            text: String(res.data.message || "Compaction failed"),
          });
        }
        return;
      }

      if (cmd === "model") {
        if (args[0]) {
          const res = await client.request("set_model", { model: args[0] });
          if (res.data.ok) {
            dispatch({
              type: "local_notice",
              level: "success",
              text: `Model set to ${args[0]}`,
            });
          } else {
            dispatch({
              type: "local_notice",
              level: "error",
              text: String(res.data.message || "Failed to set model"),
            });
          }
          return;
        }
        dispatch({ type: "local_notice", level: "info", text: "Fetching models from provider..." });
        const res = await client.request("fetch_models", {}, 30000);
        if (!res.data.ok) {
          dispatch({
            type: "local_notice",
            level: "error",
            text: String(res.data.message || "Could not fetch models"),
          });
          return;
        }
        const payload = (res.data.data || {}) as Record<string, unknown>;
        dispatch({
          type: "open_modal",
          modal: {
            kind: "models",
            provider: String(payload.provider || state.provider || "provider"),
            models: (payload.models as string[]) || [],
            current: String(payload.current || state.model),
          },
        });
        return;
      }

      if (cmd === "providers") {
        const res = await client.request("list_providers");
        if (res.data.ok) {
          const items = ((res.data.data as Record<string, unknown>)?.providers ||
            []) as ProviderListItem[];
          dispatch({ type: "open_modal", modal: { kind: "providers", items } });
        }
        return;
      }

      if (cmd === "cwd") {
        if (args[0]) {
          const res = await client.request("set_cwd", { cwd: args.join(" ") });
          if (!res.data.ok) {
            dispatch({
              type: "local_notice",
              level: "error",
              text: String(res.data.message || "Failed to switch working directory"),
            });
          }
          return;
        }
        dispatch({ type: "open_modal", modal: { kind: "cwd", currentCwd: state.cwd } });
        return;
      }

      if (cmd === "mode" || cmd === "auto" || cmd === "manual" || cmd === "plan" || cmd === "accept-edits") {
        const targetMode = cmd === "mode" ? args[0] : cmd;
        if (!targetMode) {
          dispatch({
            type: "local_notice",
            level: "info",
            text: `Execution mode: ${state.executionModeLabel} (use /mode auto|manual|plan|accept-edits or Shift+Tab)`,
          });
          return;
        }
        const res = await client.request("set_mode", { mode: targetMode });
        if (res.data.ok) {
          const d = (res.data.data || {}) as Record<string, unknown>;
          dispatch({
            type: "local_notice",
            level: "success",
            text: `Execution mode set to ${String(d.label || targetMode)} — ${String(d.summary || "")}`,
          });
        } else {
          dispatch({
            type: "local_notice",
            level: "error",
            text: String(res.data.message || "Invalid mode"),
          });
        }
        return;
      }

      if (cmd === "approval") {
        if (!args[0]) {
          dispatch({
            type: "local_notice",
            level: "info",
            text: `Approval policy: ${state.approvalPolicyLabel} (use /approval on_request|on_fail|auto|auto_edit|never|yolo)`,
          });
          return;
        }
        const res = await client.request("set_approval_policy", { policy: args[0] });
        if (res.data.ok) {
          const d = (res.data.data || {}) as Record<string, unknown>;
          dispatch({
            type: "local_notice",
            level: "success",
            text: `Approval policy set to ${String(d.label || args[0])} — ${String(d.summary || "")}`,
          });
        } else {
          dispatch({
            type: "local_notice",
            level: "error",
            text: String(res.data.message || "Invalid approval policy"),
          });
        }
        return;
      }

      if (cmd === "thinking" || cmd === "reasoning") {
        if (!args[0]) {
          const r = state.reasoning;
          dispatch({
            type: "local_notice",
            level: "info",
            text: r.enabled
              ? `Thinking: ${r.visible ? "shown" : "hidden"} (${r.effort || "default"})`
              : "Thinking: off",
          });
          return;
        }
        const res = await client.request("set_thinking", { option: args[0] });
        if (res.data.ok) {
          const d = (res.data.data || {}) as Record<string, unknown>;
          dispatch({
            type: "local_notice",
            level: "success",
            text: `Thinking updated: enabled=${String(d.enabled)} visible=${String(d.visible)}${d.effort ? ` effort=${String(d.effort)}` : ""}`,
          });
        } else {
          dispatch({
            type: "local_notice",
            level: "error",
            text: String(res.data.message || "Invalid thinking option"),
          });
        }
        return;
      }

      if (cmd === "config") {
        const res = await client.request("get_config");
        if (res.data.ok) {
          const d = (res.data.data || {}) as Record<string, unknown>;
          const lines = Object.entries(d).map(([k, v]) => ({
            label: k,
            value: typeof v === "object" && v !== null ? JSON.stringify(v) : String(v),
          }));
          dispatch({ type: "open_modal", modal: { kind: "info", title: "CONFIGURATION", lines } });
        }
        return;
      }

      if (cmd === "stats") {
        const res = await client.request("get_stats");
        if (res.data.ok) {
          const d = (res.data.data || {}) as Record<string, unknown>;
          const lines = Object.entries(d).map(([k, v]) => ({
            label: k,
            value: typeof v === "number" ? v.toLocaleString() : String(v),
          }));
          dispatch({ type: "open_modal", modal: { kind: "info", title: "SESSION STATS", lines } });
        }
        return;
      }

      if (cmd === "tools") {
        const res = await client.request("list_tools");
        if (res.data.ok) {
          const items = ((res.data.data as Record<string, unknown>)?.tools ||
            []) as ToolInfoItem[];
          dispatch({ type: "open_modal", modal: { kind: "tools", items } });
        }
        return;
      }

      if (cmd === "mcp") {
        const res = await client.request("list_mcp");
        if (res.data.ok) {
          const items = ((res.data.data as Record<string, unknown>)?.clients ||
            []) as McpClientItem[];
          dispatch({ type: "open_modal", modal: { kind: "mcp", items } });
        }
        return;
      }

      if (cmd === "doctor") {
        const res = await client.request("get_doctor");
        if (res.data.ok) {
          const d = (res.data.data || {}) as Record<string, unknown>;
          const lines = Object.entries(d).map(([k, v]) => ({
            label: k,
            value: Array.isArray(v) ? (v.length ? v.join(", ") : "none") : String(v),
          }));
          dispatch({ type: "open_modal", modal: { kind: "info", title: "KRYTH DOCTOR", lines } });
        }
        return;
      }

      dispatch({
        type: "local_notice",
        level: "error",
        text: `Unknown command: /${cmd}. Type /help for available commands.`,
      });
    },
    [
      client,
      performExit,
      state.approvalPolicyLabel,
      state.cwd,
      state.diffViewMode,
      state.executionModeLabel,
      state.model,
      state.provider,
      state.reasoning,
    ],
  );

  const handleSubmit = useCallback(
    (value: string) => {
      const trimmed = value.trim();
      if (!trimmed) return;
      if (trimmed.startsWith("/")) {
        void handleSlashCommand(trimmed);
        return;
      }
      if (state.agentState !== "idle") {
        dispatch({
          type: "local_notice",
          level: "warning",
          text: "A turn is already running. Press Esc to interrupt it first.",
        });
        return;
      }
      dispatch({ type: "user_submitted", message: trimmed });
      client.send("submit_prompt", { message: trimmed });
    },
    [client, handleSlashCommand, state.agentState],
  );

  const promptFocused = !state.pendingApproval && state.modal === null;

  return (
    <box
      flexDirection="column"
      width="100%"
      height="100%"
      backgroundColor={THEME.bg}
    >
      <Header
        model={state.model}
        provider={state.provider}
        cwd={state.cwd}
        gitBranch={state.gitBranch}
        shortId={state.shortId}
        connected={state.connected}
        width={width}
      />

      <ConversationView
        feed={state.feed}
        detailExpanded={state.detailExpanded}
        diffViewMode={state.diffViewMode}
        syntaxStyle={syntaxStyle}
        model={state.model}
        cwd={state.cwd}
        agentState={state.agentState}
        turnTokens={state.turnTokens}
      />

      <PlanPanel plan={state.plan} />

      {state.pendingApproval && (
        <ApprovalPrompt
          approval={state.pendingApproval}
          selectedIndex={approvalSelection}
          expanded={approvalExpanded}
          syntaxStyle={syntaxStyle}
          diffViewMode={state.diffViewMode}
        />
      )}

      <PromptInput
        focused={promptFocused}
        disabled={state.pendingApproval !== null || state.modal !== null}
        agentState={state.agentState}
        history={state.promptHistory}
        externalPrefill={prefill}
        onPrefillConsumed={() => setPrefill(null)}
        onSubmit={handleSubmit}
      />

      <StatusBar
        executionModeLabel={state.executionModeLabel}
        approvalPolicyLabel={state.approvalPolicyLabel}
        agentState={state.agentState}
        detailExpanded={state.detailExpanded}
        contextTokens={state.contextTokens}
        contextWindow={state.contextWindow}
        contextState={state.contextState}
        turnTokens={state.turnTokens}
        width={width}
      />

      {state.modal && (
        <ModalOverlay
          modal={state.modal}
          onClose={() => dispatch({ type: "close_modal" })}
          onSelectSession={(sid) => {
            dispatch({ type: "close_modal" });
            void client.request("resume_session", { session_id: sid });
          }}
          onDeleteSession={(sid) => {
            void client.request("delete_session", { session_id: sid }).then((res) => {
              if (res.data.ok) {
                void client.request("list_sessions", { all: false }).then((listRes) => {
                  if (listRes.data.ok) {
                    const items = ((listRes.data.data as Record<string, unknown>)?.sessions ||
                      []) as SessionListItem[];
                    dispatch({
                      type: "open_modal",
                      modal: { kind: "sessions", items, allProjects: false },
                    });
                  }
                });
              } else {
                dispatch({
                  type: "local_notice",
                  level: "error",
                  text: String(res.data.message || "Could not delete session"),
                });
              }
            });
          }}
          onSelectCheckpoint={(cpId) => {
            dispatch({ type: "close_modal" });
            void client.request("rewind_checkpoint", { checkpoint_id: cpId });
          }}
          onSelectModel={(model) => {
            dispatch({ type: "close_modal" });
            void client.request("set_model", { model });
          }}
          onSelectProvider={(provider) => {
            dispatch({ type: "close_modal" });
            void client.request("set_provider", { provider }).then((res) => {
              if (!res.data.ok) {
                dispatch({
                  type: "local_notice",
                  level: "error",
                  text: String(res.data.message || "Could not switch provider"),
                });
              }
            });
          }}
          onSubmitCwd={(cwd) => {
            dispatch({ type: "close_modal" });
            void client.request("set_cwd", { cwd }).then((res) => {
              if (!res.data.ok) {
                dispatch({
                  type: "local_notice",
                  level: "error",
                  text: String(res.data.message || "Invalid directory"),
                });
              }
            });
          }}
        />
      )}
    </box>
  );
}
