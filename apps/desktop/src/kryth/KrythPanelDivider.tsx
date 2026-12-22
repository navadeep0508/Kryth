import * as React from "react";
import { cn } from "@/lib/utils";

interface KrythPanelDividerProps {
  active: boolean;
  label: string;
  testId?: string;
  valueNow?: number;
  valueMin?: number;
  valueMax?: number;
  onPointerDown: (event: React.PointerEvent<HTMLDivElement>) => void;
  onDoubleClick: () => void;
  onKeyDown?: (event: React.KeyboardEvent<HTMLDivElement>) => void;
}

/**
 * 5px invisible hit target with a 1px resting line and 3px brand highlight
 * on hover, focus or active drag. Rendered as a flex sibling so the native
 * browser surface can never cover the drag handle.
 */
export function KrythPanelDivider({
  active,
  label,
  testId,
  valueNow,
  valueMin,
  valueMax,
  onPointerDown,
  onDoubleClick,
  onKeyDown,
}: KrythPanelDividerProps) {
  return (
    <div
      role="separator"
      aria-label={label}
      aria-orientation="vertical"
      aria-valuemin={valueMin}
      aria-valuemax={valueMax}
      aria-valuenow={valueNow}
      tabIndex={0}
      data-testid={testId}
      data-active={active ? "true" : undefined}
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        try {
          event.currentTarget.setPointerCapture(event.pointerId);
        } catch {
          // Pointer capture can fail if the pointer is already released.
        }
        onPointerDown(event);
      }}
      onDoubleClick={onDoubleClick}
      onKeyDown={onKeyDown}
      className="group relative z-30 flex w-[5px] shrink-0 cursor-col-resize touch-none select-none items-stretch justify-center bg-transparent outline-none"
    >
      <span
        aria-hidden="true"
        className={cn(
          "pointer-events-none block h-full transition-[width,background-color] duration-100 ease-out",
          active
            ? "w-[3px] bg-[#165dff]"
            : "w-px bg-[#e5e7eb] group-hover:w-[3px] group-hover:bg-[#165dff] group-focus-visible:w-[3px] group-focus-visible:bg-[#165dff]",
        )}
      />
    </div>
  );
}
