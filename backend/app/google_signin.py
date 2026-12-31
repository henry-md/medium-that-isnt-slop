"""Native iOS Google Sign-In links an identity to the existing Postgres reader."""

import logging
import os
import secrets
from typing import Annotated

import jwt
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, SecretStr

from .auth import User, digest
from .db import db, one

router = APIRouter(prefix="/api/auth")
KEYS = jwt.PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", timeout=8)
logger = logging.getLogger(__name__)
_warned_missing_owner = False


def owner_email():
    """Reserved Google email that may link to the library owner (user id 1).

    Set OWNER_EMAIL in the environment. When unset, Google sign-in never
    grants owner privileges and a warning is logged once per process.
    """
    global _warned_missing_owner
    raw = os.getenv("OWNER_EMAIL", "").strip()
    if not raw:
        if not _warned_missing_owner:
            logger.warning(
                "OWNER_EMAIL is unset; Google sign-in will not grant library owner privileges"
            )
            _warned_missing_owner = True
        return None
    return raw.casefold()


class GoogleLogin(BaseModel):
    id_token: SecretStr


def identity(token, client_id):
    try:
        key = KEYS.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=["https://accounts.google.com", "accounts.google.com"],
            options={
                "require": ["exp", "iat", "sub", "iss", "aud", "email", "email_verified"],
                "strict_aud": True,
            },
        )
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Couldn’t reach Google. Please try again.") from None
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
        raise HTTPException(401, "Google sign-in failed.") from None
    if (
        claims["email_verified"] is not True
        or not isinstance(claims["email"], str)
        or not claims["email"]
        or not isinstance(claims["sub"], str)
        or not 1 <= len(claims["sub"]) <= 255
        or claims.get("azp", client_id) != client_id
    ):
        raise HTTPException(401, "Google sign-in failed.")
    return claims["sub"], claims["email"].casefold()


def link(c, subject, email):
    c.execute("SELECT pg_advisory_xact_lock(578789)")
    account = one(c, "SELECT user_id FROM google_accounts WHERE subject=%s", (subject,))
    if account:
        return account["user_id"]
    # Registration owns the first account. A Google login must not consume
    # the reserved ID or prevent registration on a fresh instance.
    owner = one(c, "SELECT id FROM users WHERE id=1 AND is_admin AND NOT is_eval FOR UPDATE")
    if not owner:
        raise HTTPException(409, "Set up the library owner before linking Google accounts.")
    reserved = owner_email()
    if reserved and email == reserved:
        if one(c, "SELECT 1 FROM google_accounts WHERE user_id=1"):
            raise HTTPException(409, "This library is already linked or unavailable.")
        uid = owner["id"]
    else:
        # A new account starts empty. Never copy another reader's collection.
        uid = one(
            c,
            "INSERT INTO users(display_name,device_token_hash) VALUES(%s,%s) RETURNING id",
            (email.split("@")[0][:100], digest(secrets.token_urlsafe(32))),
        )["id"]
    c.execute("INSERT INTO google_accounts(subject,user_id) VALUES(%s,%s)", (subject, uid))
    return uid


@router.get("/google")
def available():
    return {"enabled": bool(os.getenv("GOOGLE_IOS_CLIENT_ID"))}


@router.post("/google")
def sign_in(body: GoogleLogin):
    audience = os.getenv("GOOGLE_IOS_CLIENT_ID")
    if not audience:
        raise HTTPException(404, "Google sign-in is disabled.")
    subject, email = identity(body.id_token.get_secret_value(), audience)
    device = secrets.token_urlsafe(32)
    with db() as c:
        uid = link(c, subject, email)
        c.execute(
            "INSERT INTO paired_devices(token_hash,user_id) VALUES(%s,%s)", (digest(device), uid)
        )
    return JSONResponse(
        {"device_token": device, "user_id": uid}, headers={"Cache-Control": "no-store"}
    )


@router.post("/google/logout")
def logout(u: User, authorization: Annotated[str, Header()]):
    with db() as c:
        session = one(
            c,
            "DELETE FROM paired_devices WHERE user_id=%s AND token_hash=%s RETURNING user_id",
            (u["id"], digest(authorization.removeprefix("Bearer "))),
        )
        if not session:
            raise HTTPException(409, "This device uses its original registration.")
    return {"signed_out": True}
