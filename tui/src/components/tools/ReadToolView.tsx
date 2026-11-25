import type { SyntaxStyle } from "@opentui/core";
import type { ToolCallRecord } from "../../protocol/types.ts";
import { GLYPHS, THEME } from "../../theme/monochrome.ts";
import { clipLines, extractReadCode, guessFiletype } from "./toolHelpers.ts";

export interface DedicatedToolViewProps {
  tool: ToolCallRecord;
  expanded: boolean;
  syntaxStyle: SyntaxStyle;
  diffViewMode: "unified" | "split";
}

export function ReadToolView({ tool, expanded, syntaxStyle }: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const filePath = String(tool.arguments.path || meta.path || "");
  const shownStart = meta.shown_start as number | undefined;
  const shownEnd = meta.shown_end as number | undefined;
  const totalLines = meta.total_lines as number | undefined;

  const { startLine, code } = extractReadCode(tool.output || "");
  const lineRange =
    shownStart && shownEnd && totalLines
      ? `lines ${shownStart}-${shownEnd} of ${totalLines}`
      : totalLines !== undefined
        ? `${totalLines} lines`
        : `${code ? code.split(/\r?\n/).length : 0} lines`;

  const readState =
    tool.status === "running"
      ? "reading..."
      : tool.status === "completed"
        ? "read"
        : tool.status;

  if (!expanded) {
    return (
      <text fg={THEME.fgMuted}>
        {"  "}
        {filePath ? `${filePath}  ${GLYPHS.bullet}  ${lineRange}` : lineRange}
        {tool.status === "running" ? `  ${GLYPHS.bullet}  ${readState}` : ""}
      </text>
    );
  }

  const { shown, hiddenCount } = clipLines(code, 36);
  const filetype = guessFiletype(filePath);

  return (
    <box flexDirection="column" paddingLeft={2} gap={0}>
      <text fg={THEME.fgMuted}>
        path: {filePath || "(unknown)"} ({lineRange}) {GLYPHS.bullet} {readState}
      </text>
      {shown.trim().length > 0 ? (
        <line-number
          fg={THEME.fgDim}
          minWidth={4}
          paddingRight={1}
          lineNumberOffset={Math.max(0, startLine - 1)}
        >
          <code
            content={shown}
            filetype={filetype}
            syntaxStyle={syntaxStyle}
            fg={THEME.fgPrimary}
            conceal={false}
          />
        </line-number>
      ) : (
        <text fg={THEME.fgDim}>(empty file)</text>
      )}
      {hiddenCount > 0 && (
        <text fg={THEME.fgDim}>... {hiddenCount} more lines</text>
      )}
    </box>
  );
}
