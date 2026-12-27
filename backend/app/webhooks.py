import hashlib
import hmac
import json
import logging
import os
import time
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb

from .collections import active_count
from .config import BASE, secret
from .db import all_rows, db, one

# Initial try plus three retries after 1s, 2s and 4s (see deliver).
MAX_ATTEMPTS = 4


def signature(timestamp, body, key):
    """Lowercase hex HMAC-SHA256(key, "<timestamp>.<raw body bytes>")."""
    message = timestamp.encode("ascii") + b"." + body
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


def signature_header(timestamp, body, key):
    """Value of X-MTIS-Signature: t=<unix seconds>,v1=<hex digest>."""
    return f"t={timestamp},v1={signature(timestamp, body, key)}"


def parse_signature_header(value):
    parts = dict(p.split("=", 1) for p in (value or "").split(",") if "=" in p)
    return parts.get("t", ""), parts.get("v1", "")


def signed_headers(payload, body, key):
    timestamp = str(int(time.time()))
    return {
        "Content-Type": "application/json",
        "X-MTIS-Timestamp": timestamp,
        "X-MTIS-Signature": signature_header(timestamp, body, key),
        "X-MTIS-Event": payload["event"],
        "X-MTIS-Delivery": payload["delivery_id"],
    }


def record(payload, code, ok, error):
    with db() as c:
        c.execute(
            """INSERT INTO webhook_deliveries(event,payload,status_code,ok,error)
                VALUES (%s,%s,%s,%s,%s)""",
            (payload["event"], Jsonb(payload), code, ok, error),
        )


def last_delivery(c, uid):
    """Summarize the newest delivery_id: prefer success, expose retry pending state."""
    latest = one(
        c,
        """SELECT payload->>'delivery_id' delivery_id FROM webhook_deliveries
           WHERE event='target_raised' AND (payload->>'user_id'=%s OR
               (payload->>'user_id' IS NULL AND %s=(SELECT min(id) FROM users WHERE is_admin)))
           ORDER BY id DESC LIMIT 1""", (str(uid), uid),
    )
    if not latest or not latest["delivery_id"]:
        return None
    rows = all_rows(
        c,
        """SELECT id,event,status_code,ok,error,created_at,
                  payload->>'delivery_id' delivery_id
           FROM webhook_deliveries WHERE payload->>'delivery_id'=%s ORDER BY id""",
        (latest["delivery_id"],),
    )
    if not rows:
        return None
    chosen = next((row for row in rows if row["ok"]), rows[-1])
    attempts = len(rows)
    pending = (
        not chosen["ok"] and chosen["error"] != "skipped" and attempts < MAX_ATTEMPTS
    )
    return {**chosen, "attempt_count": attempts, "pending": pending}


def deliver(url, payload):
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    for attempt in range(MAX_ATTEMPTS):
        if attempt:
            time.sleep(2 ** (attempt - 1))
        try:
            response = httpx.post(
                url,
                content=body,
                headers=signed_headers(payload, body, secret()),
                timeout=10,
                trust_env=False,
            )
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            record(payload, None, False, type(e).__name__)
        else:
            record(
                payload,
                response.status_code,
                response.is_success,
                None if response.is_success else "HTTP error",
            )
            if response.is_success:
                return


def set_target(uid, target, background):
    """Persist target_count. Queue at most one signed webhook per qualifying raise.

    A raise qualifies only when the new target exceeds both the previous target and the
    live article count. Same-value and lower edits update the setting without a delivery,
    so repeated saves cannot spam Grok Bot.
    """
    with db() as c:
        previous = int(
            one(c, "SELECT target_count FROM users WHERE id=%s FOR UPDATE", (uid,))["target_count"]
        )
        current = active_count(c, uid)
        c.execute(
            "UPDATE users SET target_count=%s WHERE id=%s", (target, uid)
        )
    result = {"target_count": target, "webhook": "unchanged"}
    if target > max(previous, current):
        url = os.getenv("GROKBOT_WEBHOOK_URL", "").strip()
        payload = {
            "event": "target_raised",
            "delivery_id": str(uuid4()),
            "sent_at": datetime.now(UTC).isoformat(),
            "target_count": target,
            "user_id": uid,
            "previous_target": previous,
            "current_count": current,
            "needed": target - current,
            "mcp_url": BASE + "/mcp",
            "app": "medium-that-isnt-slop",
        }
        result["delivery_id"] = payload["delivery_id"]
        if url:
            result["webhook"] = "queued"
            background.add_task(deliver, url, payload)
        else:
            result["webhook"] = "skipped"
            logging.info("No webhook configured, skipped target_raised")
            record(payload, None, False, "skipped")
    return result
