import fs from "node:fs";
import path from "node:path";

const IGNORED_DIRS = new Set([
  ".git",
  "node_modules",
  ".venv",
  "venv",
  "__pycache__",
  ".pytest_cache",
  ".ruff_cache",
  "dist",
  "build",
  ".kryth",
]);

/**
 * Lightweight workspace file indexer for @file reference autocomplete.
 * Bounded to prevent blocking the TUI thread on huge repositories.
 */
export function listWorkspaceFiles(cwd: string, maxFiles = 500): string[] {
  if (!cwd) return [];
  const results: string[] = [];
  const queue: string[] = [cwd];

  while (queue.length > 0 && results.length < maxFiles) {
    const current = queue.shift()!;
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(current, { withFileTypes: true });
    } catch {
      continue;
    }

    for (const entry of entries) {
      if (results.length >= maxFiles) break;
      if (IGNORED_DIRS.has(entry.name)) continue;

      const full = path.join(current, entry.name);
      const rel = path.relative(cwd, full).replace(/\\/g, "/");
      if (entry.isDirectory()) {
        queue.push(full);
      } else if (entry.isFile()) {
        results.push(rel);
      }
    }
  }

  return results;
}

export function extractActiveAtToken(text: string): { query: string; startIndex: number } | null {
  const match = text.match(/(?:^|\s)@([^\s@]*)$/);
  if (!match) return null;
  const query = match[1] ?? "";
  const startIndex = text.length - query.length - 1;
  return { query, startIndex };
}

export function filterWorkspaceFiles(files: string[], query: string, limit = 8): string[] {
  const q = query.toLowerCase();
  if (!q) return files.slice(0, limit);
  const startsWith: string[] = [];
  const includes: string[] = [];
  for (const f of files) {
    const lower = f.toLowerCase();
    const base = path.posix.basename(lower);
    if (base.startsWith(q) || lower.startsWith(q)) {
      startsWith.push(f);
    } else if (lower.includes(q)) {
      includes.push(f);
    }
    if (startsWith.length + includes.length >= limit * 2) break;
  }
  return [...startsWith, ...includes].slice(0, limit);
}
