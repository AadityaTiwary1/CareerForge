"""Supabase email/password Auth. Provider tokens never enter the browser."""
import re
import secrets
import threading
import time
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr

from storage import check, secret

router = APIRouter(prefix="/api/auth")
COOKIE = "cf_session"
LIFETIME = 7 * 86400
sessions = {}
guard = threading.Lock()


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: SecretStr


def provider(path, *, payload=None, token=None):
    url, key = secret("SUPABASE_URL"), secret("SUPABASE_PUBLISHABLE_KEY")
    check(url.startswith("https://") and key, "Configure Supabase Auth in the server environment.", 503)
    headers = {"apikey": key}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        response = httpx.request("GET" if path == "user" else "POST",
                                 url.rstrip("/") + "/auth/v1/" + path, headers=headers,
                                 json=payload, timeout=15)
    except httpx.HTTPError:
        raise HTTPException(503, "Supabase Auth is unavailable. Please try again.")
    if response.status_code == 429:
        raise HTTPException(429, "Too many attempts. Wait before trying again.")
    if not response.is_success:
        if response.status_code >= 500:
            raise HTTPException(503, "Supabase Auth is unavailable. Please retry.")
        if path == "signup":
            raise HTTPException(400, "Check your email and password, or sign in if already registered.")
        if path.endswith("password"):
            raise HTTPException(401, "Check your credentials and confirm your email before signing in.")
        raise HTTPException(401, "Your session expired. Please sign in again.")
    return response.json() if response.content else {}


def identity(user):
    check(user.get("email_confirmed_at") and user.get("email") and not user.get("is_anonymous"),
          "Confirm your email before signing in.", 401)
    return str(UUID(user["id"])), user["email"]


def authenticate(request):
    sid = request.cookies.get(COOKIE)
    with guard:
        session = sessions.get(sid)
    check(session, "Sign in to CareerForge.", 401)
    with session["lock"]:
        try:
            check(session["until"] > time.time() and sid in sessions, "Sign in again.", 401)
            tokens = session["tokens"]
            if tokens["expires_at"] < time.time() + 60:
                tokens = provider("token?grant_type=refresh_token",
                                  payload={"refresh_token": tokens["refresh_token"]})
                session["tokens"] = tokens
            user = identity(provider("user", token=tokens["access_token"]))
            check(user[0] == session["owner"], "Sign in again.", 401)
            return user
        except HTTPException as exc:
            if exc.status_code == 401:
                with guard:
                    sessions.pop(sid, None)
            raise


@router.post("/signup")
def signup(body: Credentials):
    address = body.email.strip()
    password = body.password.get_secret_value()
    check(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address), "Enter a valid email.")
    check(8 <= len(password) <= 512, "Use a password between 8 and 512 characters.")
    provider("signup", payload={"email":address, "password":password})
    return {"message":"Check your inbox for a confirmation link, then return here to sign in."}


@router.post("/login")
def login(body: Credentials, request: Request, response: Response):
    tokens = provider("token?grant_type=password",
                      payload={"email":body.email.strip(), "password":body.password.get_secret_value()})
    user_id, address = identity(tokens["user"])
    sid = secrets.token_urlsafe(32)
    now = time.time()
    with guard:
        for old in list(sessions):
            if sessions[old]["until"] <= now:
                sessions.pop(old, None)
        sessions.pop(request.cookies.get(COOKIE), None)
        sessions[sid] = dict(tokens=tokens, owner=user_id, until=now+LIFETIME, lock=threading.Lock())
    response.set_cookie(COOKIE, sid, max_age=LIFETIME, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/")
    return {"email":address}


@router.post("/logout")
def logout(request: Request, response: Response):
    with guard:
        session = sessions.pop(request.cookies.get(COOKIE), None)
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
    if session:
        with session["lock"]:
            try:
                provider("logout?scope=local", token=session["tokens"]["access_token"])
            except HTTPException:
                pass  # The opaque local session has already been invalidated.
    return {"signed_out":True}

