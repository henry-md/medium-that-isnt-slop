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
    text = body.preferences_text
    vec = embed(text) if text and text.strip() else None
    if body.display_name is not None and not body.display_name.strip():
        raise ValueError("Enter a display name")
    with db() as c:
        c.execute(
            """UPDATE users SET display_name=coalesce(%s,display_name),
            preferences_text=coalesce(%s,preferences_text),
            preferences_embedding=CASE WHEN %s THEN %s ELSE preferences_embedding END,
            updated_at=now() WHERE id=%s""",
            (body.display_name, text, text is not None, vec, u["id"]),
        )
    return me(u)


@router.get("/me/liked-tags")
def liked(u: User):
    with db() as c:
        return discovery.liked_tags(c, u["id"])


@router.get("/next")
def next_article(u: User, after_article_id: int | None = None):
    rows = discovery.upcoming(u["id"], after=after_article_id, consume=True)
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


