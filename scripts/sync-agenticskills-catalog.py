#!/usr/bin/env python3
"""
Sync AgenticSkills catalog (https://agenticskills.io/) into KRYTH registry JSON files.

Fetches:
  - https://agenticskills.io/skills   (catalog page with 200 skills)
  - https://agenticskills.io/mcp      (catalog page with 176 MCP servers)
  - Individual skill pages:  https://agenticskills.io/skills/{slug}
  - Individual MCP pages:    https://agenticskills.io/mcp/{slug}
  - SKILL.md raw URLs for SHA-256 computation

Writes:
  - apps/desktop/src-tauri/src/skills/registry.json
    (preserves KRYTH's default built-in skills alongside imported skills)
  - apps/desktop/src-tauri/src/mcp/registry.json
    (the imported MCP server catalog)

No auto-install is performed — this script only populates registry files.
"""

import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

BASE_URL = "https://agenticskills.io"
SKILLS_URL = f"{BASE_URL}/skills"
MCP_URL = f"{BASE_URL}/mcp"

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
SKILLS_REGISTRY_PATH = REPO_ROOT / "assets" / "catalog" / "skills_registry.json"
MCP_REGISTRY_DIR = REPO_ROOT / "assets" / "catalog"
MCP_REGISTRY_PATH = MCP_REGISTRY_DIR / "mcp_registry.json"

REQUEST_TIMEOUT = 30
REQUEST_DELAY = 0.2
MAX_WORKERS = 6
MAX_RETRIES = 3

USER_AGENT = "Mozilla/5.0 (compatible; KRYTH-Catalog-Sync/1.0; +https://github.com/kryth/kryth)"


def fetch(url: str, retries: int = MAX_RETRIES) -> str:
    """Fetch a URL and return the decoded text, with retries."""
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(0.5 * (attempt + 1))
    raise last_err


def extract_json_ld(html: str, type_name: str) -> list[dict]:
    """Extract all JSON-LD objects of a given @type from HTML."""
    results = []
    # Match <script type="application/ld+json"> blocks
    for m in re.finditer(
        r'<script[^>]*type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.DOTALL | re.IGNORECASE,
    ):
        content = m.group(1).strip()
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == type_name:
                results.append(item)
    return results


def extract_meta(html: str, name: str) -> str | None:
    """Extract a <meta name="..."> or property value."""
    m = re.search(
        rf'<meta[^>]*(?:name|property)\s*=\s*["\']{re.escape(name)}["\'][^>]*content\s*=\s*["\']([^"\']*)["\']',
        html,
        re.IGNORECASE,
    )
    if m:
        return unescape(m.group(1))
    return None


def extract_breadcrumb_category(html: str) -> str | None:
    """Extract the category from JSON-LD BreadcrumbList (second-to-last item)."""
    for m in re.finditer(
        r'<script[^>]*type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.DOTALL | re.IGNORECASE,
    ):
        try:
            data = json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "BreadcrumbList":
                elements = item.get("itemListElement", [])
                if len(elements) >= 3:
                    # Second-to-last is the category (last is the item itself)
                    return elements[-2].get("name")
    return None


def parse_catalog_list(html: str) -> list[dict]:
    """Parse the 'Complete Skill Index' / MCP index HTML list from a catalog page.
    Returns list of {id, name, description, url}.
    """
    results = []
    # Pattern: <li><a href="URL">Name</a> — Description</li>
    pattern = re.compile(
        r'<li><a href="([^"]+)">([^<]+)</a>\s*—\s*([^<]+)</li>'
    )
    for m in pattern.finditer(html):
        url = m.group(1)
        name = m.group(2).strip()
        description = m.group(3).strip()
        # Extract slug from URL
        slug = url.rstrip("/").split("/")[-1]
        results.append({
            "id": slug,
            "name": name,
            "description": description,
            "url": url,
        })
    return results


def fetch_skill_details(item: dict) -> dict:
    """Fetch an individual skill page and extract detailed data.
    Falls back to catalog-page data if the individual page cannot be fetched.
    """
    # Start with catalog data
    result = {
        "id": item["id"],
        "name": item["name"],
        "description": item["description"],
        "category": "",
        "author": "",
        "skill_md_url": "",
        "repo_url": "",
        "keywords": [],
        "sha256": "PLACEHOLDER_COMPUTE_ON_FIRST_DOWNLOAD",
    }

    try:
        html = fetch(item["url"])
    except Exception as e:
        print(f"  WARN: failed to fetch {item['url']}: {e}", file=sys.stderr)
        return result

    # JSON-LD SoftwareApplication
    apps = extract_json_ld(html, "SoftwareApplication")
    app = apps[0] if apps else {}

    # Breadcrumb category
    category = extract_breadcrumb_category(html) or ""
    result["category"] = category

    # Author
    author = ""
    if isinstance(app.get("author"), dict):
        author = app["author"].get("name", "")
    elif isinstance(app.get("author"), str):
        author = app["author"]
    result["author"] = author

    # Override name/description from JSON-LD if available
    if app.get("name"):
        result["name"] = app["name"]
    if app.get("description"):
        result["description"] = app["description"]

    # Keywords from meta tag
    keywords_meta = extract_meta(html, "keywords") or ""
    keywords = [k.strip() for k in keywords_meta.split(",") if k.strip()]
    result["keywords"] = keywords

    # SKILL.md raw URL
    for m in re.finditer(
        r'raw\.githubusercontent\.com[^"\'<\s]+/SKILL\.md',
        html,
    ):
        result["skill_md_url"] = "https://" + m.group(0)
        break

    # Repo URL (github.com)
    repo_match = re.search(
        r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',
        html,
    )
    if repo_match:
        result["repo_url"] = repo_match.group(0)

    # Download SKILL.md and compute SHA-256
    if result["skill_md_url"]:
        try:
            content = fetch(result["skill_md_url"])
            result["sha256"] = hashlib.sha256(content.encode("utf-8")).hexdigest()
        except Exception as e:
            print(
                f"  WARN: failed to download SKILL.md for {item['id']}: {e}",
                file=sys.stderr,
            )

    return result


def _unescape_js(html: str) -> str:
    """Unescape JavaScript string escapes and HTML entities for easier regex matching."""
    html = unescape(html)  # &quot; -> ", &amp; -> &, etc.
    html = html.replace('\\"', '"')
    html = html.replace('\\\\', '\\')
    html = html.replace('\\n', '\n')
    return html


def fetch_mcp_details(item: dict) -> dict:
    """Fetch an individual MCP page and extract detailed data.
    Falls back to catalog-page data if the individual page cannot be fetched.
    """
    # Start with catalog data
    result = {
        "id": item["id"],
        "name": item["name"],
        "description": item["description"],
        "category": "",
        "author": "",
        "transport": ["stdio"],
        "command": "",
        "args": [],
        "url": "",
        "required_env_vars": [],
        "requires_api_key": False,
        "keywords": [],
    }

    try:
        html = fetch(item["url"])
    except Exception as e:
        print(f"  WARN: failed to fetch {item['url']}: {e}", file=sys.stderr)
        return result

    # Unescape JavaScript string escapes for easier regex matching
    html_clean = _unescape_js(html)

    # JSON-LD SoftwareApplication
    apps = extract_json_ld(html, "SoftwareApplication")
    app = apps[0] if apps else {}

    # Breadcrumb category
    category = extract_breadcrumb_category(html) or ""
    result["category"] = category

    # Author
    author = ""
    if isinstance(app.get("author"), dict):
        author = app["author"].get("name", "")
    elif isinstance(app.get("author"), str):
        author = app["author"]
    result["author"] = author

    # Override name/description from JSON-LD if available
    if app.get("name"):
        result["name"] = app["name"]
    if app.get("description"):
        result["description"] = app["description"]

    # Keywords
    keywords_meta = extract_meta(html, "keywords") or ""
    keywords = [k.strip() for k in keywords_meta.split(",") if k.strip()]
    result["keywords"] = keywords

    # Transport (from unescaped HTML)
    transport = []
    transport_match = re.search(
        r'"transport"\s*:\s*\[([^\]]*)\]',
        html_clean,
    )
    if transport_match:
        transport = [
            t.strip().strip('"')
            for t in transport_match.group(1).split(",")
            if t.strip()
        ]
    result["transport"] = transport if transport else ["stdio"]

    # requiresApiKey
    requires_api_key = False
    rak_match = re.search(r'"requiresApiKey"\s*:\s*(true|false)', html_clean)
    if rak_match:
        requires_api_key = rak_match.group(1) == "true"
    result["requires_api_key"] = requires_api_key

    # Extract MCP server config from config blocks
    # Data appears in HTML <code> tags with &quot; entities and \n newlines
    mcp_servers = {}
    http_url = ""
    mcp_pos = html_clean.find('"mcpServers"')
    if mcp_pos >= 0:
        window = html_clean[mcp_pos:mcp_pos + 3000]
        for sm in re.finditer(
            r'"([^"]+)"\s*:\s*\{[^}]*"command"\s*:\s*"([^"]+)"[^}]*\}' ,
            window,
        ):
            sname = sm.group(1)
            command = sm.group(2)
            args_match = re.search(
                r'"args"\s*:\s*\[([^\]]*)\]',
                sm.group(0),
            )
            args = []
            if args_match:
                args = [
                    a.strip().strip('"')
                    for a in args_match.group(1).split(",")
                    if a.strip()
                ]
            mcp_servers[sname] = {"command": command, "args": args}

    # HTTP URL from config (type: "http" with url field)
    http_match = re.search(
        r'"type"\s*:\s*"http"[^}]*"url"\s*:\s*"([^"]+)"',
        html_clean,
    )
    if http_match:
        http_url = http_match.group(1)

    # Env vars from config code blocks
    env_vars = []
    env_matches = re.finditer(
        r'"([A-Z][A-Z0-9_]*)"\s*:\s*"\$\{input:[^}]+\}"',
        html_clean,
    )
    seen_env = set()
    for m in env_matches:
        var_name = m.group(1)
        if var_name not in seen_env:
            seen_env.add(var_name)
            env_vars.append(var_name)

    # Also check for requiresApiKey → add a placeholder env var
    if requires_api_key and not env_vars:
        env_vars.append("API_KEY")

    # Determine primary command/args from first MCP server
    command = ""
    args = []
    if mcp_servers:
        first = next(iter(mcp_servers.values()))
        command = first.get("command", "")
        args = first.get("args", [])

    result["command"] = command
    result["args"] = args
    result["url"] = http_url
    result["required_env_vars"] = env_vars

    return result


def strip_trailing_commas(text: str) -> str:
    """Remove trailing commas before } or ] (lenient JSON cleanup)."""
    # Remove , before } (possibly with whitespace/newlines between)
    text = re.sub(r',\s*(\})', r'\1', text)
    # Remove , before ] (possibly with whitespace/newlines between)
    text = re.sub(r',\s*(\])', r'\1', text)
    return text


def load_existing_skills_registry() -> dict:
    """Load the existing skills registry, preserving built-in skills."""
    if SKILLS_REGISTRY_PATH.exists():
        with open(SKILLS_REGISTRY_PATH, "r", encoding="utf-8") as f:
            raw = f.read()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # File may have trailing commas; try lenient parse
            cleaned = strip_trailing_commas(raw)
            return json.loads(cleaned)
    return {
        "version": 1,
        "updated_at": "",
        "skills": [],
    }


def main():
    print("=== KRYTH AgenticSkills Catalog Sync ===")
    print()

    # ── 1. Fetch catalog pages ──
    print(f"Fetching skills catalog: {SKILLS_URL}")
    skills_html = fetch(SKILLS_URL)
    print(f"  Got {len(skills_html)} bytes")

    print(f"Fetching MCP catalog: {MCP_URL}")
    mcp_html = fetch(MCP_URL)
    print(f"  Got {len(mcp_html)} bytes")

    # ── 2. Parse catalog lists ──
    skills_list = parse_catalog_list(skills_html)
    mcp_list = parse_catalog_list(mcp_html)
    print(f"Found {len(skills_list)} skills in catalog")
    print(f"Found {len(mcp_list)} MCP servers in catalog")

    # ── 3. Fetch individual skill pages in parallel ──
    print()
    print("Fetching individual skill pages (this may take a while)...")
    skill_details = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_skill_details, s): s for s in skills_list}
        for i, future in enumerate(as_completed(futures)):
            result = future.result()
            if result:
                skill_details.append(result)
            if (i + 1) % 25 == 0 or (i + 1) == len(skills_list):
                print(f"  {i + 1}/{len(skills_list)} skills processed...")
            time.sleep(REQUEST_DELAY / MAX_WORKERS)

    print(f"  Successfully processed {len(skill_details)} skills")

    # ── 4. Fetch individual MCP pages in parallel ──
    print()
    print("Fetching individual MCP pages...")
    mcp_details = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_mcp_details, m): m for m in mcp_list}
        for i, future in enumerate(as_completed(futures)):
            result = future.result()
            if result:
                mcp_details.append(result)
            if (i + 1) % 25 == 0 or (i + 1) == len(mcp_list):
                print(f"  {i + 1}/{len(mcp_list)} MCP servers processed...")
            time.sleep(REQUEST_DELAY / MAX_WORKERS)

    print(f"  Successfully processed {len(mcp_details)} MCP servers")

    # ── 5. Build skills registry ──
    print()
    print("Building skills registry...")
    existing = load_existing_skills_registry()
    builtin_skills = [
        s for s in existing.get("skills", []) if s.get("builtin")
    ]
    print(f"  Preserving {len(builtin_skills)} built-in skills")

    imported_skills = []
    for s in skill_details:
        if not s.get("skill_md_url"):
            print(f"  SKIP: {s['id']} — no SKILL.md URL found", file=sys.stderr)
            continue

        # Convert category to KRYTH category slug
        category = s.get("category", "").lower().replace(" ", "-").replace("&", "and")
        if not category:
            category = "uncategorized"

        # Build triggers from keywords
        triggers = {
            "keywords": s.get("keywords", []),
            "extensions": [],
            "packages": [],
        }

        # Build references
        references = []
        if s.get("repo_url"):
            references.append({
                "path": f"{s['id']}/SKILL.md",
                "url": s["skill_md_url"],
                "sha256": s.get("sha256", "PLACEHOLDER_COMPUTE_ON_FIRST_DOWNLOAD"),
            })

        imported_skills.append({
            "id": s["id"],
            "name": s["name"],
            "description": s["description"],
            "category": category,
            "builtin": False,
            "triggers": triggers,
            "source": {
                "type": "url",
                "url": s["skill_md_url"],
                "sha256": s.get("sha256", "PLACEHOLDER_COMPUTE_ON_FIRST_DOWNLOAD"),
                "references": references,
            },
        })

    # Combine: built-in first, then imported
    all_skills = builtin_skills + imported_skills
    skills_registry = {
        "version": 1,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "skills": all_skills,
    }

    # ── 6. Build MCP registry ──
    print()
    print("Building MCP registry...")
    mcp_entries = []
    for m in mcp_details:
        # Determine transport type for KRYTH
        transport = m.get("transport", ["stdio"])
        kryth_transport = "stdio" if "stdio" in transport else "http"

        mcp_entries.append({
            "id": m["id"],
            "name": m["name"],
            "description": m["description"],
            "category": m.get("category", "uncategorized").lower().replace(" ", "-").replace("&", "and"),
            "author": m.get("author", ""),
            "transport": kryth_transport,
            "command": m.get("command", ""),
            "args": m.get("args", []),
            "url": m.get("url", ""),
            "required_env_vars": m.get("required_env_vars", []),
        })

    mcp_registry = {
        "version": 1,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "servers": mcp_entries,
    }

    # ── 7. Write files ──
    print()
    print("Writing registry files...")

    # Skills registry
    with open(SKILLS_REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(skills_registry, f, indent=2, ensure_ascii=False)
    print(f"  Wrote {SKILLS_REGISTRY_PATH} ({len(all_skills)} skills)")

    # MCP registry
    MCP_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    with open(MCP_REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(mcp_registry, f, indent=2, ensure_ascii=False)
    print(f"  Wrote {MCP_REGISTRY_PATH} ({len(mcp_entries)} MCP servers)")

    print()
    print("=== Sync complete ===")
    print(f"  Skills: {len(builtin_skills)} built-in + {len(imported_skills)} imported = {len(all_skills)} total")
    print(f"  MCP servers: {len(mcp_entries)}")


if __name__ == "__main__":
    main()
