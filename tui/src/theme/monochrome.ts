import { SyntaxStyle, type CliRenderer } from "@opentui/core";

/**
 * KRYTH Design System Tokens
 *
 * Minimal monochromatic visual language (black, charcoal, white, muted gray)
 * with one restrained cool-slate accent and muted semantic status tokens.
 * Status is never communicated by color alone — always pair with GLYPHS.
 */
export const THEME = {
  // Surfaces
  bg: "#0A0A0A",
  bgElevated: "#121212",
  bgSubtle: "#171717",
  bgSelection: "#242424",
  bgHover: "#1C1C1C",

  // Borders
  border: "#2A2A2A",
  borderSubtle: "#1F1F1F",
  borderFocus: "#7EA8BE",
  borderStrong: "#D4D4D4",

  // Foreground / Typography hierarchy
  fgBright: "#FFFFFF",
  fgPrimary: "#EFEFEF",
  fgSecondary: "#B3B3B3",
  fgMuted: "#7A7A7A",
  fgDim: "#525252",
  fgInverse: "#0A0A0A",

  // Single restrained accent
  accent: "#7EA8BE",
  accentMuted: "#4B697A",

  // Semantic status (restrained, always paired with non-color glyphs)
  success: "#9BB89E",
  warning: "#D4B475",
  error: "#D47A7A",
  info: "#7EA8BE",

  // Diff viewer
  diffAddedBg: "#151D16",
  diffRemovedBg: "#1E1414",
  diffAddedFg: "#E6EFE7",
  diffRemovedFg: "#B89A9A",
  diffContextBg: "#0A0A0A",
  diffLineNumFg: "#525252",
} as const;

export const SPACING = {
  pageX: 1,
  sectionGap: 1,
  indent: 2,
  inlineGap: 1,
} as const;

export const GLYPHS = {
  brand: "◆",
  prompt: ">",
  pending: "○",
  running: "◐",
  completed: "✓",
  failed: "✕",
  cancelled: "–",
  awaitingApproval: "▲",
  bullet: "·",
  pointer: "›",
  expanded: "▾",
  collapsed: "▸",
} as const;

export type ComponentStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "awaiting_approval";

export function getStatusToken(status: ComponentStatus): {
  glyph: string;
  label: string;
  fg: string;
} {
  switch (status) {
    case "pending":
      return { glyph: GLYPHS.pending, label: "pending", fg: THEME.fgDim };
    case "running":
      return { glyph: GLYPHS.running, label: "running", fg: THEME.accent };
    case "completed":
      return { glyph: GLYPHS.completed, label: "done", fg: THEME.success };
    case "failed":
      return { glyph: GLYPHS.failed, label: "failed", fg: THEME.error };
    case "cancelled":
      return { glyph: GLYPHS.cancelled, label: "cancelled", fg: THEME.fgMuted };
    case "awaiting_approval":
      return { glyph: GLYPHS.awaitingApproval, label: "approval", fg: THEME.warning };
  }
}

export function createMonochromeSyntaxStyle(renderer: CliRenderer): SyntaxStyle {
  return SyntaxStyle.fromStyles(
    {
      default: { fg: THEME.fgPrimary },
      keyword: { fg: THEME.fgBright, bold: true },
      "keyword.import": { fg: THEME.fgBright, bold: true },
      "keyword.return": { fg: THEME.fgBright, bold: true },
      string: { fg: THEME.fgSecondary },
      comment: { fg: THEME.fgDim, italic: true },
      function: { fg: THEME.fgBright },
      "function.call": { fg: THEME.fgPrimary },
      type: { fg: THEME.accent, bold: true },
      number: { fg: THEME.fgSecondary },
      operator: { fg: THEME.fgMuted },
      punctuation: { fg: THEME.fgMuted },
      variable: { fg: THEME.fgPrimary },
      property: { fg: THEME.fgSecondary },
      "markup.heading": { fg: THEME.fgBright, bold: true },
      "markup.heading.1": { fg: THEME.fgBright, bold: true },
      "markup.heading.2": { fg: THEME.fgBright, bold: true },
      "markup.heading.3": { fg: THEME.fgPrimary, bold: true },
      "markup.strong": { fg: THEME.fgBright, bold: true },
      "markup.italic": { fg: THEME.fgSecondary, italic: true },
      "markup.raw": { fg: THEME.fgBright, bg: THEME.bgSubtle },
      "markup.raw.block": { fg: THEME.fgPrimary },
      "markup.link": { fg: THEME.accent, underline: true },
      "markup.list": { fg: THEME.fgMuted },
      "markup.quote": { fg: THEME.fgMuted, italic: true },
      conceal: { fg: THEME.fgDim },
    },
    renderer.nativeScene,
  );
}
