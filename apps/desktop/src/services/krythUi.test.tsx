// @vitest-environment jsdom
import * as React from "react";
import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import KrythApp from "@/kryth/KrythApp";
import { KrythManagedBrowser } from "@/kryth/KrythManagedBrowser";
import { KrythComposer } from "@/kryth/KrythComposer";
import { useKrythStore } from "./krythStore";

describe("KRYTH independent desktop UI integration", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    window.HTMLElement.prototype.scrollIntoView = vi.fn();
    useKrythStore.setState({
      connected: true,
      connecting: false,
      connectionError: null,
      sessionId: "sess_ui_1",
      cwd: "C:\\workspace\\kryth",
      recentWorkspaces: ["C:\\workspace\\kryth"],
      workspaceName: "kryth",
      gitBranch: "main",
      model: "qwen/qwen3.5-122b-a10b",
      provider: "nvidia",
      executionMode: "code",
      thinkingEnabled: true,
      agentRunning: false,
      messages: [],
      planSteps: [],
      changedFiles: {},
      pendingUserInput: null,
      pendingPlanReview: null,
      sessions: [
        {
          session_id: "sess_ui_1",
          title: "KRYTH Test Session",
          cwd: "C:\\workspace\\kryth",
          created_at: "2026-12-16T00:00:00Z",
          message_count: 0,
        },
      ],
      checkpoints: [
        {
          id: "cp_001",
          label: "Initial Snapshot",
          created_at: "2026-12-16T00:00:00Z",
        },
      ],
      memories: [
        {
          id: 1,
          text: "KRYTH uses Shadow-Git checkpoints for rollback.",
          tags: "architecture",
          created_at: 1700000000,
        },
      ],
      providers: [
        {
          name: "nvidia",
          type: "openai_compatible",
          base_url: "https://integrate.api.nvidia.com/v1",
          configured: true,
          active: true,
          models: ["qwen/qwen3.5-122b-a10b"],
        },
      ],
      mcpServers: [
        {
          name: "filesystem",
          enabled: true,
          transport: "stdio",
          command: "npx",
          args: ["-y", "mcp-fs"],
          status: "connected",
          tools: 5,
        },
      ],
      skills: [
        {
          name: "desktop-engineer",
          scope: "project",
          enabled: true,
          path: "C:\\workspace\\kryth\\.agents\\skills\\desktop-engineer\\SKILL.md",
        },
      ],
      browserTarget: "internal",
      browserMode: "autonomous",
      browserPaused: false,
      browserTabs: [],
      activeBrowserTabId: null,
      browserUrl: "https://example.com",
      browserTitle: "Example",
      browserSnapshot: '@e1 button "Continue"\n@e2 textbox "Search"',
      browserScreenshotPath: null,
      browserLastAction: null,
      browserActions: [],
      connect: vi.fn().mockResolvedValue(undefined),
      restartBridge: vi.fn().mockResolvedValue(undefined),
    });
  });

  it("renders KRYTH workspace shell and switches across all independent sections without OpenWork/CUA dependencies", () => {
    render(
      <TooltipProvider>
        <KrythApp />
      </TooltipProvider>,
    );

    expect(screen.getByTestId("kryth-desktop-root")).toBeTruthy();
    expect(screen.getByText("What should we build?")).toBeTruthy();
    expect(screen.getByText("Connected")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/OpenWork/i);
    expect(document.body.textContent).not.toMatch(/OpenCode/i);

    fireEvent.click(screen.getByTestId("nav-skills"));
    expect(screen.getByTestId("kryth-skills-view")).toBeTruthy();
    expect(screen.getByText("desktop-engineer")).toBeTruthy();

    fireEvent.click(screen.getByTestId("nav-memory"));
    expect(screen.getByTestId("kryth-memory-view")).toBeTruthy();
    expect(screen.getByText("Initial Snapshot")).toBeTruthy();

    fireEvent.click(screen.getByTestId("nav-settings"));
    expect(screen.getByTestId("kryth-settings-view")).toBeTruthy();
    expect(screen.getByText("KRYTH Settings")).toBeTruthy();
  });

  it("renders the Patchright managed browser surface", () => {
    render(<KrythManagedBrowser active={true} modalOpen={false} />);
    expect(screen.getByTestId("kryth-managed-browser")).toBeTruthy();
    expect(screen.getByText("Managed Chromium Browser")).toBeTruthy();
    expect(screen.getByText("Browser not started")).toBeTruthy();
  });

  it("shows removable browser element chips in the composer and truncates long model ids", () => {
    useKrythStore.setState({
      model: "nvidia/nemotron-3.5-super-vl-120b-a12b",
      elementAttachments: [
        {
          type: "browser_element",
          ref: "@e12",
          selector: "button.submit",
          tag: "button",
          role: "button",
          text: "Submit",
          accessible_name: "Submit",
          bounds: { x: 10, y: 20, width: 80, height: 30 },
          url: "https://example.com",
          attributes: {},
        },
        {
          type: "browser_element",
          ref: "@e18",
          selector: "div.card",
          tag: "div",
          role: "region",
          text: "Card",
          accessible_name: null,
          bounds: {},
          url: "https://example.com",
          attributes: {},
        },
      ],
    });
    render(
      <TooltipProvider>
        <KrythApp />
      </TooltipProvider>,
    );
    expect(screen.getByTestId("composer-element-chips")).toBeTruthy();
    expect(screen.getByText('<button> · Submit')).toBeTruthy();
    expect(screen.getByText('<div> · Card')).toBeTruthy();
    expect(screen.getByTitle("nvidia/nemotron-3.5-super-vl-120b-a12b (nvidia)")).toBeTruthy();
    fireEvent.click(screen.getByLabelText('Remove <button> · Submit'));
    expect(screen.queryByText('<button> · Submit')).toBeNull();
    expect(screen.getByText('<div> · Card')).toBeTruthy();
  });

  it("renders the agent question prompt inside the composer card and resolves when answered", () => {
    const submitUserInput = vi.fn().mockResolvedValue(undefined);
    useKrythStore.setState({
      pendingUserInput: {
        session_id: "sess_ui_1",
        request_id: "q_42",
        question: "Which database should I use?",
        options: ["Postgres", "SQLite"],
        multi_select: false,
        input_type: "text",
        allow_custom: true,
      },
      submitUserInput,
    });
    render(
      <KrythComposer value="" onChange={vi.fn()} onSubmit={vi.fn()} variant="session" />,
    );
    const composer = screen.getByTestId("kryth-composer");
    const prompt = screen.getByTestId("composer-ask-user");
    expect(composer.contains(prompt)).toBe(true);
    expect(prompt.textContent).toContain("Which database should I use?");

    fireEvent.click(screen.getByRole("button", { name: /Postgres/ }));
    expect(submitUserInput).toHaveBeenCalledWith("q_42", "Postgres", false);

    fireEvent.click(screen.getByTitle("Skip (Esc)"));
    expect(submitUserInput).toHaveBeenCalledWith("q_42", "", true);
    expect(screen.queryByText(/Permission Required/i)).toBeNull();
  });
});
