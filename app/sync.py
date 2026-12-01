"""Idempotent, audit-friendly Sheet -> PostgreSQL sync."""
import ipaddress
import logging
import re
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Device, LicenseAssignment, DeploymentHistory, DeviceChange, SyncRun, utcnow

logger = logging.getLogger(__name__)
EDITABLE_FIELDS = ("ip_address", "project_name", "storage", "person_owner", "ssh_port", "ssh_username", "board_type")


def normalize_mac(value):
    raw = re.sub(r"[.:-]", "", str(value)).strip().upper()
    if not re.fullmatch(r"[A-F0-9]{12}", raw):
        raise ValueError("Invalid MAC address")
    return ":".join(raw[i:i+2] for i in range(0, 12, 2))


def prepare_rows(rows):
    result = []
    seen = set()
    for row in rows:
        line = row.get("source_row", "?")
        if not row.get("mac_address"):
            raise ValueError(f"MAC is empty at source row {line}")
        try:
            mac = normalize_mac(row["mac_address"])
        except ValueError as ex:
            raise ValueError(
                f"Invalid MAC address at Google Sheet row {line}: "
                f"{row['mac_address']!r}"
            ) from ex
        if mac in seen:
            raise ValueError(f"Repeated MAC on source row {line}")
        seen.add(mac)
        ip = str(row.get("ip_address", "")).strip()
        if ip:
            try:
                ipaddress.ip_address(ip)
            except ValueError as ex:
                raise ValueError(f"Invalid device IP on source row {line}") from ex
        port_raw = str(row.get("ssh_port", "")).strip()
        if port_raw:
            if not port_raw.isdecimal() or not 1 <= int(port_raw) <= 65535:
                raise ValueError(f"Invalid SSH port on source row {line}")
            port = int(port_raw)
        else:
            port = None
        result.append({
            "mac_address": mac,
            "ip_address": ip,
            "project_name": str(row.get("project_name", "")).strip(),
            "storage": str(row.get("storage", "")).strip(),
            "person_owner": str(row.get("person_owner", "")).strip(),
            "ssh_port": port,
            "ssh_username": str(row.get("ssh_username", "")).strip(),
            "board_type": str(row.get("board_type", "")).strip(),
            "license_name": str(row.get("license_name", "")).strip(),
            "license_start": str(row.get("license_start", "")).strip(),
            "license_expiry": str(row.get("license_expiry", "")).strip(),
            "source_row": int(row["source_row"]),
        })
    if not result:
        raise ValueError("Sheet contains no device records; refusing to mark all devices missing")
    return result


def apply_rows(db: Session, rows):
    """Perform a complete, validated snapshot transaction; returns sync metrics."""
    validated = prepare_rows(rows)  # must validate all data before changing any records
    now = utcnow()
    by_mac = {d.mac_address: d for d in db.scalars(select(Device)).all()}
    seen = set()
    added = missing = 0
    changed_ids = set()
    for row in validated:
        mac = row["mac_address"]
        seen.add(mac)
        device = by_mac.get(mac)
        if device is None:
            device = Device(mac_address=mac, **{key: row[key] for key in EDITABLE_FIELDS}, source_row=row["source_row"], source_present=True, first_imported_at=now, last_synced_at=now)
            db.add(device)
            db.flush()
            added += 1
            db.add(DeploymentHistory(device_id=device.id, project_name=device.project_name, event_type="initial_snapshot", observed_at=now))
        else:
            dirty = False
            for field in EDITABLE_FIELDS:
                old = getattr(device, field)
                new = row[field]
                if old != new:
                    # Changes are visible in the audit tab; no password field is read or stored.
                    db.add(DeviceChange(device_id=device.id, field_name=field, previous_value="" if old is None else str(old), new_value="" if new is None else str(new), observed_at=now))
                    setattr(device, field, new)
                    dirty = True
                    if field == "project_name":
                        db.add(DeploymentHistory(device_id=device.id, project_name=new, event_type="project_changed", observed_at=now))
            if not device.source_present:
                dirty = True
                db.add(DeviceChange(device_id=device.id, field_name="source_present", previous_value="False", new_value="True", observed_at=now))
            if dirty:
                changed_ids.add(device.id)
            device.source_present = True
            device.source_row = row["source_row"]
            device.last_synced_at = now
        desired_license = (row["license_name"], row["license_start"], row["license_expiry"])
        desired_state = desired_license if any(desired_license) else None
        active = db.scalar(select(LicenseAssignment).where(LicenseAssignment.device_id == device.id, LicenseAssignment.ended_at.is_(None)))
        previous_license = ((active.license_name, active.start_date_raw, active.expiry_date_raw) if active else None)
        if previous_license != desired_state:
            if active:
                active.ended_at = now
            if any(desired_license):
                db.add(LicenseAssignment(device_id=device.id, license_name=desired_license[0], start_date_raw=desired_license[1], expiry_date_raw=desired_license[2], first_observed_at=now))
            if mac in by_mac:
                changed_ids.add(device.id)
    for device in by_mac.values():
        if device.mac_address not in seen and device.source_present:
            device.source_present = False
            db.add(DeviceChange(device_id=device.id, field_name="source_present", previous_value="True", new_value="False", observed_at=now))
            missing += 1
    db.flush()
    return {"rows_read": len(validated), "devices_added": added, "devices_changed": len(changed_ids), "devices_missing": missing}


def execute_sync(session_factory, fetch_rows):
    """Keep prior DB values on failure. Record all outcomes without leaking Sheet data."""
    with session_factory() as db:
        run = SyncRun(started_at=utcnow(), status="running")
        db.add(run)
        db.commit()
        run_id = run.id
    try:
        rows = fetch_rows()
        with session_factory() as db:
            # In the event of an exception, rollback inventory updates; log failure separately.
            with db.begin():
                metrics = apply_rows(db, rows)
                record = db.get(SyncRun, run_id)
                for name, value in metrics.items():
                    setattr(record, name, value)
                record.status = "success"
                record.completed_at = utcnow()
        logger.info("Sync succeeded: %s", metrics)
        return metrics
    except Exception as exc:
        # Error text must not include raw sheet rows or any credentials.
        safe_error = f"{type(exc).__name__}: sync failed; check spreadsheet format, Google API access, and server logs"
        with session_factory() as db:
            record = db.get(SyncRun, run_id)
            record.status = "failed"
            record.completed_at = utcnow()
            record.error_message = safe_error
            db.commit()
        logger.exception("Google Sheets synchronization failed")
        raise
