"""Session and scoped tool credentials. Only token digests are persisted."""

import hashlib
import os
import re
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from typing import Literal
from urllib.parse import urlsplit

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .db import PRODUCTION, PUBLIC, ROOT, engine, one, query

router = APIRouter(prefix="/api/v1/auth")
hasher = PasswordHasher()
dummy = hasher.hash(secrets.token_urlsafe())
SECURE = PUBLIC.startswith("https://")
COOKIE = "__Host-twiggy" if SECURE else "twiggy_session"


def mail_enabled():
    return bool(os.getenv("RESEND_API_KEY") or os.getenv("SMTP_HOST"))


if PRODUCTION and (not SECURE or not mail_enabled() or not os.getenv("MAIL_FROM")):
    raise RuntimeError(
        "Production needs HTTPS, MAIL_FROM and RESEND_API_KEY or SMTP_HOST."
    )
if not PRODUCTION and urlsplit(PUBLIC).hostname not in ("localhost", "127.0.0.1"):
    raise RuntimeError("Local mode is loopback-only.")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def limit(key, maximum, seconds=900):
    with engine.begin() as db:
        n = query(
            db,
            """insert into attempts as a values(:key,1,now()+:seconds * interval '1 second')
            on conflict(key) do update set hits=case when a.until_at<=now() then 1 else a.hits+1 end,
            until_at=case when a.until_at<=now() then excluded.until_at else a.until_at end returning hits""",
            key=digest(key),
            seconds=seconds,
        ).scalar()
    if n > maximum:
        raise HTTPException(429, "Too many attempts. Try again later.")


def issue(db, uid, kind, seconds, scope="", raw=None):
    token = raw or secrets.token_urlsafe(32)
    query(
        db,
        """insert into credentials(digest,owner,kind,expires,scope)
         values(:digest,:uid,:kind,now()+:seconds * interval '1 second',:scope)""",
        digest=digest(token),
        uid=uid,
        kind=kind,
        seconds=seconds,
        scope=scope,
    )
    return token


def identity(db, raw, kind="session", permission=None):
    if not raw:
        raise HTTPException(401, "Please sign in.")
    account = one(
        db,
        """select u.id,u.name,u.email,c.scope from users u join credentials c on c.owner=u.id
      where c.digest=:d and c.kind=:kind and c.expires>now() and u.verified
      and (c.kind!='session' or c.touched>now()-interval '30 minutes')""",
        d=digest(raw),
        kind=kind,
    )
    if not account:
        raise HTTPException(401, "This session expired. Sign in again.")
    if permission and permission not in account["scope"].split():
        raise HTTPException(403, "This credential lacks the required permission.")
    if kind == "session":
        query(
            db,
            "update credentials set touched=now() where digest=:d and touched<now()-interval '60 seconds'",
            d=digest(raw),
        )
    return account


def browser(db, request):
    return identity(db, request.cookies.get(COOKIE))


def deliver(email, kind, code):
    purpose = "verify your account" if kind == "verify" else "reset your password"
    content = f"Use {code} to {purpose} in Twiggy Genie. This code expires in 15 minutes. If you did not request it, ignore this message."
    if not mail_enabled():
        if PRODUCTION:
            raise HTTPException(503, "Email unavailable.")
        mailbox = ROOT / ".local" / "mailbox.txt"
        mailbox.parent.mkdir(exist_ok=True)
        mailbox.write_text(f"To {email}\n{content}\n", encoding="utf8")
        mailbox.chmod(0o600)
        return
    if not os.getenv("MAIL_FROM"):
        raise HTTPException(503, "Missing email sender.")
    if key := os.getenv("RESEND_API_KEY"):
        try:
            response = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "from": os.environ["MAIL_FROM"],
                    "to": [email],
                    "subject": "Twiggy Genie account code",
                    "text": content,
                },
                timeout=8,
            )
            response.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(503, "Email unavailable. Please try later.") from None
        return
    msg = EmailMessage()
    msg["From"] = os.environ["MAIL_FROM"]
    msg["To"] = email
    msg["Subject"] = "Twiggy Genie account code"
    msg.set_content(content)
    try:
        with smtplib.SMTP(
            os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=8
        ) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if os.getenv("SMTP_USER"):
                smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException):
        raise HTTPException(503, "Email unavailable. Please try later.")


class Input(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(default="", max_length=128)
    name: str = Field(default="", max_length=60)
    code: str = Field(default="", max_length=16)


@router.post("/account/{action}")
def account(
    action: Literal["register", "verify", "login", "forgot", "reset", "resend"],
    data: Input,
    request: Request,
    response: Response,
):
    email = data.email.strip().lower()
    if email.endswith("@guest.twiggy.invalid"):
        raise HTTPException(422, "Reserved for temporary demo sessions.")
    if not re.fullmatch(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", email):
        raise HTTPException(422, "Enter a valid email.")
    limit("auth-ip:" + request.client.host, 90)
    limit(action + ":" + email, 6 if action != "login" else 12)
    if action in ("register", "reset") and len(data.password) < 15:
        raise HTTPException(422, "Use a passphrase of 15–128 characters.")
    with engine.begin() as db:
        if action == "register":
            if not data.name.strip():
                raise HTTPException(422, "Enter your name.")
            query(
                db,
                """insert into users(name,email,password_hash) values(:name,:email,:ph)
              on conflict(email) do nothing""",
                name=data.name.strip(),
                email=email,
                ph=hasher.hash(data.password),
            )
        u = one(db, "select * from users where email=:email for update", email=email)
        if action in ("register", "resend", "forgot"):
            kind = "reset" if action == "forgot" else "verify"
            if u and u["verified"] == (kind == "reset"):
                code = secrets.token_hex(5)
                query(
                    db,
                    "delete from credentials where owner=:uid and kind=:kind",
                    uid=u["id"],
                    kind=kind,
                )
                issue(db, u["id"], kind, 900, raw=email + ":" + code)
                deliver(email, kind, code)
            return {"sent": True, "local": not mail_enabled()}
        if action in ("verify", "reset"):
            if (
                not u
                or not query(
                    db,
                    """delete from credentials where owner=:uid and kind=:kind
                and digest=:d and expires>now() returning owner""",
                    uid=u["id"],
                    kind=action,
                    d=digest(email + ":" + data.code.strip().lower()),
                ).scalar()
            ):
                raise HTTPException(400, "Invalid or expired code.")
            if action == "reset":
                query(
                    db,
                    "update users set password_hash=:ph where id=:id",
                    ph=hasher.hash(data.password),
                    id=u["id"],
                )
                query(db, "delete from credentials where owner=:uid", uid=u["id"])
                query(
                    db,
                    "update confirmations set status='revoked' where owner=:uid and status='pending'",
                    uid=u["id"],
                )
                return {"reset": True}
            # Verification must bind the password chosen by the mailbox owner.
            if len(data.password) < 15:
                raise HTTPException(
                    422, "Confirm a passphrase of at least 15 characters."
                )
            query(
                db,
                "update users set verified=true,password_hash=:ph where id=:uid",
                uid=u["id"],
                ph=hasher.hash(data.password),
            )
            for table in ("profiles", "carts", "conversations"):
                query(db, f"insert into {table}(owner) values(:uid)", uid=u["id"])
        else:
            try:
                hasher.verify(u["password_hash"] if u else dummy, data.password)
            except VerifyMismatchError:
                raise HTTPException(
                    401, "Invalid sign-in details or unverified account."
                )
            if not u or not u["verified"]:
                raise HTTPException(
                    401, "Invalid sign-in details or unverified account."
                )
        query(
            db,
            "delete from credentials where digest=:d and kind='session'",
            d=digest(request.cookies.get(COOKIE, "")),
        )
        response.set_cookie(
            COOKIE,
            issue(db, u["id"], "session", 43200),
            max_age=43200,
            secure=SECURE,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return {"authenticated": True}


@router.post("/logout")
def logout(request: Request, response: Response):
    with engine.begin() as db:
        query(
            db,
            "delete from credentials where digest=:d and kind='session'",
            d=digest(request.cookies.get(COOKIE, "")),
        )
    response.delete_cookie(
        COOKIE, path="/", secure=SECURE, httponly=True, samesite="strict"
    )
    return {"ok": True}


@router.post("/mcp-token")
def tool_token(request: Request, scope: Literal["read", "cart", "order"] = "read"):
    with engine.begin() as db:
        uid = browser(db, request)["id"]
        permissions = {"read": "read", "cart": "read cart", "order": "read cart order"}[
            scope
        ]
        return {
            "token": issue(db, uid, "mcp", 3600, permissions),
            "scope": permissions,
            "expires_in": 3600,
        }


@router.delete("/mcp-token")
def revoke(request: Request):
    with engine.begin() as db:
        uid = browser(db, request)["id"]
        query(db, "delete from credentials where owner=:uid and kind='mcp'", uid=uid)
    return {"ok": True}
