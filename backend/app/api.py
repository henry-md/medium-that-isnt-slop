from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Query
from pydantic import BaseModel, Field

from . import discovery, library, webhooks
from .auth import Admin, User, pairing_code, register
from .db import db, one
from .embeddings import embed
from .library import require

router = APIRouter(prefix="/api")
router.post("/auth/register")(register)
router.post("/auth/pairing-code")(pairing_code)


class Profile(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    preferences_text: str | None = Field(default=None, max_length=10000)


class Reaction(BaseModel):
    value: Literal[-1, 1]


class Highlight(BaseModel):
    quote: str = Field(min_length=1, max_length=15000)
    prefix: str = ""
    suffix: str = ""
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=5000)


class View(BaseModel):
    scroll_pct: float = Field(default=0, ge=0, le=100)
    opened: bool = True


class Target(BaseModel):
    target_count: int = Field(ge=0, le=2147483647)


class NewArticle(BaseModel):
    url: str = Field(min_length=5, max_length=4096)


class NewTag(BaseModel):
    slug: str
    name: str = Field(max_length=100)
    description: str = Field(max_length=3000)


@router.get("/me")
def me(u: User):
    with db() as c:
        return one(
            c,
            """SELECT id,display_name,is_admin,preferences_text,
          (SELECT count(*) FROM reactions WHERE user_id=users.id AND value=1) likes_count,
          (SELECT count(*) FROM highlights WHERE user_id=users.id) highlights_count
          FROM users WHERE id=%s""",
            (u["id"],),
        )


@router.patch("/me")
def update(body: Profile, u: User):
    # Whitespace-only preferences are treated as empty so MCP and ranking stay in sync.
    text = None if body.preferences_text is None else body.preferences_text.strip()
    vec = embed(text) if text else None
    if body.display_name is not None and not body.display_name.strip():
        raise ValueError("Enter a display name")
    with db() as c:
        c.execute(
            """UPDATE users SET display_name=coalesce(%s,display_name),
            preferences_text=coalesce(%s,preferences_text),
            preferences_embedding=CASE WHEN %s THEN %s ELSE preferences_embedding END,
            updated_at=now() WHERE id=%s""",
            (body.display_name, text, body.preferences_text is not None, vec, u["id"]),
        )
    return me(u)


@router.get("/me/liked-tags")
def liked(u: User):
    with db() as c:
        return discovery.liked_tags(c, u["id"])


@router.get("/next")
def next_article(u: User, after_article_id: int | None = None):
    rows = discovery.upcoming(u["id"], after=after_article_id, consume=True, cards=False)
    return (
        (library.detail(rows[0]["id"], True, u["id"]) | {"reason": rows[0]["reason"]})
        if rows
        else None
    )


@router.get("/feed")
def feed(u: User, limit: int = 10):
    return discovery.upcoming(u["id"], limit)


@router.get("/articles/{article_id}")
def article(article_id: int, u: User):
    return library.detail(article_id, True, u["id"])


@router.put("/articles/{article_id}/reaction")
def react(article_id: int, body: Reaction, u: User):
    with db() as c:
        return one(
            c,
            """INSERT INTO reactions(user_id,article_id,value) VALUES (%s,%s,%s)
        ON CONFLICT(user_id,article_id) DO UPDATE SET value=excluded.value,updated_at=now() RETURNING value""",
            (u["id"], article_id, body.value),
        )


@router.delete("/articles/{article_id}/reaction")
def unreact(article_id: int, u: User):
    with db() as c:
        c.execute("DELETE FROM reactions WHERE article_id=%s AND user_id=%s", (article_id, u["id"]))
        return {"value": None}


@router.get("/articles/{article_id}/highlights")
def marks(article_id: int, u: User):
    with db() as c:
        return library.highlights(c, u["id"], article_id)


@router.post("/articles/{article_id}/highlights")
def highlight(article_id: int, body: Highlight, u: User):
    with db() as c:
        text = require(one(c, "SELECT content_text FROM articles WHERE id=%s", (article_id,)))[
            "content_text"
        ]
        start, end = body.start_offset, body.end_offset
        if end > len(text) or text[start:end] != body.quote or not body.quote.strip():
            raise ValueError("Selection does not match the article")
        return one(
            c,
            """INSERT INTO highlights(user_id,article_id,quote,prefix,suffix,start_offset,end_offset,note)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(user_id,article_id,start_offset,end_offset)
            DO UPDATE SET note=excluded.note RETURNING *""",
            (
                u["id"],
                article_id,
                body.quote,
                text[max(0, start - 48) : start],
                text[end : end + 48],
                start,
                end,
                body.note,
            ),
        )


@router.delete("/highlights/{mark_id}")
def erase(mark_id: int, u: User):
    with db() as c:
        return require(
            one(
                c,
                "DELETE FROM highlights WHERE id=%s AND user_id=%s RETURNING id",
                (mark_id, u["id"]),
            )
        )


@router.post("/articles/{article_id}/view")
def view(article_id: int, body: View, u: User):
    with db() as c:
        return one(
            c,
            """INSERT INTO views(user_id,article_id,max_scroll_pct) VALUES (%s,%s,%s)
          ON CONFLICT(user_id,article_id) DO UPDATE SET view_count=views.view_count+%s,
          last_viewed_at=now(),max_scroll_pct=greatest(views.max_scroll_pct,excluded.max_scroll_pct)
          RETURNING view_count,max_scroll_pct""",
            (u["id"], article_id, body.scroll_pct, int(body.opened)),
        )


@router.get("/recently-viewed")
def recent(u: User, limit: int = 10, offset: int = Query(0, ge=0)):
    with db() as c:
        return discovery.recent(c, u["id"], limit, offset)


@router.get("/tags")
def tags(u: User):
    return library.list_tags()


@router.get("/search")
def find(q: str, u: User, limit: int = 10):
    return library.search(q, limit)


@router.get("/admin/stats")
def stats(u: Admin):
    return discovery.status(True)


@router.put("/admin/target")
def target(body: Target, u: Admin, background: BackgroundTasks):
    return webhooks.set_target(body.target_count, background)


@router.get("/admin/articles")
def browse(u: Admin, cursor: int | None = None, limit: int = 50):
    return library.list_articles(cursor, limit)


@router.post("/admin/articles")
def add(body: NewArticle, u: Admin):
    return library.add_article(body.url, added_by="admin")


@router.post("/admin/tags")
def create(body: NewTag, u: Admin):
    return library.create_tag(**body.model_dump())
