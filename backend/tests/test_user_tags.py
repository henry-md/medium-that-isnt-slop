"""Chat (per-message token) tag tools are scoped to the token's own user."""

import asyncio
import secrets
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app import chat, library
from app.auth import digest
from app.config import secret
from app.db import db


@asynccontextmanager
async def session(base, key):
    async with (
        httpx.AsyncClient(
            base_url=base, headers={"Authorization": "Bearer " + key}, timeout=60
        ) as http,
        streamable_http_client(base + "/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as s,
    ):
        await s.initialize()

        async def call(tool, **kwargs):
            r = await s.call_tool(tool, kwargs)
            if r.isError:
                return {"error": " ".join(getattr(c, "text", "") for c in r.content)}
            data = r.structuredContent
            return data.get("result", data)

        yield call


def token(uid):
    return chat.accept_message(uid, chat.Message(text="tag things"))[1]["mcp_token"]


def second_user():
    device = secrets.token_urlsafe(16)
    with db() as c:
        uid = c.execute(
            "INSERT INTO users(device_token_hash) VALUES (%s) RETURNING id", (digest(device),)
        ).fetchone()["id"]
    return uid, device


def test_chat_user_can_create_and_apply_personal_tags(client, base):
    other_uid, other_token = second_user()
    other = httpx.Client(
        base_url=base, headers={"Authorization": "Bearer " + other_token}, timeout=15
    )
    mine = library.add_article(
        "https://example.org/dune", title="Dune", content_text="desert spice " * 90, uid=1
    )["article_id"]
    theirs = library.add_article(
        "https://example.org/foundation",
        title="Foundation",
        content_text="empire math " * 90,
        uid=other_uid,
    )["article_id"]
    before_other = other.get("/api/tags").json()

    async def run():
        async with session(base, token(1)) as call:
            made = await call("create_tag", name=" Sci  Fi ")
            assert made["created"] and made["tag"]["slug"] == "sci-fi"
            assert made["tag"]["name"] == "Sci Fi" and made["tag"]["personal"]
            for variant in ["Sci Fi", "sci fi", "SCI-FI", "sci-fi", "SciFi"]:
                again = await call("create_tag", name=variant)
                assert again["already_exists"] and again["tag"]["slug"] == "sci-fi", variant
            shared = await call("create_tag", name="Science")
            assert shared["already_exists"] and not shared["tag"]["personal"]
            for bad in ["", "   ", "x" * 41, "!!!"]:
                assert "error" in await call("create_tag", name=bad), bad

            applied = await call("tag_article", article_id=mine, tag="Sci Fi")
            assert applied["added"] and "sci-fi" in applied["tags"]
            assert not (await call("tag_article", article_id=mine, tag="sci-fi"))["added"]
            refused = await call("tag_article", article_id=theirs, tag="sci-fi")
            assert "not in your library" in refused["error"]
            spoof = await call("tag_article", article_id=theirs, tag="sci-fi", user_id=other_uid)
            assert "restricted to their own user" in spoof["error"]
            assert (
                "restricted"
                in (await call("delete_my_tag", tag="sci-fi", user_id=other_uid))["error"]
            )
            for tool, kw in [
                ("set_article_tags", {"article_id": mine, "tags": ["science"], "confidence": 1}),
                ("merge_tags", {"source_slug": "sci-fi", "target_slug": "science"}),
                ("delete_articles", {"article_ids": [theirs]}),
                ("list_users_preferences", {}),
            ]:
                assert "master bearer" in (await call(tool, **kw))["error"], tool
            assert "sci-fi" in {t["slug"] for t in await call("list_tags")}

    asyncio.run(run())

    tags = {t["slug"]: t for t in client.get("/api/tags").json()}
    assert tags["sci-fi"]["article_count"] == 1
    listed = client.get("/api/articles", params={"tag": "sci-fi"}).json()
    items = (
        listed.get("items", listed.get("articles", listed)) if isinstance(listed, dict) else listed
    )
    assert [a["id"] for a in items] == [mine]
    # The other user never sees the personal tag or its use.
    assert other.get("/api/tags").json() == before_other
    assert "sci-fi" not in {t["slug"] for t in other.get("/api/tags").json()}
    with db() as c:
        assert not c.execute(
            "SELECT 1 FROM article_tags x JOIN tags t ON t.id=x.tag_id WHERE t.slug='sci-fi'"
        ).fetchone()

    async def other_user():
        async with session(base, token(other_uid)) as call:
            assert "sci-fi" not in {t["slug"] for t in await call("list_tags")}
            assert (
                "Unknown tag"
                in (await call("tag_article", article_id=theirs, tag="sci-fi"))["error"]
            )
            assert "No personal tag" in (await call("delete_my_tag", tag="sci-fi"))["error"]
            own = await call("create_tag", name="sci fi")
            assert own["created"] and own["tag"]["slug"] == "sci-fi-2"
            assert own["tag"]["name"] == "sci fi"
            assert (await call("tag_article", article_id=theirs, tag="Sci Fi"))["tags"] == [
                "sci-fi-2"
            ]
            assert (await call("delete_my_tag", tag="sci fi"))["deleted"] == "sci-fi-2"

        async with session(base, token(1)) as call:
            removed = await call("untag_article", article_id=mine, tag="SCI FI")
            assert removed["removed"] and "sci-fi" not in removed["tags"]
            assert (await call("delete_my_tag", tag="Sci Fi"))["deleted"] == "sci-fi"
            assert "sci-fi" not in {t["slug"] for t in await call("list_tags")}

        async with session(base, secret()) as call:
            master = await call("create_tag", name="Sky")
            assert "slug" in master["error"]

    asyncio.run(other_user())


def test_bad_or_expired_chat_token_is_rejected(client, base):
    stale = token(1)
    with db() as c:
        c.execute("UPDATE chat_messages SET token_expires_at=now()-interval '1 second'")
    for key in [stale, "not-a-real-token"]:
        res = httpx.post(
            base + "/mcp",
            headers={
                "Authorization": "Bearer " + key,
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert res.status_code == 401
