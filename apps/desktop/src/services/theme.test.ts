// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  bootstrapTheme,
  getInitialThemeMode,
  getResolvedThemeMode,
  setThemeMode,
  subscribeToTheme,
} from "@/app/theme";

const TOKENS_CSS = readFileSync(resolve(process.cwd(), "src/styles/tokens.css"), "utf-8");

describe("KRYTH light-only theme system", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute("data-theme");
    document.documentElement.classList.add("dark");
  });

  it("always resolves and bootstraps in light mode even if dark was saved", () => {
    window.localStorage.setItem("kryth_theme", "dark");
    bootstrapTheme();
    expect(getInitialThemeMode()).toBe("light");
    expect(getResolvedThemeMode()).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(document.documentElement.style.colorScheme).toBe("light");
    expect(window.localStorage.getItem("kryth_theme")).toBe("light");
  });

  it("keeps light mode when setThemeMode is called with dark or system", () => {
    const listener = vi.fn();
    const unsub = subscribeToTheme(listener);

    setThemeMode("dark");
    expect(getResolvedThemeMode()).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(window.localStorage.getItem("kryth_theme")).toBe("light");

    setThemeMode("system");
    expect(getResolvedThemeMode()).toBe("light");
    expect(document.documentElement.style.colorScheme).toBe("light");
    expect(listener).toHaveBeenCalledTimes(2);
    unsub();
  });

  it("locks tokens.css to color-scheme: light", () => {
    expect(TOKENS_CSS).not.toContain("color-scheme: dark;");
    expect(TOKENS_CSS).toContain("color-scheme: light;");
  });
});
