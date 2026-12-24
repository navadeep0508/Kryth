import { describe, expect, it } from "vitest";
import {
  pickPrimaryModifiedFilePath,
  resolveRightPanelSelection,
  type RightPanelTabCandidate,
} from "./rightPanelSelection";

describe("rightPanelSelection", () => {
  it("focuses the single modified file", () => {
    const tabs: RightPanelTabCandidate[] = [
      { id: "file:src/app.py", kind: "file", title: "app.py", path: "src/app.py" },
    ];
    expect(
      resolveRightPanelSelection({
        tabs,
        activeTabId: null,
        changedFilePaths: ["src/app.py"],
        userSelectedTab: false,
        latestNewArtifactTabId: null,
        latestNewArtifactHasContent: false,
      }),
    ).toBe("file:src/app.py");
  });

  it("focuses the first genuinely modified source file when multiple files and an empty artifact exist", () => {
    const tabs: RightPanelTabCandidate[] = [
      { id: "artifact:c1", kind: "artifact", title: "artifact.md", content: "" },
      { id: "file:.kryth/artifacts/s1/task.md", kind: "file", title: "task.md", path: ".kryth/artifacts/s1/task.md" },
      { id: "file:database.py", kind: "file", title: "database.py", path: "database.py" },
      { id: "file:app.py", kind: "file", title: "app.py", path: "app.py" },
    ];
    expect(
      resolveRightPanelSelection({
        tabs,
        activeTabId: "artifact:c1",
        changedFilePaths: [".kryth/artifacts/s1/task.md", "database.py", "app.py"],
        userSelectedTab: false,
        latestNewArtifactTabId: "artifact:c1",
        latestNewArtifactHasContent: false,
      }),
    ).toBe("file:database.py");
  });

  it("preserves user selection and does not reset during async streaming of additional files", () => {
    const tabs: RightPanelTabCandidate[] = [
      { id: "file:database.py", kind: "file", title: "database.py", path: "database.py" },
      { id: "file:app.py", kind: "file", title: "app.py", path: "app.py" },
      { id: "file:tests/test_app.py", kind: "file", title: "test_app.py", path: "tests/test_app.py" },
    ];
    // User clicked app.py manually; tests/test_app.py arrives asynchronously later
    expect(
      resolveRightPanelSelection({
        tabs,
        activeTabId: "file:app.py",
        changedFilePaths: ["database.py", "app.py", "tests/test_app.py"],
        userSelectedTab: true,
        latestNewArtifactTabId: null,
        latestNewArtifactHasContent: false,
      }),
    ).toBe("file:app.py");

    // Even without explicit user click, once file:database.py is focused, streaming a 3rd file keeps file:database.py
    expect(
      resolveRightPanelSelection({
        tabs,
        activeTabId: "file:database.py",
        changedFilePaths: ["database.py", "app.py", "tests/test_app.py"],
        userSelectedTab: false,
        latestNewArtifactTabId: null,
        latestNewArtifactHasContent: false,
      }),
    ).toBe("file:database.py");
  });

  it("preserves empty state when no files or non-empty artifacts exist", () => {
    expect(
      resolveRightPanelSelection({
        tabs: [{ id: "artifact:c1", kind: "artifact", title: "artifact.md", content: "   " }],
        activeTabId: null,
        changedFilePaths: [],
        userSelectedTab: false,
        latestNewArtifactTabId: "artifact:c1",
        latestNewArtifactHasContent: false,
      }),
    ).toBeNull();
  });

  it("handles deleted/renamed/created paths uniformly", () => {
    expect(pickPrimaryModifiedFilePath(["old_name.ts", "new_name.ts"])).toBe("old_name.ts");
  });
});
