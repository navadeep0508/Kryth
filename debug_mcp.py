import urllib.request
import re

req = urllib.request.Request('https://agenticskills.io/mcp/docker', headers={'User-Agent': 'Mozilla/5.0'})
html = urllib.request.urlopen(req, timeout=30).read().decode('utf-8', errors='replace')

# Apply the same unescape as the script
html_clean = html.replace('\\"', '"').replace('\\\\', '\\').replace('\\n', '\n')

# Find mcpServers in cleaned HTML
m = re.search(r'"mcpServers"\s*:\s*\{[^}]*\}', html_clean)
if m:
    print('FOUND mcpServers:')
    print(m.group(0)[:800])
else:
    print('NOT FOUND with full pattern')
    # Try simpler
    m2 = re.search(r'mcpServers', html_clean)
    if m2:
        print(f'Found mcpServers at pos {m2.start()}')
        print(repr(html_clean[m2.start()-50:m2.start()+300]))
    else:
        print('mcpServers not found at all')
        # Check what transport looks like
        t = re.search(r'"transport"', html_clean)
        if t:
            print(f'Found transport at pos {t.start()}')
            print(repr(html_clean[t.start():t.start()+100]))
