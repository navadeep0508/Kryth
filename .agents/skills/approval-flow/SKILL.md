---
name: approval-flow
description: Implement the approval_request / approval_response flow in the KRYTH Desktop frontend.
---

# Approval Flow

The approval system is enforced backend-side. The frontend ONLY receives, displays, and responds.

## Flow

```
Python ApprovalManager
    │
    ├── needs confirmation → emit approval_request event
    │
WebSocket → Frontend
    │
    ├── Show ApprovalDialog to user
    │       └── user clicks Approve or Reject
    │
    ├── Send approval_response RPC
    │
Python ApprovalManager
    └── receives response → proceeds or cancels tool
```

## approval_request Event Schema

```typescript
interface ApprovalRequest {
  call_id: string;
  tool_name: string;
  params: Record<string, unknown>;
  is_dangerous: boolean;
  affected_paths: string[];
  command?: string;
}
```

## Approval Dialog Component

```tsx
// src/components/ApprovalDialog.tsx
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { useBridgeStore } from '@/store/bridgeStore';
import { invoke } from '@tauri-apps/api/core';

export const ApprovalDialog = () => {
  const { pendingApproval, clearApproval } = useBridgeStore();

  const respond = async (approved: boolean) => {
    if (!pendingApproval) return;
    await invoke('bridge_rpc', {
      command: 'approval_response',
      payload: { call_id: pendingApproval.call_id, approved },
    });
    clearApproval();
  };

  if (!pendingApproval) return null;

  return (
    <Dialog open>
      <DialogContent className="bg-zinc-900 border-zinc-700 text-white">
        <h2 className="font-mono text-sm text-zinc-400 uppercase tracking-widest">
          Tool Approval Required
        </h2>
        <p className="text-white font-mono text-sm">{pendingApproval.tool_name}</p>
        {pendingApproval.command && (
          <pre className="bg-black text-zinc-300 text-xs p-2 rounded overflow-x-auto">
            {pendingApproval.command}
          </pre>
        )}
        {pendingApproval.is_dangerous && (
          <p className="text-zinc-400 text-xs">This operation is flagged as potentially dangerous.</p>
        )}
        <div className="flex gap-2 mt-2">
          <button
            onClick={() => respond(true)}
            className="px-4 py-1 bg-white text-black text-sm font-mono hover:bg-zinc-200"
          >
            Approve
          </button>
          <button
            onClick={() => respond(false)}
            className="px-4 py-1 bg-zinc-800 text-white text-sm font-mono hover:bg-zinc-700"
          >
            Reject
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
};
```

## Rules

- Never auto-approve in the frontend — always show UI unless backend policy is YOLO.
- The backend sends `approval_resolved` after the response is processed — dismiss UI on that event, not on the click.
- If the WebSocket disconnects while an approval is pending, the backend will timeout and reject automatically.
