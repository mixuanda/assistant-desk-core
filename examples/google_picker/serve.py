"""Loopback-only static companion. Run on the owner's workstation, separately from ADC."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
PORT = 8914
FILES = {"/": ("index.html", "text/html"), "/picker.js": ("picker.js", "text/javascript")}
CSP = (
    "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
    "script-src 'self' https://accounts.google.com/gsi/client https://apis.google.com https://www.gstatic.com; "
    "style-src 'unsafe-inline' https://accounts.google.com https://www.gstatic.com; "
    "img-src data: https://www.gstatic.com https://accounts.google.com; "
    "connect-src https://accounts.google.com https://openidconnect.googleapis.com https://www.googleapis.com https://apis.google.com; "
    "frame-src https://accounts.google.com https://docs.google.com https://drive.google.com https://content.googleapis.com"
)


class Companion(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if (
            self.headers.get_all("Host") != [f"{HOST}:{self.server.server_port}"]
            or self.headers.get("Sec-Fetch-Site", "none") not in {"none", "same-origin"}
            or any("adc_session=" in c for c in self.headers.get_all("Cookie", []))
        ):
            self.send_error(
                403, "Open the printed address in a fresh browser profile without ADC cookies"
            )
            return
        if self.path not in FILES:
            self.send_error(404)
            return
        path, mime = FILES[self.path]
        body = Path(__file__).with_name(path).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "strict-origin")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    with ThreadingHTTPServer((HOST, PORT), Companion) as server:
        print(f"Open http://{HOST}:{PORT}/ in a fresh browser profile. Stop with Ctrl+C.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
