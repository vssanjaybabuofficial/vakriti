"""OAuth 2.0 authorization code + PKCE (S256) for the Vakriti assistant, JWKS, revocation,
and the citizen's "Connected apps" page."""

from __future__ import annotations

import base64
import re
import secrets
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..keys import access_token_claims
from ..models import AuthCode, DelegateTicket, Grant, OAuthClient, RefreshToken, RevokedJti, WebSession, utcnow
from ..security import new_token, pkce_s256, sha256_hex, verify_password
from ..state import PortalState
from ..web import DB, Citizen, CsrfForm, OptionalViewer, PageError, State, check_rate, form_str, render

router = APIRouter()

SUPPORTED_SCOPES = ("draft:write", "status:read")
CODE_TTL = timedelta(minutes=5)
PKCE_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
CHALLENGE_RE = re.compile(r"^[A-Za-z0-9\-_]{43}$")
CONSENT_TEXT = (
    "Allow Vakriti assistant to prepare DRAFT applications and read their status. "
    "It can never submit, pay or change your profile."
)


def _oauth_error(error: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": error, "error_description": description}, status_code=status,
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


def _redirect_with(redirect_uri: str, params: dict[str, str]) -> RedirectResponse:
    sep = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(redirect_uri + sep + urlencode(params), status_code=303)


def _form_action_source(redirect_uri: str) -> str:
    parts = urlsplit(redirect_uri)
    if parts.scheme in ("http", "https"):
        return f"{parts.scheme}://{parts.netloc}"
    return f"{parts.scheme}:"


async def revoke_grant(db: AsyncSession, grant_id: str) -> None:
    grant = await db.get(Grant, grant_id)
    if grant is None:
        return
    grant.revoked_at = grant.revoked_at or utcnow()
    await db.execute(update(RefreshToken).where(RefreshToken.grant_id == grant_id).values(revoked=True))
    await db.execute(update(AuthCode).where(AuthCode.grant_id == grant_id).values(used=True))
    await db.execute(update(DelegateTicket).where(DelegateTicket.grant_id == grant_id).values(used=True))
    sessions = (await db.scalars(select(WebSession).where(WebSession.grant_id == grant_id))).all()
    for sess in sessions:
        await db.delete(sess)
    await db.commit()


# ---- authorize -------------------------------------------------------------------------------
def _validate_authorize(state: PortalState, params: dict[str, str]) -> tuple[str | None, dict[str, str] | None]:
    """Returns (fatal_error_message, redirect_error_params)."""
    if params.get("client_id") != state.settings.client_id:
        return "Unknown application (client_id).", None
    if params.get("redirect_uri") not in state.settings.redirect_uris:
        return "This return address (redirect_uri) is not registered for the application.", None
    err = {"state": params.get("state", "")}
    if params.get("response_type") != "code":
        return None, {**err, "error": "unsupported_response_type"}
    if params.get("code_challenge_method") != "S256" or not CHALLENGE_RE.match(params.get("code_challenge", "")):
        return None, {**err, "error": "invalid_request", "error_description": "PKCE S256 code_challenge required"}
    scopes = params.get("scope", "").split()
    if not scopes or any(s not in SUPPORTED_SCOPES for s in scopes):
        return None, {**err, "error": "invalid_scope"}
    return None, None


AUTH_PARAMS = ("response_type", "client_id", "redirect_uri", "scope", "state", "code_challenge",
               "code_challenge_method")


@router.get("/oauth/authorize", response_class=HTMLResponse)
async def authorize(request: Request, db: DB, state: State, viewer: OptionalViewer) -> Response:
    params = {k: request.query_params.get(k, "") for k in AUTH_PARAMS}
    fatal, redirect_err = _validate_authorize(state, params)
    if fatal:
        raise PageError(400, "Cannot connect this app", fatal, "oauth-error")
    if redirect_err:
        return _redirect_with(params["redirect_uri"], redirect_err)
    if viewer is None:
        next_url = "/oauth/authorize?" + urlencode(params)
        return RedirectResponse("/login?" + urlencode({"next": next_url}), status_code=303)
    if viewer.is_delegate:
        raise PageError(403, "Not allowed in an assistant session",
                        "Only the citizen can connect apps. Log in yourself to continue.", "delegate-forbidden")
    request.state.form_action_extra = [_form_action_source(params["redirect_uri"])]
    client = await db.get(OAuthClient, params["client_id"])
    return render(request, "consent.html", {
        "params": params, "consent_text": CONSENT_TEXT, "client_name": client.name if client else "Application",
        "scopes": params["scope"].split(),
    })


@router.post("/oauth/authorize", response_class=HTMLResponse)
async def authorize_decide(request: Request, db: DB, state: State, viewer: Citizen, form: CsrfForm) -> Response:
    params = {k: form_str(form, k) for k in AUTH_PARAMS}
    fatal, redirect_err = _validate_authorize(state, params)
    if fatal:
        raise PageError(400, "Cannot connect this app", fatal, "oauth-error")
    if redirect_err:
        return _redirect_with(params["redirect_uri"], redirect_err)
    if form_str(form, "decision") != "allow":
        return _redirect_with(params["redirect_uri"], {"error": "access_denied", "state": params["state"]})
    grant = Grant(id="G-" + secrets.token_hex(8), user_id=viewer.user.id, client_id=params["client_id"],
                  scope=" ".join(s for s in SUPPORTED_SCOPES if s in params["scope"].split()))
    db.add(grant)
    code = new_token()
    db.add(AuthCode(code_hash=sha256_hex(code), grant_id=grant.id, client_id=params["client_id"],
                    redirect_uri=params["redirect_uri"], code_challenge=params["code_challenge"],
                    expires_at=utcnow() + CODE_TTL))
    await db.commit()
    return _redirect_with(params["redirect_uri"], {"code": code, "state": params["state"]})


# ---- token -----------------------------------------------------------------------------------
async def _authenticate_client(request: Request, db: AsyncSession, form: Any) -> OAuthClient | None:
    client_id = form.get("client_id") or ""
    secret = form.get("client_secret") or ""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("basic "):
        try:
            client_id, secret = base64.b64decode(auth[6:]).decode().split(":", 1)
        except (ValueError, UnicodeDecodeError):
            return None
    client = await db.get(OAuthClient, client_id) if client_id else None
    if client is None or not verify_password(secret, client.secret_hash):
        return None
    return client


async def _issue_tokens(db: AsyncSession, state: PortalState, grant: Grant) -> dict[str, Any]:
    settings = state.settings
    claims = access_token_claims(issuer=settings.base_url, user_id=grant.user_id, scope=grant.scope,
                                 client_id=grant.client_id, grant_id=grant.id, ttl=settings.access_token_ttl)
    access = state.signer.sign(claims)
    refresh = new_token(48)
    db.add(RefreshToken(token_hash=sha256_hex(refresh), grant_id=grant.id,
                        expires_at=utcnow() + timedelta(days=settings.refresh_token_days)))
    grant.last_used_at = utcnow()
    await db.commit()
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": settings.access_token_ttl,
        "refresh_token": refresh,
        "scope": grant.scope,
        "portal_user_ref": grant.user_id,
    }


@router.post("/oauth/token")
async def token(request: Request, db: DB, state: State) -> Response:
    check_rate(request, "token")
    form = await request.form()
    client = await _authenticate_client(request, db, form)
    if client is None:
        return _oauth_error("invalid_client", "Client authentication failed", 401)
    grant_type = form.get("grant_type")

    if grant_type == "authorization_code":
        code = await db.get(AuthCode, sha256_hex(str(form.get("code") or "")))
        if code is None or code.client_id != client.client_id:
            return _oauth_error("invalid_grant", "Unknown code")
        if code.used:
            await revoke_grant(db, code.grant_id)  # code replay: kill everything issued from it
            return _oauth_error("invalid_grant", "Code already used")
        code.used = True
        await db.commit()
        if code.expires_at < utcnow():
            return _oauth_error("invalid_grant", "Code expired")
        if form.get("redirect_uri") != code.redirect_uri:
            return _oauth_error("invalid_grant", "redirect_uri mismatch")
        verifier = str(form.get("code_verifier") or "")
        if not PKCE_RE.match(verifier) or not secrets.compare_digest(pkce_s256(verifier), code.code_challenge):
            await revoke_grant(db, code.grant_id)
            return _oauth_error("invalid_grant", "PKCE verification failed")
        grant = await db.get(Grant, code.grant_id)
        if grant is None or grant.revoked_at:
            return _oauth_error("invalid_grant", "Grant revoked")
        return JSONResponse(await _issue_tokens(db, state, grant), headers={"Cache-Control": "no-store"})

    if grant_type == "refresh_token":
        row = await db.get(RefreshToken, sha256_hex(str(form.get("refresh_token") or "")))
        if row is None:
            return _oauth_error("invalid_grant", "Unknown refresh token")
        grant = await db.get(Grant, row.grant_id)
        if grant is None or grant.client_id != client.client_id:
            return _oauth_error("invalid_grant", "Unknown refresh token")
        if row.rotated_at is not None:
            await revoke_grant(db, grant.id)  # reuse of a rotated token: assume theft
            return _oauth_error("invalid_grant", "Refresh token already used")
        if row.revoked or grant.revoked_at or row.expires_at < utcnow():
            return _oauth_error("invalid_grant", "Refresh token revoked or expired")
        row.rotated_at = utcnow()
        return JSONResponse(await _issue_tokens(db, state, grant), headers={"Cache-Control": "no-store"})

    return _oauth_error("unsupported_grant_type", "Use authorization_code or refresh_token")


@router.post("/oauth/revoke")
async def revoke(request: Request, db: DB, state: State) -> Response:
    """RFC 7009. Revoking a refresh token unlinks the whole grant; revoking an access token blocks its jti
    (and its grant, so the link is cut). Always 200 for unknown tokens."""
    form = await request.form()
    if form.get("client_id") or request.headers.get("authorization", "").lower().startswith("basic "):
        if await _authenticate_client(request, db, form) is None:
            return _oauth_error("invalid_client", "Client authentication failed", 401)
    token_value = str(form.get("token") or "")
    row = await db.get(RefreshToken, sha256_hex(token_value)) if token_value else None
    if row is not None:
        await revoke_grant(db, row.grant_id)
        return JSONResponse({})
    if token_value.count(".") == 2:
        try:
            claims = state.signer.verify(token_value, audience="demo-portal", issuer=state.settings.base_url)
        except Exception:  # noqa: BLE001 - invalid tokens are ignored per RFC 7009
            return JSONResponse({})
        if await db.get(RevokedJti, claims["jti"]) is None:
            ttl = timedelta(seconds=state.settings.access_token_ttl)
            db.add(RevokedJti(jti=claims["jti"], expires_at=utcnow() + ttl))
            await db.commit()
        await revoke_grant(db, claims.get("gid", ""))
    return JSONResponse({})


@router.get("/.well-known/jwks.json")
async def jwks(state: State) -> Response:
    return JSONResponse(state.signer.jwks(), headers={"Cache-Control": "public, max-age=300"})


@router.get("/.well-known/oauth-authorization-server")
async def metadata(state: State) -> dict[str, Any]:
    base = state.settings.base_url
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "revocation_endpoint": f"{base}/oauth/revoke",
        "jwks_uri": f"{base}/.well-known/jwks.json",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": list(SUPPORTED_SCOPES),
        "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
    }


# ---- connected apps --------------------------------------------------------------------------
@router.get("/my/connected-apps", response_class=HTMLResponse)
async def connected_apps(request: Request, db: DB, viewer: Citizen, revoked: int = 0) -> HTMLResponse:
    grants = (await db.scalars(
        select(Grant).where(Grant.user_id == viewer.user.id, Grant.revoked_at.is_(None))
        .order_by(Grant.created_at.desc())
    )).all()
    clients = {c.client_id: c.name for c in (await db.scalars(select(OAuthClient))).all()}
    return render(request, "connected_apps.html", {"grants": grants, "clients": clients, "revoked": bool(revoked)})


@router.post("/my/connected-apps/{grant_id}/revoke")
async def connected_app_revoke(request: Request, grant_id: str, db: DB, viewer: Citizen, form: CsrfForm) -> Response:
    grant = await db.get(Grant, grant_id)
    if grant is None or grant.user_id != viewer.user.id:
        raise PageError(404, "Not found", "That connected app was not found.", "page-error")
    await revoke_grant(db, grant.id)
    return RedirectResponse("/my/connected-apps?revoked=1", status_code=303)
