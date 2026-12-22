import * as React from "react";
import { motion, useReducedMotion } from "motion/react";

export function StartupStatus({ status }: { status: string }) {
  const reduce = useReducedMotion();
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex w-[220px] flex-col items-center gap-2.5"
    >
      <div className="relative h-[2px] w-full overflow-hidden rounded-full bg-[var(--border-default)]">
        {reduce ? (
          <div className="h-full w-1/2 rounded-full bg-[var(--kryth-brand)]" />
        ) : (
          <motion.div
            className="h-full w-2/5 rounded-full bg-[var(--kryth-brand)]"
            initial={{ x: "-100%" }}
            animate={{ x: "260%" }}
            transition={{ duration: 1.5, ease: [0.4, 0, 0.2, 1], repeat: Infinity }}
          />
        )}
      </div>
      <span className="truncate text-[11.5px] font-medium text-[var(--text-secondary)]">
        {status}
      </span>
    </div>
  );
}
