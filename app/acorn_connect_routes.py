"""Only the wallet holder's consent screen. No third-party request endpoint."""
from datetime import datetime, timezone
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from app.acorn_connect import PERMISSIONS, Refused
from app.auth import current_session
from app.custody import identity_key, resolve_wallet_owner
from app.database import DATABASE_ERRORS
from app.wallet_routes import checked_form

PATH = '/account/connected-apps'
router = APIRouter(include_in_schema=False)


async def holder(request):
    session = await current_session(request)
    if not session:
        raise HTTPException(401)
    owner = identity_key(session['user'])
    if owner != resolve_wallet_owner(session['user']):
        raise HTTPException(403)
    return session, owner


@router.get(PATH)
async def connections(request: Request):
    session, owner = await holder(request)
    try:
        rows = await run_in_threadpool(request.app.state.acorn_connect.overview, owner)
    except DATABASE_ERRORS:
        raise HTTPException(503) from None
    for row in rows:
        row['until'] = datetime.fromtimestamp(row['expires'], timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    return request.app.state.templates.TemplateResponse(request=request, name='connected_apps.html',
        context={**session, 'active_page': 'preferences', 'connections': rows, 'labels': PERMISSIONS})


@router.post(PATH)
async def decide(request: Request):
    session, owner = await holder(request)
    if request.headers.get('origin') != request.app.state.settings.origin:
        raise HTTPException(403)
    form = await checked_form(request, session, max_fields=10)
    if (set(form) - {'csrf', 'id', 'action', 'permission'}
            or any(len(form.getlist(key)) != 1 for key in ('csrf', 'id', 'action'))
            or not re.fullmatch('[0-9a-f]{32}', form['id'])):
        raise HTTPException(400)
    if request.app.state.acorn_pairing and form['action'] == 'approve':
        from app.acorn_pairing import limit
        await limit(request, 'approve', owner, 10)
    try:
        await run_in_threadpool(request.app.state.acorn_connect.decide, owner, form['id'],
                                form['action'], form.getlist('permission'))
    except Refused:
        raise HTTPException(409, 'Check your selection and reload Connected apps.') from None
    except DATABASE_ERRORS:
        raise HTTPException(503, 'Reload Connected apps to check the result.') from None
    return RedirectResponse(PATH, status_code=303)
