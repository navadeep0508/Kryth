import { describe, expect, it } from "vitest";

import {
  browserSurfaceRectsEqual,
  clampRightPanelWidth,
  clampSidebarWidth,
  defaultRightPanelWidth,
  normalizeBrowserSurfaceRect,
} from "./browserLayout";

describe("browser layout sizing", () => {
  it("clamps right-panel width between usable limits", () => {
    expect(clampRightPanelWidth(280, 800)).toBe(320);
    expect(clampRightPanelWidth(900, 800)).toBe(380);
    expect(clampRightPanelWidth(480, 1400)).toBe(480);
  });

  it("clamps the sidebar and computes the 36% right-panel default", () => {
    expect(clampSidebarWidth(100)).toBe(180);
    expect(clampSidebarWidth(240)).toBe(240);
    expect(clampSidebarWidth(500)).toBe(360);
    expect(defaultRightPanelWidth(1280, 240)).toBe(461);
    expect(clampRightPanelWidth(900, 1040, 380)).toBe(660);
  });

  it("normalizes negative browser rectangles and keeps collapsed surfaces zero-size", () => {
    expect(normalizeBrowserSurfaceRect({ x: -4, y: -8, width: 0, height: 12 })).toEqual({
      x: 0,
      y: 0,
      width: 0,
      height: 12,
    });
    expect(normalizeBrowserSurfaceRect({ x: 4, y: 8, width: -3, height: -5 })).toEqual({
      x: 4,
      y: 8,
      width: 0,
      height: 0,
    });
  });

  it("deduplicates equivalent browser rectangles", () => {
    expect(browserSurfaceRectsEqual(
      { x: 10, y: 20, width: 500, height: 300 },
      { x: 10.2, y: 20.2, width: 500.3, height: 300.1 },
    )).toBe(true);
  });
});
