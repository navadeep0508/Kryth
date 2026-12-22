"""Minimal local acceptance server for WebView2 upload tests."""

from __future__ import annotations

import hashlib
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import tempfile

UPLOAD_DIR = Path(tempfile.gettempdir()) / "kryth_upload_acceptance"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            html = (Path(__file__).parent / "upload_acceptance_page.html").read_text()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html.encode())
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/upload":
            length = int(self.headers.get("Content-Length", 0))
            data = self.rfile.read(length)
            digest = hashlib.sha256(data).hexdigest()
            (UPLOAD_DIR / "last_upload.bin").write_bytes(data)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"sha256": digest, "bytes": len(data)}).encode())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    httpd = HTTPServer(("127.0.0.1", 8765), Handler)
    print("listening on http://127.0.0.1:8765")
    httpd.serve_forever()
