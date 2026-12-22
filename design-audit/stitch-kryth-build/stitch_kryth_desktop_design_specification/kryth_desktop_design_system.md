---
name: "KRYTH Desktop — Apple Fluid System"
description: "Crisp Apple-inspired light and dark IDE system built on #FFFFFF / #F5F5F7 surfaces, #D2D2D7 hairlines, #000000 primary, and #0071E3 accent."
---

## Overview

KRYTH Desktop is a Tauri 2 + React AI-native software engineering and knowledge workspace on Windows, styled with an **Apple-inspired precision palette** (`#FFFFFF` background, `#F5F5F7` surface, `#D2D2D7` borders, `#000000` primary, `#0071E3` accent, `#1D1D1F` primary text) and fluid spring interaction principles: `pointerdown` press feedback, 1:1 pointer-captured panel resizing, translucent floating overlays (`backdrop-filter: blur(20px)`), and solid high-legibility code/terminal panes.

## Colors

Exact tokens from the `:root` Apple system specification:

```yaml
colors:
  text-muted: "#86868B"
  info: "#5AC8FA"
  light:
    page: "#F5F5F7"
    on-page: "#1D1D1F"
    panel: "#FFFFFF"
    on-panel: "#1D1D1F"
    elevated: "#F5F5F7"
    on-elevated: "#1D1D1F"
    hover: "#EBEBF0"
    selected: "#E5E5EA"
    inset: "#F5F5F7"
    border-default: "#D2D2D7"
    border-subtle: "#E5E5EA"
    border-strong: "#AEAEB2"
    border-focus: "#0071E3"
    text-primary: "#1D1D1F"
    text-secondary: "#6E6E73"
    primary: "#000000"
    on-primary: "#FFFFFF"
    accent: "#0071E3"
    on-accent: "#FFFFFF"
    brand-link: "#0071E3"
    brand-active-indicator: "#0071E3"
    error: "#FF3B30"
    on-error: "#1D1D1F"
    error-bg: "#FFEBEA"
    on-error-bg: "#B81D13"
    success: "#34C759"
    on-success: "#1D1D1F"
    success-bg: "#EAF9EE"
    on-success-bg: "#166E2D"
    warning: "#FF9F0A"
    on-warning: "#1D1D1F"
    warning-bg: "#FFF4E0"
    on-warning-bg: "#8A4F00"
  dark:
    page: "#1C1C1E"
    on-page: "#F5F5F7"
    panel: "#2C2C2E"
    on-panel: "#F5F5F7"
    elevated: "#242426"
    on-elevated: "#F5F5F7"
    hover: "#3A3A3C"
    selected: "#48484A"
    inset: "#141416"
    border-default: "#3A3A3C"
    border-subtle: "#2C2C2E"
    border-strong: "#636366"
    border-focus: "#0A84FF"
    text-primary: "#F5F5F7"
    text-secondary: "#AEAEB2"
    primary: "#FFFFFF"
    on-primary: "#1D1D1F"
    accent: "#0071E3"
    on-accent: "#FFFFFF"
    brand-link: "#0A84FF"
    brand-active-indicator: "#0A84FF"
    error: "#FF453A"
    on-error: "#1D1D1F"
    error-bg: "#3B1816"
    on-error-bg: "#FF8A82"
    success: "#30D158"
    on-success: "#1D1D1F"
    success-bg: "#13331C"
    on-success-bg: "#6BE688"
    warning: "#FF9F0A"
    on-warning: "#1D1D1F"
    warning-bg: "#382609"
    on-warning-bg: "#FFC15E"
```

## Typography

**Inter** handles UI chrome and prose; **JetBrains Mono** handles file paths, git status, terminal output, token counts, and `Kbd` shortcuts.

```yaml
typography:
  display-md:
    fontFamily: "Inter"
    fontSize: 24px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.4px
  headline-lg:
    fontFamily: "Inter"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 28px
    letterSpacing: -0.3px
  headline-md:
    fontFamily: "Inter"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: -0.2px
  title-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 22px
    letterSpacing: -0.1px
  title-sm:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0px
  body-md:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 400
    lineHeight: 18px
    letterSpacing: 0px
  label-md:
    fontFamily: "Inter"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
  section-label:
    fontFamily: "Inter"
    fontSize: 10px
    fontWeight: 600
    lineHeight: 14px
    letterSpacing: 0.6px
  mono-sm:
    fontFamily: "JetBrains Mono"
    fontSize: 12px
    fontWeight: 400
    lineHeight: 18px
    letterSpacing: 0px
  mono-xs:
    fontFamily: "JetBrains Mono"
    fontSize: 11px
    fontWeight: 400
    lineHeight: 16px
    letterSpacing: 0px
  mono-badge:
    fontFamily: "JetBrains Mono"
    fontSize: 10px
    fontWeight: 500
    lineHeight: 14px
    letterSpacing: 0px
```

## Layout & Spacing

4px base spacing grid across the 4-column resizable IDE shell (`1280×720` to `1920×1080`).

```yaml
spacing:
  space-0.5: 2px
  space-1: 4px
  space-1.5: 6px
  space-2: 8px
  space-2.5: 10px
  space-3: 12px
  space-3.5: 14px
  space-4: 16px
  space-5: 20px
  space-6: 24px
  space-8: 32px
```

## Elevation & Depth

Solid `#FFFFFF` / `#F5F5F7` panes separated by `1px solid #D2D2D7` hairlines for docked IDE surfaces. Translucent `backdrop-filter: blur(20px)` is reserved exclusively for floating overlays (`CommandPalette`, `ApprovalDialog`, `SettingsModal`).

## Shapes

```yaml
rounded:
  xs: 4px
  sm: 6px
  DEFAULT: 8px
  md: 8px
  lg: 12px
  xl: 16px
  full: 9999px
```

## Motion & Micro-interaction

Spring-first, interruptible motion with `pointerdown` press response (`scale(0.97)`). Honors `prefers-reduced-motion` with instant/crossfade fallbacks.

```yaml
motion:
  fast:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.4, 0, 0.2, 1)
  base:
    duration: 250ms
    delay: 0ms
    timingFunction: cubic-bezier(0.4, 0, 0.2, 1)
  slow:
    duration: 400ms
    delay: 0ms
    timingFunction: cubic-bezier(0.4, 0, 0.2, 1)
```

## Voice & Content Strategy

Direct, calm, technical copy. Verb-first action labels (`Save Changes`, `Open Repository`, `Approve Once`).

## Components

- [button](components/button.html)
- [card](components/card.html)
- [input-field](components/input-field.html)
- [badge](components/badge.html)
- [tabs](components/tabs.html)
