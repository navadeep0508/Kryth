import { describe, expect, it } from "vitest";
import {
  aggregateChangedFiles,
  formatDuration,
  formatReadableArgs,
  groupToolActivities,
} from "./agentActivity";
import type { KrythToolCallItem } from "./krythStore";

function makeCall(overrides: Partial<KrythToolCallItem>): KrythToolCallItem {
  return {
    callId: "call-1",
    name: "read",
    toolKind: "read",
    arguments: { path: "src/App.tsx" },
    status: "completed",
    output: "ok",
    error: null,
    diff: null,
    exitCode: null,
    durationMs: 12,
    metadata: {},
    ...overrides,
  };
}

describe("agentActivity", () => {
  it("formats durations cleanly", () => {
    expect(formatDuration(null)).toBe("");
    expect(formatDuration(5)).toBe("5ms");
    expect(formatDuration(1460)).toBe("1.5s");
  });

  it("groups consecutive explore calls while keeping singletons separate", () => {
    const calls = [
      makeCall({ callId: "1", toolKind: "read", arguments: { path: "a.ts" } }),
      makeCall({ callId: "2", toolKind: "grep", name: "grep", arguments: { pattern: "foo" } }),
      makeCall({ callId: "3", toolKind: "bash", name: "bash", arguments: { command: "npm test" } }),
    ];
    const groups = groupToolActivities(calls);
    expect(groups).toHaveLength(2);
    expect(groups[0].kind).toBe("group");
    if (groups[0].kind === "group") {
      expect(groups[0].summary).toContain("Read 1 file");
      expect(groups[0].summary).toContain("Searched 1 time");
    }
    expect(groups[1].kind).toBe("single");
  });

  it("formats readable arguments without raw content blobs", () => {
    const args = formatReadableArgs({
      path: "src/index.ts",
      content: "huge file body...",
      line: 10,
    });
    expect(args).toEqual([
      { key: "path", value: "src/index.ts" },
      { key: "line", value: "10" },
    ]);
  });

  it("aggregates created, modified, and deleted file changes", () => {
    const files = aggregateChangedFiles({
      "b.ts": {
        type: "file_diff",
        path: "b.ts",
        diff: "+1",
        is_new_file: true,
        additions: 5,
        deletions: 0,
        original_content: "",
        modified_content: "new",
      },
      "a.ts": {
        type: "file_diff",
        path: "a.ts",
        diff: "-1+1",
        is_new_file: false,
        additions: 2,
        deletions: 1,
        original_content: "old",
        modified_content: "new",
      },
    });
    expect(files.map((f) => [f.name, f.kind])).toEqual([
      ["a.ts", "modified"],
      ["b.ts", "created"],
    ]);
  });
});
