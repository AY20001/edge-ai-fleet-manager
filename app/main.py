import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, func, or_, exists, desc, text
from sqlalchemy.orm import Session
from app.database import get_db, init_db
from app.models import Device, LicenseAssignment, DeploymentHistory, DeviceChange, SyncRun, UpdateJob
from app.portal_auth import require_portal_user, bootstrap_admin, session_account
from app.portal_routes import add_portal_routes
from app.license_utils import license_status

@asynccontextmanager
async def lifespan(app):
    # create_all is sufficient for a greenfield MVP. Use Alembic before schema upgrades.
    init_db()
    bootstrap_admin()
    yield


app = FastAPI(title="Edge AI LPU Fleet Portal", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
add_portal_routes(app, templates)


def template(request, name, **kwargs):
    account = session_account(request)
    kwargs['is_portal_admin'] = bool(account and account.role == 'admin')
    return templates.TemplateResponse(request=request, name=name, context={"request": request, "sheet_link": ("https://docs.google.com/spreadsheets/d/" + os.environ["GOOGLE_SHEET_ID"] + "/edit") if os.getenv("FLEET_SOURCE") == "sheets" and os.getenv("GOOGLE_SHEET_ID") else "", **kwargs})


@app.get("/healthz")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/dashboard", status_code=302)


def latest_sync(db):
    return db.scalars(select(SyncRun).order_by(SyncRun.id.desc()).limit(1)).first()



@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(
    request: Request,
    db: Session = Depends(get_db),
    user: str = Depends(require_portal_user),
):
    # Inventory summary
    total = db.scalar(
        select(func.count()).select_from(Device)
    ) or 0

    active = db.scalar(
        select(func.count()).select_from(Device)
        .where(Device.source_present.is_(True))
    ) or 0

    missing = total - active

    # Devices currently present in Google Sheets
    current_devices = db.scalars(
        select(Device)
        .where(Device.source_present.is_(True))
    ).all()

    # Current license assignments
    assignments = db.scalars(
        select(LicenseAssignment)
        .where(LicenseAssignment.ended_at.is_(None))
        .order_by(LicenseAssignment.id.desc())
    ).all()

    license_by_device = {}
    for assignment in assignments:
        license_by_device.setdefault(
            assignment.device_id, assignment
        )

    license_counts = {
        "active": 0,
        "expiring": 0,
        "expired": 0,
        "unlicensed": 0,
        "unknown": 0,
        "not_specified": 0,
    }

    for device in current_devices:
        lic = license_by_device.get(device.id)

        state = license_status(
            lic.license_name if lic else "",
            lic.expiry_date_raw if lic else "",
        )

        license_counts[state] += 1

    # Project distribution
    projects = db.execute(
        select(
            Device.project_name,
            func.count(),
        )
        .where(Device.source_present.is_(True))
        .group_by(Device.project_name)
        .order_by(desc(func.count()))
        .limit(10)
    ).all()

    # Recently synchronized devices
    recent = db.scalars(
        select(Device)
        .order_by(Device.last_synced_at.desc(), Device.id.desc())
        .limit(8)
    ).all()

    # Recent deployment and device-change events
    deployments = db.scalars(
        select(DeploymentHistory)
        .order_by(
            DeploymentHistory.observed_at.desc(),
            DeploymentHistory.id.desc(),
        )
        .limit(8)
    ).all()

    changes = db.scalars(
        select(DeviceChange)
        .order_by(
            DeviceChange.observed_at.desc(),
            DeviceChange.id.desc(),
        )
        .limit(8)
    ).all()

    events = []

    for event in deployments:
        events.append({
            "device_id": event.device_id,
            "kind": "Deployment",
            "description": (
                "Project snapshot"
                if event.event_type == "initial_snapshot"
                else "Project changed"
            ),
            "value": event.project_name or "Unassigned",
            "timestamp": event.observed_at,
        })

    for event in changes:
        events.append({
            "device_id": event.device_id,
            "kind": "Device change",
            "description": event.field_name.replace("_", " ").title(),
            "value": (
                f"{event.previous_value or '—'} → "
                f"{event.new_value or '—'}"
            ),
            "timestamp": event.observed_at,
        })

    events.sort(
        key=lambda event: event["timestamp"],
        reverse=True,
    )
    events = events[:8]

    # Resolve MAC addresses for recent events
    event_device_ids = {event["device_id"] for event in events}

    event_macs = {}
    if event_device_ids:
        devices = db.scalars(
            select(Device).where(Device.id.in_(event_device_ids))
        ).all()
        event_macs = {device.id: device.mac_address for device in devices}

    for event in events:
        event["mac"] = event_macs.get(event["device_id"], "Unknown")

    return template(
        request,
        "dashboard.html",
        page="dashboard",
        user=user,
        total=total,
        active=active,
        missing=missing,
        license_counts=license_counts,
        projects=projects,
        recent=recent,
        events=events,
        sync=latest_sync(db),
    )



@app.get("/devices", response_class=HTMLResponse)
def device_list(request: Request, q: str = "", page: int = 1, db: Session = Depends(get_db), user: str = Depends(require_portal_user)):
    page = max(1, page)
    query = select(Device)
    if q.strip():
        pattern = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(
            Device.mac_address.ilike(pattern, escape="\\"), Device.ip_address.ilike(pattern, escape="\\"),
            Device.project_name.ilike(pattern, escape="\\"), Device.person_owner.ilike(pattern, escape="\\"),
            Device.board_type.ilike(pattern, escape="\\"),
            exists(select(LicenseAssignment.id).where(LicenseAssignment.device_id == Device.id, LicenseAssignment.ended_at.is_(None), LicenseAssignment.license_name.ilike(pattern, escape="\\")))
        ))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    devices = db.scalars(query.order_by(Device.id.desc()).offset((page-1)*25).limit(25)).all()
    active_licenses = {}
    if devices:
        ids = [d.id for d in devices]
        for assignment in db.scalars(select(LicenseAssignment).where(LicenseAssignment.device_id.in_(ids), LicenseAssignment.ended_at.is_(None))).all():
            active_licenses[assignment.device_id] = assignment
    return template(request, "devices.html", page="devices", user=user, devices=devices, licenses=active_licenses, q=q, current_page=page, pages=max(1, (total+24)//25), total=total, sync=latest_sync(db))


@app.get("/devices/{device_id}", response_class=HTMLResponse)
def device_detail(device_id: int, request: Request, db: Session = Depends(get_db), user: str = Depends(require_portal_user)):
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="LPU not found")
    assignments = db.scalars(select(LicenseAssignment).where(LicenseAssignment.device_id == device.id).order_by(LicenseAssignment.id.desc())).all()
    deployment = db.scalars(select(DeploymentHistory).where(DeploymentHistory.device_id == device.id).order_by(DeploymentHistory.id.desc())).all()
    changes = db.scalars(select(DeviceChange).where(DeviceChange.device_id == device.id).order_by(DeviceChange.id.desc()).limit(80)).all()
    return template(request, "device_detail.html", page="devices", user=user, device=device, licenses=assignments, deployments=deployment, changes=changes, sync=latest_sync(db))


@app.get("/sync-history", response_class=HTMLResponse)
def sync_history(request: Request, db: Session = Depends(get_db), user: str = Depends(require_portal_user)):
    runs = db.scalars(select(SyncRun).order_by(SyncRun.id.desc()).limit(40)).all()
    return template(request, "sync.html", page="sync", user=user, runs=runs, sync=latest_sync(db))


@app.get("/updates", response_class=HTMLResponse)
def updates(request: Request, db: Session = Depends(get_db), user: str = Depends(require_portal_user)):
    jobs = db.scalars(select(UpdateJob).order_by(UpdateJob.id.desc()).limit(30)).all()
    return template(request, "updates.html", page="updates", user=user, jobs=jobs, sync=latest_sync(db))



@app.get("/api/devices")
def devices_api(
    q: str = "",
    limit: int = 100,
    db: Session = Depends(get_db),
    user: str = Depends(require_portal_user),
):
    limit = min(max(limit, 1), 100)
    qry = select(Device).order_by(Device.id)

    if q.strip():
        pattern = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"

        qry = qry.where(or_(
            Device.mac_address.ilike(pattern, escape="\\"),
            Device.ip_address.ilike(pattern, escape="\\"),
            Device.project_name.ilike(pattern, escape="\\"),
            Device.person_owner.ilike(pattern, escape="\\"),
        ))

    result = db.scalars(qry.limit(limit)).all()

    return [
        {
            "id": d.id,
            "mac_address": d.mac_address,
            "ip_address": d.ip_address,
            "project_name": d.project_name,
            "person_owner": d.person_owner,
            "board_type": d.board_type,
            "source_present": d.source_present,
        }
        for d in result
    ]


@app.get("/licenses", response_class=HTMLResponse)
def license_list(
    request: Request,
    status: str = "",
    db: Session = Depends(get_db),
    user: str = Depends(require_portal_user),
):
    valid_statuses = {
        "active", "expiring", "expired",
        "unlicensed", "unknown", "not_specified"
    }

    if status not in valid_statuses:
        status = ""

    devices = db.scalars(
        select(Device)
        .where(Device.source_present.is_(True))
        .order_by(Device.mac_address)
    ).all()

    assignments = db.scalars(
        select(LicenseAssignment)
        .where(LicenseAssignment.ended_at.is_(None))
        .order_by(LicenseAssignment.id.desc())
    ).all()

    by_device = {}
    for assignment in assignments:
        by_device.setdefault(assignment.device_id, assignment)

    rows = []
    counts = {key: 0 for key in valid_statuses}

    for device in devices:
        lic = by_device.get(device.id)

        state = license_status(
            lic.license_name if lic else "",
            lic.expiry_date_raw if lic else "",
        )

        counts[state] += 1

        if status and state != status:
            continue

        rows.append({
            "device": device,
            "license": lic,
            "status": state,
        })

    return template(
        request,
        "licenses.html",
        page="licenses",
        user=user,
        rows=rows,
        counts=counts,
        selected_status=status,
        sync=latest_sync(db),
    )

@app.get("/history", response_class=HTMLResponse)
def fleet_history(
    request: Request,
    q: str = "",
    event_type: str = "all",
    page: int = 1,
    db: Session = Depends(get_db),
    user: str = Depends(require_portal_user),
):
    page = max(1, page)
    per_page = 25

    if event_type not in {"all", "deployment", "change"}:
        event_type = "all"

    search = q.strip()
    pattern = (
        "%" + search.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_") + "%"
    )

    records = []

    if event_type in ("all", "deployment"):
        query = (
            select(DeploymentHistory, Device)
            .join(Device, DeploymentHistory.device_id == Device.id)
        )

        if search:
            query = query.where(or_(
                Device.mac_address.ilike(pattern, escape="\\"),
                Device.project_name.ilike(pattern, escape="\\"),
                DeploymentHistory.project_name.ilike(
                    pattern, escape="\\"
                ),
            ))

        for event, device in db.execute(query).all():
            records.append({
                "id": event.id,
                "kind": "deployment",
                "mac": device.mac_address,
                "device_id": device.id,
                "field": "Project",
                "old": "",
                "new": event.project_name,
                "description": event.event_type.replace("_", " ").title(),
                "timestamp": event.observed_at,
            })

    if event_type in ("all", "change"):
        query = (
            select(DeviceChange, Device)
            .join(Device, DeviceChange.device_id == Device.id)
        )

        if search:
            query = query.where(or_(
                Device.mac_address.ilike(pattern, escape="\\"),
                Device.project_name.ilike(pattern, escape="\\"),
                DeviceChange.previous_value.ilike(
                    pattern, escape="\\"
                ),
                DeviceChange.new_value.ilike(
                    pattern, escape="\\"
                ),
            ))

        for event, device in db.execute(query).all():
            records.append({
                "id": event.id,
                "kind": "change",
                "mac": device.mac_address,
                "device_id": device.id,
                "field": event.field_name.replace("_", " ").title(),
                "old": event.previous_value,
                "new": event.new_value,
                "description": "Field changed",
                "timestamp": event.observed_at,
            })

    records.sort(
        key=lambda r: (
            r["timestamp"],
            r["kind"],
            r["id"],
        ),
        reverse=True,
    )

    total = len(records)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)

    start = (page - 1) * per_page
    records = records[start:start + per_page]

    return template(
        request,
        "history.html",
        page="history",
        user=user,
        records=records,
        q=q,
        event_type=event_type,
        current_page=page,
        pages=pages,
        total=total,
        sync=latest_sync(db),
    )
