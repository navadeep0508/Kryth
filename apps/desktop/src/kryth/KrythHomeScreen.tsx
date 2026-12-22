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
      className="relative flex flex-1 flex-col items-center overflow-y-auto bg-[var(--bg-main)] px-6 pb-8 pt-10"
      data-testid="kryth-guid-screen"
    >
      <div className="relative flex w-full max-w-[680px] flex-1 flex-col items-center justify-center gap-4 pb-6 pt-4 text-center">
        <div className="flex items-center gap-2.5">
          <img src={krythEmblemUrl} alt="" width={26} height={22} className="shrink-0" />
          <span className="text-[12px] font-medium text-[var(--text-secondary)]">
            KRYTH workspace
          </span>
        </div>
        <div className="space-y-2">
          <h1 className="text-[34px] font-semibold leading-[1.1] tracking-[-0.035em] text-[var(--text-primary)]">
            What should we build?
          </h1>
          <p className="mx-auto max-w-[440px] text-[13.5px] leading-relaxed text-[var(--text-secondary)]">
            Give KRYTH a task. It reads your workspace, plans the work and shows every step.
          </p>
        </div>
      </div>

      <div className="relative flex w-full max-w-[680px] flex-col items-center gap-3">

        {firstTaskPending ? (
          <div
            data-testid="first-task-card"
            className="w-full max-w-[640px] rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-3.5 text-left shadow-[var(--shadow-xs)]"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 text-[12.5px] font-medium text-[var(--text-primary)]">
                  <CheckCircle2 className="size-4 shrink-0 text-[var(--kryth-brand-link)]" />
                  Let&apos;s complete your first task.
                </div>
                <p className="mt-1 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
                  Inspect my project, explain its folder structure, identify the technologies used and
                  summarize how the application works. Do not modify any files.
                </p>
              </div>
              <button
                type="button"
                onClick={onSkipFirstTask}
                aria-label="Skip first task"
                title="Skip"
                className="flex size-6 shrink-0 items-center justify-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <X className="size-3.5" />
              </button>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={onRunFirstTask}
                className="t-press rounded-lg bg-[var(--kryth-brand-link)] px-3.5 py-1.5 text-[12px] font-medium text-white transition-colors hover:bg-[var(--kryth-brand-hover)]"
              >
                Run first task
              </button>
              <button
                type="button"
                onClick={onSkipFirstTask}
                className="t-press rounded-lg px-3 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                Skip and continue
              </button>
            </div>
          </div>
        ) : null}

        <div className="w-full max-w-[640px]">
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

        <div className="grid w-full max-w-[640px] grid-cols-1 gap-2 sm:grid-cols-2">
          {SUGGESTIONS.map((item) => (
            <button
              key={item.title}
              type="button"
              onClick={() => onComposerChange(item.prompt)}
              className="t-press group flex items-start justify-between gap-3 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] px-3.5 py-3 text-left shadow-[var(--shadow-xs)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-subtle)]"
            >
              <span className="min-w-0">
                <span className="block text-[12.5px] font-medium text-[var(--text-primary)]">{item.title}</span>
                <span className="mt-0.5 line-clamp-1 block text-[11.5px] text-[var(--text-secondary)]">{item.prompt}</span>
              </span>
              <ArrowUpRight className="mt-0.5 size-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-200 group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-[var(--text-primary)]" />
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
