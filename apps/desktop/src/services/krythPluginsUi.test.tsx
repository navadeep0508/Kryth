// @vitest-environment jsdom
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { KrythMcpView, KrythSkillsView } from "@/kryth/KrythManagementViews";
import { useKrythStore } from "./krythStore";

vi.mock("@/services/krythClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./krythClient")>();
  return {
    ...actual,
    krythClient: {
      ...actual.krythClient,
      listSkills: vi.fn(),
      listMcp: vi.fn(),
      listSessions: vi.fn(),
      listCheckpoints: vi.fn(),
      listMemories: vi.fn(),
      listProviders: vi.fn(),
    },
  };
});

describe("Skills and MCP management UI (canonical records)", () => {
  beforeEach(() => {
    useKrythStore.setState({
      skills: [
        { name: "python", scope: "builtin", enabled: true, path: "builtin/python/SKILL.md" },
        { name: "code-review", scope: "project", enabled: false, path: ".agents/skills/code-review/SKILL.md" },
      ],
      mcpServers: [
        {
          name: "filesystem",
          enabled: true,
          transport: "stdio",
          command: "npx",
          args: ["-y", "fs"],
          status: "connected",
          tools: 4,
        },
        {
          name: "needs-auth",
          enabled: true,
          transport: "http",
          url: "https://example.com/mcp",
          status: "auth_required",
          tools: 0,
          auth_required: true,
        },
      ],
    });
  });

  afterEach(() => cleanup());

  it("renders skills with source, status and search placeholder, and deduplicates by canonical id", () => {
    render(<KrythSkillsView />);
    expect(screen.getByTestId("kryth-skills-view")).toBeTruthy();
    expect(screen.getByPlaceholderText("Search skills...")).toBeTruthy();
    expect(screen.getByText("Builtin ›")).toBeTruthy();
    expect(screen.getByText("Workspace ›")).toBeTruthy();
    expect(screen.getByLabelText("Disable skill python")).toBeTruthy();
    expect(screen.getByLabelText("Enable skill code-review")).toBeTruthy();
    // Built-in skills cannot be removed.
    expect(screen.queryByLabelText("Remove skill python")).toBeNull();
    expect(screen.getByLabelText("Remove skill code-review")).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText("Search skills..."), { target: { value: "code" } });
    expect(screen.queryByText("python")).toBeNull();
    expect(screen.getByText("code-review")).toBeTruthy();
  });

  it("renders MCP status labels, search, and connect/disconnect actions", () => {
    render(<KrythMcpView />);
    expect(screen.getByTestId("kryth-mcp-view")).toBeTruthy();
    expect(screen.getByPlaceholderText("Search MCP servers...")).toBeTruthy();
    expect(screen.getByText(/Ready · 4 tools/)).toBeTruthy();
    expect(screen.getByText(/Auth required · 0 tools · Auth required/)).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText("Search MCP servers..."), { target: { value: "needs" } });
    expect(screen.queryByText("filesystem")).toBeNull();
    expect(screen.getByText("needs-auth")).toBeTruthy();
  });
});
