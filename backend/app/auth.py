import hashlib
import hmac
import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel, Field

from .config import secret
from .db import db, one


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def trusted(auth):
    return hmac.compare_digest((auth or "").encode(), ("Bearer " + secret()).encode())


def user(
    authorization: Annotated[str | None, Header()] = None,
    x_user_id: Annotated[int | None, Header()] = None,
):
    with db() as c:
        u = None
        if x_user_id and trusted(authorization):
            u = one(c, "SELECT id,is_admin FROM users WHERE id=%s", (x_user_id,))
        elif authorization and authorization.startswith("Bearer "):
            hashed = digest(authorization[7:])
            u = one(
                c,
                """SELECT id,is_admin FROM users WHERE device_token_hash=%s OR id=(
                SELECT user_id FROM paired_devices WHERE token_hash=%s)""",
                (hashed, hashed),
            )
        if not u:
            raise HTTPException(
                401, "Sign in with a device token", headers={"WWW-Authenticate": "Bearer"}
            )
        return u


User = Annotated[dict, Depends(user)]


def admin(u: User):
    if not u["is_admin"]:
        raise HTTPException(403, "Administrator access required")
    return u


Admin = Annotated[dict, Depends(admin)]


class Registration(BaseModel):
    pairing_code: str | None = Field(default=None, max_length=64)


def register(body: Registration):
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("SELECT pg_advisory_xact_lock(578789)")
        if not one(c, "SELECT 1 FROM users LIMIT 1"):
            uid = one(
                c,
                "INSERT INTO users(is_admin,device_token_hash,target_count) VALUES(true,%s,(SELECT value::text::int FROM settings WHERE key='target_count')) RETURNING id",
                (digest(token),),
            )["id"]
            c.execute("""INSERT INTO user_articles(user_id,article_id,added_at,added_by)
                         SELECT %s,id,created_at,added_by FROM articles""", (uid,))
        elif body.pairing_code:
            linked = one(
                c,
                "DELETE FROM pairing_codes WHERE code_hash=%s AND expires_at>now() RETURNING user_id",
                (digest(body.pairing_code.upper().replace("-", "").strip()),),
            )
            if not linked:
                raise HTTPException(401, "Pairing code is invalid or expired")
            uid = linked["user_id"]
            c.execute(
                "INSERT INTO paired_devices(token_hash,user_id) VALUES (%s,%s)",
                (digest(token), uid),
            )
        else:
            raise HTTPException(409, "Enter a pairing code from Profile on your other device")
        return {"device_token": token, "user_id": uid}


def pairing_code(u: User):
    code = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(10))
    with db() as c:
        c.execute("DELETE FROM pairing_codes WHERE expires_at<=now() OR user_id=%s", (u["id"],))
        row = one(
            c,
            """INSERT INTO pairing_codes(code_hash,user_id,expires_at) VALUES (%s,%s,now()+interval '10 minutes')
            RETURNING expires_at""",
            (digest(code), u["id"]),
        )
        return {"pairing_code": code[:5] + "-" + code[5:], **row}
