"""Send messages as the fake eval user and record server stages and client-visible latency."""

import argparse
import asyncio
import json
import logging
import statistics
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import httpx

from .eval_user import PROD, TOKEN_PATH, credential

METRICS = {
    "sent→received": ("created_at", "received_at"),
    "sent→awake": ("created_at", "awake_at"),
    "sent→first_mcp": ("created_at", "first_mcp_at"),
    "awake→reply": ("awake_at", "replied_at"),
    "sent→reply": ("created_at", "replied_at"),
}


def timings(row):
    return {
        name: round(
            (datetime.fromisoformat(row[b]) - datetime.fromisoformat(row[a])).total_seconds(), 3
        )
        if row.get(a) and row.get(b)
        else None
        for name, (a, b) in METRICS.items()
    } | {"sent→reply_visible": row.get("client_visible_s")}


async def read_turn(api, message_id):
    return (
        (await api.get("/api/chat/messages", params={"message_id": message_id}))
        .raise_for_status()
        .json()["messages"][0]
    )


async def observe(api, submitted, started, seconds, interval=0.85):
    last = None
    end = started + seconds
    previous = None
    while True:
        last = await read_turn(api, submitted["message_id"])
        event = (last["stage"], len(last["working_events"]), len(last["delivery_attempts"]))
        if event != previous:
            print(
                "Stage",
                submitted["message_id"],
                *event,
                last["working_events"][-1]["text"] if last["working_events"] else "",
                flush=True,
            )
            previous = event
        if last["replied_at"]:
            last["client_visible_s"] = round(time.monotonic() - started, 3)
            await api.post(
                "/api/chat/visible", json={k: last[k] for k in ("message_id", "chat_id")}
            )
            return last
        if time.monotonic() >= end or (last["stage"] == "error" and last["delivery_error"]):
            return last
        await asyncio.sleep(interval)


async def send(api, text, seconds):
    started = time.monotonic()
    submitted = (
        (
            await api.post(
                "/api/chat/messages",
                json={
                    "text": text,
                    "request_id": str(uuid4()),
                },
            )
        )
        .raise_for_status()
        .json()
    )
    return await observe(api, submitted, started, seconds)


def report(rows):
    individual = [timings(row) for row in rows]
    for row, values in zip(rows, individual):
        print(row["message_id"], json.dumps(values, ensure_ascii=False), flush=True)
    if not rows:
        return
    for name in individual[0]:
        values = [r[name] for r in individual if r[name] is not None]
        print(
            name,
            "n",
            len(values),
            "median",
            round(statistics.median(values), 3) if values else "n/a",
            "max",
            max(values) if values else "n/a",
        )


async def main(args):
    token = credential(args.token_file)
    async with httpx.AsyncClient(
        base_url=args.base,
        headers={"Authorization": "Bearer " + token},
        timeout=30,
        trust_env=False,
    ) as api:
        profile = (await api.get("/api/me")).raise_for_status().json()
        if profile["display_name"] != "Eval Test User" or profile["is_admin"]:
            raise RuntimeError("The script requires the fake eval user")
        if args.message_id:
            row = await read_turn(api, args.message_id)
            print(json.dumps(row, ensure_ascii=False, indent=2))
            report([row])
            return
        text = (
            args.text
            or "Use get_status, then tell me the active article count. Do not change my library."
        )
        if args.parallel:
            rows = await asyncio.gather(*(send(api, text, args.wait) for _ in range(args.count)))
        else:
            rows = [await send(api, text, args.wait) for _ in range(args.count)]
    report(rows)
    if args.output:
        args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    logging.disable(logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=PROD)
    parser.add_argument("--token-file", type=Path, default=TOKEN_PATH)
    parser.add_argument("--text")
    parser.add_argument("--message-id")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--parallel", action="store_true", help="Use only for read-only prompts")
    parser.add_argument("--wait", type=float, default=620)
    parser.add_argument("--output", type=Path)
    asyncio.run(main(parser.parse_args()))
