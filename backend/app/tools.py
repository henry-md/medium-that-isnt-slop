import asyncio
import logging
from functools import wraps
from inspect import iscoroutinefunction
from typing import Any
from urllib.parse import urlsplit

from fastapi.encoders import jsonable_encoder
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.tools import Tool
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field, ValidationError

from . import chat, collections, discovery, library
from .config import BASE
from .db import db


def validate_action(name, arguments):
    # FastMCP normally drops extra keys and coerces True to article ID 1.
    # Check the original JSON before either transport can invoke a write.
    action = CHAT_ACTIONS.get(name)
    if action is None or not isinstance(arguments, dict):
        raise ValueError("Unknown reader action")
    try:
        action.fn_metadata.arg_model.model_validate(arguments, strict=True, extra="forbid")
    except ValidationError:
        raise ValueError("Supply only the declared tool arguments and types") from None
    return action


class ReaderMCP(FastMCP):
    async def call_tool(self, name, arguments):
        if name in CHAT_ACTIONS:
            validate_action(name, arguments)
        return await super().call_tool(name, arguments)


mcp = ReaderMCP(
    "Not Slop",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["localhost:*", "127.0.0.1:*", "[::1]:*", urlsplit(BASE).netloc],
        allowed_origins=[BASE],
    ),
)


CHAT_ACTIONS: dict[str, Tool] = {}
SCOPED_TOOLS = {
    "set_article_comment",
    "get_status",
    "get_user_signals",
    "list_tags",
    "add_article",
    "add_articles_bulk",
    "set_user_liked_tags",
    "push_recommendations",
    "search_articles",
    "get_article",
    "list_articles",
    "remove_articles",
    "display_articles_in_chat",
    "discover_author_articles",
    "create_tag",
    "tag_article",
    "untag_article",
    "delete_my_tag",
}


def selected_user(uid=None):
    if grant := chat.chat_scope.get():
        if uid is not None and uid != grant["user_id"]:
            raise ValueError("Chat credentials are restricted to their own user")
        return grant["user_id"]
    if uid is not None:
        return uid
    with db() as c:
        return collections.primary_user(c)


def tool(fn):
    @wraps(fn)
    async def execute(*args, **kwargs):
        if grant := chat.chat_scope.get():
            await asyncio.to_thread(chat.record_mcp, grant)
            if fn.__name__ not in SCOPED_TOOLS:
                raise ValueError("This tool requires the master bearer")
            for key in ("user_id", "exclude_viewed_by_user_id"):
                selected_user(kwargs.get(key))
        if iscoroutinefunction(fn):
            result = await fn(*args, **kwargs)
        else:
            result = await asyncio.to_thread(fn, *args, **kwargs)
        if grant and fn.__name__ in {"discover_author_articles", "display_articles_in_chat"}:
            logging.getLogger("uvicorn.error").info(
                "Chat tool completed name=%s message_id=%s", fn.__name__, grant["message_id"]
            )
        return jsonable_encoder(result)

    if fn.__name__ in SCOPED_TOOLS:
        CHAT_ACTIONS[fn.__name__] = Tool.from_function(execute)
    return mcp.tool()(execute)


@tool
def get_status(user_id: int | None = None) -> dict[str, Any]:
    """Count active articles and progress toward this user's target."""
    return discovery.status(uid=selected_user(user_id), scoped=chat.chat_scope.get() is not None)


@tool
def list_users_preferences() -> list[dict]:
    """List user IDs, display names, preferences and administrator status."""
    return discovery.preferences()


@tool
def get_user_signals(user_id: int | None = None, limit: int = 50) -> dict[str, Any]:
    """Read reactions with comments, highlights, views, interests, and removals. Never re-add a removed article."""
    return discovery.signals(library.require(selected_user(user_id)), limit)


@tool
def set_article_comment(article_id: int, comment: str, value: int | None = None) -> dict[str, Any]:
    """Save or edit the comment on a like or dislike. Leave value unset to keep the current
    reaction. For a new reaction use 1 for a like or -1 for a dislike only if the reader says so."""
    from .api import Reaction, react

    uid = library.require(selected_user())
    if value is None:
        with db() as c:
            row = c.execute(
                "SELECT value FROM reactions WHERE user_id=%s AND article_id=%s",
                (uid, article_id),
            ).fetchone()
        if not row:
            raise ValueError("Ask whether the reader liked or disliked this article")
        value = row["value"]
    return react(article_id, Reaction(value=value, comment=comment), {"id": uid})


@tool
def list_tags() -> list[dict]:
    """List tag slugs, names, descriptions, article counts and whether each tag is personal."""
    return library.list_tags(selected_user() if chat.chat_scope.get() else None)


@tool
def create_tag(
    name: str, slug: str | None = None, description: str | None = None
) -> dict[str, Any]:
    """Create a tag. In chat this makes a personal tag for the signed-in user only (other users
    never see it); slug is derived from the name ("Sci Fi" -> sci-fi) and description is optional.
    Idempotent: if a tag with the same name already exists it is returned with already_exists=true.
    With the master bearer it adds a shared tag (slug and description required) and backfills."""
    if grant := chat.chat_scope.get():
        return library.create_tag(slug, name, description, owner=grant["user_id"])
    if not slug or not description:
        raise ValueError("Use a lowercase slug, name and description")
    return library.create_tag(slug, name, description)


@tool
def tag_article(article_id: int, tag: str, user_id: int | None = None) -> dict[str, Any]:
    """Apply a tag (slug or name, e.g. "Sci Fi") to an article in this user's own library.
    Personal to this user: it does not change the article for anyone else."""
    return library.add_user_article_tag(library.require(selected_user(user_id)), article_id, tag)


@tool
def untag_article(article_id: int, tag: str, user_id: int | None = None) -> dict[str, Any]:
    """Remove a tag this user added to an article in their own library. Shared tags set by the
    library's tagger cannot be removed this way."""
    return library.remove_user_article_tag(library.require(selected_user(user_id)), article_id, tag)


@tool
def delete_my_tag(tag: str, user_id: int | None = None) -> dict[str, Any]:
    """Delete one of this user's personal tags (and its uses on their articles)."""
    return library.delete_user_tag(library.require(selected_user(user_id)), tag)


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
    user_id: int | None = None,
) -> dict[str, Any]:
    """Add an article to this user's library. Known URLs are linked without scraping again.
    Removed URLs return skipped=removed_by_user. For author questions use discover_author_articles
    and display_articles_in_chat without adding anything. For fiction use an existing genre
    tag or omit tags. A plot device alone does not justify a nonfiction topic."""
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
        uid=selected_user(user_id),
    )


@tool
async def add_articles_bulk(urls: list[str], user_id: int | None = None) -> list[dict]:
    """Add up to 50 URLs to this user's library. Check added_to_collection and skipped before counting new entries."""
    if len(urls) > 50:
        raise ValueError("Batch limit is 50")
    uid = await asyncio.to_thread(selected_user, user_id)
    gate = asyncio.Semaphore(4)

    async def add(url):
        async with gate:
            try:
                return await asyncio.to_thread(library.add_article, url, uid=uid)
            except Exception as e:
                return {"url": url, "error": type(e).__name__}

    return await asyncio.gather(*(add(url) for url in urls))


@tool
def set_article_tags(
    article_id: int, tags: list[str], confidence: float | None = None
) -> dict[str, Any]:
    """Replace shared tags with one to three slugs and resolve pending reviews. For fiction,
    choose genre tags. Add a nonfiction topic only after verifying substantive coverage."""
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
def set_user_liked_tags(tags: list[Interest], user_id: int | None = None) -> dict[str, Any]:
    """Replace this user's weighted interests and the reasons shown in Profile."""
    return discovery.set_liked(library.require(selected_user(user_id)), tags)


class Pick(BaseModel):
    article_id: int
    reason: str


@tool
def push_recommendations(
    items: list[Pick], user_id: int | None = None, replace: bool = True
) -> dict[str, Any]:
    """Queue active articles in order, skipping removed and missing items. Set replace=false to append."""
    return discovery.push(library.require(selected_user(user_id)), items, replace)


@tool
def search_articles(
    query: str = "",
    limit: int = 10,
    exclude_viewed_by_user_id: int | None = None,
    user_id: int | None = None,
    author: str | None = None,
) -> list[dict]:
    """Search the active library by meaning, optionally filtering by exact author.
    Use discover_author_articles for public work outside the library."""
    uid = selected_user(user_id if user_id is not None else exclude_viewed_by_user_id)
    return library.search(query, limit, exclude_viewed_by_user_id, uid=uid, author=author)


@tool
def get_article(article_id: int, include_content: bool = False) -> dict[str, Any]:
    """Read article metadata and tags, optionally including both text and sanitized HTML."""
    uid = selected_user() if chat.chat_scope.get() else None
    return library.detail(article_id, include_content, uid=uid, include_text=include_content)


@tool
def list_articles(
    cursor: int | None = None, limit: int = 50, user_id: int | None = None
) -> dict[str, Any]:
    """Page through article metadata newest ID first. Pass next_cursor for the next page."""
    return library.list_articles(cursor, limit, selected_user(user_id), include_tags=True)


@tool
def remove_articles(
    article_ids: list[int], user_id: int | None = None, reason: str | None = None
) -> dict[str, Any]:
    """Soft-remove articles from this library. To keep only likes, page through list_articles
    and preserve IDs from get_user_signals.likes. Check article_count before and after adding
    toward a requested target. Removed articles cannot be re-added."""
    return collections.remove(library.require(selected_user(user_id)), article_ids, reason)


@tool
def display_articles_in_chat(
    article_ids: list[int] | None = None, urls: list[str] | None = None, note: str | None = None
) -> dict[str, Any]:
    """Attach tappable cards from collection IDs or public URLs. External pages supply publisher
    preview metadata. Creates no library entries. For author questions, discover candidates
    first, then use this without calling add_article or push_recommendations."""
    grant = chat.chat_scope.get()
    if not grant:
        raise ValueError("Use the bearer for the current chat turn")
    return chat.attach_cards(grant, article_ids or [], urls or [], note)


@tool
def discover_author_articles(
    author: str | None = None, url: str | None = None, limit: int = 10, user_id: int | None = None
) -> list[dict]:
    """Find other work by an author or public article/profile URL, ranked by this user's interests.
    Saves nothing. Send the best candidate URLs to display_articles_in_chat and explain the fit."""
    from .authors import discover

    return discover(library.require(selected_user(user_id)), author, url, limit)


@tool
def rescrape_articles(article_ids: list[int] = [], source_domain: str | None = None) -> list[dict]:
    """Re-scrape articles from their source URLs with the current cleaner and re-embed when the
    embedded text changes. Keeps ids, tags and reading history. Pass ids and/or a source domain
    (at most 100 articles per call)."""
    ids = list(article_ids)
    if source_domain:
        ids += [a["id"] for a in library.ids_for_domain(source_domain)]
    out = []
    for i in dict.fromkeys(ids[:100]):
        try:
            out.append(library.rescrape(i))
        except Exception as e:  # report per-article failures
            out.append({"article_id": i, "error": type(e).__name__})
    return out


@tool
def delete_articles(article_ids: list[int]) -> list[dict]:
    """Permanently delete articles (max 50). Tag links, recommendation queue entries, reactions,
    highlights and view history for them are removed too."""
    if len(article_ids) > 50:
        raise ValueError("Delete at most 50 articles per call")
    return library.delete_articles(article_ids)


@tool
def merge_tags(source_slug: str, target_slug: str, name: str | None = None) -> dict[str, Any]:
    """Merge a duplicate tag into the canonical one: re-point article tags, liked tags and backfill
    items, then delete the duplicate. If the target slug does not exist, rename the source instead."""
    return library.merge_tag(source_slug, target_slug, name)


@tool
def backfill_medium_previews(after_id: int = 0, limit: int = 10) -> dict[str, Any]:
    """Master-only. Inspect Medium links and Medium-style post URLs and trim confirmed
    member stories to the public preview. Keeps article IDs and all user rows."""
    from .db import all_rows

    if not 1 <= limit <= 20:
        raise ValueError("Limit must be between 1 and 20")
    with db() as c:
        rows = all_rows(
            c,
            """SELECT id FROM articles WHERE id>%s
            AND (source_domain='medium.com' OR source_domain LIKE '%%.medium.com'
                 OR url ~ '-[a-f0-9]{12}([/?]|$)') ORDER BY id LIMIT %s""",
            (after_id, limit),
        )
    results = []
    for row in rows:
        try:
            results.append(library.rescrape(row["id"], preview_only=True))
        except Exception as exc:
            results.append({"article_id": row["id"], "error": type(exc).__name__})
    return {"items": results, "last_id": rows[-1]["id"] if len(rows) == limit else None}
