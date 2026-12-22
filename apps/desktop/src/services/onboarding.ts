import { krythClient } from "./krythClient";

export const ONBOARDING_KEY = "kryth.onboarding";
export const ONBOARDING_VERSION = 1;
export const STARTUP_PREF_KEY = "kryth.startup";

export const ONBOARDING_STEPS = [
  "welcome",
  "workspace",
  "provider",
  "preferences",
  "verification",
] as const;

export type OnboardingStepId = (typeof ONBOARDING_STEPS)[number];
export type StartupPreference = "restore" | "empty";
export const FIRST_TASK_PROMPT =
  "Inspect my project, explain its folder structure, identify the technologies used and summarize how the application works. Do not modify any files.";

export interface OnboardingState {
  completed: boolean;
  version: number;
  currentStep: string | null;
  workspaceConfigured: boolean;
  modelConfigured: boolean;
  environmentVerified: boolean;
  tourCompleted: boolean;
  firstTaskCompleted: boolean;
  completedAt?: string;
}

export function defaultOnboardingState(): OnboardingState {
  return {
    completed: false,
    version: ONBOARDING_VERSION,
    currentStep: "welcome",
    workspaceConfigured: false,
    modelConfigured: false,
    environmentVerified: false,
    tourCompleted: false,
    firstTaskCompleted: false,
  };
}

export function stepIndexOf(step: string | null | undefined): number {
  const index = ONBOARDING_STEPS.indexOf(step as OnboardingStepId);
  return index >= 0 ? index : 0;
}

export function stepAt(index: number): OnboardingStepId {
  return ONBOARDING_STEPS[Math.max(0, Math.min(ONBOARDING_STEPS.length - 1, index))];
}

function normalize(raw: unknown): OnboardingState {
  const base = defaultOnboardingState();
  if (!raw || typeof raw !== "object") return base;
  const parsed = raw as Partial<OnboardingState>;
  return {
    ...base,
    ...parsed,
    completed: parsed.completed === true,
    version: ONBOARDING_VERSION,
    currentStep:
      typeof parsed.currentStep === "string"
        ? stepAt(stepIndexOf(parsed.currentStep))
        : parsed.completed
          ? null
          : "welcome",
    workspaceConfigured: parsed.workspaceConfigured === true,
    modelConfigured: parsed.modelConfigured === true,
    environmentVerified: parsed.environmentVerified === true,
    tourCompleted: parsed.tourCompleted === true,
    firstTaskCompleted: parsed.firstTaskCompleted === true,
  };
}

export function loadOnboardingState(): OnboardingState {
  try {
    const raw = window.localStorage.getItem(ONBOARDING_KEY);
    if (!raw) return defaultOnboardingState();
    return normalize(JSON.parse(raw));
  } catch {
    return defaultOnboardingState();
  }
}

export function saveOnboardingState(state: OnboardingState): boolean {
  try {
    window.localStorage.setItem(ONBOARDING_KEY, JSON.stringify(normalize(state)));
    return true;
  } catch {
    // ignore storage failures; the caller decides how to recover
    return false;
  }
}

/**
 * First-launch detection. A missing onboarding key is a first launch only when no
 * configuration exists. If valid configuration exists (for example a saved
 * workspace or an earlier install), onboarding is skipped and marked complete.
 */
export function resolveInitialOnboardingState(hasExistingConfig: boolean): OnboardingState {
  let raw: string | null = null;
  try {
    raw = window.localStorage.getItem(ONBOARDING_KEY);
  } catch {
    raw = null;
  }
  if (raw) {
    const state = normalize((() => {
      try {
        return JSON.parse(raw);
      } catch {
        return null;
      }
    })());
    if (!state.completed && hasExistingConfig && state.currentStep === "welcome") {
      // An install with real configuration but no saved progress is a returning user.
      const adopted: OnboardingState = {
        ...state,
        completed: true,
        currentStep: null,
        workspaceConfigured: true,
        environmentVerified: true,
        tourCompleted: true,
        firstTaskCompleted: true,
        completedAt: new Date().toISOString(),
      };
      saveOnboardingState(adopted);
      return adopted;
    }
    return state;
  }
  if (hasExistingConfig) {
    const adopted: OnboardingState = {
      ...defaultOnboardingState(),
      completed: true,
      currentStep: null,
      workspaceConfigured: true,
      environmentVerified: true,
      tourCompleted: true,
      firstTaskCompleted: true,
      completedAt: new Date().toISOString(),
    };
    saveOnboardingState(adopted);
    return adopted;
  }
  return defaultOnboardingState();
}

export function loadStartupPreference(): StartupPreference {
  try {
    const raw = window.localStorage.getItem(STARTUP_PREF_KEY);
    return raw === "empty" ? "empty" : "restore";
  } catch {
    return "restore";
  }
}

export function saveStartupPreference(preference: StartupPreference): void {
  try {
    window.localStorage.setItem(STARTUP_PREF_KEY, preference === "empty" ? "empty" : "restore");
  } catch {
    // ignore
  }
}

export async function completeOnboardingBridge(): Promise<void> {
  try {
    await krythClient.completeOnboarding();
  } catch {
    // The bridge can be offline during first launch; local state stays authoritative.
  }
}

export async function fetchOnboardingStateFromBridge(): Promise<boolean | null> {
  try {
    const res = await krythClient.getOnboardingState();
    if (res.ok) return Boolean(res.data?.completed);
  } catch {
    // ignore
  }
  return null;
}
