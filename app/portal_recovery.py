"""One-time password recovery for accounts with an approved email."""
import hashlib
import hmac
import logging
import os
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage

from sqlalchemy import delete, select

from app.database import SessionLocal
from app.models import PasswordReset, PortalSession, PortalUser, RegistrationRequest
from app.portal_auth import lock_sqlite_account_writes
from app.security import hash_password

CODE_TTL = 600
RESEND_DELAY = 60
MAX_ATTEMPTS = 5
logger = logging.getLogger(__name__)


def recovery_enabled():
    return bool(
        os.getenv("PORTAL_GMAIL_USER") and os.getenv("PORTAL_GMAIL_APP_PASSWORD")
        and len(os.getenv("PORTAL_RESET_SECRET", "")) >= 32
    )


def code_digest(user_id, nonce, code):
    key = os.environ["PORTAL_RESET_SECRET"].encode()
    return hmac.new(key, f"{user_id}:{nonce}:{code}".encode(), hashlib.sha256).hexdigest()


def send_code(email, code):
    sender = os.environ["PORTAL_GMAIL_USER"]
    message = EmailMessage()
    message["From"] = sender
    message["To"] = email
    message["Subject"] = "Edge AI Fleet Manager password reset code"
    message.set_content(f"Your password reset code is {code}. It expires in 10 minutes.")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=8, context=ssl.create_default_context()) as smtp:
        smtp.login(sender, os.environ["PORTAL_GMAIL_APP_PASSWORD"].replace(" ", ""))
        smtp.send_message(message)


def lock_recovery_account(db, username, email):
    # Use the same account lock as login so reset and session creation serialize.
    lock_sqlite_account_writes(db, username)
    return db.scalar(
        select(PortalUser)
        .join(RegistrationRequest, RegistrationRequest.username == PortalUser.username)
        .where(PortalUser.username == username, PortalUser.active.is_(True),
               RegistrationRequest.email == email, RegistrationRequest.status == "approved")
        .with_for_update(of=PortalUser)
    )


def request_reset(username, email):
    if not recovery_enabled() or len(username) > 128 or len(email) > 254:
        return
    email = email.strip().lower()
    with SessionLocal() as db:
        account = lock_recovery_account(db, username.strip(), email)
        if account is None:
            return
        now = int(time.time())
        reset = db.get(PasswordReset, account.id)
        if reset and reset.resend_after > now:
            return
        code = f"{secrets.randbelow(1_000_000):06d}"
        nonce = secrets.token_hex(16)
        if reset is None:
            reset = PasswordReset(user_id=account.id)
            db.add(reset)
        reset.nonce = nonce
        reset.code_hash = code_digest(account.id, nonce, code)
        reset.expires_at = now + CODE_TTL
        reset.resend_after = now + RESEND_DELAY
        reset.attempts_left = MAX_ATTEMPTS
        db.commit()
    try:
        send_code(email, code)
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning("Password reset email delivery failed (%s)", type(exc).__name__)


def reset_password(username, email, code, password):
    if (not recovery_enabled() or len(username) > 128 or len(email) > 254
            or len(code) != 6 or not code.isascii() or not code.isdecimal()
            or not 15 <= len(password) <= 1024):
        return False
    with SessionLocal() as db:
        account = lock_recovery_account(db, username.strip(), email.strip().lower())
        if account is None:
            return False
        reset = db.get(PasswordReset, account.id)
        if not reset or reset.expires_at <= int(time.time()) or reset.attempts_left <= 0:
            return False
        reset.attempts_left -= 1
        if not hmac.compare_digest(reset.code_hash, code_digest(account.id, reset.nonce, code)):
            db.commit()
            return False
        account.password_hash = hash_password(password)
        reset.code_hash = ""
        reset.attempts_left = 0
        db.execute(delete(PortalSession).where(PortalSession.user_id == account.id))
        db.commit()
        return True
