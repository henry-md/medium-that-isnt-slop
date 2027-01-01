import asyncio
import hashlib
import hmac
import json
import secrets
import threading
from uuid import uuid4

import httpx
import pytest

from app import discovery, library, previews, scraper
from app.config import secret
from app.db import db
from scripts.mcp_smoke import connect


@pytest.fixture
def second(client):
    token = secrets.token_urlsafe(32)
    admin = {"Authorization": "Bearer " + secret()}
    data = client.post("/api/eval/account", headers=admin, json={"device_token": token})
    assert data.status_code == 200
    return data.json()["user_id"], {"Authorization": "Bearer " + token}


def test_collections_remove_comments_and_search(client, second):
    uid, headers = second
    stories = [
        library.add_article(
            "https://example.org/net",
            title="DNS networking reference",
            content_text="networking DNS TCP IP " * 80,
            uid=uid,
        ),
        library.add_article(
            "https://example.org/net2",
            title="DNS networking notes",
            content_text="networking DNS TCP " * 80,
            uid=uid,
        ),
        library.add_article(
            "https://example.org/net3",
            title="DNS private to the other user",
            content_text="networking DNS TCP " * 80,
        ),
    ]
    a, b, other = (story["article_id"] for story in stories)
    assert client.get(f"/api/articles/{other}", headers=headers).status_code == 404
    assert client.get(f"/api/articles/{a}").status_code == 404
    assert (
        client.post(
            f"/api/articles/{a}/view", headers=headers, json={"opened": False, "scroll_pct": 3}
        ).json()
        is None
    )
    assert client.get("/api/recently-viewed", headers=headers).json() == []
    assert client.post(f"/api/articles/{a}/view", headers=headers, json={}).is_success
    assert (
        client.put(
            f"/api/articles/{a}/reaction",
            headers=headers,
            json={"value": 1, "comment": "More DNS debugging"},
        ).json()["comment"]
        == "More DNS debugging"
    )
    assert discovery.signals(uid, 20)["likes"][0]["comment"] == "More DNS debugging"
    assert (
        client.get(f"/api/articles/{a}", headers=headers).json()["reaction_comment"]
        == "More DNS debugging"
    )
    with db() as c:
        assert c.execute("SELECT comment_embedding IS NOT NULL ok FROM reactions").fetchone()["ok"]

    for mode, q in [("fuzzy", "D"), ("fuzzy", "netwoking"), ("semantic", "DNS networks")]:
        for scope, expected in [("read", {a, b}), ("recent", {a})]:
            result = client.get(
                "/api/search", headers=headers, params=dict(q=q, mode=mode, scope=scope)
            )
            assert result.is_success
            assert {item["id"] for item in result.json()} == expected

    removed = client.delete(f"/api/articles/{a}", headers=headers).json()
    assert removed["article_count"] == discovery.status(uid=uid)["article_count"] == 1
    assert client.delete(f"/api/articles/{a}", headers=headers).json()["article_count"] == 1
    assert discovery.signals(uid, 20)["removed"][0]["article_id"] == a
    assert (
        library.add_article("https://www.example.org/net/?utm_campaign=test", uid=uid)["skipped"]
        == "removed_by_user"
    )
    from app.tools import Pick

    assert (
        discovery.push(uid, [Pick(article_id=a, reason="test")], False)["skipped"][0]["skipped"]
        == "removed_by_user"
    )
    for mode in ("fuzzy", "semantic"):
        for scope in ("read", "recent"):
            result = client.get(
                "/api/search", headers=headers, params=dict(q="DNS", mode=mode, scope=scope)
            )
            assert a not in {item["id"] for item in result.json()}
    assert all(item["id"] != a for item in client.get("/api/feed", headers=headers).json())
    assert library.detail(a)["id"] == a


def test_chat_real_contract(client, second, monkeypatch, base, caplog):
    uid, headers = second
    monkeypatch.setenv("GROKBOT_CHAT_WEBHOOK_URL", "https://example.invalid/hook")
    key = secrets.token_hex(32)
    monkeypatch.setenv("GROKBOT_CHAT_WEBHOOK_SECRET", key)
    monkeypatch.setattr(previews, "fetch_metadata", lambda url: {})
    arrived = threading.Event()
    captured = {}

    async def receiver(self, url, *, content, headers):
        assert headers["X-MTIS-Event"] == "chat_message"
        ts, supplied = headers["X-MTIS-Signature"].split(",")
        assert (
            supplied
            == "v1="
            + hmac.new(key.encode(), ts[2:].encode() + b"." + content, hashlib.sha256).hexdigest()
        )
        assert "Authorization" not in headers
        captured.update(json.loads(content))
        arrived.set()
        return httpx.Response(204)

    # Replace only the webhook POST, leaving client/MCP requests intact.
    original = httpx.AsyncClient.post

    async def dispatch(self, url, **kwargs):
        if url == "https://example.invalid/hook":
            return await receiver(self, url, **kwargs)
        return await original(self, url, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", dispatch)
    request_id = str(uuid4())
    posted = client.post(
        "/api/chat/messages",
        headers=headers,
        json={"text": "Show me reading ideas", "request_id": request_id},
    )
    assert posted.status_code == 202 and posted.json()["stage"] == "sent"
    assert arrived.wait(3)
    assert captured["message_id"] == posted.json()["message_id"] and captured["user_id"] == uid
    assert captured["history"] == []
    assert (
        client.post(
            "/api/chat/messages",
            headers=headers,
            json={"text": "Show me reading ideas", "request_id": request_id},
        ).json()
        == posted.json()
    )
    scope = {k: captured[k] for k in ("chat_id", "message_id")}
    token = captured["mcp_token"]
    bearer = {"Authorization": "Bearer " + token}
    assert client.get("/api/chat/messages", headers=bearer).status_code == 401
    assert (
        client.get("/api/chat/messages", params={"message_id": scope["message_id"]}).status_code
        == 404
    )
    assert (
        client.post(
            "/api/chat/status",
            headers=bearer,
            json={
                **scope,
                "stage": "awake",
                "message_id": str(uuid4()),
            },
        ).status_code
        == 401
    )
    assert (
        client.post("/api/chat/status", headers=bearer, json={**scope, "stage": "awake"}).json()[
            "stage"
        ]
        == "awake"
    )
    for part in ("Searching", "Searching", "Reading"):
        assert (
            client.post(
                "/api/chat/status",
                headers=bearer,
                json={
                    **scope,
                    "stage": "working",
                    "text": part,
                    "extra": True,
                },
            ).json()["stage"]
            == "working"
        )

    async def routine():
        async with connect(base, token) as (call, _):
            assert (await call("get_status"))["article_count"] == 0
            for name, args in [
                ("get_user_signals", {"user_id": 1}),
                ("list_users_preferences", {}),
                ("search_articles", {"query": "x", "exclude_viewed_by_user_id": 1}),
                ("delete_articles", {"article_ids": [1]}),
                ("set_article_tags", {"article_id": 1, "tags": ["ai"]}),
            ]:
                with pytest.raises(RuntimeError):
                    await call(name, **args)
            card = await call("display_articles_in_chat", urls=["https://example.org/reader"])
            assert card["cards"][0]["id"] is None
            assert not (await call("list_articles"))["items"]

    asyncio.run(routine())
    for text in ("A suggested article", "Duplicate callback"):
        assert (
            client.post("/api/chat/reply", headers=bearer, json={**scope, "text": text}).json()[
                "stage"
            ]
            == "replied"
        )
    row = client.get("/api/chat/messages", headers=headers).json()["messages"][0]
    assert row["stage"] == "replied" and row["reply"] == "A suggested article"
    lines = [r.message for r in caplog.records if "path=webhook outcome=replied" in r.message]
    assert len(lines) == 1
    assert f"reader={uid} message_id={row['message_id']}" in lines[0]
    fields = dict(pair.split("=") for pair in lines[0].split()[2:])
    assert int(fields["ttft_ms"]) == int(fields["total_ms"])
    assert token not in lines[0] and row["reply"] not in lines[0]
    assert row["received_at"] and row["first_mcp_at"] and row["awake_at"]
    assert [event["text"] for event in row["working_events"]] == ["Searching", "Reading"]
    assert row["cards"] and "token_hash" not in row
    assert client.post("/api/chat/visible", headers=headers, json=scope).json()["reply_visible_at"]
    with db() as c:
        c.execute(
            "UPDATE chat_messages SET token_expires_at=now() WHERE id=%s", (scope["message_id"],)
        )
    assert client.post("/mcp", headers=bearer).status_code == 401
    assert (
        client.post(
            "/api/chat/reply", headers=bearer, json={**scope, "reply": "expired"}
        ).status_code
        == 401
    )


def test_configured_medium_scraper(monkeypatch):
    text = "A long article about an ordinary programming technique. " * 50
    html = (
        f'<html><head><title>Example essay</title><meta property="og:description" '
        f'content="This is the publicly accessible preview."></head><body><article><h1>Example essay</h1>'
        f"<p>{text}</p></article></body></html>"
    )
    for url, locked in [
        ("https://medium.com/@eric/free", False),
        ("https://medium.com/@eric/locked", True),
        ("https://example.org/ordinary", False),
    ]:
        page = html.replace("<article>", "<article><p>Member-only story</p>") if locked else html
        monkeypatch.setattr(scraper, "download", lambda link: (page.encode(), url))
        result = scraper.prepare(url)
        assert result["paywalled"] is locked
        if locked:
            assert "publicly accessible preview" in result["content_text"]
            assert "programming technique" not in result["content_text"]
        else:
            assert result["word_count"] > 150


def test_timeout_and_retry(client, second):
    _, headers = second
    admin = {"Authorization": "Bearer " + secret()}
    stalled = client.post("/api/eval/harness", headers=admin, json={"text": "Hello"}).json()
    message_id = stalled["message_id"]
    with db() as c:
        c.execute(
            "UPDATE chat_messages SET created_at=now()-interval '61 seconds' WHERE id=%s",
            (message_id,),
        )
    turn = client.get("/api/chat/messages", headers=headers).json()["messages"][0]
    assert turn["stage"] == "error" and turn["error"] == "The agent has not started"
    token = {"Authorization": "Bearer " + stalled["mcp_token"]}
    ref = {key: stalled[key] for key in ("chat_id", "message_id")}
    assert client.post("/api/chat/status", headers=token, json={**ref, "stage": "awake"}).is_success
    with db() as c:
        c.execute("UPDATE chat_messages SET token_expires_at=now() WHERE id=%s", (message_id,))
    turn = client.get("/api/chat/messages", headers=headers).json()["messages"][0]
    assert turn["stage"] == "error" and turn["error"] == "The agent did not reply in time"
    retry = client.post(
        "/api/chat/messages",
        headers=headers,
        json={
            "text": "new UI text",
            "retry_message_id": message_id,
        },
    )
    assert retry.status_code == 202 and retry.json()["message_id"] != message_id
    rows = client.get("/api/chat/messages", headers=headers).json()["messages"]
    assert [row["text"] for row in rows] == ["Hello", "Hello"]
    assert rows[0]["superseded_at"]
    assert (
        client.post("/api/chat/status", headers=token, json={**ref, "stage": "working"}).status_code
        == 401
    )


def test_medium_public_rss_fallback(monkeypatch):
    from app import medium

    url = "https://medium.com/@author/example-writing-012345abcdef"
    feed = "https://medium.com/feed/@author"
    words = "A public explanation of a programming technique. " * 50

    def fetch(item):
        def download(address):
            if address != feed:
                raise ValueError("Blocked")
            return (
                f"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/">
              <channel><item><title>Example article</title><link>{url}</link>
                <guid>012345abcdef</guid><description>Public preview</description>{item}
              </item></channel></rss>""".encode(),
                address,
            )

        return download

    assert medium.feed_url(url) == feed
    monkeypatch.setattr(
        scraper, "download", fetch(f"<content:encoded><![CDATA[<p>{words}</p>]]></content:encoded>")
    )
    assert scraper.prepare(url)["word_count"] > 150
    monkeypatch.setattr(scraper, "download", fetch(""))
    locked = scraper.prepare(url)
    assert locked["paywalled"] and locked["content_text"] == "Public preview"
    with pytest.raises(ValueError, match="original URL"):
        scraper.prepare("https://freedium-mirror.cfd/locked")


def test_preview_backfill_keeps_ids_and_hides_out_of_range_marks(client, monkeypatch):
    src = "https://example.org/example"
    aid = library.add_article(
        src, title="Story", content_text="Public preview. " + "Full story. " * 100
    )["article_id"]
    preview = {"quote": "Public preview.", "start_offset": 0, "end_offset": 15}
    private = {"quote": "Full story.", "start_offset": 16, "end_offset": 27}
    keep = client.post(f"/api/articles/{aid}/highlights", json=preview).json()
    hide = client.post(f"/api/articles/{aid}/highlights", json=private).json()
    assert keep.get("id") and hide.get("id")
    article = library.detail(aid, True, include_text=True)
    monkeypatch.setattr(
        library,
        "prepare",
        lambda url: {
            **article,
            "content_html": "<p>Public preview.</p>",
            "content_text": "Public preview.",
            "excerpt": "Public preview.",
            "paywalled": True,
            "word_count": 2,
        },
    )
    result = library.rescrape(aid, preview_only=True)
    assert result["article_id"] == aid and result["changed"] and result["paywalled"]
    assert [a["id"] for a in client.get(f"/api/articles/{aid}/highlights").json()] == [keep["id"]]
    assert [h["quote"] for h in discovery.signals(1, 10)["highlights"]] == ["Public preview."]
    with db() as c:
        assert c.execute("SELECT count(*) n FROM highlights").fetchone()["n"] == 2
