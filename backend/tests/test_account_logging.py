import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.codex_rpc import Server, login_failure


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("device auth timed out after 15 minutes", "expired"),
        ("Login was not completed", "cancelled"),
        ("device code exchange failed: sensitive", "exchange_failed"),
        ("device auth failed with status 429 Too Many Requests", "poll_http_429"),
        ("error sending request for url (sensitive)", "network"),
        ("unrecognized sensitive details", "failed"),
        (None, "failed"),
    ],
)
def test_safe_login_errors(raw, expected):
    assert login_failure(raw) == expected


def test_read_racing_completion():
    async def check():
        server = Server(1)
        server.login_id = "current"

        async def reply(method, params):
            assert method == "account/read" and params == {"refreshToken": False}
            if server.login_id:
                server.finish_login(None)
                return {"account": None}
            return {"account": {"type": "chatgpt"}}

        server.rpc = AsyncMock(side_effect=reply)
        assert await server.signed_in()
        assert server.rpc.await_count == 2

    asyncio.run(check())


def test_access_logs_use_only_templates(client, caplog):
    marker = "sensitive-marker"
    message_id = str(uuid4())
    url = f"/api/chat/messages/{message_id}/stream?private={marker}"
    assert client.get(url, headers={"Authorization": marker}).status_code == 401
    assert client.post("/api/auth/google", json={"private": marker}).status_code == 422
    assert client.get("/healthz").status_code == 200
    logs = [r.message for r in caplog.records if r.name == "app.access"]
    assert len(logs) == 2
    assert "method=GET route=/api/chat/messages/{message_id}/stream status=401" in logs[0]
    assert "method=POST route=/api/auth/google status=422" in logs[1]
    assert all(message_id not in line and marker not in line for line in logs)
