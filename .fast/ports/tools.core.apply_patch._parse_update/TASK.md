# Port `tools.core.apply_patch._parse_update` to Rust

You're in a Rust crate fast-anything generated for this: `C:\Users\navadeep\Documents\projects\kryth\.fast\ports\tools.core.apply_patch._parse_update`.
Write `_parse_update` in `src/lib.rs` so it behaves **exactly** like the Python below, and runs fast.
Only edit files in this folder. Don't touch the Python project.

## The original (tools/core/apply_patch.py:161)

```python
def _parse_update(
    lines: list[str],
    start: int,
    path: Path,
) -> tuple[PatchOperation | None, int, str | None]:
    """Parse one or more search/replace blocks belonging to an update."""
    hunks: list[PatchHunk] = []
    i = start
    while i < len(lines):
        stripped = lines[i].strip()
        if _is_directive(stripped):
            break
        if not stripped:
            i += 1
            continue
        if not _SEARCH_START.match(stripped):
            if hunks:
                break
            # Tolerate prose between the header and the first block.
            i += 1
            continue
        i += 1
        search_lines: list[str] = []
        while i < len(lines) and not _SEPARATOR.match(lines[i].strip()):
            if _is_directive(lines[i].strip()):
                return None, i, f"Missing ======= separator for {path}"
            search_lines.append(lines[i])
            i += 1
        if i >= len(lines):
            return None, i, f"Missing ======= separator for {path}"
        i += 1
        replace_lines: list[str] = []
        while i < len(lines) and not _REPLACE_END.match(lines[i].strip()):
            if _is_directive(lines[i].strip()):
                return None, i, f"Missing >>>>>>> REPLACE for {path}"
            replace_lines.append(lines[i])
            i += 1
        if i >= len(lines):
            return None, i, f"Missing >>>>>>> REPLACE for {path}"
        i += 1
        hunks.append(
            PatchHunk(
                search="\n".join(search_lines),
                replace="\n".join(replace_lines),
            )
        )
    if not hunks:
        return None, i, f"Missing <<<<<<< SEARCH for {path}"
    return (
        PatchOperation(
            action=PatchAction.UPDATE,
            path=path,
            hunks=hunks,
        ),
        i,
        None,
    )
```

## Helpers it calls

Port these as private Rust functions in the same crate (they stay in Python for everyone else).

```python
def _is_directive(stripped: str) -> bool:
    return bool(
        _UPDATE_FILE.match(stripped)
        or _CREATE_FILE.match(stripped)
        or _DELETE_FILE.match(stripped)
        or _RENAME_FILE.match(stripped)
        or _PATCH_END.match(stripped)
        or _PATCH_START.match(stripped)
    )
```

## Real calls

fast-anything recorded 400 real calls (out of 60,000 while the app ran). A few:

```
_parse_update(["*** Begin Patch", "*** Update File: src/example.py", "<<<<<<< SEARCH", "def old():", "    ret…  ->  ([("def old():\n    return 1", "def new():\n    return 2")]…
_parse_update(["*** Begin Patch", "*** Update File: src/example.py", "<<<<<<< SEARCH", "def old():", "    ret…  ->  ([("def old():\n    return 1", "def new():\n    return 2")]…
_parse_update(["*** Begin Patch", "*** Update File: src/example.py", "<<<<<<< SEARCH", "def old():", "    ret…  ->  ([("def old():\n    return 1", "def new():\n    return 2")]…
_parse_update(["*** Begin Patch", "*** Update File: src/example.py", "<<<<<<< SEARCH", "def old():", "    ret…  ->  ([("def old():\n    return 1", "def new():\n    return 2")]…
_parse_update(["*** Begin Patch", "*** Update File: src/example.py", "<<<<<<< SEARCH", "def old():", "    ret…  ->  ([("def old():\n    return 1", "def new():\n    return 2")]…
_parse_update(["*** Begin Patch", "*** Update File: src/example.py", "<<<<<<< SEARCH", "def old():", "    ret…  ->  ([("def old():\n    return 1", "def new():\n    return 2")]…
_parse_update(["*** Begin Patch", "*** Update File: src/example.py", "<<<<<<< SEARCH", "def old():", "    ret…  ->  ([("def old():\n    return 1", "def new():\n    return 2")]…
_parse_update(["*** Begin Patch", "*** Update File: src/example.py", "<<<<<<< SEARCH", "def old():", "    ret…  ->  ([("def old():\n    return 1", "def new():\n    return 2")]…
```

100 more recorded calls are held out: verify checks them too and reports a mismatch there without the values.

## Rules

- Same result for every input, edge cases included: empty input, zero, negatives, NaN and infinity, non-ASCII text, very long input. verify tests these too.
- Python `str` indexes by Unicode code point: use `.chars()` (or bytes only after checking `is_ascii()`).
- Python ints don't overflow. `i64` is fine unless the recorded values are bigger.
- Floats must match within 1e-9 of their size (or of the largest value in the same list), and zeros keep their sign: -0.0 is not 0.0. Keep the same order of float operations.
- `.sum()` of an empty float iterator is -0.0 in Rust: start float sums with `fold(0.0, |a, x| a + x)`.
- Where Python raises, raise too (`PyValueError::new_err(...)`, `PyKeyError`, ...).
- Make it fast: no needless allocation or cloning, borrow inputs, `with_capacity`, fast paths for common cases.
- std only, unless a crate clearly pays off. Keep the function and module names as they are.
- Note: calls _is_directive, they get ported together with it.
- Note: `PatchOperation` is a dataclass/NamedTuple in tools/core/apply_patch.py (action: PatchAction, path: Path, content: str | None, hunks: list[PatchHunk], move_path: Path | None). The result must be a `PatchOperation` too: get the class with `py.import("tools.core.apply_patch")?.getattr("PatchOperation")?` and call it; verify checks the class and every field.

## Check

Run `cargo check` here. Then fast-anything builds the crate in release mode and replays all 500 recorded calls against it
(`fast-anything verify tools.core.apply_patch._parse_update`).
