import asyncio
from functools import wraps
from typing import Any
from urllib.parse import urlsplit

from fastapi.encoders import jsonable_encoder
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

from . import discovery, library
from .config import BASE

mcp = FastMCP(
    "Not Slop",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["localhost:*", "127.0.0.1:*", "[::1]:*", urlsplit(BASE).netloc],
        allowed_origins=[BASE],
    ),
)


def tool(fn):
    @wraps(fn)
    async def execute(*args, **kwargs):
        return jsonable_encoder(await asyncio.to_thread(fn, *args, **kwargs))

    return mcp.tool()(execute)


@tool
def get_status() -> dict[str, Any]:
    """Count articles, outstanding reviews, users, tags and progress toward the target."""
    return discovery.status()


@tool
def list_users_preferences() -> list[dict]:
    """List user IDs, display names, preferences and administrator status."""
    return discovery.preferences()


@tool
def get_user_signals(user_id: int, limit: int = 50) -> dict[str, Any]:
    """Read a user's reactions, highlights, recent views, tag weights and remaining queue."""
    return discovery.signals(user_id, limit)


@tool
def list_tags() -> list[dict]:
    """List canonical tag slugs, names, descriptions and article counts."""
    return library.list_tags()


@tool
def create_tag(slug: str, name: str, description: str) -> dict[str, Any]:
    """Add a unique lowercase slug, embed the tag and backfill relevant articles."""
    return library.create_tag(slug, name, description)


@tool
def add_article(
    url: str,
    title: str | None = None,
    author: str | None = None,
    content_html: str | None = None,
    content_text: str | None = None,
    image_url: str | None = None,
    published_at: str | None = None,
    excerpt: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Deduplicate a URL, scrape missing content, sanitize, embed and tag. Supply a title with custom text."""
    return library.add_article(
        url,
        title=title,
        author=author,
        content_html=content_html,
        content_text=content_text,
        image_url=image_url,
        published_at=published_at,
        excerpt=excerpt,
        tags=tags,
    )


@mcp.tool()
async def add_articles_bulk(urls: list[str]) -> list[dict]:
    """Import up to 50 URLs in input order with at most four simultaneous scrapes per batch."""
    if len(urls) > 50:
        raise ValueError("Batch limit is 50")
    gate = asyncio.Semaphore(4)

    async def add(url):
        async with gate:
            try:
                return await asyncio.to_thread(library.add_article, url)
            except Exception as e:
                return {"url": url, "error": type(e).__name__}

    return await asyncio.gather(*(add(url) for url in urls))


@tool
def set_article_tags(
    article_id: int, tags: list[str], confidence: float | None = None
) -> dict[str, Any]:
    """Replace all tags with one to three distinct slugs and resolve the article's pending reviews."""
    return library.set_article_tags(article_id, tags, confidence)


@tool
def list_untagged_or_backfill_queue(limit: int = 50) -> dict[str, Any]:
    """List untagged articles, provisional tags and pending backfill decisions."""
    return library.reviews(limit)


@tool
def resolve_backfill_item(queue_id: int, accept: bool) -> dict[str, Any]:
    """Accept one suggested tag or skip it and detach its provisional assignment."""
    return library.resolve(queue_id, accept)


class Interest(BaseModel):
    slug: str
    weight: float = Field(allow_inf_nan=False)
    reason: str


@tool
def set_user_liked_tags(user_id: int, tags: list[Interest]) -> dict[str, Any]:
    """Replace this user's weighted interests and the reasons shown in Profile."""
    return discovery.set_liked(user_id, tags)


class Pick(BaseModel):
    article_id: int
    reason: str


@tool
def push_recommendations(user_id: int, items: list[Pick], replace: bool = True) -> dict[str, Any]:
    """Queue articles in order. Set replace to false to append to pending picks."""
    return discovery.push(user_id, items, replace)


@tool
def search_articles(
    query: str, limit: int = 10, exclude_viewed_by_user_id: int | None = None
) -> list[dict]:
    """Search by meaning with optional exclusion of a user's viewed articles."""
    return library.search(query, limit, exclude_viewed_by_user_id)


@tool
def get_article(article_id: int, include_content: bool = False) -> dict[str, Any]:
    """Read article metadata and tags, optionally including both text and sanitized HTML."""
    return library.detail(article_id, include_content)


@tool
def list_articles(cursor: int | None = None, limit: int = 50) -> dict[str, Any]:
    """Page through article metadata newest ID first. Pass next_cursor for the next page."""
    return library.list_articles(cursor, limit)
