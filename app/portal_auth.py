"""Signed single-admin session cookies using the existing PBKDF2 admin hash.
No new dependencies; requires PORTAL_SESSION_SECRET and TLS outside localhost.
"""
import base64
import hashlib
import hmac
import os
import secrets
import time
from fastapi import HTTPException, Request
from app.security import check_password

COOKIE = 'edge_fleet_session'
TTL = 8 * 60 * 60

def secret_key():
    key = os.getenv('PORTAL_SESSION_SECRET', '')
    if len(key) < 40:
        raise RuntimeError('Set PORTAL_SESSION_SECRET to a random string (at least 40 characters)')
    return key.encode()

def authenticated(username, password):
    correct_name = os.getenv('PORTAL_ADMIN_USER', 'admin')
    digest = os.getenv('PORTAL_ADMIN_PASSWORD_HASH', '')
    return (secrets.compare_digest(username.encode(), correct_name.encode())
            and check_password(password, digest))

def sign_session(username):
    expiry = int(time.time()) + TTL
    payload = base64.urlsafe_b64encode(f'{username}|{expiry}'.encode()).decode().rstrip('=')
    mac = hmac.new(secret_key(), payload.encode(), hashlib.sha256).hexdigest()
    return f'{payload}.{mac}'

def session_user(request: Request):
    token = request.cookies.get(COOKIE, '')
    try:
        payload, mac = token.split('.', 1)
        expected = hmac.new(secret_key(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, expected):
            return None
        decoded = base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)).decode()
        username, expiry = decoded.rsplit('|', 1)
        if int(expiry) < int(time.time()):
            return None
        if not secrets.compare_digest(username.encode(), os.getenv('PORTAL_ADMIN_USER','admin').encode()):
            return None
        return username
    except (ValueError, UnicodeError, TypeError):
        return None

def require_portal_admin(request: Request):
    user = session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail='Authentication required')
    return user
