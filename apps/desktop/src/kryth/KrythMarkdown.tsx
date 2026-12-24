import * as React from "react";
import { marked } from "marked";
import { isTauriEnvironment, krythNative } from "@/services/krythClient";
import DOMPurify from "dompurify";
import { codeToHtml } from "shiki";

const SHIKI_THEME = "github-light";

const LANG_ALIASES: Record<string, string> = {
  js: "javascript",
  ts: "typescript",
  py: "python",
  sh: "bash",
  yml: "yaml",
  md: "markdown",
  ps1: "powershell",
  cs: "csharp",
  "c++": "cpp",
  cxx: "cpp",
  hpp: "cpp",
  h: "c",
};

function normalizeLang(lang: string): string {
  const cleaned = (lang || "").trim().toLowerCase().replace(/^language-/, "");
  return LANG_ALIASES[cleaned] || cleaned || "text";
}

const highlightCache = new Map<string, string>();

async function highlightCode(code: string, lang: string): Promise<string> {
  const normalized = normalizeLang(lang);
  const key = `${normalized}\u0000${code}`;
  const cached = highlightCache.get(key);
  if (cached) return cached;

  try {
    const html = await codeToHtml(code, { lang: normalized, theme: SHIKI_THEME });
    highlightCache.set(key, html);
    return html;
  } catch {
    const escaped = code
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    const fallback = `<pre class="shiki"><code class="language-${normalized}">${escaped}</code></pre>`;
    highlightCache.set(key, fallback);
    return fallback;
  }
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function encodeBase64(value: string): string {
  try {
    return btoa(unescape(encodeURIComponent(value)));
  } catch {
    return "";
  }
}

function tableToText(table: HTMLTableElement, format: "text" | "tsv" | "csv"): string {
  const rows = Array.from(table.querySelectorAll("tr"));
  const cells = rows.map((row) =>
    Array.from(row.querySelectorAll("th, td")).map((cell) => (cell.textContent || "").trim()),
  );
  if (format === "text") {
    return cells.map((row) => row.join("  |  ")).join("\n");
  }
  const separator = format === "tsv" ? "\t" : ",";
  return cells
    .map((row) =>
      row
        .map((cell) => {
          if (format === "csv" && /[",\n]/.test(cell)) {
            return `"${cell.replace(/"/g, '""')}"`;
          }
          return cell;
        })
        .join(separator),
    )
    .join("\n");
}

function preprocessCallouts(markdown: string): string {
  return markdown.replace(
    /(^|\n)> \[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\][^\n]*\n((?:>.*\n?)*)/g,
    (_match, prefix: string, type: string, body: string) => {
      const content = body.replace(/^> ?/gm, "").trim();
      const lower = type.toLowerCase();
      return `${prefix}<div class="kryth-callout kryth-callout-${lower}">\n\n${content}\n\n</div>\n`;
    },
  );
}

const FILE_REF_REGEX =
  /(?<!`)\b((?:[A-Za-z0-9_.-]+\/)+[A-Za-z0-9_.-]+\.(?:ts|tsx|js|jsx|py|rs|json|md|css|html|yml|yaml|toml|sql|sh|ps1|java|go|php|xml|cpp|c|h)(?::\d+(?:-\d+)?)?)\b/g;

function preprocessFileRefs(markdown: string): string {
  // Skip inline code spans (`...`) and existing markdown links ([...](...))
  // so file paths inside commands or already-linked references are never double-wrapped.
  return markdown.replace(/(`[^`\n]+`|\[[^\]]+\]\([^)]+\))/g, "\u0000$1\u0000")
    .split("\u0000")
    .map((segment, index) => {
      if (index % 2 === 1) return segment;
      return segment.replace(FILE_REF_REGEX, (match) => {
        return `[${match}](kryth-file:${encodeURIComponent(match)})`;
      });
    })
    .join("");
}

function extractCodeBlocks(markdown: string): { markdown: string; blocks: { lang: string; code: string }[] } {
  const blocks: { lang: string; code: string }[] = [];
  const withClosedFence =
    (markdown.match(/```/g) || []).length % 2 === 1 ? `${markdown}\n\`\`\`` : markdown;
  const replaced = withClosedFence.replace(/```([^\n]*)\n([\s\S]*?)```/g, (_m, lang, code) => {
    const index = blocks.length;
    blocks.push({ lang: (lang || "").trim(), code: code.replace(/\n$/, "") });
    return `\n\n<!--KRYTH_CODEBLOCK_${index}-->\n\n`;
  });
  return { markdown: replaced, blocks };
}

marked.setOptions({ breaks: true, gfm: true });

marked.use({
  renderer: {
    link(token: { href: string; text: string }) {
      const href = token.href || "";
      const text = token.text || "";
      if (href.startsWith("kryth-file:")) {
        const path = decodeURIComponent(href.slice("kryth-file:".length));
        return `<a class="kryth-file-ref" data-path="${escapeHtml(path)}" href="#">${text}</a>`;
      }
      return `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${text}</a>`;
    },
  },
});

export function KrythMarkdown({
  content,
  className,
  onOpenFile,
}: {
  content: string;
  className?: string;
  onOpenFile?: (path: string) => void;
}) {
  const [html, setHtml] = React.useState("");

  React.useEffect(() => {
    let cancelled = false;

    async function render() {
      const { markdown: withoutCode, blocks } = extractCodeBlocks(content || "");
      const highlighted = await Promise.all(blocks.map((block) => highlightCode(block.code, block.lang)));

      let markdown = withoutCode;
      markdown = preprocessCallouts(markdown);
      markdown = preprocessFileRefs(markdown);

      highlighted.forEach((highlightedHtml, index) => {
        const block = blocks[index];
        const lang = block.lang || "text";
        const encoded = encodeBase64(block.code);
        const lines = block.code.split("\n").length;
        const body =
          lines > 18
            ? `<details class="kryth-code-details"><summary>Show ${lines} lines</summary>${highlightedHtml}</details>`
            : highlightedHtml;
        const wrapped = `<div class="kryth-codeblock" data-code="${encoded}"><div class="kryth-codeblock-header"><span class="kryth-codeblock-lang">${escapeHtml(lang)}</span><button type="button" class="kryth-copy-btn" data-copy="code">Copy</button></div>${body}</div>`;
        markdown = markdown.replace(`<!--KRYTH_CODEBLOCK_${index}-->`, wrapped);
      });

      const parsed = marked.parse(markdown) as string;

      const withTables = parsed
        .replace(
          /<table>/g,
          '<div class="kryth-table-wrap"><div class="kryth-table-actions"><button type="button" class="kryth-copy-btn" data-copy="table" data-format="tsv">Copy TSV</button><button type="button" class="kryth-copy-btn" data-copy="table" data-format="csv">Copy CSV</button><button type="button" class="kryth-copy-btn" data-copy="table" data-format="text">Copy</button></div><div class="kryth-table-scroll"><table>',
        )
        .replace(/<\/table>/g, "</table></div></div>");

      const sanitized = DOMPurify.sanitize(withTables, {
        ADD_TAGS: [
          "math",
          "semantics",
          "mrow",
          "mi",
          "mo",
          "mn",
          "msup",
          "msub",
          "mfrac",
          "annotation",
          "details",
          "summary",
        ],
        ADD_ATTR: [
          "class",
          "style",
          "data-code",
          "data-copy",
          "data-format",
          "data-path",
          "aria-hidden",
          "aria-expanded",
          "open",
        ],
      });

      if (!cancelled) setHtml(sanitized);
    }

    void render();
    return () => {
      cancelled = true;
    };
  }, [content]);

  const handleClick = React.useCallback(
    (event: React.MouseEvent<HTMLDivElement>) => {
      const target = event.target as HTMLElement;
      const button = target.closest("button[data-copy]") as HTMLButtonElement | null;
      if (button) {
        const copyType = button.getAttribute("data-copy");
        if (copyType === "code") {
          const block = button.closest(".kryth-codeblock") as HTMLElement | null;
          const encoded = block?.getAttribute("data-code") || "";
          try {
            const code = decodeURIComponent(escape(atob(encoded)));
            void navigator.clipboard?.writeText(code);
          } catch {
            // Ignore clipboard failures.
          }
        } else if (copyType === "table") {
          const wrap = button.closest(".kryth-table-wrap") as HTMLElement | null;
          const table = wrap?.querySelector("table") as HTMLTableElement | null;
          const format = (button.getAttribute("data-format") || "text") as "text" | "tsv" | "csv";
          if (table) {
            void navigator.clipboard?.writeText(tableToText(table, format));
          }
        }
        return;
      }

      const fileRef = target.closest(".kryth-file-ref") as HTMLElement | null;
      if (fileRef) {
        event.preventDefault();
        const path = fileRef.getAttribute("data-path") || "";
        if (onOpenFile) {
          onOpenFile(path);
        } else {
          window.dispatchEvent(new CustomEvent("kryth:open-file", { detail: path }));
        }
        return;
      }

      // External links must never navigate the main Tauri webview: route them
      // to the system browser (or the managed browser) instead.
      const anchor = target.closest("a[href]") as HTMLAnchorElement | null;
      if (anchor) {
        const href = anchor.getAttribute("href") || "";
        if (/^https?:\/\//i.test(href)) {
          event.preventDefault();
          if (isTauriEnvironment()) {
            void krythNative.openExternalUrl(href);
          } else {
            window.open(href, "_blank", "noopener,noreferrer");
          }
        }
      }
    },
    [onOpenFile],
  );

  return (
    <div
      className={`kryth-markdown prose prose-sm max-w-none text-[var(--text-primary)] ${className ?? ""}`}
      onClick={handleClick}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
