import asyncio

from app.config import secret
from scripts.mcp_smoke import connect


def test_live_mcp(client, base, fixture_url):
    assert client.post("/mcp", headers={"Authorization": ""}).status_code == 401
    assert client.post("/mcp").status_code == 401

    async def run():
        async with connect(base, secret()) as (call, _):
            assert (await call("list_users_preferences"))[0]["user_id"] == 1
            assert len(await call("list_tags")) == 18
            a = await call(
                "add_article",
                url="https://example.org/story/?utm_campaign=test#page",
                content_text="sky stars galaxies " * 80,
                title="Sky stars galaxies",
            )
            # Absolute similarity floor leaves weak/zero matches untagged (fake embedder).
            assert a["created"] and a["tags"] == []
            aid = a["article_id"]
            assert not (await call("add_article", url="https://example.org/story"))["created"]
            b = await call("add_article", url=fixture_url)
            assert b["word_count"] > 150 and b["title"] == "Computing at the edge"
            await call("set_article_tags", article_id=aid, tags=["science"], confidence=0.9)
            tag = await call("create_tag", slug="space", name="Sky", description="stars galaxies")
            assert tag["backfill"] == {"queued": 1, "auto_attached": 1}
            review = await call("list_untagged_or_backfill_queue")
            assert any(item["article_id"] == aid for item in review["needs_review"])
            assert review["backfill"]
            await call(
                "resolve_backfill_item", queue_id=review["backfill"][0]["queue_id"], accept=True
            )
            article = await call("get_article", article_id=aid)
            assert article["tags"] == ["science", "space"]
            assert "Sky" in article["tag_names"] and "Science" in article["tag_names"]
            await call(
                "set_user_liked_tags",
                user_id=1,
                tags=[{"slug": "space", "weight": 0.7, "reason": "Astronomy"}],
            )
            assert (await call("get_user_signals", user_id=1))["liked_tags"][0]["slug"] == "space"
            assert (await call("search_articles", query="stars"))[0]["id"] == aid
            assert len((await call("list_articles"))["items"]) == 2
            await call(
                "push_recommendations",
                user_id=1,
                items=[{"article_id": b["article_id"], "reason": "Try this"}],
            )
            assert client.get("/api/feed").json()[0]["id"] == b["article_id"]
            head = client.get("/api/next").json()
            assert head["id"] == b["article_id"] and head["reason"] == "Picked by Grok: Try this"
            assert (await call("get_user_signals", user_id=1))["queue_remaining"] == 0
            bulk = await call("add_articles_bulk", urls=[fixture_url, "file:///example"])
            assert bulk[0]["created"] is False and "error" in bulk[1]
            assert (await call("get_status"))["article_count"] == 2

    asyncio.run(run())
