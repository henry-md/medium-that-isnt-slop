import hmac
import json
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from app.config import secret
from app.webhooks import parse_signature_header, signature


def verified(headers, body, key):
    ts, v1 = parse_signature_header(headers.get("X-MTIS-Signature", ""))
    if not ts.isascii() or not ts.isdigit() or len(ts) > 12 or abs(time.time() - int(ts)) > 300:
        return False
    return hmac.compare_digest(v1.encode(), signature(ts, body, key).encode())


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if 0 < length < 16384 else b""
        ok = verified(self.headers, body, secret())
        if ok:
            payload = json.loads(body)
            print(
                "verified HMAC signature",
                json.dumps(payload).replace(secret(), "[redacted]"),
                flush=True,
            )
        else:
            print("invalid", flush=True)
        self.send_response(204 if ok else 401)
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8790), Handler).serve_forever()
