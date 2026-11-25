import type { SyntaxStyle } from "@opentui/core";
import type { FeedEntry } from "../state/reducer.ts";
import { GLYPHS, THEME } from "../theme/monochrome.ts";
import { ToolCallItem } from "./tools/ToolCallItem.tsx";

export interface ConversationViewProps {
  feed: FeedEntry[];
  detailExpanded: boolean;
  diffViewMode: "unified" | "split";
  syntaxStyle: SyntaxStyle;
  model: string;
  cwd: string;
  agentState: string;
  activityDescription?: string;
  turnTokens: number;
}

const MAX_COLLAPSED_ASSISTANT_LINES = 48;

function collapseLongMarkdown(
  content: string,
  expanded: boolean,
  streaming: boolean,
): { text: string; hiddenLines: number } {
  if (expanded || streaming) {
    return { text: content, hiddenLines: 0 };
  }
  const lines = content.split(/\r?\n/);
  if (lines.length <= MAX_COLLAPSED_ASSISTANT_LINES) {
    return { text: content, hiddenLines: 0 };
  }
  return {
    text: lines.slice(0, MAX_COLLAPSED_ASSISTANT_LINES).join("\n"),
    hiddenLines: lines.length - MAX_COLLAPSED_ASSISTANT_LINES,
  };
}

export function ConversationView({
  feed,
  detailExpanded,
  diffViewMode,
  syntaxStyle,
  model,
  cwd,
  agentState,
  activityDescription,
  turnTokens,
}: ConversationViewProps) {
  return (
    <scrollbox
      flexGrow={1}
      flexShrink={1}
      minHeight={0}
      stickyScroll
      stickyStart="bottom"
      scrollY
      scrollX={false}
      paddingX={1}
      paddingY={1}
      backgroundColor={THEME.bg}
    >
      {feed.length === 0 ? (
        <box flexDirection="column" paddingY={1} paddingX={1} gap={0}>
          <text>
            <span fg={THEME.accent}>{GLYPHS.brand} </span>
            <strong fg={THEME.fgBright}>KRYTH</strong>
            <span fg={THEME.fgDim}>  {GLYPHS.bullet}  </span>
            <span fg={THEME.fgMuted}>{model || "configure a model with /model"}</span>
          </text>
          <text fg={THEME.fgDim} marginTop={1}>
            Workspace: {cwd}
          </text>
          <text fg={THEME.fgMuted} marginTop={1}>
            Enter a task, @file to reference files, or / for commands.
          </text>
          <text fg={THEME.fgDim}>
            Shift+Tab mode  {GLYPHS.bullet}  Ctrl+P palette  {GLYPHS.bullet}  Ctrl+O details
          </text>
        </box>
      ) : (
        <box flexDirection="column" gap={1}>
          {feed.map((entry) => {
            if (entry.kind === "user") {
              return (
                <box
                  key={entry.id}
                  border={["left"]}
                  borderStyle="single"
                  borderColor={THEME.accent}
                  backgroundColor={THEME.bgSubtle}
                  paddingX={1}
                  paddingY={0}
                >
                  <text>
                    <strong fg={THEME.accent}>{GLYPHS.prompt} </strong>
                    <span fg={THEME.fgBright}>{entry.text}</span>
                  </text>
                </box>
              );
            }

            if (entry.kind === "assistant") {
              const { text: shownMarkdown, hiddenLines } = collapseLongMarkdown(
                entry.text,
                detailExpanded,
                entry.streaming,
              );
              return (
                <box key={entry.id} flexDirection="column" paddingLeft={2} gap={0}>
                  {entry.reasoning && detailExpanded && (
                    <box
                      border={["left"]}
                      borderStyle="single"
                      borderColor={THEME.fgDim}
                      paddingLeft={1}
                      marginBottom={1}
                    >
                      <text fg={THEME.fgDim}>{entry.reasoning}</text>
                    </box>
                  )}
                  <markdown
                    content={shownMarkdown}
                    syntaxStyle={syntaxStyle}
                    streaming={entry.streaming}
                    fg={THEME.fgPrimary}
                    conceal
                    taskMarkers={{ unchecked: "[ ]", checked: "[x]" }}
                    tableOptions={{
                      style: "columns",
                      borderColor: THEME.border,
                    }}
                  />
                  {hiddenLines > 0 && (
                    <text fg={THEME.fgDim} marginTop={0}>
                      ... {hiddenLines} more lines collapsed (Ctrl+O to expand)
                    </text>
                  )}
                </box>
              );
            }

            if (entry.kind === "tool") {
              return (
                <ToolCallItem
                  key={entry.id}
                  tool={entry.tool}
                  expanded={detailExpanded}
                  syntaxStyle={syntaxStyle}
                  diffViewMode={diffViewMode}
                />
              );
            }

            if (entry.kind === "notice") {
              const styleMap = {
                error: { fg: THEME.error, glyph: GLYPHS.failed, label: "ERROR" },
                warning: { fg: THEME.warning, glyph: GLYPHS.awaitingApproval, label: "WARN" },
                success: { fg: THEME.success, glyph: GLYPHS.completed, label: "OK" },
                info: { fg: THEME.fgMuted, glyph: GLYPHS.bullet, label: "INFO" },
              } as const;
              const style = styleMap[entry.level] ?? styleMap.info;

              if (entry.level === "error") {
                return (
                  <box
                    key={entry.id}
                    flexDirection="column"
                    border={["left"]}
                    borderStyle="single"
                    borderColor={THEME.error}
                    backgroundColor={THEME.bgElevated}
                    paddingX={1}
                  >
                    <text>
                      <strong fg={THEME.error}>
                        {style.glyph} {style.label}
                      </strong>
                      <span fg={THEME.fgDim}>  {GLYPHS.bullet}  </span>
                      <span fg={THEME.fgPrimary}>{entry.text}</span>
                    </text>
                  </box>
                );
              }

              return (
                <text key={entry.id} fg={style.fg} paddingLeft={1}>
                  {style.glyph} {entry.level === "info" ? "" : `${style.label}  `}
                  {entry.text}
                </text>
              );
            }

            if (entry.kind === "turn_summary") {
              const statusText = entry.interrupted
                ? `${GLYPHS.awaitingApproval} INTERRUPTED`
                : entry.completed
                  ? `${GLYPHS.completed} COMPLETED`
                  : `${GLYPHS.completed} DONE`;
              const statusFg = entry.interrupted ? THEME.warning : THEME.fgMuted;
              const counters: string[] = [];
              if (entry.files_inspected > 0) counters.push(`${entry.files_inspected} read`);
              if (entry.files_modified > 0) counters.push(`${entry.files_modified} modified`);
              if (entry.tests_passed) {
                counters.push(`${entry.tests_passed[0]}/${entry.tests_passed[1]} tests`);
              }
              return (
                <box key={entry.id} flexDirection="column" paddingLeft={1}>
                  <text>
                    <strong fg={statusFg}>{statusText}</strong>
                    {counters.length > 0 ? (
                      <span fg={THEME.fgDim}>
                        {"  "}
                        {GLYPHS.bullet}
                        {"  "}
                        {counters.join(`  ${GLYPHS.bullet}  `)}
                      </span>
                    ) : null}
                  </text>
                  {entry.interruption_reason && (
                    <text fg={THEME.fgMuted}>  {entry.interruption_reason}</text>
                  )}
                </box>
              );
            }

            return null;
          })}

          {agentState !== "idle" && agentState !== "responding" && agentState !== "awaiting_approval" && (
            <text fg={THEME.accent} paddingLeft={1}>
              {GLYPHS.running} {activityDescription || "Working..."}
              {turnTokens > 0 ? (
                <span fg={THEME.fgDim}> ({turnTokens.toLocaleString()} tokens)</span>
              ) : null}
            </text>
          )}
        </box>
      )}
    </scrollbox>
  );
}
