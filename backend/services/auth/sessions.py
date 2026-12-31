"""Ather-style email/Google sign-in, adapted to existing Frontier users.

Only pre-provisioned users can sign in. Session keys and OTPs are hashed at rest.
Cookie-authenticated writes require a synchronizer CSRF token.
"""
import os
import secrets
import smtplib
from datetime import timedelta
from email.message import EmailMessage

from fastapi import HTTPException, Request, Response
from sqlalchemy import select

from db.auth_models import User
from db.session_models import AuthSession, LoginCode, WorkspaceMember
from db.types import now
from services.auth import Principal, hash_token

COOKIE = "fi_session"
CSRF_COOKIE = "fi_csrf"


def cookie_path():
    return os.getenv("AUTH_COOKIE_PATH", "/")


def cookie_secure():
    return os.getenv("AUTH_COOKIE_SECURE", "1") != "0"


def issue_session(db, user_id, response: Response):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    from db.workspace_models import Workspace
    selected = db.scalar(select(Workspace.id).join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
                         .where(WorkspaceMember.user_id == user_id, Workspace.status == "active")
                         .order_by((Workspace.id != "frontier"), Workspace.created_at).limit(1))
    db.add(AuthSession(token_hash=hash_token(token), csrf_hash=hash_token(csrf), user_id=user_id,
                       workspace_id=selected, expires_at=now() + timedelta(days=7)))
    response.set_cookie(COOKIE, token, httponly=True, secure=cookie_secure(), samesite="lax", max_age=604800, path=cookie_path())
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, secure=cookie_secure(), samesite="lax", max_age=604800, path=cookie_path())


def session_principal(db, request: Request):
    token = request.cookies.get(COOKIE)
    row = db.get(AuthSession, hash_token(token)) if token else None
    if not row or row.revoked_at or row.expires_at <= now():
        return None
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        csrf = request.headers.get("X-CSRF-Token", "")
        if not secrets.compare_digest(hash_token(csrf), row.csrf_hash):
            raise HTTPException(403, "invalid CSRF token")
    user = db.get(User, row.user_id)
    if user is None:
        return None
    member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == row.workspace_id,
                                                    WorkspaceMember.user_id == user.user_id))
    return Principal(user.user_id, member.role if member else "viewer", tuple(user.audiences or []), user.read_only,
                     scopes=tuple(member.permissions or []) if member else (), workspace_id=row.workspace_id)


def send_code(email: str, code: str):
    host = os.getenv("AUTH_SMTP_HOST")
    if not host:
        raise HTTPException(503, "Email login is not configured. Sign in with an API token.")
    msg = EmailMessage()
    msg["From"] = os.environ["AUTH_SMTP_FROM"]
    msg["To"] = email
    msg["Subject"] = "Your Fundthesia sign-in code"
    msg.set_content(f"Your sign-in code is {code}. It expires in 10 minutes.")
    with smtplib.SMTP(host, int(os.getenv("AUTH_SMTP_PORT", "587")), timeout=15) as smtp:
        if os.getenv("AUTH_SMTP_USE_TLS", "true").lower() not in ("0", "false", "no"):
            smtp.starttls()
        if os.getenv("AUTH_SMTP_USER"):
            smtp.login(os.environ["AUTH_SMTP_USER"], os.environ["AUTH_SMTP_PASSWORD"])
        smtp.send_message(msg)


def request_code(db, email: str):
    # A transaction advisory lock closes the concurrent-request rate-limit race.
    from sqlalchemy import text

    from services.chat import ident
    db.execute(text("select pg_advisory_xact_lock(hashtext(:email))"), {"email": email})
    recent = db.scalar(select(LoginCode).where(LoginCode.email == email, LoginCode.created_at > now() - timedelta(seconds=60)))
    if recent:
        raise HTTPException(429, "Wait a minute before requesting another code.")
    code = f"{secrets.randbelow(1000000):06d}"
    challenge = LoginCode(id=ident("otp"), email=email, code_hash="", expires_at=now() + timedelta(minutes=10))
    challenge.code_hash = hash_token(challenge.id + code)
    db.add(challenge)
    user = db.scalar(select(User).where(User.email == email))
    if user:
        send_code(email, code)
    return challenge.id


def verify_code(db, challenge_id, code):
    row = db.get(LoginCode, challenge_id, with_for_update=True)
    if not row or row.consumed_at or row.expires_at <= now() or row.attempts >= 5:
        raise HTTPException(401, "Invalid or expired code")
    row.attempts += 1
    if not secrets.compare_digest(hash_token(row.id + code), row.code_hash):
        db.commit()  # failed attempts must survive the HTTP error
        raise HTTPException(401, "Invalid or expired code")
    user = db.scalar(select(User).where(User.email == row.email))
    if not user:
        raise HTTPException(401, "Invalid or expired code")
    row.consumed_at = now()
    return user
