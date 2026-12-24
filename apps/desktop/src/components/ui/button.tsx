import { Button as ButtonPrimitive } from "@base-ui/react/button"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils"

const buttonVariants = cva(
  "group/button inline-flex shrink-0 items-center justify-center rounded-[6px] border border-transparent bg-clip-padding text-[12.5px] font-medium whitespace-nowrap transition-colors outline-none select-none focus-visible:ring-2 focus-visible:ring-[var(--kryth-border-focus)] focus-visible:ring-offset-1 disabled:pointer-events-none disabled:opacity-45 aria-invalid:border-[var(--status-error)] [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-3.5 relative",
  {
    variants: {
      variant: {
        default: "bg-[var(--text-primary)] text-white hover:bg-[#1F2937] active:translate-y-px",
        primary: "bg-[var(--kryth-brand)] text-white hover:bg-[var(--kryth-brand-hover)] active:translate-y-px",
        outline:
          "border-[var(--border-default)] bg-[var(--bg-main)] text-[var(--text-primary)] hover:bg-[var(--bg-hover)] hover:border-[var(--border-strong)] aria-expanded:bg-[var(--bg-hover)] active:translate-y-px",
        secondary:
          "bg-[var(--bg-subtle)] text-[var(--text-primary)] hover:bg-[#E5E6EB] aria-expanded:bg-[#E5E6EB] active:translate-y-px",
        ghost:
          "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] aria-expanded:bg-[var(--bg-hover)] aria-expanded:text-[var(--text-primary)]",
        destructive:
          "border-[var(--border-default)] bg-[var(--bg-main)] text-[var(--status-error-text)] hover:bg-[var(--status-error-bg)] hover:border-[var(--status-error)]/40 active:translate-y-px",
        link: "text-[var(--kryth-brand)] underline-offset-4 hover:underline",
      },
      size: {
        default:
          "h-8 gap-1.5 px-3 has-data-[icon=inline-end]:pe-2.5 has-data-[icon=inline-start]:ps-2.5",
        xs: "h-6 gap-1 px-2 text-[11px] rounded-[6px] has-data-[icon=inline-end]:pe-1.5 has-data-[icon=inline-start]:ps-1.5 [&_svg:not([class*='size-'])]:size-3",
        sm: "h-7 gap-1.5 px-2.5 text-[12px] rounded-[6px] has-data-[icon=inline-end]:pe-2 has-data-[icon=inline-start]:ps-2",
        lg: "h-9 gap-2 px-4 text-[13px] rounded-[8px] has-data-[icon=inline-end]:pe-3.5 has-data-[icon=inline-start]:ps-3",
        icon: "size-8 rounded-[6px]",
        "icon-xs": "size-6 rounded-[6px] [&_svg:not([class*='size-'])]:size-3",
        "icon-sm": "size-7 rounded-[6px]",
        "icon-lg": "size-9 rounded-[8px]",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

function Button({
  className,
  variant = "default",
  size = "default",
  ...props
}: ButtonPrimitive.Props & VariantProps<typeof buttonVariants>) {
  return (
    <ButtonPrimitive
      data-slot="button"
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
}

export { Button, buttonVariants }
