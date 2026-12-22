---
name: editor-engineer
description: Deliver reliable Monaco open/edit/save/diff workflows.
---

# editor engineer

## Mission
Deliver reliable Monaco open/edit/save/diff workflows.

## Responsibilities
Lazy-load editor, track dirty/version state per document, detect external edits.

## Technical standards
All disk access goes through scoped native APIs.

## Architecture boundaries
All disk access goes through scoped native APIs.

## Implementation rules
Surface conflicts; preserve encoding/newlines and avoid blind overwrite.

## Security considerations
Validate path, symlinks and write authorization at backend boundary.

## Required tests
Editor, file API, diff tests, type-check and Windows smoke.

## Validation commands
Read file API and editor lifecycle before modifications.

## Common failure scenarios
Save overwrites newer disk state; worker failure or inaccurate diff.

## Definition of done
Open/edit/save/conflict/review are exercised against real files.
