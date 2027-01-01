import asyncio
import json
import secrets
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app import chat, chat_context, codex_rpc, fast_chat, library, tools
from app.auth import digest
from app.db import db


def setup_peer(tmp_path, monkeypatch, client):
    # Use this venv's Python without relying on a shell or the developer's Codex installation.
    exe = tmp_path / "peer"
    exe.write_text(
        "#!"
        + str(Path(sys.executable).resolve())
        + "\n"
        + Path(__file__).with_name("codex_stub.py").read_text()
    )
    exe.chmod(0o700)
    monkeypatch.setenv("CHAT_CODEX_BIN", str(exe))
    monkeypatch.setenv("CHAT_CODEX_ROOT", str(tmp_path))
    monkeypatch.setenv("CHAT_BACKEND", "codex")
    device = secrets.token_urlsafe(32)
    with db() as c:
        uid = c.execute(
            "INSERT INTO users(is_eval,device_token_hash) VALUES(true,%s) RETURNING id",
            (digest(device),),
        ).fetchone()["id"]
    assert uid == 2
    client.headers["Authorization"] = "Bearer " + device
    return uid


def wait_for(client, mid):
    for _ in range(150):
        msg = (
            client.get("/api/chat/messages", params={"message_id": mid})
            .raise_for_status()
            .json()["messages"][0]
        )
        if msg["stage"] in ("error", "replied"):
            return msg
        time.sleep(0.02)
    pytest.fail("turn didn't finish")


def test_login_stream_and_fallback(client, tmp_path, monkeypatch, caplog):
    sent = []

    async def webhook(data):
        sent.append(data["message_id"])

    monkeypatch.setattr(chat, "deliver", webhook)
    uid = setup_peer(tmp_path, monkeypatch, client)
    monkeypatch.delenv("CHAT_BACKEND")
    assert not client.get("/api/chat/account").json()["enabled"]
    assert client.post("/api/chat/account/login").status_code == 503
    off = client.post("/api/chat/messages", json={"text": "flag off"}).json()
    assert not off.get("stream")
    monkeypatch.setenv("CHAT_BACKEND", "codex")
    home = tmp_path / f"reader-{uid}"
    home.mkdir()
    (home / "auth.json").touch()
    client.get("/api/chat/messages").raise_for_status()
    for _ in range(100):
        if "Codex warm reader=2" in caplog.text:
            break
        time.sleep(0.02)
    assert "Codex warm reader=2" in caplog.text
    proc = codex_rpc._servers[uid].process
    assert not client.get("/api/chat/account").json()["signed_in"]
    out = client.post("/api/chat/messages", json={"text": "Hi!"}).json()
    # The peer sends a failure in the same write as the start response.
    failure = tmp_path / "fail-login"
    failure.touch()
    client.post("/api/chat/account/login").raise_for_status()
    state = client.get("/api/chat/account").raise_for_status().json()
    assert not state["signed_in"] and not state["pending"]
    assert state["login_error"] == "poll_http_429"
    assert "reader=2 state=poll_http_429" in caplog.text
    assert "private-body" not in caplog.text and "TEST-ONLY" not in caplog.text
    failure.unlink()
    login = client.post("/api/chat/account/login").raise_for_status()
    assert login.headers["cache-control"] == "no-store"
    assert login.json()["user_code"] == "TEST-ONLY"
    state = client.get("/api/chat/account").json()
    assert state["signed_in"] and not state["pending"] and state["login_error"] is None
    assert sent == [off["message_id"], out["message_id"]]
    for greeting in ("Hi!", "Hello", "hey"):
        mid = client.post("/api/chat/messages", json={"text": greeting}).json()["message_id"]
        assert wait_for(client, mid)["reply"] == "First words ✨"
    key = str(uuid4())
    row = client.post("/api/chat/messages", json={"text": "Test chat", "request_id": key}).json()
    assert row["stream"]
    mid = row["message_id"]
    path = f"/api/chat/messages/{mid}/stream"
    assert client.get(path, headers={"Authorization": ""}).status_code == 401
    with client.stream("GET", path) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(s[6:]) for s in response.iter_lines() if s.startswith("data: ")]
    assert "First " in [e["delta"] for e in events]
    assert events[-1]["done"]
    m = wait_for(client, mid)
    assert m["reply"] == "First words ✨" and m["first_mcp_at"] and m["awake_at"]
    assert m["working_events"] and m["received_at"]
    line = next(
        r.message for r in caplog.records if f"message_id={mid} path=codex outcome=" in r.message
    )
    assert "reader=2" in line and "outcome=replied" in line
    fields = dict(pair.split("=") for pair in line.split()[2:])
    assert 0 <= int(fields["ttft_ms"]) < int(fields["total_ms"])
    assert "First words" not in line
    assert codex_rpc._servers[uid].process is proc
    assert "spawn_ms" not in fields
    assert fields["effort"] == "low" and fields["pre_text_calls"] == "1"
    for metric in (
        "account_ms",
        "thread_start_ms",
        "turn_to_delta_ms",
        "tool1_get_status_ms",
        "sse_ms",
    ):
        assert int(fields[metric]) >= 0
    assert (
        client.post("/api/chat/messages", json={"text": "duplicate", "request_id": key}).json()[
            "message_id"
        ]
        == mid
    )
    assert client.get(path).status_code == 404
    crash = client.post("/api/chat/messages", json={"text": "Test crash"}).json()
    assert wait_for(client, crash["message_id"])["stage"] == "error"
    monkeypatch.setattr(fast_chat, "IDLE_SECONDS", 0.25)
    stalled = client.post("/api/chat/messages", json={"text": "Test stall"}).json()["message_id"]
    failed = wait_for(client, stalled)
    assert failed["error"].startswith(chat.CODEX_TIMEOUT)
    assert "Incomplete result" in failed["error"]
    assert failed["reply"] is None and failed["replied_at"] is None
    assert "Incomplete result" not in caplog.text
    retry = (
        client.post("/api/chat/messages", json={"text": "Hi", "retry_message_id": stalled})
        .raise_for_status()
        .json()
    )
    assert wait_for(client, retry["message_id"])["reply"] == "First words ✨"
    assert wait_for(client, stalled)["superseded_at"]
    assert len(sent) == 2
    assert not client.post("/api/chat/account/logout").json()["signed_in"]
    assert (tmp_path / f"reader-{uid}").is_dir()


def test_dynamic_tools_are_scoped(client, monkeypatch, tmp_path):
    uid = setup_peer(tmp_path, monkeypatch, client)
    row, payload = chat.accept_message(uid, chat.Message(text="Organize"))
    scope = chat.principal("Bearer " + payload["mcp_token"])
    aid = library.add_article(
        "https://example.org/sun", uid=uid, title="Sun", content_text="Spring sunshine " * 100
    )["article_id"]

    async def check():
        assert set(tools.CHAT_ACTIONS) == tools.SCOPED_TOOLS
        specs = {t["name"] for t in fast_chat.thread_settings()["dynamicTools"]}
        assert specs == tools.SCOPED_TOOLS

        async def call(tool_name, **args):
            return await fast_chat.call_tool(scope, {"tool": tool_name, "arguments": args})

        assert (await call("get_status"))["article_count"] == 1
        assert (await call("create_tag", name="Bench"))["created"]
        assert (await call("tag_article", article_id=aid, tag="Bench"))["added"]
        assert "bench" in (await call("get_article", article_id=aid))["tags"]
        await call("untag_article", article_id=aid, tag="Bench")
        await call("delete_my_tag", tag="Bench")
        await call("set_article_comment", article_id=aid, comment="Good", value=1)
        await call("set_article_comment", article_id=aid, comment="Clear")
        assert (await call("get_user_signals"))["likes"][0]["comment"] == "Clear"
        assert (await call("display_articles_in_chat", article_ids=[aid]))["cards"][0]["id"] == aid
        for name, args in [
            ("remove_articles", {"article_ids": [True]}),
            ("remove_articles", {"article_ids": [aid], "dry_run": True}),
            ("set_article_comment", {"article_id": aid, "comment": "Invalid", "value": True}),
            (
                "set_user_liked_tags",
                {"tags": [{"slug": "ai", "reason": "test", "weight": 1, "user_id": 77}]},
            ),
            ("delete_articles", {}),
            ("list_users_preferences", {}),
            ("get_status", {"user_id": 1}),
            ("search_articles", {"exclude_viewed_by_user_id": 1}),
        ]:
            with pytest.raises((ValueError, tools_error)):
                await call(name, **args)
            assert chat.chat_scope.get() is None
        assert (await call("get_status"))["article_count"] == 1
        assert (await call("get_user_signals"))["likes"][0]["comment"] == "Clear"
        await call("remove_articles", article_ids=[aid])
        assert (await call("get_status"))["article_count"] == 0

    from mcp.server.fastmcp.exceptions import ToolError as tools_error

    asyncio.run(check())


def test_direct_counts_use_live_membership_and_replay_sse(client, tmp_path, monkeypatch):
    other = client.headers["Authorization"]
    uid = setup_peer(tmp_path, monkeypatch, client)

    async def unexpected(*args):
        pytest.fail("A direct answer should never contact an agent")

    monkeypatch.setattr(codex_rpc, "get_server", unexpected)
    monkeypatch.setattr(chat, "deliver", unexpected)
    question = "How many articles are in my library?"
    assert fast_chat.local_answer(uid, question) == "You have 0 articles in your library."
    library.add_article(
        "https://example.org/a", uid=uid, title="A", content_text="Example text " * 100
    )
    expected = "You have 1 article in your library."
    for text in (question, "How many articles do I have?"):
        mid = client.post("/api/chat/messages", json={"text": text}).json()["message_id"]
        assert wait_for(client, mid)["reply"] == expected
        path = f"/api/chat/messages/{mid}/stream"
        assert client.get(path, headers={"Authorization": other}).status_code == 404
        events = [
            json.loads(s[6:]) for s in client.get(path).iter_lines() if s.startswith("data: ")
        ]
        assert events[0]["delta"] == expected and not events[0].get("done")
        assert events[-1]["done"]
    for text in ("Hi, find books", question + " Remove one.", "How many articles are unread?"):
        assert fast_chat.local_answer(uid, text) is None
    monkeypatch.setattr(fast_chat.collections, "active_count", lambda c, uid: 50)
    assert fast_chat.local_answer(uid, question) == "You have 50 articles in your library."


def test_worker_restart_preserves_webhook_callbacks(client, tmp_path, monkeypatch):
    uid = setup_peer(tmp_path, monkeypatch, client)
    row, _ = chat.accept_message(uid, chat.Message(text="Interrupted"))
    mid = row["message_id"]
    chat.save_delivery(mid, 1, None, None, ok=True)
    with db() as c:
        c.execute("UPDATE chat_messages SET created_at=now()-interval '1 day' WHERE id=%s", (mid,))
    assert wait_for(client, mid)["error"] == chat.CODEX_STOPPED
    chat.save_delivery(mid, 2, 200, None, ok=True)
    m = client.get("/api/chat/messages", params={"message_id": mid}).json()["messages"][0]
    assert m["error"] == "The agent has not started"


def test_library_snapshot_is_fresh_and_scoped(client, tmp_path, monkeypatch):
    uid = setup_peer(tmp_path, monkeypatch, client)
    empty = chat_context.library_summary(uid)
    assert empty["total"] == empty["unread"] == 0 and empty["articles"] == []
    with db() as c:
        other = c.execute(
            "INSERT INTO users(device_token_hash) VALUES('other') RETURNING id"
        ).fetchone()["id"]

    def add(reader, title):
        return library.add_article(
            f"https://example.org/{title}",
            uid=reader,
            title=title,
            tags=["science"],
            content_text="The solar wind " * 80,
        )["article_id"]

    sun = add(uid, "Sun")
    add(other, "Sun")
    add(other, "Private")
    moon = add(uid, "Moon")
    viewed = add(uid, "Mars")
    library.create_personal_tag(uid, "sky", "Sky")
    library.add_user_article_tag(uid, sun, "sky")
    library.create_personal_tag(other, "secret", "Secret")
    library.add_user_article_tag(other, sun, "secret")
    with db() as c:
        c.execute(
            "INSERT INTO views(user_id,article_id,max_scroll_pct) VALUES(%s,%s,90)", (uid, viewed)
        )
        c.execute("INSERT INTO reactions(user_id,article_id,value) VALUES(%s,%s,-1)", (uid, viewed))
    summary = chat_context.library_summary(uid)
    assert summary["total"] == 3 and summary["unread"] == 2 and "more" not in summary
    rows = [dict(zip(summary["columns"], row, strict=True)) for row in summary["articles"]]
    assert [r["id"] for r in rows] == [moon, sun, viewed]
    assert rows[1]["title"] == "Sun" and rows[1]["tags"] == ["science", "sky"]
    assert rows[1]["blurb"].startswith("The solar wind") and len(rows[1]["blurb"]) == 100
    assert rows[2]["viewed"] and rows[2]["reaction"] == "dislike"
    fast_chat.collections.remove(uid, [sun])
    updated = chat_context.library_summary(uid)
    assert updated["total"] == 2 and updated["unread"] == 1
    assert [r[0] for r in updated["articles"]] == [moon, viewed]


def test_summary_caps_encoded_bytes_and_prioritizes_first_rows():
    def rows(n, title):
        return [
            dict(
                article_id=i,
                title=title,
                tags=["science"],
                reading_minutes=5,
                viewed=False,
                value=None,
                author=None,
                source_domain="example.org",
                excerpt='✨"\\' * 100,
                total=n,
                unread=n,
            )
            for i in range(n, 0, -1)
        ]

    for n, title in [(50, "Earth"), (500, "宇宙✨" * 100)]:
        summary = chat_context.summarize(rows(n, title)[:100])
        assert len(chat_context.compact(summary).encode()) <= 6000
        assert summary["total"] == n
        articles = summary["articles"]
        assert articles[0][-1] and articles[0][0] == n
        if n == 50:
            assert len(articles) == 50 and "more" not in summary
        else:
            assert 0 < len(articles) < n and "list_articles" in summary["more"]


def test_card_markers_are_hidden_and_validated():
    marker = "[[cards:3, 9,3,0,-7,x,9223372036854775808,4]]"
    for i in range(len(marker) + 1):
        assert fast_chat.split_cards("Try these\n" + marker[:i], streaming=True)[0] == "Try these"
    assert fast_chat.split_cards("Try these\n" + marker) == ("Try these", [3, 9, 4])
    assert fast_chat.split_cards("Try these\n[[cards:123") == ("Try these", [])
    assert fast_chat.split_cards("Read [the post]") == ("Read [the post]", [])
    many = ",".join(map(str, range(1, 42)))
    assert fast_chat.split_cards(f"Hi [[cards:{many}]]{marker}")[1] == list(range(1, 31))


def test_recommendation_stream_saves_card_without_tools(client, tmp_path, monkeypatch, caplog):
    uid = setup_peer(tmp_path, monkeypatch, client)

    async def signed_in(server):
        return True

    monkeypatch.setattr(codex_rpc.Server, "signed_in", signed_in)
    aid = library.add_article(
        "https://example.org/sun",
        uid=uid,
        title="Sun",
        tags=["science"],
        content_text="The solar wind " * 80,
    )["article_id"]
    question = "Suggest one article to read next"
    mid = client.post("/api/chat/messages", json={"text": question}).json()["message_id"]
    with client.stream("GET", f"/api/chat/messages/{mid}/stream") as response:
        events = [json.loads(s[6:]) for s in response.iter_lines() if s.startswith("data: ")]
    assert events[-1]["done"]
    assert not any(e.get("reset") for e in events)
    saved = wait_for(client, mid)
    assert "".join(e["delta"] for e in events) == saved["reply"] == "Try Sun"
    assert [card["id"] for card in saved["cards"]] == [aid]
    assert saved["first_mcp_at"] is None and not saved["working_events"]
    assert "summary_bytes=" in caplog.text and "pre_text_calls=" not in caplog.text
    assert "Try Sun" not in caplog.text and "solar wind" not in caplog.text
    _, payload = chat.accept_message(uid, chat.Message(text="Why?"))
    context = json.loads(chat_context.turn_input(payload, None))
    assert context["history"] == [
        {"role": "user", "text": question},
        {"role": "assistant", "text": "Try Sun", "article_ids": [aid]},
    ]


def test_card_ids_checked_again_when_saving(client, tmp_path, monkeypatch):
    uid = setup_peer(tmp_path, monkeypatch, client)
    with db() as c:
        other = c.execute(
            "INSERT INTO users(device_token_hash) VALUES('other') RETURNING id"
        ).fetchone()["id"]
    ids = [
        library.add_article(
            f"https://example.org/{i}",
            uid=reader,
            title=f"Story {i}",
            content_text="Example words " * 100,
        )["article_id"]
        for i, reader in enumerate([uid, other, uid, uid])
    ]
    first, private, stale, last = ids
    ref, payload = chat.accept_message(uid, chat.Message(text="Which are about science?"))
    reply, cards = fast_chat.split_cards(f"Try these\n[[cards:{last},{private},{stale},{first}]]")
    fast_chat.collections.remove(uid, [stale])
    chat.save_reply(
        chat.Reply(
            chat_id=ref["chat_id"],
            message_id=ref["message_id"],
            reply=reply,
            displayed_article_ids=cards,
        ),
        "Bearer " + payload["mcp_token"],
        path="codex",
    )
    saved = wait_for(client, str(ref["message_id"]))
    assert [card["id"] for card in saved["cards"]] == [last, first]
