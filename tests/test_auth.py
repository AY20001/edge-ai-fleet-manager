import time
import pytest
from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database import Base
from app.models import PortalUser, PortalSession
from app import portal_auth as auth, portal_recovery as recovery
from app.portal_routes import add_portal_routes
from app.security import hash_password
from fastapi.templating import Jinja2Templates

@pytest.fixture
def setup(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(auth, "SessionLocal", factory)
    monkeypatch.setattr(recovery, "SessionLocal", factory)
    monkeypatch.setenv("PORTAL_ADMIN_USER", "admin")
    monkeypatch.setenv("PORTAL_ADMIN_PASSWORD_HASH", hash_password("admin-test-password"))
    monkeypatch.setenv("PORTAL_COOKIE_SECURE", "false")
    auth.bootstrap_admin()
    auth.bootstrap_admin()
    with factory() as db:
        db.add(PortalUser(username="viewer", role="viewer", active=True, password_hash=hash_password("test-password")))
        db.commit()
    app = FastAPI()
    add_portal_routes(app, Jinja2Templates(directory="app/templates"))
    @app.get("/dashboard")
    def dashboard(user=Depends(auth.require_portal_user)): return {"user":user}
    @app.get("/admin")
    def admin(user=Depends(auth.require_portal_admin)): return {"user":user}
    with TestClient(app) as client:
        yield client, factory
    engine.dispose()

def login(client, username="admin", password="admin-test-password"):
    return client.post("/login", data={"username":username,"password":password}, follow_redirects=False)

def test_login_and_bootstrap(setup):
    c,f=setup
    assert c.get("/dashboard").status_code == 401
    assert login(c,password="wrong").status_code == 401
    assert login(c,"unknown","wrong").status_code == 401
    r=login(c)
    assert r.status_code == 303
    assert "httponly" in r.headers["set-cookie"].lower()
    assert "samesite=strict" in r.headers["set-cookie"].lower()
    assert c.get("/dashboard").json() == {"user":"admin"}
    with f() as db:
        assert len(db.scalars(select(PortalUser).where(PortalUser.username=="admin")).all()) == 1
        assert db.scalar(select(PortalSession)).token_hash != c.cookies[auth.COOKIE]

def test_roles(setup):
    client, _ = setup
    assert login(client, "viewer", "test-password").status_code == 303
    assert client.get("/dashboard").status_code == 200
    assert client.get("/admin").status_code == 403
    assert login(client).status_code == 303
    assert client.get("/admin").status_code == 200

def test_logout_replay(setup):
    c,_=setup
    login(c)
    token=c.cookies[auth.COOKIE]
    assert c.post("/logout",follow_redirects=False).status_code == 303
    c.cookies.set(auth.COOKIE,token)
    assert c.get("/dashboard").status_code == 401

def test_expired_and_disabled(setup):
    c,f=setup
    login(c)
    with f() as db:
        db.scalar(select(PortalSession)).expires_at=int(time.time())-1
        db.commit()
    assert c.get("/dashboard").status_code == 401
    login(c)
    with f() as db:
        db.scalar(select(PortalUser).where(PortalUser.username=="admin")).active=False
        db.commit()
    assert c.get("/dashboard").status_code == 401
    assert login(c).status_code == 401

def test_forged_token(setup):
    c,_=setup
    c.cookies.set(auth.COOKIE,"forged-token")
    assert c.get("/dashboard").status_code == 401


def test_registration_requires_admin_approval(setup):
    import re

    c, factory = setup
    password = "some-long-test-password"
    registration = {"username": "new.viewer", "email": " Viewer@Example.com ", "password": password}
    assert 'href="/register"' in c.get("/login").text
    assert c.post("/register", data={**registration, "password": "short"}).status_code == 422
    for _ in range(2):
        assert c.post("/register", data=registration, follow_redirects=False).status_code == 303
    assert login(c, "new.viewer", password).status_code == 401
    assert c.get("/admin/account-requests").status_code == 401

    assert login(c, "viewer", "test-password").status_code == 303
    assert c.get("/admin/account-requests").status_code == 403
    assert c.post("/admin/account-requests/1", data={"decision": "approved"}).status_code == 403
    assert login(c).status_code == 303

    page = c.get("/admin/account-requests")
    assert page.status_code == 200
    assert "viewer@example.com" in page.text
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    assert c.post("/admin/account-requests/1", data={"decision": "approved"}).status_code == 403
    decision = {"csrf": csrf, "decision": "approved"}
    for _ in range(2):
        assert c.post("/admin/account-requests/1", data=decision, follow_redirects=False).status_code == 303
    history = c.get("/admin/account-requests").text
    assert "No pending requests." in history
    assert history.count("<td>Approved</td>") == 1
    assert "<td>admin</td>" in history
    assert login(c, "new.viewer", password).status_code == 303
    assert c.get("/admin/account-requests").status_code == 403
    with factory() as db:
        assert db.scalar(select(PortalUser).where(PortalUser.username == "new.viewer")).role == "viewer"


def test_registration_rejection(setup):
    import re
    from app.models import RegistrationRequest

    c, factory = setup
    password = "some-long-test-password"
    c.post("/register", data={"username": "rejected", "email": "rejected@example.com", "password": password})
    login(c)
    page = c.get("/admin/account-requests")
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    decision = {"csrf": csrf, "decision": "rejected"}
    assert c.post("/admin/account-requests/1", data=decision, follow_redirects=False).status_code == 303
    assert login(c, "rejected", password).status_code == 401
    with factory() as db:
        registration = db.get(RegistrationRequest, 1)
        assert registration.status == "rejected"
        assert registration.password_hash == ""


@pytest.fixture
def recovery_account(setup, monkeypatch):
    from app.models import RegistrationRequest

    client, factory = setup
    with factory() as db:
        db.add(RegistrationRequest(
            username="viewer", email="viewer@example.com", password_hash="", status="approved",
        ))
        db.commit()
    monkeypatch.setenv("PORTAL_GMAIL_USER", "sender@example.com")
    monkeypatch.setenv("PORTAL_GMAIL_APP_PASSWORD", "test-secret")
    monkeypatch.setenv("PORTAL_RESET_SECRET", "x" * 32)
    deliveries = []
    monkeypatch.setattr(recovery, "send_code", lambda email, code: deliveries.append((email, code)))
    return client, factory, deliveries


def test_password_reset_revokes_sessions_and_consumes_code(recovery_account):
    client, factory, deliveries = recovery_account
    assert 'href="/forgot-password"' in client.get("/login").text
    assert login(client, "viewer", "test-password").status_code == 303
    identity = {"username": "viewer", "email": "viewer@example.com"}
    for email in ("other@example.com", "VIEWER@example.com", "viewer@example.com"):
        response = client.post("/forgot-password", data={**identity, "email": email}, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/reset-password"
    assert len(deliveries) == 1
    code = deliveries[0][1]
    from app.models import PasswordReset
    with factory() as db:
        reset = db.scalar(select(PasswordReset))
        assert reset.code_hash != code
    form = {**identity, "code": code, "password": "a-new-long-password"}
    response = client.post("/reset-password", data=form, follow_redirects=False)
    assert response.status_code == 303
    assert client.get("/dashboard").status_code == 401
    assert client.post("/reset-password", data=form).status_code == 422
    assert login(client, "viewer", "test-password").status_code == 401
    assert login(client, "viewer", form["password"]).status_code == 303


def test_password_reset_attempt_limit_and_expiry(recovery_account):
    from app.models import PasswordReset

    client, factory, deliveries = recovery_account
    identity = {"username": "viewer", "email": "viewer@example.com"}
    client.post("/forgot-password", data=identity)
    code = deliveries[0][1]
    wrong_code = "000000" if code != "000000" else "000001"
    form = {**identity, "code": wrong_code, "password": "a-new-long-password"}
    for _ in range(recovery.MAX_ATTEMPTS):
        assert client.post("/reset-password", data=form).status_code == 422
    assert client.post("/reset-password", data={**form, "code": code}).status_code == 422
    with factory() as db:
        reset = db.scalar(select(PasswordReset))
        assert reset.attempts_left == 0
        reset.attempts_left = 1
        reset.expires_at = int(time.time()) - 1
        db.commit()
    assert client.post("/reset-password", data={**form, "code": code}).status_code == 422
