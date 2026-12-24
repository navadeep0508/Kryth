import * as React from "react";
import { Input as InputPrimitive } from "@base-ui/react/input"

import { cn } from "@/lib/utils"

function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <InputPrimitive
      type={type}
      data-slot="input"
      className={cn(
        "h-8 w-full min-w-0 rounded-[6px] border border-[var(--border-default)] bg-[var(--bg-main)] px-3 py-1 text-[12.5px] text-[var(--text-primary)] transition-colors outline-none file:inline-flex file:h-6 file:border-0 file:bg-transparent file:text-[12px] file:font-medium file:text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus-visible:border-[var(--kryth-brand)] focus-visible:ring-2 focus-visible:ring-[var(--kryth-brand)]/20 disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-[var(--status-error)]",
        className
      )}
      {...props}
    />
  )
}

export { Input }
