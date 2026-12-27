import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

import pytest
from pgvector import Vector

from app import authors, chat, library, previews, scraper
from app.collections import TASTE
from app.db import db, one
from scripts.mcp_smoke import connect


def new_turn(uid=1):
    row, payload = chat.accept_message(uid, chat.Message(text="A question"))
    return row, payload["mcp_token"]


def raw_post(base, path, bearer, raw):
    request = Request(
        base + "/api/chat/" + path,
        data=raw,
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + bearer},
    )
    try:
        with urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        with exc:
            return exc.code, json.load(exc)


def test_author_mcp_ranks_public_candidates_with_db_vector(client, base, monkeypatch):
    a = library.add_article(
        "https://jvns.ca/blog/liked",
        title="DNS nameservers and records",
        author="Julia Evans",
        content_text="DNS nameservers and records " * 80,
    )
    client.put(f"/api/articles/{a['article_id']}/reaction", json={"value": 1})
    with db() as c:
        stored = one(c, f"WITH {TASTE} SELECT center FROM taste", {"uid": 1})["center"]
        assert isinstance(stored, Vector)
    monkeypatch.setattr(
        authors,
        "public_candidates",
        lambda author, url: [
            ("https://jvns.ca/blog/liked", "DNS nameservers and records", ""),
            ("https://jvns.ca/blog/mountains", "Mountain hikes", ""),
            ("https://jvns.ca/blog/dns", "DNS and nameservers", "DNS records"),
        ],
    )
    _, token = new_turn()

    async def run():
        async with connect(base, token) as (call, _):
            result = await call("discover_author_articles", author="Julia Evans")
            assert [r["url"] for r in result] == [
                "https://jvns.ca/blog/dns",
                "https://jvns.ca/blog/mountains",
            ]
            assert result[0]["similarity"] > 0.8
            assert result[1]["similarity"] < result[0]["similarity"]
            assert (await call("get_status"))["article_count"] == 1

    asyncio.run(run())


@pytest.fixture
def publisher(monkeypatch):
    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"""<!doctype html><html><head>
                <title>Site tab title</title>
                <meta property="og:title" content="DNS doesn't propagate">
                <meta name="author" content="Julia Evans">
                <meta property="og:site_name" content="Julia's articles">
                <meta property="og:image" content="/art/dns.png">
                <meta name="description" content="How DNS records change.">
                </head><body><article><p>Body content stays at the publisher.</p></article></body></html>""")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
        port = server.server_port
        public = scraper.public_address
        monkeypatch.setattr(
            scraper,
            "public_address",
            lambda host, p: host if (host, p) == ("127.0.0.1", port) else public(host, p),
        )
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            server.shutdown()
            thread.join()


def test_external_card_persists_publisher_metadata_without_library_entry(client, base, publisher):
    row, token = new_turn()
    url = publisher + "/unrelated-slug"

    async def run():
        async with connect(base, token) as (call, _):
            result = await call(
                "display_articles_in_chat", urls=[url, url + "?utm_source=duplicate"]
            )
            return result["cards"]

    cards = asyncio.run(run())
    assert cards == [
        {
            "id": None,
            "url": url,
            "source_domain": "127.0.0.1",
            "title": "DNS doesn't propagate",
            "author": "Julia Evans",
            "site_name": "Julia's articles",
            "image_url": publisher + "/art/dns.png",
            "excerpt": "How DNS records change.",
        }
    ]
    shown = client.get("/api/chat/messages", params={"message_id": row["message_id"]}).json()[
        "messages"
    ][0]
    assert shown["cards"] == cards
    with db() as c:
        assert one(c, "SELECT count(*) n FROM articles")["n"] == 0
        assert one(c, "SELECT count(*) n FROM user_articles")["n"] == 0


def test_preview_batch_returns_when_publisher_stalls(monkeypatch):
    release = Event()

    def blocked(url):
        release.wait(1)
        return {"title": "Too late for the batch"}

    monkeypatch.setattr(previews, "BATCH_TIMEOUT", 0.02)
    monkeypatch.setattr(previews, "fetch_metadata", blocked)
    card = previews.base_card("https://example.invalid/story")
    try:
        previews.enrich([card])
        assert card["title"] is None
        assert card["url"] == "https://example.invalid/story"
    finally:
        release.set()


def test_raw_callback_variants_validation_and_retry(client, base, caplog):
    row, token = new_turn()
    ref = {"chat_id": str(row["chat_id"].int), "message_id": row["message_id"].int}
    original = library.add_article(
        "https://example.org/picked", title="Picked", content_text="DNS " * 180
    )
    later = library.add_article(
        "https://example.org/later", title="Later", content_text="DNS " * 180
    )

    def post(path, body):
        return raw_post(base, path, token, json.dumps(body).encode())

    assert post("status", {**ref, "stage": " AWAKE ", "extra": True}) == (200, {"stage": "awake"})
    for key in ("text", "reply", "message"):
        assert post("status", {**ref, "stage": "WoRkInG", key: key, "unknown": {}}) == (
            200,
            {"stage": "working"},
        )
    status, detail = post("status", {**ref, "stage": token, "text": token})
    assert status == 422 and detail == {"detail": "Send stage as awake or working."}
    status, detail = raw_post(base, "status", token, b"{")
    assert status == 422 and "valid JSON" in detail["detail"]
    status, detail = post("reply", {**ref, "message_id": "bad-uuid", "reply": token})
    assert status == 422 and "message_id" in detail["detail"]
    status, detail = post("reply", {**ref, "text": " "})
    assert status == 422 and "non-blank" in detail["detail"]
    status, _ = post("reply", {**ref, "message_id": UUID(str(uuid4())).int, "reply": "wrong turn"})
    assert status == 401
    assert "status=422" in caplog.text and "Send stage as awake or working" in caplog.text
    assert token not in caplog.text

    assert post(
        "reply",
        {
            **ref,
            "message": "First reply",
            "reply": " ",
            "displayed_article_ids": [str(original["article_id"])],
            "ignored": "extra",
        },
    ) == (200, {"stage": "replied", "already_replied": False})
    assert post(
        "reply",
        {
            "chat_id": str(row["chat_id"]),
            "message_id": str(row["message_id"]),
            "text": "Duplicate",
            "displayed_article_ids": [later["article_id"]],
        },
    ) == (
        200,
        {"stage": "replied", "already_replied": True},
    )
    saved = client.get("/api/chat/messages", params={"message_id": row["message_id"]}).json()[
        "messages"
    ][0]
    assert saved["reply"] == "First reply"
    assert [event["text"] for event in saved["working_events"]] == ["text", "reply", "message"]
    assert [card["id"] for card in saved["cards"]] == [original["article_id"]]


def test_concurrent_replies_record_only_one(client, base):
    row, token = new_turn()

    def post(text):
        return raw_post(
            base,
            "reply",
            token,
            json.dumps(
                {
                    "chat_id": str(row["chat_id"]),
                    "message_id": str(row["message_id"]),
                    "reply": text,
                }
            ).encode(),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(post, ("One", "Two")))
    assert [status for status, _ in results] == [200, 200]
    assert sorted(result["already_replied"] for _, result in results) == [False, True]
    saved = client.get("/api/chat/messages", params={"message_id": row["message_id"]}).json()[
        "messages"
    ]
    assert len(saved) == 1 and saved[0]["reply"] in ("One", "Two")
