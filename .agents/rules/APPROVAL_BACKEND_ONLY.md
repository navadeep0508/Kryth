# Rule: APPROVAL_BACKEND_ONLY

**Priority:** CRITICAL — Security constraint

## Rule

The ApprovalManager (`safety/approval.py`) is the ONLY authority for tool approval decisions.

You MUST NOT:
- Implement approval enforcement in TypeScript/React
- Implement approval enforcement in Rust
- Bypass the approval RPC by calling tools directly
- Skip sending `approval_response` to the bridge

The frontend ONLY:
1. Receives `approval_request` events from the bridge
2. Displays the approval UI to the user
3. Sends `approval_response` back to the bridge
4. The Python backend then calls `ApprovalManager` to enforce the decision

## Rationale

If approval were enforced frontend-side, a compromised or malfunctioning frontend could silently auto-approve dangerous operations. Backend enforcement is mandatory.
