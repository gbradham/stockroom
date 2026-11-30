"""Serves the stand-in DigiKey, Mouser and SnapMagic pages for the extension test, routed by Host header
(the browser maps those hosts to this server with --host-resolver-rules).

    python server.py PORT ZIP_FILE [PAGES_DIR]     (PAGES_DIR: digikey.html, mouser.html, snapmagic.html)
"""
import http.server
import os
import sys

PAGES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures", "pages")
PDF = b"%PDF-1.4\n% stand-in datasheet\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def page(self, name):
        with open(os.path.join(PAGES, name), "rb") as f:
            self.send(f.read(), "text/html; charset=utf-8")

    def do_GET(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        path = self.path
        if host.endswith("digikey.com") and path.startswith("/en/products/detail/"):
            return self.page("digikey.html")
        if host.endswith("mouser.com") and path.startswith("/ProductDetail/"):
            return self.page("mouser.html")
        if path.endswith(".pdf"):
            return self.send(PDF, "application/pdf")
        if host.endswith("snapeda.com") and path.startswith("/parts/"):
            return self.page("snapmagic.html")
        if host.endswith("snapeda.com") and path.startswith("/download/"):
            with open(ZIP, "rb") as f:
                return self.send(f.read(), "application/zip",
                                 {"Content-Disposition": 'attachment; filename="RP2040.zip"'})
        self.send_response(404)
        self.end_headers()


if __name__ == "__main__":
    ZIP = sys.argv[2]
    if len(sys.argv) > 3:
        PAGES = sys.argv[3]
    http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
