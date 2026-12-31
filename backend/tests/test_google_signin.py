import secrets
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app import google_signin, library
from app.auth import digest
from app.db import db

AUD = "ios.reader.example"
OWNER = "owner@example.org"
PATH = "/api/auth/google"


@pytest.fixture
def issue(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setenv("GOOGLE_IOS_CLIENT_ID", AUD)
    monkeypatch.setenv("OWNER_EMAIL", OWNER)
    monkeypatch.setattr(google_signin, "_warned_missing_owner", False)
    monkeypatch.setattr(
        google_signin.KEYS,
        "get_signing_key_from_jwt",
        lambda _: SimpleNamespace(key=key.public_key()),
    )

    def sign(**override):
        claims = dict(
            iss="accounts.google.com",
            aud=AUD,
            sub="eval",
            iat=int(time.time()),
            exp=int(time.time()) + 300,
            email="eval@example.org",
            email_verified=True,
        )
        return {"id_token": jwt.encode(claims | override, key, algorithm="RS256")}

    return sign


def test_invalid_credentials(client, issue, monkeypatch):
    for bad in (
        {"iss": "https://example.org"},
        {"aud": "other"},
        {"aud": [AUD, "other"]},
        {"exp": int(time.time()) - 1},
        {"email_verified": False},
        {"sub": ""},
        {"azp": "other"},
    ):
        result = client.post(PATH, json=issue(**bad))
        assert result.status_code == 401 and set(result.json()) == {"detail"}
    broken = issue()
    broken["id_token"] = broken["id_token"].split(".")[0] + ".ignored.invalid"
    assert client.post(PATH, json=broken).status_code == 401
    invalid = client.post(PATH, json={"id_token": {"value": "never_echo"}})
    assert invalid.status_code == 422 and "never_echo" not in invalid.text
    monkeypatch.delenv("GOOGLE_IOS_CLIENT_ID")
    assert client.post(PATH, json=issue()).status_code == 404
    assert client.get(PATH).json() == {"enabled": False}


def test_google_sessions_and_isolation(client, issue):
    # Disposable mtis_test only. The synthetic admin has no relationship to production.
    with db() as c:
        assert c.info.dbname == "mtis_test"
        c.execute(
            "INSERT INTO users(is_eval,device_token_hash) VALUES(true,%s)",
            (digest(secrets.token_urlsafe(32)),),
        )
        c.execute("INSERT INTO google_accounts(subject,user_id) VALUES('eval',2)")
    aid = library.add_article(
        "https://example.org/sample", uid=2, title="Sample", content_text="Clear writing " * 100
    )["article_id"]

    def signin():
        auth = client.post(PATH, json=issue(iss="https://accounts.google.com")).raise_for_status()
        assert auth.json()["user_id"] == 2 and auth.headers["cache-control"] == "no-store"
        client.headers["Authorization"] = "Bearer " + auth.json()["device_token"]

    assert client.get(f"/api/articles/{aid}").status_code == 404
    signin()
    assert client.get("/api/me").json()["id"] == 2
    assert client.get(f"/api/articles/{aid}").json()["title"] == "Sample"
    client.put(
        f"/api/articles/{aid}/reaction", json={"value": 1, "comment": "Remember"}
    ).raise_for_status()
    assert client.post(PATH + "/logout").status_code == 200
    assert client.get("/api/me").status_code == 401
    signin()
    assert client.get("/api/me").json()["likes_count"] == 1
    del client.headers["Authorization"]
    signin()
    assert client.get("/api/collection").json()["article_count"] == 1
    assert client.get("/api/admin/stats").status_code == 403


def test_first_verified_identity_links_existing_owner(client, issue):
    # A synthetic empty fixture verifies the one-time binding without a real login.
    with db() as c:
        assert c.info.dbname == "mtis_test"
        before = c.execute("SELECT * FROM users").fetchone()
    data = issue(email=OWNER, sub="fixture-owner")
    assert client.post(PATH, json=data).json()["user_id"] == before["id"]
    assert client.post(PATH, json=data).json()["user_id"] == before["id"]
    other = issue(email=OWNER, sub="different")
    assert client.post(PATH, json=other).status_code == 409
    with db() as c:
        assert c.execute("SELECT * FROM users").fetchone() == before
        assert c.execute("SELECT count(*) n FROM google_accounts").fetchone()["n"] == 1


def test_registration_is_not_a_google_session(client):
    assert client.post(PATH + "/logout").status_code == 409
    assert client.get("/api/me").status_code == 200


@pytest.mark.parametrize("email", ["guest@example.org", OWNER])
def test_google_does_not_block_first_registration(client, issue, email):
    with db() as c:
        assert c.info.dbname == "mtis_test"
        c.execute("TRUNCATE users RESTART IDENTITY CASCADE")
    assert client.post(PATH, json=issue(email=email)).status_code == 409
    assert client.post("/api/auth/register", json={}).json()["user_id"] == 1
    response = client.post(PATH, json=issue(email=email)).raise_for_status()
    expected = 1 if email == OWNER else 2
    assert response.json()["user_id"] == expected


def test_unset_owner_email_skips_owner_privileges(client, issue, monkeypatch, caplog):
    monkeypatch.delenv("OWNER_EMAIL", raising=False)
    monkeypatch.setattr(google_signin, "_warned_missing_owner", False)
    with db() as c:
        assert c.info.dbname == "mtis_test"
        before = c.execute("SELECT id FROM users WHERE id=1").fetchone()
    with caplog.at_level("WARNING", logger="app.google_signin"):
        response = client.post(PATH, json=issue(email=OWNER, sub="no-owner-link")).raise_for_status()
    assert response.json()["user_id"] != before["id"]
    assert any("OWNER_EMAIL is unset" in record.message for record in caplog.records)
    # Second sign-in with the same subject reuses the non-owner account.
    again = client.post(PATH, json=issue(email=OWNER, sub="no-owner-link")).raise_for_status()
    assert again.json()["user_id"] == response.json()["user_id"]
