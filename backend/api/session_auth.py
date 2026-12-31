"""Bare login routes, API-token exchange, OTP and Google OAuth code flow."""
import os
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from db.auth_models import User
from db.base import SessionLocal
from db.session_models import AuthSession, OAuthState
from db.types import now
from services.auth import Principal, current_identity, hash_token, principal_for_token
from services.auth.sessions import COOKIE, CSRF_COOKIE, cookie_path, cookie_secure, issue_session, request_code, verify_code

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me")
def identity_me(p: Principal = Depends(current_identity)):
    """Identity bootstrap also works for users who have no workspace membership."""
    return {"user_id": p.user_id, "workspace_id": p.workspace_id, "read_only": p.read_only}


class TokenLogin(BaseModel):
    token: str = Field(min_length=1, max_length=1000)


@router.post("/token")
def token_login(body: TokenLogin, response: Response):
    with SessionLocal() as db:
        p = principal_for_token(db, body.token)
        if not p:
            raise HTTPException(401, "Invalid API token")
        issue_session(db, p.user_id, response)
        db.commit()
    return {"ok": True}


class EmailLogin(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


@router.post("/otp")
def otp(body: EmailLogin):
    if not os.getenv("AUTH_SMTP_HOST"):
        raise HTTPException(503, "Email sign-in is not configured. Ask your workspace administrator to enable sign-in.")
    with SessionLocal() as db:
        challenge_id = request_code(db, body.email.strip().lower())
        db.commit()
    return {"challenge_id": challenge_id, "message": "If your account exists, a sign-in code has been sent."}


class VerifyCode(BaseModel):
    challenge_id: str = Field(max_length=100)
    code: str = Field(pattern=r"^\d{6}$")


@router.post("/otp/verify")
def verify(body: VerifyCode, response: Response):
    with SessionLocal() as db:
        user = verify_code(db, body.challenge_id, body.code)
        issue_session(db, user.user_id, response)
        db.commit()
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, response: Response, p: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        token = request.cookies.get(COOKIE)
        row = db.get(AuthSession, hash_token(token)) if token else None
        if row and row.user_id == p.user_id:
            row.revoked_at = now()
            db.commit()
    response.delete_cookie(COOKIE, path=cookie_path())
    response.delete_cookie(CSRF_COOKIE, path=cookie_path())
    return {"ok": True}


@router.get("/options")
def options():
    import settings
    return {"email": bool(os.getenv("AUTH_SMTP_HOST")), "google": bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET")),
        "demo": settings.DEMO_USERS_ENABLED and settings.DEMO_TOKEN == "demo" and settings.REVIEWER_TOKEN == "reviewer"}


def redirect_uri():
    uri = os.getenv("GOOGLE_REDIRECT_URI")
    if not uri:
        raise HTTPException(503, "Google sign-in is not configured")
    return uri


@router.get("/google")
def google():
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    if not client_id or not os.getenv("GOOGLE_CLIENT_SECRET"):
        raise HTTPException(503, "Google sign-in is not configured")
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with SessionLocal() as db:
        db.add(OAuthState(state_hash=hash_token(state), nonce=nonce, expires_at=now() + timedelta(minutes=10)))
        db.commit()
    response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri(), "response_type": "code", "scope": "openid email profile",
        "state": state, "nonce": nonce, "prompt": "select_account"}))
    response.set_cookie("fi_oauth_state", state, secure=cookie_secure(), httponly=True, samesite="lax", max_age=600, path=cookie_path())
    return response


def verify_google_token(token):
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2.id_token import verify_oauth2_token
    return verify_oauth2_token(token, GoogleRequest(), os.environ["GOOGLE_CLIENT_ID"])


@router.get("/google/callback")
async def google_callback(request: Request, state: str = "", code: str = ""):
    cookie_state = request.cookies.get("fi_oauth_state", "")
    if not state or not code or not secrets.compare_digest(state, cookie_state):
        raise HTTPException(401, "Invalid OAuth state")
    with SessionLocal() as db:
        row = db.get(OAuthState, hash_token(state), with_for_update=True)
        if not row or row.expires_at <= now():
            raise HTTPException(401, "Expired OAuth state")
        nonce = row.nonce
        db.delete(row)
        db.commit()
    async with httpx.AsyncClient(timeout=20) as client:
        exchange = await client.post("https://oauth2.googleapis.com/token", data={"code": code,
            "client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
            "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
    if exchange.status_code != 200:
        raise HTTPException(401, "Google sign-in failed")
    try:
        claims = verify_google_token(exchange.json()["id_token"])
    except Exception:
        raise HTTPException(401, "Google identity verification failed")
    if claims.get("nonce") != nonce or claims.get("email_verified") is not True:
        raise HTTPException(401, "Unverified Google identity")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == str(claims["email"]).lower()))
        if not user:
            raise HTTPException(403, "Ask an administrator to provision your account")
        response = RedirectResponse(cookie_path().rstrip("/") + "/auth/callback", status_code=303)
        issue_session(db, user.user_id, response)
        response.delete_cookie("fi_oauth_state", path=cookie_path())
        db.commit()
        return response
