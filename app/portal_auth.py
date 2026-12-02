"""Database-backed accounts and opaque, revocable sessions."""
import hashlib
import os
import re
import secrets
import time
from fastapi import HTTPException, Request
from sqlalchemy import select, delete, update
from sqlalchemy.exc import IntegrityError
from app.database import SessionLocal
from app.models import PortalUser, PortalSession, RegistrationDecision, RegistrationRequest
from app.security import check_password, hash_password

COOKIE = "edge_fleet_session"
TTL = 8 * 60 * 60
ROLES = {"admin", "viewer"}
DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def bootstrap_admin():
    username = os.getenv("PORTAL_ADMIN_USER", "admin")
    digest = os.getenv("PORTAL_ADMIN_PASSWORD_HASH", "")
    if not digest.startswith("pbkdf2_sha256$600000$"):
        return
    with SessionLocal() as db:
        if db.scalar(select(PortalUser).where(PortalUser.username == username)) is None:
            db.add(PortalUser(username=username, password_hash=digest, role="admin", active=True))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def lock_sqlite_account_writes(db, username):
    if db.get_bind().dialect.name == "sqlite":
        # SQLite ignores FOR UPDATE. Begin the write transaction before reading.
        db.execute(update(PortalUser).where(PortalUser.username == username)
                   .values(active=PortalUser.active))


def login_session(username, password):
    if len(username) > 128 or len(password) > 1024:
        return None
    with SessionLocal() as db:
        lock_sqlite_account_writes(db, username)
        user = db.scalar(select(PortalUser).where(PortalUser.username == username).with_for_update())
        valid = check_password(password, user.password_hash if user else DUMMY_HASH)
        if not (user and user.active and user.role in ROLES and valid):
            return None
        token = secrets.token_urlsafe(32)
        db.execute(delete(PortalSession).where(PortalSession.expires_at <= int(time.time())))
        db.add(PortalSession(token_hash=token_digest(token), user_id=user.id,
                             expires_at=int(time.time()) + TTL))
        db.commit()
        return token


def session_account(request):
    token = request.cookies.get(COOKIE, "")
    if not token or len(token) > 128:
        return None
    with SessionLocal() as db:
        session = db.get(PortalSession, token_digest(token))
        if not session or session.expires_at <= int(time.time()):
            return None
        user = db.get(PortalUser, session.user_id)
        return user if user and user.active and user.role in ROLES else None


def session_user(request):
    user = session_account(request)
    return user.username if user else None


def revoke_session(request):
    token = request.cookies.get(COOKIE, "")
    if token and len(token) <= 128:
        with SessionLocal() as db:
            db.execute(delete(PortalSession).where(PortalSession.token_hash == token_digest(token)))
            db.commit()


def require_roles(*roles):
    def dependency(request: Request):
        user = session_account(request)
        if not user:
            raise HTTPException(401, "Authentication required")
        if user.role not in roles:
            raise HTTPException(403, "Insufficient permissions")
        return user.username
    return dependency


require_portal_user = require_roles("admin", "viewer")
require_portal_admin = require_roles("admin")


def request_registration(username, email, password):
    username = username.strip()
    email = email.strip().lower()
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", username)
        or len(email) > 254
        or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
        or not 15 <= len(password) <= 1024
    ):
        return False

    with SessionLocal() as db:
        if db.scalar(select(PortalUser.id).where(PortalUser.username == username)) is None:
            db.add(RegistrationRequest(username=username, email=email, password_hash=hash_password(password)))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
    return True


def pending_registrations():
    with SessionLocal() as db:
        return db.execute(
            select(RegistrationRequest.id, RegistrationRequest.username,
                   RegistrationRequest.email, RegistrationRequest.created_at)
            .where(RegistrationRequest.status == "pending")
            .order_by(RegistrationRequest.id)
        ).all()


def recent_registration_decisions():
    with SessionLocal() as db:
        return db.execute(
            select(RegistrationRequest.username, RegistrationDecision.actor_username,
                   RegistrationDecision.decided_at, RegistrationDecision.decision)
            .join(RegistrationDecision, RegistrationDecision.registration_id == RegistrationRequest.id)
            .order_by(RegistrationDecision.decided_at.desc(), RegistrationDecision.registration_id.desc())
            .limit(50)
        ).all()


def review_registration(registration_id, decision, actor_username):
    with SessionLocal() as db:
        registration = db.execute(
            update(RegistrationRequest)
            .where(RegistrationRequest.id == registration_id, RegistrationRequest.status == "pending")
            .values(status=decision)
            .returning(RegistrationRequest.username, RegistrationRequest.password_hash)
        ).one_or_none()
        if registration is None:
            return
        db.execute(
            update(RegistrationRequest).where(RegistrationRequest.id == registration_id)
            .values(password_hash="")
        )
        db.add(RegistrationDecision(
            registration_id=registration_id, actor_username=actor_username, decision=decision,
        ))
        if decision == "approved":
            db.add(PortalUser(
                username=registration.username, password_hash=registration.password_hash,
                role="viewer", active=True,
            ))
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, "That username is already assigned to an account") from exc


def registration_csrf(request):
    return token_digest("registration-decision:" + request.cookies[COOKIE])
