// @vitest-environment jsdom
import { describe, expect, it, vi, beforeEach } from "vitest";
import { mapKrythToolToKind, krythClient } from "./krythClient";
import { useKrythStore } from "./krythStore";

describe("krythClient tool & event mapping", () => {
  beforeEach(() => {
    useKrythStore.setState({
      connected: false,
      connecting: false,
      connectionError: null,
      messages: [],
      planSteps: [],
      changedFiles: {},
      pendingUserInput: null,
      pendingPlanReview: null,
      checkpoints: [],
      memories: [],
      mcpServers: [],
      skills: [],
      providers: [],
      browserActions: [],
      browserUrl: "",
      browserTitle: "",
      browserSnapshot: "",
      browserScreenshotPath: null,
      browserLastAction: null,
      browserPaused: false,
      browserMode: "autonomous",
      browserTarget: "internal",
      agentRunning: false,
    });
  });

  it("maps every KRYTH tool to canonical tool kind", () => {
    expect(mapKrythToolToKind("bash")).toBe("bash");
    expect(mapKrythToolToKind("terminal_start")).toBe("bash");
    expect(mapKrythToolToKind("read_file")).toBe("read");
    expect(mapKrythToolToKind("write_file")).toBe("write");
    expect(mapKrythToolToKind("multi_write")).toBe("write");
    expect(mapKrythToolToKind("edit")).toBe("edit");
    expect(mapKrythToolToKind("apply_patch")).toBe("apply_patch");
    expect(mapKrythToolToKind("glob")).toBe("glob");
    expect(mapKrythToolToKind("grep")).toBe("grep");
    expect(mapKrythToolToKind("lsp_diagnostics")).toBe("lsp");
    expect(mapKrythToolToKind("web_fetch")).toBe("webfetch");
    expect(mapKrythToolToKind("web_search")).toBe("websearch");
    expect(mapKrythToolToKind("plan")).toBe("todowrite");
    expect(mapKrythToolToKind("ask_user")).toBe("question");
    expect(mapKrythToolToKind("skill_load")).toBe("skill");
    expect(mapKrythToolToKind("subagent")).toBe("task");
    expect(mapKrythToolToKind("browser_autonomous_task")).toBe("browser");
  });

  it("hydrates session_ready and streams reasoning, text, tool calls, and diffs", () => {
    const store = useKrythStore.getState();

    store.handleBridgeEvent({
      type: "session_ready",
      seq: 1,
      data: {
        session_id: "sess_123",
        service_epoch: "epoch_1",
        cwd: "C:\\workspace\\kryth",
        workspace_name: "kryth",
        model: "qwen/qwen3.5-122b-a10b",
        provider: "nvidia",
        browser_target: "internal",
      },
    });
    expect(useKrythStore.getState().sessionId).toBe("sess_123");
    expect(useKrythStore.getState().cwd).toBe("C:\\workspace\\kryth");
    expect(useKrythStore.getState().provider).toBe("nvidia");

    store.handleBridgeEvent({ type: "agent_start", seq: 2, data: {} });
    store.handleBridgeEvent({
      type: "reasoning_delta",
      seq: 3,
      data: { content: "Checking files..." },
    });
    store.handleBridgeEvent({
      type: "text_delta",
      seq: 4,
      data: { content: "Updated main.py" },
    });
    store.handleBridgeEvent({
      type: "tool_call_start",
      seq: 5,
      data: { call_id: "tc_1", name: "edit", arguments: { path: "main.py" } },
    });
    store.handleBridgeEvent({
      type: "tool_call_complete",
      seq: 6,
      data: {
        call_id: "tc_1",
        name: "edit",
        success: true,
        output: "Edited main.py",
        error: null,
        diff: {
          type: "file_diff",
          path: "main.py",
          diff: "+print('hi')",
          is_new_file: false,
          additions: 1,
          deletions: 0,
          original_content: "",
          modified_content: "print('hi')",
        },
        exit_code: 0,
        metadata: {},
        truncated: false,
        execution_status: "completed",
      },
    });
    store.handleBridgeEvent({ type: "text_complete", seq: 7, data: {} });

    const state = useKrythStore.getState();
    expect(state.agentRunning).toBe(false);
    expect(state.messages).toHaveLength(1);
    expect(state.messages[0].reasoning).toBe("Checking files...");
    expect(state.messages[0].text).toBe("Updated main.py");
    expect(state.messages[0].toolCalls[0].toolKind).toBe("edit");
    expect(state.messages[0].toolCalls[0].diff?.additions).toBe(1);
    expect(state.changedFiles["main.py"]?.diff).toBe("+print('hi')");
  });

  it("handles user_input_required and submits answers while ignoring approval_request", async () => {
    const sendSpy = vi
      .spyOn(krythClient, "send")
      .mockResolvedValue({ command: "submit_user_input", ok: true });

    const store = useKrythStore.getState();
    store.handleBridgeEvent({
      type: "user_input_required",
      seq: 8,
      data: {
        session_id: "sess_1",
        request_id: "q_1",
        question: "Which branch should I use?",
        options: ["main", "dev"],
        multi_select: false,
        input_type: "text",
        allow_custom: true,
      },
    });
    expect(useKrythStore.getState().pendingUserInput?.request_id).toBe("q_1");
    expect(useKrythStore.getState().pendingUserInput?.question).toBe("Which branch should I use?");

    await store.submitUserInput("q_1", "main", false);
    expect(sendSpy).toHaveBeenCalledWith("submit_user_input", {
      request_id: "q_1",
      value: "main",
      skipped: false,
    });
    expect(useKrythStore.getState().pendingUserInput).toBeNull();

    store.handleBridgeEvent({
      type: "approval_request",
      seq: 9,
      data: { request_id: "apr_1", tool_name: "bash" },
    });
    expect((useKrythStore.getState() as unknown as Record<string, unknown>).pendingApproval).toBeUndefined();
    sendSpy.mockRestore();
  });

  it("tracks inbuilt browser agent actions, snapshots, screenshots, and pause/mode events", () => {
    const store = useKrythStore.getState();
    store.handleBridgeEvent({
      type: "browser_mode_changed",
      seq: 9,
      data: { mode: "interactive" },
    });
    store.handleBridgeEvent({
      type: "browser_paused_changed",
      seq: 10,
      data: { paused: true },
    });
    store.handleBridgeEvent({
      type: "browser_action_request",
      seq: 11,
      data: {
        request_id: "br_1",
        action: "snapshot",
        url: "https://example.com",
        snapshot: '@e1 button "Sign in"\n@e2 textbox "Email"',
        screenshot_path: "C:\\temp\\shot.png",
      },
    });
    store.handleBridgeEvent({
      type: "browser_action_response",
      seq: 12,
      data: {
        request_id: "br_1",
        ok: true,
        url: "https://example.com",
        snapshot: '@e1 button "Sign in"\n@e2 textbox "Email"',
        screenshot_path: "C:\\temp\\shot.png",
        outcome: "snapshot_collected",
      },
    });

    const state = useKrythStore.getState();
    expect(state.browserMode).toBe("interactive");
    expect(state.browserPaused).toBe(true);
    expect(state.browserUrl).toBe("https://example.com");
    expect(state.browserSnapshot).toContain('@e1 button "Sign in"');
    expect(state.browserScreenshotPath).toBe("C:\\temp\\shot.png");
    expect(state.browserActions[0].status).toBe("completed");
  });

  it("dispatches MCP, Skills, Checkpoints, Memory, and Provider RPC commands accurately", async () => {
    const sendSpy = vi
      .spyOn(krythClient, "send")
      .mockResolvedValue({ command: "ok", ok: true, data: {} });

    await krythClient.addMcp({ name: "fs", transport: "stdio", command: "npx", args: ["-y", "srv"] });
    await krythClient.toggleMcp("fs", false);
    await krythClient.testMcp("fs");
    await krythClient.removeMcp("fs");
    await krythClient.toggleSkill("git-engineer", false);
    await krythClient.installSkill("my-skill", "---\nname: my-skill\n---\n", "project");
    await krythClient.diffCheckpoint("cp_1");
    await krythClient.searchMemories("auth", 10);
    await krythClient.setProvider("nvidia", { api_key: "nvapi-secret", activate: true });

    expect(sendSpy).toHaveBeenCalledWith("add_mcp", {
      name: "fs",
      transport: "stdio",
      command: "npx",
      args: ["-y", "srv"],
    });
    expect(sendSpy).toHaveBeenCalledWith("toggle_mcp", { name: "fs", enabled: false });
    expect(sendSpy).toHaveBeenCalledWith("test_mcp", { name: "fs" });
    expect(sendSpy).toHaveBeenCalledWith("remove_mcp", { name: "fs" });
    expect(sendSpy).toHaveBeenCalledWith("toggle_skill", { name: "git-engineer", enabled: false });
    expect(sendSpy).toHaveBeenCalledWith("install_skill", {
      name: "my-skill",
      content: "---\nname: my-skill\n---\n",
      scope: "project",
    });
    expect(sendSpy).toHaveBeenCalledWith("diff_checkpoint", { checkpoint_id: "cp_1" });
    expect(sendSpy).toHaveBeenCalledWith("search_memories", { query: "auth", limit: 10 });
    expect(sendSpy).toHaveBeenCalledWith("set_provider", {
      provider: "nvidia",
      api_key: "nvapi-secret",
      activate: true,
    });
    sendSpy.mockRestore();
  });
});
