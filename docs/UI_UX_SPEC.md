# UI and UX specification

Status: design acceptance criteria; not a claim that every screen is built.

## Visual system
Use the official KRYTH metallic-K logo where available; monochrome black/white/neutral palette; restrained borders; consistent spacing and typography; clear keyboard focus. Avoid decorative gradients, excessive cards and emoji navigation.

## Workspace layout
Target proportions: activity rail about 56 px, explorer about 250 px, agent about 380 px, bottom panel about 220 px; editor flexes. These are starting dimensions, not hard-coded sizes. Panels should collapse/resize and remember user state.

## Navigation
Explorer, Search, Source Control, Agent, Browser, Extensions, History and Settings. Each entry must be functional or visibly unavailable with a truthful explanation.

## States and interactions
Every async surface needs loading, empty, error, offline and success states. Preserve focus through dialogs and panel switches. Support keyboard shortcuts, tabs, split editors, search and context actions as each feature is implemented.

## Review gate
Inspect target Windows dimensions and DPI scaling. Check typography, overflow, scroll ownership, focus, hover/active/disabled states, accessible labels, contrast and keyboard-only completion. Record visual verification in status; source-only review is not a visual pass.
