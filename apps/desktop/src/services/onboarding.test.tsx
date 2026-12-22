// @vitest-environment jsdom
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import {
  loadOnboardingState,
  loadStartupPreference,
  ONBOARDING_STEPS,
  ONBOARDING_KEY,
  resolveInitialOnboardingState,
  saveOnboardingState,
  saveStartupPreference,
  stepAt,
  stepIndexOf,
  type OnboardingState,
} from "./onboarding";
import { ONBOARDING_STEP_LABELS } from "@/kryth/OnboardingProgress";
import { PreferencesStep } from "@/kryth/PreferencesStep";

describe("onboarding flow steps", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.dataset.theme = "light";
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("defines the five onboarding steps in order", () => {
    expect([...ONBOARDING_STEPS]).toEqual([
      "welcome",
      "workspace",
      "provider",
      "preferences",
      "verification",
    ]);
    expect([...ONBOARDING_STEP_LABELS]).toEqual([
      "Welcome",
      "Workspace",
      "AI provider",
      "Preferences",
      "Verification",
    ]);
    expect(ONBOARDING_STEP_LABELS.length).toBe(ONBOARDING_STEPS.length);
  });

  it("resolves step indexes including preferences and verification", () => {
    expect(stepIndexOf("welcome")).toBe(0);
    expect(stepIndexOf("preferences")).toBe(3);
    expect(stepIndexOf("verification")).toBe(4);
    expect(stepAt(3)).toBe("preferences");
    expect(stepAt(4)).toBe("verification");
    expect(stepAt(99)).toBe("verification");
    expect(stepAt(-1)).toBe("welcome");
  });

  it("normalizes a saved state that resumes on the preferences step", () => {
    const saved: OnboardingState = {
      completed: false,
      version: 1,
      currentStep: "preferences",
      workspaceConfigured: true,
      modelConfigured: false,
      environmentVerified: false,
      tourCompleted: false,
      firstTaskCompleted: false,
    };
    expect(saveOnboardingState(saved)).toBe(true);
    const loaded = loadOnboardingState();
    expect(loaded.currentStep).toBe("preferences");
    expect(stepIndexOf(loaded.currentStep)).toBe(3);
  });

  it("adopts returning users with tour and first task complete", () => {
    const adopted = resolveInitialOnboardingState(true);
    expect(adopted.completed).toBe(true);
    expect(adopted.tourCompleted).toBe(true);
    expect(adopted.firstTaskCompleted).toBe(true);
    expect(JSON.parse(window.localStorage.getItem(ONBOARDING_KEY) ?? "{}").completed).toBe(true);
  });

  it("loads and saves the startup preference", () => {
    expect(loadStartupPreference()).toBe("restore");
    saveStartupPreference("empty");
    expect(loadStartupPreference()).toBe("empty");
    saveStartupPreference("restore");
    expect(loadStartupPreference()).toBe("restore");
  });

  it("renders the preferences step and applies theme and startup choices", () => {
    const onTheme = vi.fn();
    const onStartup = vi.fn();
    render(
      <PreferencesStep theme="system" onTheme={onTheme} startup="restore" onStartup={onStartup} />,
    );

    expect(screen.getByText("Make KRYTH yours")).toBeTruthy();
    expect(screen.getByText("Optional")).toBeTruthy();

    expect(screen.queryByRole("radio", { name: /Dark/ })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /Light/ }));
    expect(onTheme).toHaveBeenCalledWith("light");
    expect(document.documentElement.dataset.theme).toBe("light");

    fireEvent.click(screen.getByRole("radio", { name: /Start with an empty workspace/ }));
    expect(onStartup).toHaveBeenCalledWith("empty");
  });
});
