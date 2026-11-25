---
name: react-panel
description: How to build a new React panel component for the KRYTH Desktop UI.
---

# KRYTH Desktop — React Panel Development

## Stack

- React 18 + TypeScript
- Tailwind CSS (monochrome palette — black/white/gray only)
- shadcn/ui + Radix primitives
- Zustand for global state
- TanStack Query for server state

## Design Rules

1. **Monochrome only** — no color except grayscale. No blue, green, red in UI chrome.
2. **No emoji** in UI.
3. **Compact spacing** — use `p-2`, `gap-1`, `text-sm` as defaults.
4. **Minimal borders** — use `border-zinc-800` for subtle separation.
5. **Typography** — use `font-mono` for code, `font-sans` for prose.
6. **No decorative elements** — every pixel must serve a function.

## Component Template

```tsx
// src/panels/ExamplePanel.tsx
import { FC } from 'react';
import { cn } from '@/lib/utils';

interface ExamplePanelProps {
  className?: string;
}

export const ExamplePanel: FC<ExamplePanelProps> = ({ className }) => {
  return (
    <div className={cn('flex flex-col h-full bg-black text-white', className)}>
      <PanelHeader title="Example" />
      <div className="flex-1 overflow-y-auto p-2">
        {/* panel content */}
      </div>
    </div>
  );
};
```

## Panel Header

```tsx
// src/components/PanelHeader.tsx
export const PanelHeader: FC<{ title: string; actions?: ReactNode }> = ({ title, actions }) => (
  <div className="flex items-center justify-between px-3 py-2 border-b border-zinc-800">
    <span className="text-xs font-mono text-zinc-400 uppercase tracking-widest">{title}</span>
    {actions && <div className="flex gap-1">{actions}</div>}
  </div>
);
```

## Zustand Store Pattern

```typescript
// src/store/sessionStore.ts
import { create } from 'zustand';

interface SessionState {
  sessionId: string | null;
  isConnected: boolean;
  messages: Message[];
  setSessionId: (id: string) => void;
  appendMessage: (msg: Message) => void;
}

export const useSessionStore = create<SessionState>((set) => ({
  sessionId: null,
  isConnected: false,
  messages: [],
  setSessionId: (id) => set({ sessionId: id }),
  appendMessage: (msg) => set((s) => ({ messages: [...s.messages, msg] })),
}));
```

## Tailwind Color Palette

```
bg-black         — main background
bg-zinc-900      — panel background
bg-zinc-800      — elevated surface
bg-zinc-700      — hover state
border-zinc-800  — subtle border
text-white       — primary text
text-zinc-400    — secondary text
text-zinc-600    — placeholder/disabled
text-zinc-300    — code/mono text
```

## File Organization

```
src/
├── panels/          # Top-level panels (Conversation, Editor, Terminal, ...)
├── components/      # Shared UI components
├── hooks/           # React hooks (useBridge, useSession, ...)
├── store/           # Zustand stores
├── lib/             # Utilities (cn, formatters, ...)
└── types/           # TypeScript types (BridgeEvent, etc.)
```
