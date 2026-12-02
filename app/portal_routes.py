"""Routes added to existing app via add_portal_routes(app, templates)."""
import os
import secrets
from fastapi import Depends, Form, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse, HTMLResponse
from app.portal_auth import (
    COOKIE, TTL, login_session, pending_registrations, recent_registration_decisions, registration_csrf,
    request_registration, require_portal_admin, review_registration,
    revoke_session, session_user,
)

from app.portal_recovery import recovery_enabled, request_reset, reset_password

def add_portal_routes(app, templates):
    @app.get('/login', response_class=HTMLResponse, include_in_schema=False)
    def login_page(request: Request, password_reset: bool = False):
        if session_user(request):
            return RedirectResponse('/dashboard', status_code=303)
        return templates.TemplateResponse(request=request, name='login.html', context={'recovery_enabled': recovery_enabled(), 'password_reset': password_reset})

    @app.post('/login', response_class=HTMLResponse, include_in_schema=False)
    def login_submit(request: Request, username: str = Form(''), password: str = Form('')):
        token = login_session(username, password)
        if token is None:
            return templates.TemplateResponse(request=request, name='login.html', context={'error': 'Invalid username or password', 'recovery_enabled': recovery_enabled()}, status_code=401)
        response = RedirectResponse('/dashboard', status_code=303)
        response.set_cookie(COOKIE, token, max_age=TTL,
                            httponly=True, samesite='strict', path='/',
                            secure=os.getenv('PORTAL_COOKIE_SECURE', 'true').lower() == 'true')
        return response

    def recovery_page(request, *, enter_code=False, error=None, status_code=200):
        if not recovery_enabled():
            raise HTTPException(404, 'Password recovery is unavailable')
        return templates.TemplateResponse(
            request=request, name='password_recovery.html', status_code=status_code,
            headers={'Cache-Control': 'no-store'}, context={'enter_code': enter_code, 'error': error},
        )

    @app.get('/forgot-password', response_class=HTMLResponse, include_in_schema=False)
    def forgot_password_page(request: Request):
        return recovery_page(request)

    @app.post('/forgot-password', include_in_schema=False)
    def forgot_password_submit(username: str = Form(''), email: str = Form('')):
        if not recovery_enabled():
            raise HTTPException(404, 'Password recovery is unavailable')
        request_reset(username, email)
        return RedirectResponse('/reset-password', status_code=303)

    @app.get('/reset-password', response_class=HTMLResponse, include_in_schema=False)
    def reset_password_page(request: Request):
        return recovery_page(request, enter_code=True)

    @app.post('/reset-password', include_in_schema=False)
    def reset_password_submit(
        request: Request, username: str = Form(''), email: str = Form(''),
        code: str = Form(''), password: str = Form(''),
    ):
        if not reset_password(username, email, code, password):
            return recovery_page(
                request, enter_code=True, status_code=422,
                error='Check your username, email and reset code. Use a password of 15 to 1024 characters.',
            )
        return RedirectResponse('/login?password_reset=true', status_code=303)

    @app.get('/register', response_class=HTMLResponse, include_in_schema=False)
    def register_page(request: Request, submitted: bool = False):
        return templates.TemplateResponse(
            request=request, name='register.html', context={'submitted': submitted},
        )

    @app.post('/register', response_class=HTMLResponse, include_in_schema=False)
    def register_submit(
        request: Request, username: str = Form(''), email: str = Form(''), password: str = Form(''),
    ):
        if request_registration(username, email, password):
            return RedirectResponse('/register?submitted=true', status_code=303)
        return templates.TemplateResponse(
            request=request, name='register.html', status_code=422,
            context={'error': 'Enter a valid email, a username with letters, numbers, dots, underscores or hyphens, and a password of 15 to 1024 characters.'},
        )

    @app.get('/admin/account-requests', response_class=HTMLResponse, include_in_schema=False)
    def account_requests(request: Request, user: str = Depends(require_portal_admin)):
        return templates.TemplateResponse(request=request, name='account_requests.html', context={
            'user': user, 'is_portal_admin': True, 'page': 'account-requests',
            'registrations': pending_registrations(), 'csrf': registration_csrf(request),
            'decisions': recent_registration_decisions(),
        })

    @app.post('/admin/account-requests/{registration_id}', include_in_schema=False)
    def account_decision(
        request: Request, registration_id: int, decision: str = Form(''),
        csrf: str = Form(''), user: str = Depends(require_portal_admin),
    ):
        if not secrets.compare_digest(csrf.encode(), registration_csrf(request).encode()):
            raise HTTPException(403, 'Invalid form token')
        if decision not in {'approved', 'rejected'}:
            raise HTTPException(422, 'Invalid account decision')
        review_registration(registration_id, decision, user)
        return RedirectResponse('/admin/account-requests', status_code=303)

    @app.post('/logout', include_in_schema=False)
    def logout(request: Request):
        revoke_session(request)
        response = RedirectResponse('/login', status_code=303)
        response.delete_cookie(COOKIE, path='/', samesite='strict')
        return response

    # Browser page navigation goes to the sign-in screen rather than JSON 401.
    # API clients still receive the normal unauthorized response.
    @app.exception_handler(HTTPException)
    async def login_redirect_for_pages(request: Request, exc: HTTPException):
        accept = request.headers.get('accept', '')
        if (exc.status_code == 401 and request.method == 'GET'
                and 'text/html' in accept and not request.url.path.startswith('/api/')):
            return RedirectResponse('/login', status_code=303)
        return await http_exception_handler(request, exc)
