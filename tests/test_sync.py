import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database import Base
from app.models import Device, LicenseAssignment, DeploymentHistory, DeviceChange, SyncRun
from app.sync import apply_rows, execute_sync
from app.security import hash_password, check_password


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


def sample(**changes):
    row = dict(source_row=2, mac_address="aa-bb-cc-dd-ee-ff", ip_address="192.168.10.20", license_name="EDGE FLEET-V2", license_start="01/10/2026", license_expiry="31/10/2027", project_name="Site A", storage="256 GB", person_owner="Ops", ssh_port="22", ssh_username="operator", board_type="Orin NX")
    row.update(changes)
    return row


def test_initial_and_repeat_sync_is_idempotent(factory):
    execute_sync(factory, lambda: [sample()])
    execute_sync(factory, lambda: [sample()])
    with factory() as db:
        assert len(db.scalars(select(Device)).all()) == 1
        assert len(db.scalars(select(LicenseAssignment)).all()) == 1
        assert len(db.scalars(select(DeploymentHistory)).all()) == 1
        assert db.scalar(select(Device)).mac_address == "AA:BB:CC:DD:EE:FF"
        assert [s.status for s in db.scalars(select(SyncRun)).all()] == ["success", "success"]


def test_updates_preserve_license_and_project_history(factory):
    execute_sync(factory, lambda: [sample()])
    execute_sync(factory, lambda: [sample(license_name="NEW-LICENSE", project_name="Site B", ip_address="192.168.10.21")])
    with factory() as db:
        licenses = db.scalars(select(LicenseAssignment).order_by(LicenseAssignment.id)).all()
        assert len(licenses) == 2
        assert licenses[0].ended_at is not None
        assert licenses[1].license_name == "NEW-LICENSE" and licenses[1].ended_at is None
        assert len(db.scalars(select(DeploymentHistory)).all()) == 2
        assert len(db.scalars(select(DeviceChange)).all()) >= 2
        assert db.scalar(select(SyncRun).order_by(SyncRun.id.desc())).devices_changed == 1


def test_missing_from_source_not_deleted(factory):
    execute_sync(factory, lambda: [sample(), sample(source_row=3, mac_address="11:22:33:44:55:66", ip_address="192.168.10.30")])
    execute_sync(factory, lambda: [sample()])
    with factory() as db:
        devices = db.scalars(select(Device)).all()
        assert len(devices) == 2
        assert sum(not d.source_present for d in devices) == 1


def test_bad_row_rolls_back_and_records_failure(factory):
    execute_sync(factory, lambda: [sample()])
    with pytest.raises(ValueError):
        execute_sync(factory, lambda: [sample(ip_address="not an IP")])
    with factory() as db:
        assert db.scalar(select(Device)).ip_address == "192.168.10.20"
        assert db.scalar(select(SyncRun).order_by(SyncRun.id.desc())).status == "failed"


def test_no_empty_sheet_deletion(factory):
    execute_sync(factory, lambda: [sample()])
    with pytest.raises(ValueError):
        execute_sync(factory, lambda: [])
    with factory() as db:
        assert db.scalar(select(Device)).source_present is True


def test_password_hashing():
    encoded = hash_password("test-strong-password")
    assert check_password("test-strong-password", encoded)
    assert not check_password("bad", encoded)


def test_unexpected_password_key_is_never_stored(factory):
    execute_sync(factory, lambda: [sample(password="DO-NOT-STORE", PASSWORD="DO-NOT-STORE")])
    with factory() as db:
        record = db.scalar(select(Device))
        assert not hasattr(record, "password")
        assert not hasattr(record, "PASSWORD")
