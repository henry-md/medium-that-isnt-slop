"""Master-only fixtures. All writable rows belong to the explicitly marked eval account."""

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field, SecretStr

from .auth import digest, trusted
from .chat import Message, accept_message
from .db import db, one
from .library import list_articles, require

router = APIRouter(prefix="/api/eval")


def master(auth):
    if not trusted(auth):
        raise HTTPException(401, "Master bearer required")


class Provision(BaseModel):
    device_token: SecretStr


class Seed(BaseModel):
    article_ids: list[int] = Field(max_length=100)


@router.post("/account")
def provision(body: Provision, authorization: str | None = Header(default=None)):
    master(authorization)
    token = body.device_token.get_secret_value()
    if len(token) < 40 or not token.isascii() or not token.isprintable():
        raise ValueError("Supply an opaque eval device token")
    hashed = digest(token)
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock(578789)")
        row = one(c, "SELECT id,device_token_hash FROM users WHERE is_eval AND NOT is_admin")
        if row:
            if row["device_token_hash"] != hashed:
                raise HTTPException(409, "The existing eval account uses a different token")
            return {"user_id": row["id"]}
        return one(
            c,
            """INSERT INTO users(display_name,device_token_hash,is_eval)
                          VALUES ('Eval Test User',%s,true) RETURNING id user_id""",
            (hashed,),
        )


@router.get("/catalog")
def catalog(cursor: int | None = None, authorization: str | None = Header(default=None)):
    master(authorization)
    return list_articles(cursor, 100, include_tags=True)


def eval_user(c):
    return require(one(c, "SELECT id FROM users WHERE is_eval AND NOT is_admin FOR UPDATE"))["id"]


@router.put("/seed")
def seed(body: Seed, authorization: str | None = Header(default=None)):
    master(authorization)
    with db() as c:
        uid = eval_user(c)
        for table in (
            "chat_threads",
            "reactions",
            "highlights",
            "views",
            "recommendations",
            "user_liked_tags",
            "user_articles",
        ):
            c.execute(f"DELETE FROM {table} WHERE user_id=%s", (uid,))
        c.execute(
            """INSERT INTO user_articles(user_id,article_id,added_by)
                     SELECT %s,id,'seed' FROM articles WHERE id=ANY(%s)""",
            (uid, body.article_ids),
        )
        c.execute(
            """UPDATE users SET target_count=0,preferences_text='',preferences_embedding=NULL
                     WHERE id=%s""",
            (uid,),
        )
    return {"user_id": uid}


@router.post("/harness")
def harness(body: Message, authorization: str | None = Header(default=None)):
    master(authorization)
    with db() as c:
        uid = eval_user(c)
    row, payload = accept_message(uid, body)
    return {**row, "mcp_token": payload["mcp_token"] if payload else None}
