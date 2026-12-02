from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Device(Base):
    __tablename__ = "lpu_devices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mac_address: Mapped[str] = mapped_column(String(17), nullable=False, unique=True, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    project_name: Mapped[str] = mapped_column(String(255), default="", index=True)
    storage: Mapped[str] = mapped_column(String(255), default="")
    channel: Mapped[str] = mapped_column(String(100), default="")
    duration: Mapped[str] = mapped_column(String(100), default="")
    person_owner: Mapped[str] = mapped_column(String(255), default="")
    ssh_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ssh_username: Mapped[str] = mapped_column(String(128), default="")
    board_type: Mapped[str] = mapped_column(String(255), default="")
    source_row: Mapped[int | None] = mapped_column(Integer)
    source_present: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    first_imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    license_assignments: Mapped[list["LicenseAssignment"]] = relationship(back_populates="device", order_by="LicenseAssignment.id.desc()")
    deployment_history: Mapped[list["DeploymentHistory"]] = relationship(back_populates="device", order_by="DeploymentHistory.id.desc()")
    change_history: Mapped[list["DeviceChange"]] = relationship(back_populates="device", order_by="DeviceChange.id.desc()")


class LicenseAssignment(Base):
    __tablename__ = "license_assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("lpu_devices.id"), index=True)
    license_name: Mapped[str] = mapped_column(String(255), default="", index=True)
    start_date_raw: Mapped[str] = mapped_column(String(100), default="")
    expiry_date_raw: Mapped[str] = mapped_column(String(100), default="")
    first_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    device: Mapped[Device] = relationship(back_populates="license_assignments")


class DeploymentHistory(Base):
    __tablename__ = "deployment_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("lpu_devices.id"), index=True)
    project_name: Mapped[str] = mapped_column(String(255), default="")
    event_type: Mapped[str] = mapped_column(String(40))  # initial_snapshot / project_changed
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    device: Mapped[Device] = relationship(back_populates="deployment_history")


class DeviceChange(Base):
    __tablename__ = "device_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("lpu_devices.id"), index=True)
    field_name: Mapped[str] = mapped_column(String(64))
    previous_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    device: Mapped[Device] = relationship(back_populates="change_history")


class SyncRun(Base):
    __tablename__ = "sync_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="running")
    rows_read: Mapped[int] = mapped_column(Integer, default=0)
    devices_added: Mapped[int] = mapped_column(Integer, default=0)
    devices_changed: Mapped[int] = mapped_column(Integer, default=0)
    devices_missing: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")


class UpdateJob(Base):
    __tablename__ = "update_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    target_version: Mapped[str] = mapped_column(String(100))
    parallelism: Mapped[int] = mapped_column(Integer, default=25)
    status: Mapped[str] = mapped_column(String(30), default="pending")
    requested_by: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UpdateJobDevice(Base):
    __tablename__ = "update_job_devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("update_jobs.id"), index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("lpu_devices.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result_message: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("job_id", "device_id", name="uq_job_device"),)

class PortalUser(Base):
    __tablename__ = "portal_users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class PortalSession(Base):
    __tablename__ = "portal_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("portal_users.id"), index=True)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)


class RegistrationRequest(Base):
    __tablename__ = "portal_registration_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RegistrationDecision(Base):
    __tablename__ = "portal_registration_decisions"
    registration_id: Mapped[int] = mapped_column(ForeignKey("portal_registration_requests.id"), primary_key=True)
    actor_username: Mapped[str] = mapped_column(String(128), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)


class PasswordReset(Base):
    __tablename__ = "portal_password_resets"
    user_id: Mapped[int] = mapped_column(ForeignKey("portal_users.id"), primary_key=True)
    nonce: Mapped[str] = mapped_column(String(32), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)
    resend_after: Mapped[int] = mapped_column(Integer, nullable=False)
    attempts_left: Mapped[int] = mapped_column(Integer, nullable=False)
