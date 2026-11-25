export interface SlashCommandDef {
  name: string;
  description: string;
  usage?: string;
}

export const SLASH_COMMANDS: SlashCommandDef[] = [
  { name: "help", description: "Show commands and keyboard shortcuts" },
  { name: "clear", description: "Clear conversation history (saves previous session)" },
  { name: "sessions", description: "Switch or inspect saved sessions (/sessions all)" },
  { name: "resume", description: "Resume a saved session (/resume <id>)" },
  { name: "checkpoint", description: "Save a named checkpoint (/checkpoint [label])" },
  { name: "save", description: "Alias for /checkpoint" },
  { name: "checkpoints", description: "List checkpoints in the active session" },
  { name: "rewind", description: "Rewind conversation to a checkpoint (/rewind <id>)" },
  { name: "compact", description: "Compact conversation context (/compact [instructions])" },
  { name: "model", description: "Switch model or open model picker (/model [name])" },
  { name: "providers", description: "Switch or inspect AI providers" },
  { name: "cwd", description: "Change working directory (/cwd <path>)" },
  { name: "mode", description: "Set execution mode (/mode auto|manual|plan|accept-edits)" },
  { name: "auto", description: "Set execution mode to AUTO" },
  { name: "manual", description: "Set execution mode to MANUAL" },
  { name: "plan", description: "Set execution mode to PLAN (read-only)" },
  { name: "accept-edits", description: "Set execution mode to ACCEPT EDITS" },
  { name: "approval", description: "Set approval policy (/approval on_request|auto|auto_edit|on_fail|never|yolo)" },
  { name: "thinking", description: "Configure reasoning (/thinking on|off|minimal|low|medium|high|none)" },
  { name: "reasoning", description: "Alias for /thinking" },
  { name: "config", description: "Show active configuration" },
  { name: "stats", description: "Show session token and turn statistics" },
  { name: "tools", description: "List available tools" },
  { name: "mcp", description: "Show connected MCP servers" },
  { name: "doctor", description: "Run diagnostics and configuration health check" },
  { name: "diff", description: "Toggle unified/split diff view mode" },
  { name: "exit", description: "Exit KRYTH" },
  { name: "quit", description: "Exit KRYTH" },
];

export function filterSlashCommands(prefix: string): SlashCommandDef[] {
  const clean = prefix.replace(/^\//, "").toLowerCase();
  if (!clean) return SLASH_COMMANDS;
  return SLASH_COMMANDS.filter((c) => c.name.startsWith(clean));
}
