export type ThemeMode = "light";
export type ResolvedThemeMode = "light";

const STORAGE_KEY = "kryth_theme";
const listeners = new Set<() => void>();
const currentMode: ThemeMode = "light";

const syncNativeWindowTheme = () => {
  if (typeof window === "undefined") return;
  const w = window as unknown as { __TAURI_INTERNALS__?: unknown };
  if (!w.__TAURI_INTERNALS__) return;
  void import("@tauri-apps/api/window")
    .then(({ getCurrentWindow }) => getCurrentWindow().setTheme("light"))
    .catch(() => {
      // Ignore outside Tauri or if platform rejects setTheme.
    });
};

const applyTheme = () => {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = "light";
  root.classList.remove("dark");
  root.style.colorScheme = "light";
  root.style.backgroundColor = "#FFFFFF";
  const themeMetas = document.querySelectorAll('meta[name="theme-color"]');
  for (const meta of themeMetas) {
    meta.setAttribute("content", "#FFFFFF");
  }
  syncNativeWindowTheme();
};

export const bootstrapTheme = () => {
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(STORAGE_KEY, "light");
    } catch {
      // ignore storage errors
    }
  }
  applyTheme();
};

export const getInitialThemeMode = (): ThemeMode => currentMode;

export const getResolvedThemeMode = (): ResolvedThemeMode => "light";

export const setThemeMode = (_mode?: ThemeMode | string) => {
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(STORAGE_KEY, "light");
    } catch {
      // ignore storage errors
    }
  }
  applyTheme();
  for (const listener of listeners) {
    listener();
  }
};

export const subscribeToTheme = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
