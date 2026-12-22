// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import {
  canonicalId,
  catalogSlug,
  normalizeMcpServer,
  normalizeMcpServers,
  normalizeMcpStatus,
  normalizeSkill,
  normalizeSkills,
  mergeFlexProviderModels,
} from "./krythCatalog";

describe("canonical Skills/MCP catalog records", () => {
  it("normalizes skill records to skill:<source>:<slug> ids", () => {
    const builtin = normalizeSkill({ name: "Python", scope: "builtin", enabled: true, path: "builtin/python/SKILL.md" });
    expect(builtin.id).toBe("skill:builtin:python");
    expect(builtin.kind).toBe("skill");
    expect(builtin.source).toBe("builtin");
    expect(builtin.status).toBe("ready");

    const workspace = normalizeSkill({ name: "code-review", scope: "project", enabled: false, path: "x" });
    expect(workspace.id).toBe("skill:workspace:code-review");
    expect(workspace.status).toBe("disabled");

    const globalSkill = normalizeSkill({ name: "My Skill", scope: "user", enabled: true, path: "x" });
    expect(globalSkill.id).toBe("skill:global:my-skill");

    const errored = normalizeSkill({ name: "bad", scope: "workspace", enabled: true, error: "broken", path: "x" });
    expect(errored.status).toBe("error");
  });

  describe("flex provider model merge", () => {
    it("uses live IDs and preserves custom and enabled overrides", () => {
      const merged = mergeFlexProviderModels(
        ["live-a", "live-b"],
        ["offline-a"],
        [
          { modelId: "live-a", name: "Live A", modalities: ["text"], supportsTools: true, isFree: true, enabled: false },
          { modelId: "custom-c", name: "Custom C", modalities: ["text", "image"], supportsTools: true, isFree: false, enabled: true, custom: true },
        ],
      );
      expect(merged.map((model) => model.modelId)).toEqual(["live-a", "live-b", "custom-c"]);
      expect(merged[0].enabled).toBe(false);
      expect(merged[2].modalities).toContain("image");
    });

    it("falls back to bundled defaults when live discovery is empty", () => {
      const merged = mergeFlexProviderModels([], ["default-a", "default-b"]);
      expect(merged.map((model) => model.modelId)).toEqual(["default-a", "default-b"]);
    });
  });

  it("normalizes MCP records and five-state statuses", () => {
    const ready = normalizeMcpServer({ name: "Filesystem", enabled: true, status: "connected", transport: "stdio", tools: 2 });
    expect(ready.id).toBe("mcp:global:filesystem");
    expect(ready.source).toBe("global");
    expect(ready.status).toBe("ready");
    expect(ready.connected).toBe(true);

    const disabled = normalizeMcpServer({ name: "fs", enabled: false, status: "connected", transport: "stdio", tools: 0 });
    expect(disabled.status).toBe("ready");

    const errored = normalizeMcpServer({
      name: "broken",
      enabled: true,
      status: "error",
      last_error: "boom",
      transport: "stdio",
      tools: 0,
    });
    expect(errored.status).toBe("error");
    expect(errored.error).toBe("boom");

    expect(normalizeMcpStatus("disconnected", true, false)).toBe("disconnected");
    expect(normalizeMcpStatus("connecting", true, false)).toBe("connecting");
    expect(normalizeMcpStatus("disconnected", true, true)).toBe("auth_required");
    expect(normalizeMcpStatus("error", true, false)).toBe("error");
  });

  it("deduplicates by canonical id with deterministic ordering", () => {
    const skills = normalizeSkills([
      { name: "zeta", scope: "project", enabled: true, path: "a" },
      { name: "alpha", scope: "builtin", enabled: true, path: "b" },
      { name: "zeta", scope: "project", enabled: false, path: "c" },
      { name: "beta", scope: "user", enabled: true, path: "d" },
    ]);
    expect(skills.map((skill) => skill.id)).toEqual([
      "skill:workspace:zeta",
      "skill:global:beta",
      "skill:builtin:alpha",
    ]);
    // First record wins, no duplicate resurrection.
    expect(skills.filter((skill) => skill.id === "skill:workspace:zeta")).toHaveLength(1);
    expect(skills[0].enabled).toBe(true);

    const servers = normalizeMcpServers([
      { name: "fs", enabled: true, status: "connected", transport: "stdio", tools: 1 },
      { name: "FS", enabled: true, status: "disconnected", transport: "stdio", tools: 0 },
      { name: "git", enabled: false, status: "disconnected", transport: "stdio", tools: 0 },
    ]);
    expect(servers.map((server) => server.id)).toEqual(["mcp:global:fs", "mcp:global:git"]);
    expect(servers[0].status).toBe("ready");
  });

  it("handles slug and id edge cases", () => {
    expect(catalogSlug("  My_Skill.v2 ")).toBe("my_skill.v2");
    expect(catalogSlug("")).toBe("unnamed");
    expect(canonicalId("mcp", "global", "filesystem")).toBe("mcp:global:filesystem");
  });
});
