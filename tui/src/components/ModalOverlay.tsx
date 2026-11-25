import type { InputRenderable, SelectOption } from "@opentui/core";
import { useKeyboard } from "@opentui/react";
import { useRef, useState } from "react";
import { SLASH_COMMANDS } from "../commands/catalog.ts";
import type { ActiveModal } from "../state/reducer.ts";
import { THEME } from "../theme/monochrome.ts";
import { formatRelativeTime } from "../utils/format.ts";

export interface ModalOverlayProps {
  modal: NonNullable<ActiveModal>;
  onClose: () => void;
  onSelectSession: (sessionId: string) => void;
  onDeleteSession: (sessionId: string) => void;
  onSelectCheckpoint: (checkpointId: string) => void;
  onSelectModel: (model: string) => void;
  onSelectProvider: (provider: string) => void;
  onSubmitCwd: (cwd: string) => void;
}

export function ModalOverlay({
  modal,
  onClose,
  onSelectSession,
  onDeleteSession,
  onSelectCheckpoint,
  onSelectModel,
  onSelectProvider,
  onSubmitCwd,
}: ModalOverlayProps) {
  const [selectedIndex, setSelectedIndex] = useState(0);
  const cwdInputRef = useRef<InputRenderable>(null);

  useKeyboard((key) => {
    if (key.name === "escape") {
      key.preventDefault();
      onClose();
      return;
    }

    if (modal.kind === "help" || modal.kind === "info" || modal.kind === "tools" || modal.kind === "mcp") {
      if (key.name === "return" || key.name === "q") {
        key.preventDefault();
        onClose();
      }
      return;
    }

    if (modal.kind === "sessions" && (key.name === "d" || key.name === "delete")) {
      const target = modal.items[selectedIndex];
      if (target && !target.current) {
        key.preventDefault();
        onDeleteSession(target.session_id);
      }
    }
  });

  const renderHeader = (title: string, subtitle?: string) => (
    <box
      flexDirection="row"
      justifyContent="space-between"
      border={["bottom"]}
      borderStyle="single"
      borderColor={THEME.border}
      paddingBottom={0}
      marginBottom={1}
    >
      <text>
        <strong fg={THEME.fgBright}>{title}</strong>
        {subtitle ? <span fg={THEME.fgMuted}>  ·  {subtitle}</span> : null}
      </text>
      <text fg={THEME.fgDim}>Esc close</text>
    </box>
  );

  const renderSelect = (
    options: SelectOption[],
    onSelect: (opt: SelectOption) => void,
    emptyText: string,
  ) => {
    if (options.length === 0) {
      return <text fg={THEME.fgMuted}>{emptyText}</text>;
    }
    return (
      <select
        focused
        height={Math.min(14, Math.max(4, options.length * 2))}
        options={options}
        backgroundColor={THEME.bgElevated}
        focusedBackgroundColor={THEME.bgElevated}
        textColor={THEME.fgSecondary}
        focusedTextColor={THEME.fgSecondary}
        selectedBackgroundColor={THEME.bgSelection}
        selectedTextColor={THEME.fgBright}
        descriptionColor={THEME.fgDim}
        selectedDescriptionColor={THEME.fgMuted}
        showScrollIndicator
        wrapSelection
        onChange={(idx) => setSelectedIndex(idx)}
        onSelect={(_idx, opt) => {
          if (opt) onSelect(opt);
        }}
      />
    );
  };

  let content = null;

  if (modal.kind === "help") {
    content = (
      <box flexDirection="column">
        {renderHeader("KRYTH HELP", "Commands & Shortcuts")}
        <scrollbox height={16} scrollY>
          <box flexDirection="column" gap={0}>
            <text fg={THEME.fgBright}>
              <strong>Keyboard Shortcuts</strong>
            </text>
            <text fg={THEME.fgSecondary}>  Enter        Submit prompt or run slash command</text>
            <text fg={THEME.fgSecondary}>  Shift+Enter  Insert newline (also Ctrl+J)</text>
            <text fg={THEME.fgSecondary}>  Shift+Tab    Cycle execution mode (AUTO / MANUAL / PLAN / ACCEPT EDITS)</text>
            <text fg={THEME.fgSecondary}>  Ctrl+O       Toggle expanded tool output & diffs</text>
            <text fg={THEME.fgSecondary}>  Ctrl+P       Open slash command picker</text>
            <text fg={THEME.fgSecondary}>  Escape       Interrupt active turn / close modal</text>
            <text fg={THEME.fgSecondary}>  Ctrl+C       Interrupt active turn (twice or when idle to exit)</text>
            <text fg={THEME.fgBright} marginTop={1}>
              <strong>Slash Commands</strong>
            </text>
            {SLASH_COMMANDS.map((cmd) => (
              <text key={cmd.name} fg={THEME.fgMuted}>
                {"  "}
                <span fg={THEME.fgPrimary}>{`/${cmd.name}`.padEnd(16)}</span>
                {cmd.description}
              </text>
            ))}
          </box>
        </scrollbox>
      </box>
    );
  } else if (modal.kind === "sessions") {
    const options: SelectOption[] = modal.items.map((s) => ({
      name: `${s.short_id}  ${s.title}${s.current ? " (current)" : ""}`,
      description: `${s.turns} turns · ${formatRelativeTime(s.updated_at)} · ${s.cwd}`,
      value: s.session_id,
    }));
    content = (
      <box flexDirection="column">
        {renderHeader(
          modal.allProjects ? "ALL SESSIONS" : "WORKSPACE SESSIONS",
          "Enter resume · d delete",
        )}
        {renderSelect(
          options,
          (opt) => onSelectSession(String(opt.value)),
          "No saved sessions found.",
        )}
      </box>
    );
  } else if (modal.kind === "checkpoints") {
    const options: SelectOption[] = modal.items.map((cp) => ({
      name: `${cp.id}  ${cp.label}`,
      description: `turn ${cp.turn} · ${cp.message_count} messages · ${formatRelativeTime(cp.created_at)}`,
      value: cp.id,
    }));
    content = (
      <box flexDirection="column">
        {renderHeader("CHECKPOINTS", "Enter rewind to checkpoint")}
        {renderSelect(
          options,
          (opt) => onSelectCheckpoint(String(opt.value)),
          "No checkpoints saved yet. Use /checkpoint [label].",
        )}
      </box>
    );
  } else if (modal.kind === "models") {
    const options: SelectOption[] = modal.models.map((m) => ({
      name: m === modal.current ? `${m} (current)` : m,
      description: `Provider: ${modal.provider}`,
      value: m,
    }));
    content = (
      <box flexDirection="column">
        {renderHeader("SWITCH MODEL", `${modal.provider} · Enter select`)}
        {renderSelect(
          options,
          (opt) => onSelectModel(String(opt.value)),
          "No models returned by provider. Use /model <model-id>.",
        )}
      </box>
    );
  } else if (modal.kind === "providers") {
    const options: SelectOption[] = modal.items.map((p) => ({
      name: `${p.name}${p.active ? " (active)" : ""}${p.configured ? " [configured]" : ""}`,
      description: `${p.type} · ${p.base_url || "custom URL"}`,
      value: p.name,
    }));
    content = (
      <box flexDirection="column">
        {renderHeader("PROVIDERS", "Enter switch active provider")}
        {renderSelect(
          options,
          (opt) => onSelectProvider(String(opt.value)),
          "No providers available.",
        )}
      </box>
    );
  } else if (modal.kind === "cwd") {
    content = (
      <box flexDirection="column" gap={1}>
        {renderHeader("WORKING DIRECTORY", "Enter path and press Enter")}
        <text fg={THEME.fgMuted}>Current: {modal.currentCwd}</text>
        <box border borderStyle="single" borderColor={THEME.borderFocus} paddingX={1}>
          <input
            ref={cwdInputRef}
            focused
            value={modal.currentCwd}
            placeholder="Enter directory path..."
            textColor={THEME.fgBright}
            backgroundColor={THEME.bgElevated}
            focusedTextColor={THEME.fgBright}
            focusedBackgroundColor={THEME.bgElevated}
            onSubmit={(val) => {
              const target = val.trim();
              if (target) onSubmitCwd(target);
            }}
          />
        </box>
      </box>
    );
  } else if (modal.kind === "info") {
    content = (
      <box flexDirection="column">
        {renderHeader(modal.title)}
        <scrollbox height={Math.min(16, Math.max(4, modal.lines.length + 1))} scrollY>
          <box flexDirection="column">
            {modal.lines.map((row, idx) => (
              <text key={idx}>
                <span fg={THEME.fgMuted}>{row.label.padEnd(22)}</span>
                <span fg={THEME.fgPrimary}>{row.value}</span>
              </text>
            ))}
          </box>
        </scrollbox>
      </box>
    );
  } else if (modal.kind === "tools") {
    content = (
      <box flexDirection="column">
        {renderHeader("AVAILABLE TOOLS", `${modal.items.length} registered`)}
        <scrollbox height={16} scrollY>
          <box flexDirection="column">
            {modal.items.map((t) => (
              <text key={t.name}>
                <span fg={THEME.fgPrimary}>{t.name.padEnd(24)}</span>
                <span fg={THEME.fgDim}>{`[${t.kind}] `.padEnd(10)}</span>
                <span fg={THEME.fgMuted}>{t.description}</span>
              </text>
            ))}
          </box>
        </scrollbox>
      </box>
    );
  } else if (modal.kind === "mcp") {
    content = (
      <box flexDirection="column">
        {renderHeader("MCP SERVERS", `${modal.items.length} configured`)}
        {modal.items.length === 0 ? (
          <text fg={THEME.fgMuted}>No MCP servers configured.</text>
        ) : (
          <box flexDirection="column">
            {modal.items.map((c) => (
              <text key={c.name}>
                <span fg={THEME.fgPrimary}>{c.name.padEnd(24)}</span>
                <span fg={THEME.fgSecondary}>{c.status.padEnd(14)}</span>
                <span fg={THEME.fgMuted}>{c.tools} tools</span>
              </text>
            ))}
          </box>
        )}
      </box>
    );
  }

  return (
    <box
      position="absolute"
      top={2}
      left={2}
      right={2}
      maxHeight="80%"
      border
      borderStyle="single"
      borderColor={THEME.borderStrong}
      backgroundColor={THEME.bgElevated}
      paddingX={2}
      paddingY={1}
      zIndex={10}
    >
      {content}
    </box>
  );
}
