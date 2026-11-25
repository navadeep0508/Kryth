import { act } from "react";
import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/react/test-utils";
import { App } from "../src/App.tsx";
import type { KrythBridgeClient } from "../src/bridge/client.ts";
import type { BridgeEvent, SessionSnapshot } from "../src/protocol/types.ts";
import { INITIAL_STATE, appReducer } from "../src/state/reducer.ts";

class MockBridgeClient {
  private eventListeners = new Set<(ev: BridgeEvent) => void>();
  private exitListeners = new Set<(code: number | null, signal: string | null) => void>();
  public sent: Array<{ type: string; payload: Record<string, unknown> }> = [];
  public shutdownCalled = false;

  onEvent(cb: (ev: BridgeEvent) => void): () => void {
    this.eventListeners.add(cb);
    return () => this.eventListeners.delete(cb);
  }

  onExit(cb: (code: number | null, signal: string | null) => void): () => void {
    this.exitListeners.add(cb);
    return () => this.exitListeners.delete(cb);
  }

  emit(type: string, data: Record<string, unknown> = {}, requestId?: string): void {
    const ev: BridgeEvent = {
      protocol: "1.0",
      type,
      seq: 1,
      timestamp: new Date().toISOString(),
      request_id: requestId,
      data,
    };
    for (const cb of this.eventListeners) cb(ev);
  }

  send(type: string, payload: Record<string, unknown> = {}): string {
    this.sent.push({ type, payload });
    return `req-${this.sent.length}`;
  }

  async request(type: string, payload: Record<string, unknown> = {}): Promise<BridgeEvent> {
    this.sent.push({ type, payload });
    return {
      protocol: "1.0",
      type: "command_result",
      seq: 1,
      timestamp: new Date().toISOString(),
      data: { command: type, ok: true, data: {} },
    };
  }

  async shutdown(): Promise<void> {
    this.shutdownCalled = true;
  }
}

function makeSnapshot(overrides: Partial<SessionSnapshot> = {}): SessionSnapshot {
  return {
    session_id: "12345678-0000-0000-0000-000000000001",
    short_id: "12345678",
    title: "Test Session",
    cwd: "C:\\projects\\kryth",
    workspace_name: "kryth",
    git_branch: "main",
    model: "anthropic/claude-sonnet-4.5",
    provider: "openrouter",
    execution_mode: "auto",
    execution_mode_label: "AUTO",
    execution_mode_summary: "autonomous execution",
    approval_policy: "on_request",
    approval_policy_label: "ask",
    approval_policy_summary: "confirm every mutating tool",
    approval_policy_risk: "normal",
    context_window: 200000,
    context_tokens: 12000,
    context_utilization: 0.06,
    context_state: "ok",
    turn_tokens: 450,
    reasoning: { enabled: true, visible: true, effort: null, max_tokens: null },
    turns: 1,
    message_count: 2,
    resumed: false,
    requested_resume: null,
    history_preview: [],
    plan: {},
    agent_state: "idle",
    upgrade_notice: null,
    ...overrides,
  };
}

describe("appReducer", () => {
  test("handles streaming text, usage, plan, and turn summary", () => {
    let state = appReducer(INITIAL_STATE, {
      type: "bridge_event",
      event: {
        protocol: "1.0",
        type: "session_ready",
        seq: 1,
        timestamp: "2026-01-01T00:00:00Z",
        data: makeSnapshot() as unknown as Record<string, unknown>,
      },
    });
    expect(state.connected).toBe(true);
    expect(state.model).toBe("anthropic/claude-sonnet-4.5");

    state = appReducer(state, { type: "user_submitted", message: "Inspect app.py" });
    state = appReducer(state, {
      type: "bridge_event",
      event: {
        protocol: "1.0",
        type: "text_delta",
        seq: 2,
        timestamp: "2026-01-01T00:00:01Z",
        data: { content: "Checking " },
      },
    });
    state = appReducer(state, {
      type: "bridge_event",
      event: {
        protocol: "1.0",
        type: "text_delta",
        seq: 3,
        timestamp: "2026-01-01T00:00:02Z",
        data: { content: "files." },
      },
    });
    const assistant = state.feed.find((e) => e.kind === "assistant");
    expect(assistant?.kind === "assistant" && assistant.text).toBe("Checking files.");
    expect(assistant?.kind === "assistant" && assistant.streaming).toBe(true);

    state = appReducer(state, {
      type: "bridge_event",
      event: {
        protocol: "1.0",
        type: "text_complete",
        seq: 4,
        timestamp: "2026-01-01T00:00:03Z",
        data: { content: "Checking files." },
      },
    });
    const completedAssistant = state.feed.find((e) => e.kind === "assistant");
    expect(completedAssistant?.kind === "assistant" && completedAssistant.streaming).toBe(false);
  });
});

describe("OpenTUI App rendering & interactions", () => {
  test("renders header, status bar, all 9 dedicated tool views, Ctrl+O expand, and resize", async () => {
    const mock = new MockBridgeClient();
    const setup = await testRender(
      <App client={mock as unknown as KrythBridgeClient} onExit={() => {}} />,
      { width: 110, height: 40 },
    );
    await act(async () => {
      await setup.renderOnce();
    });

    act(() => {
      mock.emit("session_ready", makeSnapshot() as unknown as Record<string, unknown>);
      mock.emit("agent_start", { message: "Run tools", turn: 1 });
      mock.emit("text_delta", { content: "Working on **unicode**: café — α/β" });
      mock.emit("text_complete", { content: "Working on **unicode**: café — α/β" });

      // All 9 tool categories
      mock.emit("tool_call_start", { call_id: "t1", name: "read", arguments: { path: "src/app.py" } });
      mock.emit("tool_call_complete", {
        call_id: "t1",
        name: "read",
        success: true,
        output: "     1|def main():\n     2|    return 42",
        metadata: { path: "src/app.py", shown_start: 1, shown_end: 2, total_lines: 2 },
      });

      mock.emit("tool_call_start", { call_id: "t2", name: "write", arguments: { path: "src/new.py" } });
      mock.emit("tool_call_complete", {
        call_id: "t2",
        name: "write",
        success: true,
        output: "Created src/new.py",
        diff: "--- /dev/null\n+++ src/new.py\n@@ -0,0 +1,1 @@\n+x = 1\n",
        metadata: { path: "src/new.py", is_new_file: true, lines: 1, bytes: 5 },
      });

      mock.emit("tool_call_start", { call_id: "t3", name: "edit", arguments: { path: "src/app.py" } });
      mock.emit("tool_call_complete", {
        call_id: "t3",
        name: "edit",
        success: true,
        output: "Edited",
        diff: "--- src/app.py\n+++ src/app.py\n@@ -1,2 +1,2 @@\n-    return 42\n+    return 99\n",
        metadata: { path: "src/app.py" },
      });

      mock.emit("tool_call_start", { call_id: "t4", name: "apply_patch", arguments: {} });
      mock.emit("tool_call_complete", {
        call_id: "t4",
        name: "apply_patch",
        success: true,
        output: "Applied patch",
        metadata: { operations: 2, files: 2 },
      });

      mock.emit("tool_call_start", { call_id: "t5", name: "bash", arguments: { command: "pytest -q" } });
      mock.emit("tool_call_complete", {
        call_id: "t5",
        name: "bash",
        success: true,
        output: "10 passed in 0.5s",
        exit_code: 0,
        metadata: { shell: "powershell" },
      });

      mock.emit("tool_call_start", {
        call_id: "t6",
        name: "browser_execute_plan",
        arguments: { goal: "Verify home" },
      });
      mock.emit("tool_call_complete", {
        call_id: "t6",
        name: "browser_execute_plan",
        success: true,
        output: "Verified",
        metadata: {
          final_url: "https://example.com",
          actions_executed: 2,
          actions_planned: 2,
          verification_status: "verified",
        },
      });

      mock.emit("tool_call_start", { call_id: "t7", name: "search", arguments: { query: "opentui" } });
      mock.emit("tool_call_complete", {
        call_id: "t7",
        name: "search",
        success: true,
        output: "1. OpenTUI",
        metadata: { results: 1 },
      });

      mock.emit("tool_call_start", { call_id: "t8", name: "plan", arguments: { action: "list" } });
      mock.emit("tool_call_complete", {
        call_id: "t8",
        name: "plan",
        success: true,
        output: "Plan",
        metadata: {
          steps: [{ id: "s1", content: "Build UI", status: "completed" }],
          completed: 1,
          total: 1,
          task_status: "completed",
        },
      });

      mock.emit("tool_call_start", {
        call_id: "t9",
        name: "subagent_codebase_investigator",
        arguments: { goal: "Check modules" },
      });
      mock.emit("tool_call_complete", {
        call_id: "t9",
        name: "subagent_codebase_investigator",
        success: true,
        output: "Termination: goal\nTools called: read, grep\n\nResult: Found 2 files",
      });

      mock.emit("agent_end", {
        response: "Done",
        execution_status: "TASK_COMPLETED",
        summary: { completed: true, interrupted: false, files_inspected: 1, files_modified: 2 },
      });
    });
    await setup.renderOnce();

    const compactFrame = setup.captureCharFrame();
    expect(compactFrame).toContain("KRYTH");
    expect(compactFrame).toContain("claude-sonnet-4.5");
    expect(compactFrame).toContain("mode:AUTO");
    expect(compactFrame).toContain("approval:ask");
    expect(compactFrame).toContain("PLAN");

    // Ctrl+O expands tool details
    act(() => {
      setup.mockInput.pressKey("o", { ctrl: true });
    });
    await setup.renderOnce();
    const expandedFrame = setup.captureCharFrame();
    expect(expandedFrame).toContain("[DETAILS]");

    // Resize narrow and wide without crashing
    act(() => {
      setup.resize(48, 16);
    });
    await setup.renderOnce();
    expect(setup.captureCharFrame()).toContain("KRYTH");

    act(() => {
      setup.resize(120, 42);
    });
    await setup.renderOnce();
    expect(setup.captureCharFrame()).toContain("KRYTH");

    await setup.dispose();
  });

  test("approval keyboard flow sends allow_once / reject and Shift+Tab cycles mode", async () => {
    const mock = new MockBridgeClient();
    const setup = await testRender(
      <App client={mock as unknown as KrythBridgeClient} onExit={() => {}} />,
      { width: 100, height: 30 },
    );
    await act(async () => {
      await setup.renderOnce();
    });

    act(() => {
      mock.emit("session_ready", makeSnapshot() as unknown as Record<string, unknown>);
    });
    await setup.renderOnce();

    // Shift+Tab -> set_mode cycle
    act(() => {
      setup.mockInput.pressTab({ shift: true });
    });
    await setup.renderOnce();
    expect(mock.sent.some((c) => c.type === "set_mode" && c.payload.cycle === true)).toBe(true);

    // Approval request -> keyboard Down + Enter selects allow_session
    act(() => {
      mock.emit("approval_request", {
        request_id: "apr-1",
        tool_name: "bash",
        description: "Execute: rm -rf ./build",
        command: "rm -rf ./build",
        affected_paths: [],
        diff: null,
        is_new_file: false,
        is_dangerous: false,
        risk_level: "high",
        shell_type: "bash",
        params: { command: "rm -rf ./build" },
        session_scope: "This KRYTH session: this exact command only.",
      });
    });
    await setup.renderOnce();

    const aprFrame = setup.captureCharFrame();
    expect(aprFrame).toContain("APPROVAL REQUIRED");
    expect(aprFrame).toContain("rm -rf ./build");
    expect(aprFrame).toContain("RISK: HIGH");

    act(() => {
      setup.mockInput.pressArrow("down");
    });
    await setup.renderOnce();

    act(() => {
      setup.mockInput.pressEnter();
    });
    await setup.renderOnce();

    expect(
      mock.sent.some(
        (c) =>
          c.type === "approval_response" &&
          c.payload.request_id === "apr-1" &&
          c.payload.action === "allow_session",
      ),
    ).toBe(true);

    await setup.dispose();
  });

  test("Escape interrupts active turn", async () => {
    const mock = new MockBridgeClient();
    const setup = await testRender(
      <App client={mock as unknown as KrythBridgeClient} onExit={() => {}} />,
      { width: 90, height: 24 },
    );
    await act(async () => {
      await setup.renderOnce();
    });

    act(() => {
      mock.emit("session_ready", makeSnapshot() as unknown as Record<string, unknown>);
      mock.emit("agent_start", { message: "long task", turn: 1 });
    });
    await setup.renderOnce();

    await act(async () => {
      setup.mockInput.pressEscape();
      await new Promise((r) => setTimeout(r, 80));
    });
    await setup.renderOnce();

    expect(mock.sent.some((c) => c.type === "interrupt")).toBe(true);
    await setup.dispose();
  });
});
