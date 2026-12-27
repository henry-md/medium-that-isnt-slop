import argparse
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import DEFAULT_SECRET

TOOLS = set(
    """get_status list_users_preferences get_user_signals list_tags create_tag add_article
 add_articles_bulk set_article_tags list_untagged_or_backfill_queue resolve_backfill_item
 set_user_liked_tags push_recommendations search_articles get_article list_articles
 rescrape_articles delete_articles merge_tags""".split()
)


@asynccontextmanager
async def connect(base, key):
    async with (
        httpx.AsyncClient(
            base_url=base, headers={"Authorization": "Bearer " + key}, timeout=90
        ) as http,
        streamable_http_client(base + "/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        assert TOOLS <= {t.name for t in (await session.list_tools()).tools}

        async def call(tool, **kwargs):
            result = await session.call_tool(tool, kwargs)
            if result.isError or result.structuredContent is None:
                raise RuntimeError(f"{tool} failed")
            data = result.structuredContent
            return data.get("result", data)

        yield call, http


async def smoke(base, key):
    from app.scraper import prepare

    async with httpx.AsyncClient() as cli:
        assert (await cli.post(base + "/mcp")).status_code == 401
    async with connect(base, key) as (call, http):
        users = await call("list_users_preferences")
        if not users:
            raise RuntimeError("Register the first device before the smoke run")
        uid = users[0]["user_id"]
        user = {"X-User-Id": str(uid)}
        supplied = await asyncio.to_thread(prepare, "https://www.paulgraham.com/think.html")
        submitted = await call(
            "add_article",
            **{k: supplied[k] for k in ("url", "title", "author", "content_html", "excerpt")},
        )
        article = await call("add_article", url="https://www.paulgraham.com/writing44.html")
        assert submitted["word_count"] > 150 and article["word_count"] > 150
        aid = article["article_id"]
        await call("set_article_tags", article_id=aid, tags=["culture", "design"])
        tag = await call(
            "create_tag",
            slug="writing-" + uuid4().hex[:6],
            name="Writing",
            description="Writing well, drafting and revising essays, clarity of thought, authors and ideas",
        )
        counts = tag["backfill"]
        assert counts["queued"] >= counts["auto_attached"] >= 0
        # Omit articles the user has already opened. Keep repeat runs useful.
        feed = (await http.get("/api/feed?limit=100", headers=user)).raise_for_status().json()
        pick = next((a for a in feed if a["id"] == aid), feed[0])
        await call(
            "push_recommendations",
            user_id=uid,
            items=[{"article_id": pick["id"], "reason": "An essay worth revisiting"}],
        )
        result = (await http.get("/api/next", headers=user)).raise_for_status().json()
        assert result["id"] == pick["id"] and result["reason"].startswith("Picked by Grok:")
        # Clean up: drop articles this run created and fold the probe tag into the canonical one,
        # so repeated smoke runs leave no duplicates behind. (The user's pending queue is replaced.)
        created = [a["article_id"] for a in (submitted, article) if a["created"]]
        if created:
            await call("delete_articles", article_ids=created)
        await call("merge_tags", source_slug=tag["tag"]["slug"], target_slug="writing", name="Writing")
        print(
            "MCP OK",
            len(TOOLS),
            "tools, supplied and scraped:",
            submitted["created"],
            article["created"],
            "next:",
            result["id"],
            "backfill:",
            counts,
            "status:",
            await call("get_status"),
        )


if __name__ == "__main__":
    logging.disable(logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:8787")
    parser.add_argument("--secret-file", type=Path, default=DEFAULT_SECRET)
    args = parser.parse_args()
    asyncio.run(smoke(args.base.rstrip("/"), args.secret_file.expanduser().read_text().strip()))
