/** @jsxImportSource react */
import * as React from "react";
import ReactDOM from "react-dom/client";
import { Toaster } from "sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { bootstrapTheme } from "./app/theme";
import KrythApp from "./kryth/KrythApp";
import "./app/index.css";

if (typeof performance !== "undefined" && performance.mark) {
  performance.mark("kryth:js_boot");
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

class KrythErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error?.message || "Unexpected rendering error in KRYTH Desktop.",
    };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex h-screen w-screen flex-col items-center justify-center gap-4 bg-[var(--bg-main)] p-6 text-center text-[var(--text-primary)]">
          <h1 className="text-[18px] font-semibold">KRYTH Desktop hit an unexpected error</h1>
          <p className="max-w-lg rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] px-4 py-3 font-mono text-[12px] text-[var(--text-secondary)]">
            {this.state.message}
          </p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="rounded-lg bg-[var(--kryth-brand-link)] px-4 py-2 text-[13px] font-medium text-white"
          >
            Reload KRYTH
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

const root = document.getElementById("root");
if (!root) {
  throw new Error("Root element not found");
}

bootstrapTheme();

ReactDOM.createRoot(root).render(
  <React.StrictMode>
    <KrythErrorBoundary>
      <TooltipProvider>
        <KrythApp />
        <Toaster position="bottom-right" />
      </TooltipProvider>
    </KrythErrorBoundary>
  </React.StrictMode>,
);

if (typeof performance !== "undefined" && performance.mark) {
  performance.mark("kryth:react_mounted");
}
