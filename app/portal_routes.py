"""Routes added to existing app via add_portal_routes(app, templates)."""
import os
from fastapi import Request, Form
from fastapi.responses import RedirectResponse, HTMLResponse
from app.portal_auth import COOKIE, TTL, authenticated, session_user, sign_session

def add_portal_routes(app, templates):
    @app.get('/login', response_class=HTMLResponse, include_in_schema=False)
    def login_page(request: Request):
        if session_user(request):
            return RedirectResponse('/dashboard', status_code=303)
        return templates.TemplateResponse(request=request, name='login.html', context={'error': None})

    @app.post('/login', response_class=HTMLResponse, include_in_schema=False)
    def login_submit(request: Request, username: str = Form(''), password: str = Form('')):
        if not authenticated(username, password):
            return templates.TemplateResponse(request=request, name='login.html', context={'error': 'Invalid username or password'}, status_code=401)
        response = RedirectResponse('/dashboard', status_code=303)
        response.set_cookie(COOKIE, sign_session(username), max_age=TTL,
                            httponly=True, samesite='strict', path='/',
                            secure=os.getenv('PORTAL_COOKIE_SECURE', 'true').lower() == 'true')
        return response

    @app.post('/logout', include_in_schema=False)
    def logout(request: Request):
        response = RedirectResponse('/login', status_code=303)
        response.delete_cookie(COOKIE, path='/', samesite='strict')
        return response

    # Browser page navigation goes to the sign-in screen rather than JSON 401.
    # API clients still receive the normal unauthorized response.
    from fastapi import HTTPException
    from fastapi.exception_handlers import http_exception_handler

    @app.exception_handler(HTTPException)
    async def login_redirect_for_pages(request: Request, exc: HTTPException):
        accept = request.headers.get('accept', '')
        if (exc.status_code == 401 and request.method == 'GET'
                and 'text/html' in accept and not request.url.path.startswith('/api/')):
            return RedirectResponse('/login', status_code=303)
        return await http_exception_handler(request, exc)
