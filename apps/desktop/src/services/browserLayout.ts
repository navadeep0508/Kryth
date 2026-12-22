export interface BrowserSurfaceRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export const SIDEBAR_DEFAULT_WIDTH = 240;
export const SIDEBAR_MIN_WIDTH = 180;
export const SIDEBAR_MAX_WIDTH = 360;
export const SIDEBAR_COLLAPSED_WIDTH = 56;
export const SIDEBAR_COLLAPSE_SNAP = 110;

export const RIGHT_PANEL_DEFAULT_RATIO = 0.36;
export const RIGHT_PANEL_MIN_WIDTH = 320;
export const RIGHT_PANEL_CHAT_MIN_WIDTH = 380;
export const RIGHT_PANEL_COLLAPSE_SNAP = 140;

export function clampSidebarWidth(width: number): number {
  return Math.round(Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, width)));
}

export function defaultRightPanelWidth(windowWidth: number, leftWidth: number): number {
  const desired = Math.round(windowWidth * RIGHT_PANEL_DEFAULT_RATIO);
  return clampRightPanelWidth(desired, Math.max(0, windowWidth - leftWidth), 380);
}

export function clampRightPanelWidth(
  width: number,
  availableWidth: number,
  chatMinimum = 420,
): number {
  const usable = Math.max(320, availableWidth - chatMinimum);
  return Math.round(Math.min(usable, Math.max(320, width)));
}

export function normalizeBrowserSurfaceRect(
  rect: BrowserSurfaceRect,
): BrowserSurfaceRect {
  // A collapsed/hidden panel reports a zero-size surface. Keep the zero so
  // callers can detect the collapsed state; never inflate it to 1x1 here —
  // a phantom 1x1 WebView2 pixel could peek over sibling chrome.
  return {
    x: Math.max(0, rect.x),
    y: Math.max(0, rect.y),
    width: rect.width > 0 ? rect.width : 0,
    height: rect.height > 0 ? rect.height : 0,
  };
}

export function browserSurfaceRectsEqual(
  left: BrowserSurfaceRect,
  right: BrowserSurfaceRect,
  epsilon = 0.5,
): boolean {
  return (
    Math.abs(left.x - right.x) <= epsilon &&
    Math.abs(left.y - right.y) <= epsilon &&
    Math.abs(left.width - right.width) <= epsilon &&
    Math.abs(left.height - right.height) <= epsilon
  );
}
