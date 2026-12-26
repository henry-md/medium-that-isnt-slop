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

from .config import BASE, secret
from .db import db, one


def signature(timestamp, body, key):
    message = timestamp.encode("ascii") + b"." + body
    return "sha256=" + hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


def signed_headers(payload, body, key):
    timestamp = str(int(time.time()))
    return {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + key,
        "X-MTIS-Timestamp": timestamp,
        "X-MTIS-Signature": signature(timestamp, body, key),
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


def deliver(url, payload):
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    for attempt in range(4):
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


def set_target(target, background):
    with db() as c:
        previous = one(c, "SELECT value FROM settings WHERE key='target_count' FOR UPDATE")["value"]
        current = one(c, "SELECT count(*) n FROM articles")["n"]
        c.execute(
            "UPDATE settings SET value=to_jsonb(%s::integer) WHERE key='target_count'", (target,)
        )
    result = {"target_count": target, "webhook": "unchanged"}
    if target > max(previous, current):
        url = os.getenv("GROKBOT_WEBHOOK_URL", "").strip()
        payload = {
            "event": "target_raised",
            "delivery_id": str(uuid4()),
            "sent_at": datetime.now(UTC).isoformat(),
            "target_count": target,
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
