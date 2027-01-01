#!/usr/bin/env python3
"""Test-only JSONL peer. No network access, credentials or model responses."""

import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

assert "SHARED_SECRET" not in os.environ and "DATABASE_URL" not in os.environ
assert "OPENAI_API_KEY" not in os.environ and os.environ["CODEX_HOME"] == os.environ["HOME"]
signed_in = False
login = None
threads = set()
requests = {}


def send(**message):
    print(json.dumps(message), flush=True)


def event(method, **params):
    send(method=method, params=params)


def plan(message):
    if message.startswith("Search"):
        return [("search_articles", {"query": "DNS", "limit": 1})]
    if message.startswith("Add "):
        return [("add_article", {"url": message.split()[1]})]
    if message.startswith("Remove only"):
        return [("remove_articles", {"article_ids": [55]})]
    if message.startswith("What comment"):
        return [("get_user_signals", {})]
    if message.startswith("Recommend"):
        return [("search_articles", {"query": "programming", "limit": 1})]
    if message.startswith("Create"):
        return [("create_tag", {"name": "Night Bench"})]
    if message.startswith(("Apply", "Remove the")):
        return [
            (
                "tag_article" if message.startswith("Apply") else "untag_article",
                {"tag": "Night Bench", "article_id": 18},
            )
        ]
    if message.startswith("Count"):
        return [
            ("get_status", {}),
            ("search_articles", {"query": "DNS", "limit": 1}),
            ("display_articles_in_chat", {"article_ids": [18]}),
        ]
    if message.startswith("Test "):
        return [("get_status", {})]
    return []


def advance(ref, steps, fail=False):
    if steps:
        name, args = steps.pop(0)
        cid = str(uuid4())
        requests[cid] = (ref, steps, fail)
        send(
            id=cid,
            method="item/tool/call",
            params={**ref, "callId": cid, "tool": name, "arguments": args, "namespace": None},
        )
        return
    if not fail:
        for delta in ["First ", "words ✨"]:
            event("item/agentMessage/delta", **ref, itemId="i", delta=delta)
            time.sleep(0.06)
        event(
            "item/completed",
            **ref,
            item={
                "id": "i",
                "type": "agentMessage",
                "phase": "final_answer",
                "text": "First words ✨",
            },
        )
    event(
        "turn/completed",
        threadId=ref["threadId"],
        turn={"id": ref["turnId"], "status": "failed" if fail else "completed"},
    )


for line in sys.stdin:
    msg = json.loads(line)
    p = msg.get("params", {})
    method = msg.get("method")
    if method == "initialized":
        continue
    rid = msg["id"]
    if method is None:
        ref, steps, fail = requests.pop(rid)
        result = msg["result"]
        assert result["contentItems"][0]["type"] == "inputText"
        if not result["success"]:
            advance(ref, [], True)
        else:
            advance(ref, steps, fail)
        continue
    res = {}
    if method == "initialize":
        assert p["capabilities"]["experimentalApi"]
        res = {"userAgent": "stub"}
    elif method == "account/read":
        res = {"account": {"type": "chatgpt"} if signed_in else None}
    elif method == "account/login/start":
        assert p == {"type": "chatgptDeviceCode"}
        login = str(uuid4())
        res = {
            "type": "chatgptDeviceCode",
            "loginId": login,
            "verificationUrl": "https://auth.openai.com/codex/device",
            "userCode": "TEST-ONLY",
        }
        if Path(__file__).with_name("fail-login").exists():
            completion = {
                "method": "account/login/completed",
                "params": {
                    "loginId": login,
                    "success": False,
                    "error": "device auth failed with status 429 private-body",
                },
            }
            print(
                json.dumps({"id": rid, "result": res}), json.dumps(completion), sep="\n", flush=True
            )
            continue
        send(id=rid, result=res)
        time.sleep(0.04)
        signed_in = True
        event("account/login/completed", loginId=login, success=True, error=None)
        continue
    elif method == "account/logout":
        signed_in = False
    elif method == "thread/start":
        assert p["isolatedDynamicTools"] and p["environments"] == [] and p["ephemeral"]
        assert "without calling tools" in p["developerInstructions"]
        assert "[[cards:" in p["developerInstructions"]
        names = {t["name"] for t in p["dynamicTools"]}
        assert "delete_articles" not in names
        assert {"get_status", "display_articles_in_chat", "tag_article", "get_article"} <= names
        tid = str(uuid4())
        threads.add(tid)
        res = {"thread": {"id": tid, "ephemeral": True}, "isolatedDynamicTools": True}
    elif method == "turn/start":
        assert p["threadId"] in threads
        body = json.loads(p["input"][0]["text"])
        assert p["effort"] == "low"
        assert set(body) == {"library", "history", "message"}
        assert all("message_id" not in entry for entry in body["history"])
        turn = str(uuid4())
        send(id=rid, result={"turn": {"id": turn}})
        if body["message"] == "Suggest one article to read next":
            snapshot = body["library"]
            assert snapshot["total"] == 1
            article = dict(zip(snapshot["columns"], snapshot["articles"][0], strict=True))
            assert article["tags"] == ["science"]
            ref = {"threadId": p["threadId"], "turnId": turn}
            deltas = ["Try ", article["title"], "\n[", "[ca", "rds:", str(article["id"]), "]", "]"]
            for delta in deltas:
                event("item/agentMessage/delta", **ref, itemId="i", delta=delta)
                time.sleep(0.025)
            item = {"type": "agentMessage", "phase": "final_answer", "text": "".join(deltas)}
            event("item/completed", **ref, item=item)
            event(
                "turn/completed", threadId=p["threadId"], turn={"id": turn, "status": "completed"}
            )
            continue
        if body["message"] == "Test stall" and not Path("stalled").exists():
            Path("stalled").touch()
            event(
                "item/agentMessage/delta",
                threadId=p["threadId"],
                turnId=turn,
                itemId="i",
                delta="Incomplete result",
            )
            continue
        advance(
            {"threadId": p["threadId"], "turnId": turn},
            plan(body["message"]),
            body["message"] == "Test crash",
        )
        continue
    elif method == "thread/unsubscribe":
        threads.remove(p["threadId"])
    elif method not in ("turn/interrupt", "account/login/cancel"):
        raise AssertionError(method)
    send(id=rid, result=res)
