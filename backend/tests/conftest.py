import os
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
import uvicorn

os.environ.update(
    DATABASE_URL="postgresql:///mtis_test",
    SHARED_SECRET=secrets.token_urlsafe(32),
    EMBED_FAKE="1",
    GROKBOT_WEBHOOK_URL="",
    PUBLIC_BASE_URL="http://localhost:8787",
)


@pytest.fixture(scope="session")
def base():
    from app.main import app

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        server.should_exit = True
        thread.join(5)


@pytest.fixture
def client(base):
    from app.db import TAGS, db

    with db() as c:
        assert c.info.dbname == "mtis_test"
        c.execute("TRUNCATE users, articles, webhook_deliveries RESTART IDENTITY CASCADE")
        c.execute("DELETE FROM tags WHERE NOT(slug=ANY(%s))", (list(TAGS),))
        # tags.owner_user_id references users, so TRUNCATE users CASCADE also empties tags: reseed.
        from app.embeddings import embed

        have = {r["slug"] for r in c.execute("SELECT slug FROM tags").fetchall()}
        for slug, desc in TAGS.items():
            if slug not in have:
                name = "AI" if slug == "ai" else slug.replace("-", " ").title()
                c.execute(
                    "INSERT INTO tags(slug,name,description,embedding) VALUES (%s,%s,%s,%s)",
                    (slug, name, desc, embed(f"{name}: {desc}")),
                )
        c.execute("UPDATE settings SET value='0' WHERE key='target_count'")
    with httpx.Client(base_url=base, timeout=15) as cli:
        res = cli.post("/api/auth/register", json={})
        assert res.status_code == 200
        cli.headers["Authorization"] = "Bearer " + res.json()["device_token"]
        yield cli


@pytest.fixture
def fixture_url(monkeypatch):
    from app import scraper

    class Static(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                (
                    "<html><head><title>Computing at the edge</title>"
                    "<meta property='og:image' content='/photo.jpg'></head><body><article>"
                    + "".join(
                        f"<p>In chapter {i} we learn how computers make programs run and how compilers work on various platforms.</p>"
                        for i in range(15)
                    )
                    + "</article></body></html>"
                ).encode()
            )

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Static) as server:
        port = server.server_port
        original = scraper.public_address
        monkeypatch.setattr(
            scraper,
            "public_address",
            lambda host, p: host if (host, p) == ("127.0.0.1", port) else original(host, p),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{port}/article"
        server.shutdown()
        thread.join()
