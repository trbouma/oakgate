import logging
import secrets
import time
from urllib.parse import urlencode

import httpx
from authlib.common.errors import AuthlibBaseError
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from app.sessions import record_key

router = APIRouter()
LOGIN_TTL = 600
AUTH_FAILURES = (AuthlibBaseError, httpx.HTTPError, ValueError, KeyError, TypeError)


def cookie_name(request, kind):
    return ("__Host-oakgate_" if request.app.state.settings.secure else "oakgate_dev_") + kind


def set_cookie(request, response, kind, value, ttl):
    response.set_cookie(cookie_name(request, kind), value, max_age=ttl,
                        secure=request.app.state.settings.secure,
                        httponly=True, samesite="lax", path="/")


def clear_cookie(request, response, kind):
    response.delete_cookie(cookie_name(request, kind), path="/",
                           secure=request.app.state.settings.secure,
                           httponly=True, samesite="lax")


def error_page(request, message, status=400, *, return_url=None, return_label=None):
    session = getattr(request.state, "authenticated_session", None)
    context = {**(session or {}), "message": message, "authenticated": bool(session),
               "return_url": return_url, "return_label": return_label}
    if session:
        context["active_page"] = "records" if request.url.path.startswith("/account/record") else "account"
    return request.app.state.templates.TemplateResponse(
        request=request, name="message.html", context=context, status_code=status)


async def wallet_principal(request, user):
    from app.database import DATABASE_ERRORS
    service = request.app.state.wallets
    if not service or not getattr(service.store, 'explicit_bindings', False):
        return user
    try:
        return await run_in_threadpool(service.store.principal, user)
    except DATABASE_ERRORS:
        logging.getLogger('uvicorn.error.oakgate.bindings').warning('wallet_resolution explicit unavailable')
        raise HTTPException(503, 'Wallet access is temporarily unavailable.') from None


async def current_session(request, *, wallet=True):
    request.state.authenticated_session = None
    value = request.cookies.get(cookie_name(request, "session"))
    if not value:
        return None
    session = await request.app.state.store.get(record_key("session", value))
    if session and session["expires_at"] > time.time():
        service = request.app.state.wallets
        if service and getattr(service.store, 'explicit_bindings', False):
            if wallet:
                session = dict(session, user=await wallet_principal(request, session['user']))
        elif service and not getattr(request.state, 'binding_observed', False):
            request.state.binding_observed = True
            await request.app.state.binding_comparison.observe(service.store, session['user'])
        if not hasattr(request.state, 'language'):
            from app.custody import identity_key
            from app.database import DATABASE_ERRORS
            try:
                request.state.language = service.store.language(identity_key(session['user'])) if service else 'en'
            except DATABASE_ERRORS:
                # A preference read must not prevent sign-out or session recovery.
                request.state.language = 'en'
        request.state.authenticated_session = session
        return session
    return None


@router.get("/auth/options", include_in_schema=False)
async def options(request: Request):
    from app.nfc_login import enabled
    if not enabled():
        return await begin_login(request)
    return request.app.state.templates.TemplateResponse(request=request, name='login_options.html', context={})


@router.get("/auth/login", include_in_schema=False)
async def login(request: Request):
    return await begin_login(request)


async def begin_login(request, extra=None):
    if not request.app.state.settings.enabled:
        return error_page(request, "Sign-in is not configured yet. Please try again after setup is complete.", 503)
    transaction = {"state": secrets.token_urlsafe(32), "nonce": secrets.token_urlsafe(32),
                   "verifier": secrets.token_urlsafe(64)}
    transaction.update(extra or {})
    try:
        provider = request.app.state.provider
        if transaction.get('purpose') == 'nfc-login':
            from app.nfc_login import nfc_provider
            provider = nfc_provider(request)
        url = await provider.authorize(transaction)
        binding = secrets.token_urlsafe(32)
        await request.app.state.store.put(
            record_key("login", binding + transaction["state"]), transaction, LOGIN_TTL)
    except AUTH_FAILURES:
        return error_page(request, "The sign-in service is unavailable. Please try again.", 503)
    response = RedirectResponse(url, status_code=303)
    set_cookie(request, response, "login", binding, LOGIN_TTL)
    return response


@router.get("/auth/callback", include_in_schema=False)
async def callback(request: Request):
    state = request.query_params.get("state", "")
    binding = request.cookies.get(cookie_name(request, "login"), "")
    transaction = None
    if state and binding and len(state) <= 256 and len(binding) <= 256:
        transaction = await request.app.state.store.pop(record_key("login", binding + state))
    if not transaction:
        response = error_page(request, "This sign-in has expired or was already used. Please start again.")
    elif request.query_params.get("error"):
        response = error_page(request, "Sign-in was cancelled or declined. You can try again.")
    else:
        try:
            code = request.query_params.get("code")
            if not code or not request.app.state.settings.enabled:
                raise ValueError("Missing code or client configuration")
            provider = request.app.state.provider
            if transaction.get('purpose') == 'nfc-login':
                from app.nfc_login import nfc_provider
                provider = nfc_provider(request)
            claims = await provider.exchange(code, transaction)
            if claims["exp"] <= time.time():
                raise ValueError("Expired identity")
            if transaction.get('purpose') == 'nfc-enroll':
                from app.nfc_login import finish_activation
                response = await finish_activation(request, transaction, claims)
                clear_cookie(request, response, "login")
                return response
            if transaction.get('purpose') == 'recovery':
                from app.recovery import finish_reauthentication
                response = await finish_reauthentication(request, transaction, claims)
                clear_cookie(request, response, "login")
                return response
            # The validated ID token establishes identity at sign-in. OakGate
            # owns a separate fixed-lifetime session; it does not reuse tokens.
            ttl = request.app.state.settings.session_ttl_seconds
            user = {"iss": claims["iss"], "sub": claims["sub"],
                    "name": claims.get("name") or claims.get("preferred_username") or "OakGate user",
                    "email": claims.get("email"), "email_verified": claims.get("email_verified") is True}
            session_id = secrets.token_urlsafe(32)
            await request.app.state.store.put(record_key("session", session_id),
                {"user": user, "csrf": secrets.token_urlsafe(32), "expires_at": time.time() + ttl}, ttl)
            old = request.cookies.get(cookie_name(request, "session"))
            if old:
                await request.app.state.store.delete(record_key("session", old))
            response = RedirectResponse("/account", status_code=303)
            set_cookie(request, response, "session", session_id, ttl)
        except AUTH_FAILURES:
            response = error_page(request, "We could not verify this sign-in. Please start again.")
    clear_cookie(request, response, "login")
    return response


@router.get("/account", include_in_schema=False)
async def account(request: Request):
    session = await current_session(request)
    if not session:
        return RedirectResponse("/auth/login", status_code=303)
    from app.wallet_routes import account_page
    return await account_page(request, session)


@router.get("/api/me", tags=["Account"])
async def me(request: Request):
    session = await current_session(request, wallet=False)
    if not session:
        return JSONResponse({"detail": "Sign-in required"}, status_code=401)
    return session["user"]


@router.post("/auth/logout", include_in_schema=False)
async def logout(request: Request):
    session = await current_session(request, wallet=False)
    if not session:
        response = RedirectResponse("/", status_code=303)
        clear_cookie(request, response, "session")
        return response
    form = await request.form(max_fields=5, max_files=0)
    csrf = form.get("csrf", "")
    origin = request.headers.get("origin")
    if (not isinstance(csrf, str) or not secrets.compare_digest(csrf, session["csrf"])
            or (origin and origin != request.app.state.settings.origin)):
        return error_page(request, "Please sign out using the button on your account page.", 403)
    value = request.cookies[cookie_name(request, "session")]
    await request.app.state.store.delete(record_key("session", value))
    # Local logout succeeds even when the provider is unavailable.
    try:
        metadata = await request.app.state.provider.metadata()
        url = metadata["end_session_endpoint"] + "?" + urlencode({
            "client_id": request.app.state.settings.client_id,
            "post_logout_redirect_uri": request.app.state.settings.origin + "/",
        })
        response = RedirectResponse(url, status_code=303)
    except AUTH_FAILURES:
        response = error_page(request, "You are signed out of OakGate. The identity service could not be reached, so its sign-in session may still be active.", 200)
    clear_cookie(request, response, "session")
    clear_cookie(request, response, "login")
    return response
