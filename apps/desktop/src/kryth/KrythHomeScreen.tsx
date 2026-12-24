import * as React from "react";
import { ArrowUpRight, CheckCircle2, FolderOpen, X } from "lucide-react";
import { AssistantModeId, KrythComposer } from "@/kryth/KrythComposer";
import { useKrythStore } from "@/services/krythStore";
import krythEmblemUrl from "@/assets/kryth-emblem.png";

interface KrythHomeScreenProps {
  assistantMode: AssistantModeId;
  onModeChange: (mode: AssistantModeId) => void;
  composerValue: string;
  onComposerChange: (value: string) => void;
  onSend: (text: string) => void;
  onChooseProject?: () => void;
  onOpenSettings?: () => void;
  firstTaskPending?: boolean;
  onRunFirstTask?: () => void;
  onSkipFirstTask?: () => void;
}

const SUGGESTIONS = [
  {
    title: "Explore the codebase",
    prompt: "Map this project and explain how the main pieces fit together.",
  },
  {
    title: "Fix a bug",
    prompt: "Find the cause of the failing test and fix it. Show the diff.",
  },
  {
    title: "Build a feature",
    prompt: "Plan and build the next feature. Keep the changes small and tested.",
  },
  {
    title: "Audit the work",
    prompt: "Review the current changes for risks, missing tests and regressions.",
  },
];

export function KrythHomeScreen({
  composerValue,
  onComposerChange,
  onSend,
  onChooseProject,
  onOpenSettings,
  firstTaskPending = false,
  onRunFirstTask,
  onSkipFirstTask,
}: KrythHomeScreenProps) {
  const { agentRunning, cwd, workspaceName } = useKrythStore();

  return (
    <div
      className="relative flex flex-1 flex-col items-center overflow-y-auto bg-[var(--bg-main)] px-6 py-8"
      data-testid="kryth-guid-screen"
    >
      <div className="my-auto flex w-full max-w-[640px] flex-col items-center gap-6">
        <div className="flex flex-col items-center gap-2.5 text-center">
          <div className="flex items-center gap-2">
            <img src={krythEmblemUrl} alt="" width={22} height={19} className="shrink-0" />
            <span className="text-[12px] font-medium text-[var(--text-secondary)]">
              KRYTH workspace
            </span>
          </div>
          <div className="space-y-1.5">
            <h1 className="text-[28px] font-semibold leading-[1.15] tracking-[-0.025em] text-[var(--text-primary)]">
              What should we build?
            </h1>
            <p className="mx-auto max-w-[440px] text-[13px] leading-[1.5] text-[var(--text-secondary)]">
              Give KRYTH a task. It reads your workspace, plans the work, and shows every step.
            </p>
          </div>
        </div>

        <div className="flex w-full flex-col items-center gap-3">
          {firstTaskPending ? (
            <div
              data-testid="first-task-card"
              className="w-full rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)] p-3.5 text-left"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 text-[12.5px] font-medium text-[var(--text-primary)]">
                    <CheckCircle2 className="size-4 shrink-0 text-[var(--text-secondary)]" />
                    Let&apos;s complete your first task.
                  </div>
                  <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                    Inspect my project, explain its folder structure, identify the technologies used and
                    summarize how the application works. Do not modify any files.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={onSkipFirstTask}
                  aria-label="Skip first task"
                  title="Skip"
                  className="flex size-6 shrink-0 items-center justify-center rounded-[6px] text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  <X className="size-3.5" />
                </button>
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={onRunFirstTask}
                  className="t-press rounded-[6px] bg-[var(--kryth-brand)] px-3 py-1.5 text-[12px] font-medium text-white transition-colors hover:bg-[var(--kryth-brand-hover)]"
                >
                  Run first task
                </button>
                <button
                  type="button"
                  onClick={onSkipFirstTask}
                  className="t-press rounded-[6px] px-3 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  Skip and continue
                </button>
              </div>
            </div>
          ) : null}

          <div className="w-full">
            <KrythComposer
              value={composerValue}
              onChange={onComposerChange}
              onSubmit={onSend}
              agentRunning={agentRunning}
              variant="hero"
              placeholder="Describe a task, ask a question, or @ a file..."
              onChooseProject={onChooseProject}
              onOpenSettings={onOpenSettings}
            />
          </div>

          <div className="grid w-full grid-cols-1 gap-2 sm:grid-cols-2">
            {SUGGESTIONS.map((item) => (
              <button
                key={item.title}
                type="button"
                onClick={() => onComposerChange(item.prompt)}
                className="t-press group flex items-start justify-between gap-3 rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)] px-3.5 py-2.5 text-left transition-colors hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)]"
              >
                <span className="min-w-0">
                  <span className="block text-[12.5px] font-medium text-[var(--text-primary)]">{item.title}</span>
                  <span className="mt-0.5 line-clamp-1 block text-[11.5px] text-[var(--text-secondary)]">{item.prompt}</span>
                </span>
                <ArrowUpRight className="mt-0.5 size-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-150 group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-[var(--text-primary)]" />
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
