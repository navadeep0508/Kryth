export function formatNumber(n: number): string {
  return n.toLocaleString("en-US");
}

export function formatDurationMs(ms: number): string {
  if (ms < 1000) return `${Math.max(1, Math.round(ms))}ms`;
  const secs = ms / 1000;
  if (secs < 60) return `${secs.toFixed(1)}s`;
  const mins = Math.floor(secs / 60);
  const rem = Math.round(secs % 60);
  return `${mins}m ${rem}s`;
}

export function truncateMid(text: string, maxLen: number): string {
  if (maxLen <= 3) return text.slice(0, Math.max(0, maxLen));
  if (text.length <= maxLen) return text;
  const side = Math.floor((maxLen - 3) / 2);
  return `${text.slice(0, side)}...${text.slice(text.length - side)}`;
}

export function truncateEnd(text: string, maxLen: number): string {
  if (maxLen <= 3) return text.slice(0, Math.max(0, maxLen));
  if (text.length <= maxLen) return text;
  return text.slice(0, maxLen - 3).trimEnd() + "...";
}

export function formatRelativeTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const diffSec = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  return `${diffDay}d ago`;
}

export function formatContextShort(tokens: number, windowSize: number): string {
  const k = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`);
  if (!windowSize) return k(tokens);
  const pct = Math.min(100, (tokens / windowSize) * 100);
  return `${k(tokens)}/${k(windowSize)} (${pct.toFixed(0)}%)`;
}
