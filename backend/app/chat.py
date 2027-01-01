import json
import logging
import os
import secrets
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

import anyio
import httpx
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, BeforeValidator, Field

from . import previews, webhooks
from .auth import User, digest
from .config import BASE
from .db import all_rows, db, one
from .library import CARD, require
from .scraper import canonical, identity_urls

router = APIRouter(prefix="/api/chat")
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
CODEX_STOPPED = "Chat stopped. Check your library before retrying."
CODEX_TIMEOUT = "ChatGPT took too long to respond. Check your library before retrying."
STARTED_AT = datetime.now(UTC)
CALLBACK_PATHS = {"/api/chat/status", "/api/chat/reply"}
chat_scope = ContextVar("chat_scope", default=None)
PUBLIC_COLUMNS = """m.id message_id,m.chat_id,m.text,m.reply,m.cards,m.created_at,m.received_at,
m.awake_at,m.first_mcp_at,m.replied_at,m.reply_visible_at,m.delivery_attempts,m.delivery_error,
m.superseded_at,m.token_expires_at"""


def principal(auth):
    if not auth or not auth.startswith("Bearer "):
        return None
    with db() as c:
        return one(
            c,
            """SELECT t.user_id,m.chat_id,m.id message_id FROM chat_messages m
                     JOIN chat_threads t ON t.id=m.chat_id WHERE m.token_hash=%s
                     AND m.token_expires_at>now() AND m.superseded_at IS NULL""",
            (digest(auth[7:]),),
        )


def authorized(auth, body):
    scope = principal(auth)
    if not scope or scope["message_id"] != body.message_id or scope["chat_id"] != body.chat_id:
        raise HTTPException(401, "Invalid chat credentials", headers={"WWW-Authenticate": "Bearer"})
    return scope


def record_mcp(scope):
    with db() as c:
        c.execute(
            """UPDATE chat_messages SET first_mcp_at=now()
                     WHERE id=%s AND first_mcp_at IS NULL""",
            (scope["message_id"],),
        )


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=12000)
    request_id: UUID | None = None
    retry_message_id: UUID | None = None


class Reference(BaseModel):
    chat_id: UUID
    message_id: UUID


def callback_id(value):
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        value = value.strip()
        if not (value.isascii() and value.isdecimal()):
            return UUID(value)
        if len(value) > 39:
            raise ValueError("ID is outside the UUID range")
        value = int(value)
    if type(value) is int:
        return UUID(int=value)
    raise ValueError("Use a UUID or a decimal integer")


def normalized_stage(value):
    return value.strip().casefold() if isinstance(value, str) else value


CallbackID = Annotated[UUID, BeforeValidator(callback_id)]
ArticleID = Annotated[int, Field(gt=0, le=2**63 - 1)]


class CallbackReference(BaseModel):
    chat_id: CallbackID
    message_id: CallbackID


class Progress(CallbackReference):
    stage: Annotated[Literal["awake", "working"], BeforeValidator(normalized_stage)]
    text: str | None = Field(default=None, max_length=2000)
    reply: str | None = Field(default=None, max_length=2000)
    message: str | None = Field(default=None, max_length=2000)


class Reply(CallbackReference):
    reply: str | None = Field(default=None, max_length=32000)
    text: str | None = Field(default=None, max_length=32000)
    message: str | None = Field(default=None, max_length=32000)
    displayed_article_ids: list[ArticleID] = Field(default_factory=list, max_length=30)


def callback_text(authorization, *values):
    return next(
        (
            value.strip().replace(authorization[7:], "[redacted]")
            for value in values
            if value and value.strip()
        ),
        "",
    )


def validation_detail(errors):
    """Return fixed descriptions without echoing body values or validation context."""
    fields = {
        "chat_id": "Supply chat_id as a UUID or decimal UUID integer.",
        "message_id": "Supply message_id as a UUID or decimal UUID integer.",
        "stage": "Send stage as awake or working.",
        "displayed_article_ids": "Send up to 30 positive article IDs.",
    }
    detail = []
    for error in errors:
        kind = error["type"]
        location = error["loc"]
        field = location[1] if len(location) > 1 and location[0] == "body" else None
        if kind == "json_invalid":
            reason = "Send valid JSON with Content-Type application/json."
        elif field in ("text", "reply", "message"):
            reason = f"{field} must be a string within the callback's length limit."
        else:
            reason = fields.get(field, "Send a JSON object with chat_id and message_id.")
        if reason not in detail:
            detail.append(reason)
    return " ".join(detail)


def accept_message(uid, body):
    text = body.text.strip()
    if not text:
        raise ValueError("Enter a message")
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute(
            "INSERT INTO chat_threads(id,user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (uuid4(), uid),
        )
        thread = one(c, "SELECT id FROM chat_threads WHERE user_id=%s FOR UPDATE", (uid,))["id"]
        if body.request_id:
            existing = one(
                c,
                """SELECT chat_id,id message_id FROM chat_messages
                                  WHERE chat_id=%s AND request_id=%s""",
                (thread, body.request_id),
            )
            if existing:
                return {**existing, "stage": "sent"}, None
        if body.retry_message_id:
            old = require(
                one(
                    c,
                    """SELECT text,replied_at,superseded_at FROM chat_messages
                                    WHERE id=%s AND chat_id=%s FOR UPDATE""",
                    (body.retry_message_id, thread),
                )
            )
            if old["replied_at"] or old["superseded_at"]:
                raise HTTPException(409, "This message has already been answered or retried")
            c.execute(
                "UPDATE chat_messages SET superseded_at=now() WHERE id=%s", (body.retry_message_id,)
            )
            text = old["text"]
        # Timestamp the insert after the thread lock, which concurrent sends may wait for.
        row = one(
            c,
            """INSERT INTO chat_messages(
                       id,chat_id,delivery_id,text,token_hash,created_at,token_expires_at,request_id)
                  VALUES (%s,%s,%s,%s,%s,statement_timestamp(),
                          statement_timestamp()+interval '10 minutes',%s)
                  RETURNING id message_id,chat_id,created_at,delivery_id""",
            (uuid4(), thread, uuid4(), text, digest(token), body.request_id),
        )
        history = all_rows(
            c,
            """SELECT id,text,reply,cards FROM chat_messages
                      WHERE chat_id=%s AND created_at<%s AND superseded_at IS NULL
                        AND replied_at IS NOT NULL AND reply IS NOT NULL
                      ORDER BY created_at DESC,id DESC LIMIT 5""",
            (thread, row["created_at"]),
        )
    turns = []
    for entry in reversed(history):
        message_id = str(entry["id"])
        turns.extend(
            (
                {
                    "message_id": message_id,
                    "role": "user",
                    "text": entry["text"],
                    "article_ids": [],
                },
                {
                    "message_id": message_id,
                    "role": "assistant",
                    "text": entry["reply"],
                    "article_ids": [a["id"] for a in entry["cards"] if a.get("id") is not None],
                },
            )
        )
    payload = {
        "event": "chat_message",
        "delivery_id": str(row["delivery_id"]),
        "sent_at": row["created_at"].isoformat(),
        "chat_id": str(thread),
        "message_id": str(row["message_id"]),
        "user_id": uid,
        "message": text,
        "history": turns,
        "instructions": "Answer only 'message'. Use 'history' only as context.",
        "mcp_url": BASE + "/mcp",
        "mcp_token": token,
        "reply_url": BASE + "/api/chat/reply",
        "status_url": BASE + "/api/chat/status",
        "app": "medium-that-isnt-slop",
    }
    return {"chat_id": thread, "message_id": row["message_id"], "stage": "sent"}, payload


def save_delivery(message_id, attempt, status, error, *, ok=False, final=False):
    with db() as c:
        c.execute(
            """UPDATE chat_messages SET delivery_attempts=delivery_attempts || %s,
                     received_at=CASE WHEN %s THEN coalesce(received_at,now()) ELSE received_at END,
                     delivery_error=CASE WHEN %s THEN %s ELSE delivery_error END WHERE id=%s""",
            (
                Jsonb(
                    [
                        {
                            "attempt": attempt,
                            "http_status": status,
                            "error": error,
                            "at": datetime.now(UTC).isoformat(),
                        }
                    ]
                ),
                ok,
                final,
                error,
                message_id,
            ),
        )


def save_stopped(message_id, error, partial):
    # The installed client shows error with Retry. Keep failed drafts out of completed history.
    if partial:
        error += " Partial reply: " + partial
    with db() as c:
        c.execute(
            """UPDATE chat_messages SET delivery_error=%s
               WHERE id=%s AND replied_at IS NULL AND superseded_at IS NULL""",
            (error, message_id),
        )


# The webhook can acknowledge a large body without starting the routine.
# Leave room below 4 KiB and put the callback fields before optional context.
WEBHOOK_BUDGET = 3800


def webhook_body(payload):
    """Keep the newest complete exchanges without changing the saved or Codex history."""
    envelope = payload.copy()
    history = envelope.pop("history", [])
    while True:
        envelope["history"] = history
        body = json.dumps(envelope, separators=(",", ":"), ensure_ascii=False).encode()
        if len(body) <= WEBHOOK_BUDGET:
            return body
        if not history:
            # Never send a partial instruction that could change the reader's intent.
            return None
        history = history[2:]


def log_turn(payload, path, outcome, first_text=None, end=None, phases=None):
    start = datetime.fromisoformat(payload["sent_at"])
    total = (end or datetime.now(UTC)) - start
    logger.info(
        "Chat turn reader=%s message_id=%s path=%s outcome=%s ttft_ms=%s total_ms=%d%s",
        payload["user_id"],
        payload["message_id"],
        path,
        outcome,
        round((first_text - start).total_seconds() * 1000) if first_text else "none",
        round(total.total_seconds() * 1000),
        "".join(f" {k}={v}" for k, v in (phases or {}).items()),
    )


async def deliver(payload):
    url = os.getenv("GROKBOT_CHAT_WEBHOOK_URL", "").strip()
    key = os.getenv("GROKBOT_CHAT_WEBHOOK_SECRET", "").strip()
    aid = payload["message_id"]
    logger.info("Chat start reader=%s message_id=%s path=webhook", payload["user_id"], aid)
    if not url or not key:
        await anyio.to_thread.run_sync(
            lambda: save_delivery(aid, 0, None, "Chat webhook is not configured", final=True)
        )
        log_turn(payload, "webhook", "unconfigured")
        return
    body = webhook_body(payload)
    if body is None:
        await anyio.to_thread.run_sync(
            lambda: save_delivery(
                aid,
                0,
                None,
                "Message too long for Grok. Send a shorter message or connect ChatGPT in Profile.",
                final=True,
            )
        )
        log_turn(payload, "webhook", "oversize")
        return
    logger.info("Chat webhook message_id=%s bytes=%d", aid, len(body))
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        for attempt in range(webhooks.MAX_ATTEMPTS):
            if attempt:
                await anyio.sleep(2 ** (attempt - 1))
            try:
                res = await client.post(
                    url, content=body, headers=webhooks.signed_headers(payload, body, key)
                )
                code, ok = res.status_code, res.is_success
                error = None if ok else "Webhook returned HTTP " + str(code)
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                code, ok, error = None, False, type(exc).__name__
            await anyio.to_thread.run_sync(
                lambda: save_delivery(
                    aid,
                    attempt + 1,
                    code,
                    error,
                    ok=ok,
                    final=attempt == webhooks.MAX_ATTEMPTS - 1,
                )
            )
            if ok:
                return
    log_turn(payload, "webhook", "delivery_failed")


@router.post("/messages", status_code=202)
def send_message(body: Message, u: User, background: BackgroundTasks):
    from .fast_chat import dispatch, enabled

    result, payload = accept_message(u["id"], body)
    if payload:
        if enabled():
            result["stream"] = True
            background.add_task(dispatch, payload)
        else:
            background.add_task(deliver, payload)
    return result


def stage(row, progress, now):
    if row["replied_at"]:
        return "replied", None
    if row["superseded_at"]:
        return "error", "Retried"
    if row["delivery_error"] and (
        not row["awake_at"] or row["delivery_error"].startswith((CODEX_STOPPED, CODEX_TIMEOUT))
    ):
        return "error", row["delivery_error"]
    # A worker restart loses in-memory Codex threads. Webhooks can still call back.
    if row["created_at"] < STARTED_AT and row["received_at"] and row["delivery_attempts"]:
        last = row["delivery_attempts"][-1]
        if last.get("http_status") is None and not last.get("error"):
            return "error", CODEX_STOPPED
    if now >= row["token_expires_at"]:
        return "error", "The agent did not reply in time"
    if not row["awake_at"] and (now - row["created_at"]).total_seconds() >= 60:
        return "error", "The agent has not started"
    if progress:
        return "working", None
    if row["awake_at"]:
        return "awake", None
    if row["received_at"]:
        return "received", None
    return "sent", None


@router.get("/messages")
def messages(
    u: User, background: BackgroundTasks, message_id: UUID | None = None, before: UUID | None = None
):
    from . import codex_rpc
    from .fast_chat import enabled, live

    if not message_id and not before and enabled():
        background.add_task(codex_rpc.warm, u["id"])

    with db() as c:
        rows = all_rows(
            c,
            f"""SELECT {PUBLIC_COLUMNS} FROM chat_messages m
                 JOIN chat_threads t ON t.id=m.chat_id WHERE t.user_id=%s
                 AND (%s::uuid IS NULL OR m.id=%s)
                 AND (%s::uuid IS NULL OR (m.created_at,m.id)<(
                   SELECT created_at,id FROM chat_messages WHERE id=%s AND chat_id=t.id))
                 ORDER BY m.created_at DESC,m.id DESC LIMIT 51""",
            (u["id"], message_id, message_id, before, before),
        )
        if message_id and not rows:
            raise HTTPException(404, "Message not found")
        more = len(rows) > 50
        rows = rows[:50]
        events = {}
        for item in all_rows(
            c,
            """SELECT message_id,text,created_at FROM chat_progress
                         WHERE message_id=ANY(%s) ORDER BY id""",
            ([r["message_id"] for r in rows],),
        ):
            events.setdefault(item.pop("message_id"), []).append(item)
    now = datetime.now(UTC)
    for row in rows:
        progress = events.get(row["message_id"], [])
        row["stage"], row["error"] = stage(row, progress, now)
        row["working_events"] = progress
        feed = live.get(str(row["message_id"]))
        if feed and not feed.state.get("done") and row["stage"] not in ("error", "replied"):
            row["stream"] = True
    return {
        "messages": list(reversed(rows)),
        "next_before": rows[-1]["message_id"] if more else None,
    }


def lock_message(c, scope):
    row = one(
        c,
        """SELECT * FROM chat_messages WHERE id=%s AND chat_id=%s
                    AND superseded_at IS NULL AND token_expires_at>now() FOR UPDATE""",
        (scope["message_id"], scope["chat_id"]),
    )
    if row is None:
        raise HTTPException(401, "Invalid chat credentials")
    return row


@router.post("/status")
def status(body: Progress, authorization: str | None = Header(default=None)):
    scope = authorized(authorization, body)
    with db() as c:
        row = lock_message(c, scope)
        if row["replied_at"]:
            return {"stage": "replied"}
        c.execute(
            "UPDATE chat_messages SET awake_at=coalesce(awake_at,now()) WHERE id=%s", (row["id"],)
        )
        last = one(
            c,
            """SELECT text FROM chat_progress WHERE message_id=%s ORDER BY id DESC LIMIT 1""",
            (row["id"],),
        )
        if body.stage == "working":
            progress = (
                callback_text(authorization, body.text, body.reply, body.message) or "Working…"
            )
            if not last or last["text"] != progress:
                c.execute(
                    "INSERT INTO chat_progress(message_id,text) VALUES (%s,%s)",
                    (row["id"], progress),
                )
        return {"stage": "working" if last or body.stage == "working" else "awake"}


def card_rows(c, ids, urls, *, available=None):
    # IDs must be from the caller's active collection or already on this turn.
    # An explicit public URL is enough to create a preview, even without a matching row.
    cards = []
    if ids:
        found = all_rows(
            c,
            f"""SELECT {CARD},a.excerpt FROM articles a WHERE a.id=ANY(%s)
                     AND EXISTS(SELECT 1 FROM user_articles ua WHERE ua.article_id=a.id
                       AND ua.user_id=%s AND ua.removed_at IS NULL)""",
            (ids, available),
        )
        by_id = {a["id"]: a for a in found}
        cards.extend(by_id[i] for i in ids if i in by_id)
    for url in urls:
        keys = identity_urls(url)
        row = one(
            c,
            f"""SELECT {CARD},a.excerpt FROM articles a WHERE a.url=ANY(%s)
                    OR id IN (SELECT article_id FROM article_url_aliases WHERE url=ANY(%s))
                    ORDER BY id LIMIT 1""",
            (keys, keys),
        )
        cards.append(row or previews.base_card(canonical(url)))
    return cards


def merged_cards(old, added):
    from fastapi.encoders import jsonable_encoder

    cards = {a["url"]: a for a in old}
    for card in jsonable_encoder(added):
        previous = cards.get(card["url"])
        if previous and previous.get("title") and not card.get("title"):
            card = {**previous, **({"note": card["note"]} if card.get("note") else {})}
        cards[card["url"]] = card
    return list(cards.values())[:30]


def attach_cards(scope, ids, urls, note):
    if not ids and not urls:
        raise ValueError("Send at least one article ID or URL")
    if len(ids) + len(urls) > 30 or (note and len(note) > 2000):
        raise ValueError("Send up to 30 cards and a note of at most 2,000 characters")
    with db() as c:
        row = require(
            one(c, "SELECT cards,replied_at FROM chat_messages WHERE id=%s", (scope["message_id"],))
        )
        if row["replied_at"]:
            return {"cards": row["cards"]}
        added = merged_cards([], card_rows(c, ids, urls, available=scope["user_id"]))
        old_cards = {a["url"]: a for a in row["cards"]}
    for card in added:
        cached = old_cards.get(card["url"])
        if not card.get("title") and cached and cached.get("title") not in (None, card["url"]):
            card.update(cached)
    previews.enrich(added)
    with db() as c:
        row = lock_message(c, scope)
        # A reply may arrive while publisher requests are in flight. Finish the
        # already-started attachment on the same turn without touching its reply.
        cards = merged_cards(
            row["cards"], [{**a, **({"note": note} if note else {})} for a in added]
        )
        c.execute("UPDATE chat_messages SET cards=%s WHERE id=%s", (Jsonb(cards), row["id"]))
        return {"cards": cards}


@router.post("/reply")
def reply(body: Reply, authorization: str | None = Header(default=None)):
    return save_reply(body, authorization, path="webhook")


def save_reply(body, authorization, *, path, first_text=None, phases=None):
    scope = authorized(authorization, body)
    with db() as c:
        row = lock_message(c, scope)
        if row["replied_at"]:
            return {"stage": "replied", "already_replied": True}
        text = callback_text(authorization, body.reply, body.text, body.message)
        if not text:
            detail = "Include non-blank reply, text, or message."
            logger.warning(
                "Chat callback rejected path=/api/chat/reply status=422 reason=%s", detail
            )
            raise HTTPException(422, detail)
        cards = merged_cards(
            row["cards"],
            card_rows(c, body.displayed_article_ids, [], available=scope["user_id"]),
        )
        end = one(
            c,
            """UPDATE chat_messages SET reply=%s,replied_at=now(),cards=%s
               WHERE id=%s RETURNING replied_at""",
            (text, Jsonb(cards), row["id"]),
        )["replied_at"]
    # Webhook callbacks carry the whole answer. Progress is never reply text.
    log_turn(
        {**scope, "sent_at": row["created_at"].isoformat()},
        path,
        "replied",
        first_text or end,
        end,
        phases,
    )
    return {"stage": "replied", "already_replied": False}


@router.post("/visible")
def visible(body: Reference, u: User):
    with db() as c:
        return require(
            one(
                c,
                """UPDATE chat_messages m SET reply_visible_at=coalesce(reply_visible_at,now())
                    FROM chat_threads t WHERE t.id=m.chat_id AND t.user_id=%s AND m.chat_id=%s
                    AND m.id=%s AND m.replied_at IS NOT NULL RETURNING reply_visible_at""",
                (u["id"], body.chat_id, body.message_id),
            )
        )
