import { type KeyEvent, type TextareaRenderable, defaultTextareaKeyBindings } from "@opentui/core";
import { useEffect, useMemo, useRef, useState } from "react";
import { filterSlashCommands } from "../commands/catalog.ts";
import { GLYPHS, THEME } from "../theme/monochrome.ts";
import {
  extractActiveAtToken,
  filterWorkspaceFiles,
  listWorkspaceFiles,
} from "../utils/files.ts";

export interface PromptInputProps {
  focused: boolean;
  disabled: boolean;
  agentState: string;
  cwd: string;
  history: string[];
  externalPrefill?: string | null;
  onPrefillConsumed?: () => void;
  onSubmit: (value: string) => void;
}

const PROMPT_KEYBINDINGS = [
  ...defaultTextareaKeyBindings.filter(
    (b) => b.name !== "return" && b.name !== "kpenter" && b.name !== "linefeed",
  ),
  { name: "return", action: "submit" as const },
  { name: "kpenter", action: "submit" as const },
  { name: "return", shift: true, action: "newline" as const },
  { name: "linefeed", action: "newline" as const },
  { name: "j", ctrl: true, action: "newline" as const },
];

export function PromptInput({
  focused,
  disabled,
  agentState,
  cwd,
  history,
  externalPrefill,
  onPrefillConsumed,
  onSubmit,
}: PromptInputProps) {
  const ref = useRef<TextareaRenderable>(null);
  const [text, setText] = useState("");
  const [slashIndex, setSlashIndex] = useState(0);
  const [fileIndex, setFileIndex] = useState(0);
  const [dismissedPopup, setDismissedPopup] = useState(false);
  const [historyCursor, setHistoryCursor] = useState<number | null>(null);
  const draftRef = useRef("");

  const workspaceFiles = useMemo(() => listWorkspaceFiles(cwd), [cwd]);

  useEffect(() => {
    if (externalPrefill !== undefined && externalPrefill !== null && ref.current) {
      ref.current.setText(externalPrefill);
      ref.current.gotoBufferEnd();
      setText(externalPrefill);
      setSlashIndex(0);
      setDismissedPopup(false);
      onPrefillConsumed?.();
    }
  }, [externalPrefill, onPrefillConsumed]);

  useEffect(() => {
    if (focused && ref.current) {
      ref.current.focus();
    }
  }, [focused]);

  const slashActive =
    !dismissedPopup && text.startsWith("/") && !text.includes(" ") && !text.includes("\n");
  const slashMatches = useMemo(
    () => (slashActive ? filterSlashCommands(text) : []),
    [slashActive, text],
  );

  const atToken = useMemo(
    () => (!slashActive && !dismissedPopup ? extractActiveAtToken(text) : null),
    [dismissedPopup, slashActive, text],
  );
  const fileMatches = useMemo(
    () => (atToken ? filterWorkspaceFiles(workspaceFiles, atToken.query, 7) : []),
    [atToken, workspaceFiles],
  );

  useEffect(() => {
    if (slashIndex >= slashMatches.length) setSlashIndex(0);
  }, [slashMatches.length, slashIndex]);

  useEffect(() => {
    if (fileIndex >= fileMatches.length) setFileIndex(0);
  }, [fileMatches.length, fileIndex]);

  const applyFileSelection = (selectedPath: string) => {
    if (!atToken || !ref.current) return;
    const prefix = text.slice(0, atToken.startIndex);
    const nextVal = `${prefix}@${selectedPath} `;
    ref.current.setText(nextVal);
    ref.current.gotoBufferEnd();
    setText(nextVal);
    setFileIndex(0);
  };

  const submitCurrent = () => {
    const raw = ref.current?.plainText ?? text;
    if (slashActive && slashMatches.length > 0) {
      const selected = slashMatches[slashIndex];
      if (selected) {
        const cmd = `/${selected.name}`;
        ref.current?.clear();
        setText("");
        setSlashIndex(0);
        setHistoryCursor(null);
        onSubmit(cmd);
        return;
      }
    }
    if (atToken && fileMatches.length > 0) {
      const selected = fileMatches[fileIndex];
      if (selected) {
        applyFileSelection(selected);
        return;
      }
    }
    const trimmed = raw.trim();
    if (!trimmed) return;
    ref.current?.clear();
    setText("");
    setSlashIndex(0);
    setFileIndex(0);
    setHistoryCursor(null);
    onSubmit(trimmed);
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (disabled) {
      event.preventDefault();
      return;
    }

    if (event.name === "escape" && (slashActive || (atToken && fileMatches.length > 0))) {
      event.preventDefault();
      setDismissedPopup(true);
      return;
    }

    if (slashActive && slashMatches.length > 0) {
      if (event.name === "down") {
        event.preventDefault();
        setSlashIndex((i) => Math.min(slashMatches.length - 1, i + 1));
        return;
      }
      if (event.name === "up") {
        event.preventDefault();
        setSlashIndex((i) => Math.max(0, i - 1));
        return;
      }
      if (event.name === "tab") {
        event.preventDefault();
        const selected = slashMatches[slashIndex];
        if (selected && ref.current) {
          const nextVal = `/${selected.name} `;
          ref.current.setText(nextVal);
          ref.current.gotoBufferEnd();
          setText(nextVal);
        }
        return;
      }
    }

    if (atToken && fileMatches.length > 0) {
      if (event.name === "down") {
        event.preventDefault();
        setFileIndex((i) => Math.min(fileMatches.length - 1, i + 1));
        return;
      }
      if (event.name === "up") {
        event.preventDefault();
        setFileIndex((i) => Math.max(0, i - 1));
        return;
      }
      if (event.name === "tab") {
        event.preventDefault();
        const selected = fileMatches[fileIndex];
        if (selected) applyFileSelection(selected);
        return;
      }
    }

    if (!slashActive && !atToken && !text.includes("\n") && history.length > 0) {
      if (event.name === "up") {
        event.preventDefault();
        const nextIdx =
          historyCursor === null ? history.length - 1 : Math.max(0, historyCursor - 1);
        if (historyCursor === null) {
          draftRef.current = text;
        }
        const item = history[nextIdx] ?? "";
        setHistoryCursor(nextIdx);
        ref.current?.setText(item);
        ref.current?.gotoBufferEnd();
        setText(item);
        return;
      }
      if (event.name === "down" && historyCursor !== null) {
        event.preventDefault();
        if (historyCursor >= history.length - 1) {
          setHistoryCursor(null);
          ref.current?.setText(draftRef.current);
          ref.current?.gotoBufferEnd();
          setText(draftRef.current);
        } else {
          const nextIdx = historyCursor + 1;
          const item = history[nextIdx] ?? "";
          setHistoryCursor(nextIdx);
          ref.current?.setText(item);
          ref.current?.gotoBufferEnd();
          setText(item);
        }
        return;
      }
    }
  };

  const visibleMatches = useMemo(() => {
    const maxVisible = 7;
    if (slashMatches.length <= maxVisible) return { items: slashMatches, offset: 0 };
    const start = Math.max(
      0,
      Math.min(slashIndex - Math.floor(maxVisible / 2), slashMatches.length - maxVisible),
    );
    return { items: slashMatches.slice(start, start + maxVisible), offset: start };
  }, [slashMatches, slashIndex]);

  const placeholder =
    agentState === "idle"
      ? "Describe a coding task, @file to attach path, or / for commands..."
      : "Agent is running (Esc to interrupt)...";

  const lines = text.split("\n");
  const lineCount = Math.min(6, Math.max(1, lines.length));
  const isMultiline = lines.length > 1;

  return (
    <box flexDirection="column" flexShrink={0} paddingX={1} backgroundColor={THEME.bg}>
      {slashActive && visibleMatches.items.length > 0 && (
        <box
          flexDirection="column"
          border
          borderStyle="single"
          borderColor={THEME.border}
          backgroundColor={THEME.bgElevated}
          paddingX={1}
        >
          {visibleMatches.items.map((cmd, idx) => {
            const actualIdx = visibleMatches.offset + idx;
            const selected = actualIdx === slashIndex;
            return (
              <box key={cmd.name} flexDirection="row" justifyContent="space-between">
                <text
                  fg={selected ? THEME.fgBright : THEME.fgSecondary}
                  bg={selected ? THEME.bgSelection : undefined}
                >
                  {selected
                    ? `${GLYPHS.pointer} /${cmd.name.padEnd(15)}`
                    : `  /${cmd.name.padEnd(15)}`}
                </text>
                <text fg={selected ? THEME.fgPrimary : THEME.fgMuted}>
                  {cmd.description}
                </text>
              </box>
            );
          })}
          {slashMatches.length > visibleMatches.items.length && (
            <text fg={THEME.fgDim}>
              {"  "}showing {visibleMatches.offset + 1}-
              {visibleMatches.offset + visibleMatches.items.length} of {slashMatches.length}
            </text>
          )}
        </box>
      )}

      {atToken && fileMatches.length > 0 && (
        <box
          flexDirection="column"
          border
          borderStyle="single"
          borderColor={THEME.border}
          backgroundColor={THEME.bgElevated}
          paddingX={1}
        >
          <text fg={THEME.fgDim}>FILES (Tab or Enter to insert, Esc to dismiss)</text>
          {fileMatches.map((filePath, idx) => {
            const selected = idx === fileIndex;
            return (
              <text
                key={filePath}
                fg={selected ? THEME.fgBright : THEME.fgSecondary}
                bg={selected ? THEME.bgSelection : undefined}
              >
                {selected ? `${GLYPHS.pointer} @${filePath}` : `  @${filePath}`}
              </text>
            );
          })}
        </box>
      )}

      <box
        flexDirection="row"
        alignItems="flex-start"
        border={["top"]}
        borderStyle="single"
        borderColor={focused ? THEME.borderFocus : THEME.border}
        paddingTop={0}
        gap={1}
      >
        <text fg={focused ? THEME.accent : THEME.fgMuted}>
          <strong>{GLYPHS.prompt}</strong>
        </text>
        <textarea
          ref={ref}
          focused={focused && !disabled}
          height={lineCount}
          flexGrow={1}
          placeholder={placeholder}
          placeholderColor={THEME.fgDim}
          textColor={THEME.fgBright}
          backgroundColor={THEME.bg}
          focusedTextColor={THEME.fgBright}
          focusedBackgroundColor={THEME.bg}
          cursorColor={THEME.accent}
          wrapMode="word"
          keyBindings={PROMPT_KEYBINDINGS}
          onKeyDown={handleKeyDown}
          onContentChange={() => {
            setDismissedPopup(false);
            setText(ref.current?.plainText ?? "");
          }}
          onSubmit={submitCurrent}
        />
        {isMultiline && (
          <text fg={THEME.fgDim} flexShrink={0}>
            {lines.length}L
          </text>
        )}
      </box>
    </box>
  );
}
