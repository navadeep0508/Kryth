import { GLYPHS, THEME } from "../../theme/monochrome.ts";
import type { DedicatedToolViewProps } from "./ReadToolView.tsx";
import { clipLines } from "./toolHelpers.ts";

export function TerminalToolView({ tool, expanded }: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const command = String(tool.arguments.command || meta.command || "").trim();
  const cwd = typeof meta.cwd === "string" ? meta.cwd : typeof tool.arguments.cwd === "string" ? tool.arguments.cwd : undefined;
  const sessionName = String(meta.name || meta.session || tool.arguments.name || "");
  const exitCode = tool.exit_code ?? (typeof meta.exit_code === "number" ? meta.exit_code : null);
  const shellName = typeof meta.shell === "string" ? meta.shell : undefined;
  const outputText = (tool.output || tool.progressLines.join("\n")).trim();
  const outputLines = outputText ? outputText.split(/\r?\n/) : [];
  const lineCount = outputLines.length;

  const summaryParts: string[] = [];
  if (sessionName) summaryParts.push(`session:${sessionName}`);
  if (shellName) summaryParts.push(shellName);
  if (cwd) summaryParts.push(`cwd:${cwd}`);
  if (exitCode !== null) summaryParts.push(`exit ${exitCode}`);
  if (lineCount > 0) summaryParts.push(`${lineCount} lines`);

  if (!expanded) {
    const previewLines =
      tool.status === "running"
        ? tool.progressLines.slice(-2)
        : outputLines.slice(-2);

    return (
      <box flexDirection="column" paddingLeft={2}>
        {summaryParts.length > 0 && (
          <text fg={exitCode !== null && exitCode !== 0 ? THEME.error : THEME.fgMuted}>
            {summaryParts.join(`  ${GLYPHS.bullet}  `)}
          </text>
        )}
        {previewLines.length > 0 && (
          <text fg={THEME.fgDim}>
            {"  "}
            {previewLines.join(" | ")}
          </text>
        )}
      </box>
    );
  }

  const { shown, hiddenCount } = clipLines(outputText, 60);

  return (
    <box flexDirection="column" paddingLeft={2}>
      {command && <text fg={THEME.fgBright}>$ {command}</text>}
      {summaryParts.length > 0 && (
        <text fg={exitCode !== null && exitCode !== 0 ? THEME.error : THEME.fgMuted}>
          {summaryParts.join(`  ${GLYPHS.bullet}  `)}
        </text>
      )}
      {shown ? (
        <text fg={THEME.fgSecondary}>{shown}</text>
      ) : (
        <text fg={THEME.fgDim}>(no output)</text>
      )}
      {hiddenCount > 0 && <text fg={THEME.fgDim}>... {hiddenCount} more lines</text>}
    </box>
  );
}
