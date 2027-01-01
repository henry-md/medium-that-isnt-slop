import asyncio
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Barrier

from app import chat, library, previews
from app.db import db
from scripts.mcp_smoke import connect


def send(text):
    _, payload = chat.accept_message(1, chat.Message(text=text))
    return payload


def callback(client, turn, path, **fields):
    return client.post(
        f"/api/chat/{path}",
        headers={"Authorization": "Bearer " + turn["mcp_token"]},
        json={"chat_id": turn["chat_id"], "message_id": turn["message_id"], **fields},
    )


def test_parallel_counts_exclude_in_flight_add_from_history(client, monkeypatch):
    article_id = library.add_article(
        "https://example.org/dns", title="DNS", content_text="DNS records " * 90
    )["article_id"]
    earlier = send("What should I read?")
    callback(
        client, earlier, "reply", reply="Try DNS.", displayed_article_ids=[article_id]
    ).raise_for_status()
    pending = send("Add the first one you showed me.")
    callback(client, pending, "status", stage="working", text="Finding it").raise_for_status()

    webhooks = Queue()

    async def capture(payload):
        webhooks.put(payload)

    monkeypatch.setattr(chat, "deliver", capture)
    question = "Use get_status to count active articles. Do not change the library."

    def post_question():
        response = client.post("/api/chat/messages", json={"text": question})
        assert response.status_code == 202
        return response.json()["message_id"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        requests = [pool.submit(post_question) for _ in range(3)]
        posted_ids = {request.result() for request in requests}

    payloads = [webhooks.get(timeout=5) for _ in range(3)]
    assert len(posted_ids) == 3
    assert {turn["message_id"] for turn in payloads} == posted_ids
    for turn in payloads:
        assert turn["message"] == question
        assert [entry["text"] for entry in turn["history"]] == [earlier["message"], "Try DNS."]
        assert turn["history"] == [
            {
                "message_id": earlier["message_id"],
                "role": "user",
                "text": earlier["message"],
                "article_ids": [],
            },
            {
                "message_id": earlier["message_id"],
                "role": "assistant",
                "text": "Try DNS.",
                "article_ids": [article_id],
            },
        ]
        assert turn["instructions"] == "Answer only 'message'. Use 'history' only as context."

    callback(client, pending, "reply", reply="Added DNS.").raise_for_status()
    history = send("What's in the library now?")["history"]
    assert [entry["text"] for entry in history] == [
        earlier["message"],
        "Try DNS.",
        pending["message"],
        "Added DNS.",
    ]


def test_history_limits_complete_pairs_after_filtering_by_time(client):
    for i in range(6):
        callback(client, send(f"Question {i}"), "reply", reply=f"Answer {i}").raise_for_status()
    later = send("Later turn")
    callback(client, later, "reply", reply="Later reply").raise_for_status()
    with db() as c:
        c.execute(
            """UPDATE chat_messages SET created_at=now()+interval '1 hour',
               replied_at=now()+interval '2 hours' WHERE id=%s""",
            (later["message_id"],),
        )
    for _ in range(10):
        send("Still pending")

    history = send("Current question")["history"]
    assert [entry["text"] for entry in history] == [
        text for i in range(1, 6) for text in (f"Question {i}", f"Answer {i}")
    ]


def test_same_thread_tokens_isolate_cards_status_and_reply(client, base, monkeypatch):
    left, right = send("Show A"), send("Show B")
    assert left["chat_id"] == right["chat_id"]
    for turn, other in ((left, right), (right, left)):
        switched = {"message_id": other["message_id"]}
        assert callback(client, turn, "status", stage="working", **switched).status_code == 401
        assert callback(client, turn, "reply", reply="Wrong turn", **switched).status_code == 401

    # Hold each preview until both MCP requests are in flight. No publisher traffic.
    overlap = Barrier(2)
    monkeypatch.setattr(previews, "enrich", lambda cards: overlap.wait(timeout=5))

    async def display(turn, url):
        async with connect(base, turn["mcp_token"]) as (call, _):
            await call("display_articles_in_chat", urls=[url])

    async def run():
        await asyncio.gather(
            display(left, "https://example.org/a"), display(right, "https://example.org/b")
        )

    asyncio.run(run())
    for turn, label in ((right, "b"), (left, "a")):
        callback(
            client, turn, "status", stage="working", text=f"Finding {label}"
        ).raise_for_status()
        callback(client, turn, "reply", reply=f"Found {label}").raise_for_status()

    rows = client.get("/api/chat/messages").json()["messages"]
    assert len(rows) == 2
    for row, turn, label in zip(rows, (left, right), ("a", "b"), strict=True):
        assert row["message_id"] == turn["message_id"]
        assert [event["text"] for event in row["working_events"]] == [f"Finding {label}"]
        assert [card["url"] for card in row["cards"]] == [f"https://example.org/{label}"]
        assert row["reply"] == f"Found {label}"


def test_webhook_limits_encoded_history_to_recent_complete_pairs(client):
    import json

    for i in range(5):
        callback(client, send(f"Question {i}"), "reply", reply="📚" * 160).raise_for_status()
    payload = send('A question with "quotes" and a newline.\nKeep it intact.')
    body = chat.webhook_body(payload)
    assert len(body) <= chat.WEBHOOK_BUDGET
    wire = json.loads(body)
    assert body.index(b'"status_url"') < body.index(b'"history"')
    assert 0 < len(wire["history"]) < 10
    assert len(wire["history"]) % 2 == 0
    assert len(payload["history"]) == 10
    assert wire == {**payload, "history": payload["history"][-len(wire["history"]) :]}
    assert chat.webhook_body({**payload, "message": "📚" * 1200}) is None
