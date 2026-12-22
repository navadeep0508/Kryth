---
name: architecture-planning
description: Turn a request into requirements, a dependency-aware design, and a minimal implementation plan.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: build; implement; add feature; new feature; create; add support; scaffold; explore
  phase: plan
---

# Architecture & Implementation Planning

Use before writing code for anything that touches more than one module, changes a
public contract, or needs new dependencies. For a one-line fix, skip to
`systematic-debugging` or the stack skill and make the change.

## 1. Requirements analysis

Write the requirement as observable behavior:

- **Actor and trigger** — who does what, in which screen/command.
- **Input and output** — exact shapes, including error shapes.
- **Success criteria** — the command or interaction that proves it works.
- **Non-goals** — what this change must not touch. This list prevents scope creep.

If two requirements conflict, stop and ask. Do not guess a preference that is
expensive to reverse (data model, public bridge command, approval semantics).

## 2. Repository exploration

Before designing, establish the real shape of the code (see
`repository-exploration` for the full sweep):

1. Find the entry points and the module that already owns this concern.
2. Read the existing tests for the area — they document intended behavior.
3. Find the closest existing implementation and extend its pattern instead of
   inventing a parallel one.

## 3. Dependency analysis

For every new dependency ask, in order:

1. Can the standard library do it?
2. Is it already a dependency (check `pyproject.toml`, `package.json`,
   `Cargo.toml`)? Reuse beats adding.
3. If new: license, maintenance signal, transitive weight, and whether it is
   needed at runtime or only in tests. Record the answer in the plan.

Never add a dependency to work around a missing abstraction you could write in
twenty lines.

## 4. Design

Describe the change as a graph of touched units, not prose:

- modules/files created or modified, and why each one,
- data flow across boundaries (Rust ↔ Python bridge ↔ React),
- the contract (types, events, commands, schemas) with exact names,
- failure modes and what the user sees for each,
- what stays untouched, and how the design keeps it untouched.

Prefer the smallest design that satisfies the success criteria. A second
mechanism for an existing job is a defect.

## 5. Implementation plan

Order steps so each one leaves the tree working:

1. Test that expresses the behavior (failing for the right reason).
2. Minimal implementation.
3. Contract/wiring changes.
4. Cleanup and docs that the change actually invalidated.

Each step names the command that verifies it. If a step cannot be verified, it
is not ready to be a step.

## Definition of done

- Every requirement maps to a named test or a recorded manual check.
- No unrequested files, dependencies, or abstractions.
- The plan lists the exact commands that will prove completion.
