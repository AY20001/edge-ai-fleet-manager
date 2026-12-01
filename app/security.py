"""Single-admin bootstrap authentication. Put behind TLS before network exposure."""
import base64
import getpass
import hashlib
import hmac
import os
import secrets
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

basic = HTTPBasic()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return "pbkdf2_sha256$600000$" + base64.urlsafe_b64encode(salt).decode() + "$" + base64.urlsafe_b64encode(digest).decode()


def check_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256" or int(iterations) != 600_000:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.urlsafe_b64decode(salt), int(iterations))
        return hmac.compare_digest(actual, base64.urlsafe_b64decode(expected))
    except (ValueError, TypeError):
        return False


def require_admin(credentials: HTTPBasicCredentials = Depends(basic)) -> str:
    configured_user = os.getenv("PORTAL_ADMIN_USER", "admin")
    configured_hash = os.getenv("PORTAL_ADMIN_PASSWORD_HASH", "")
    valid_user = secrets.compare_digest(credentials.username.encode(), configured_user.encode())
    valid_password = check_password(credentials.password, configured_hash)
    if not (valid_user and valid_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials", headers={"WWW-Authenticate": "Basic"})
    return credentials.username


if __name__ == "__main__":
    p = getpass.getpass("New portal admin password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if not p or p != confirmation:
        raise SystemExit("Password is empty or did not match")
    print("PORTAL_ADMIN_PASSWORD_HASH=\'" + hash_password(p) + "\'")
