
"""Synchronize Channel and Duration by MAC address.

Called after the existing inventory synchronization.
Does not modify licenses or deployment history.
"""

import logging
import re

from app.models import Device, DeviceChange

logger = logging.getLogger(__name__)


def normalize_mac(value):
    """Normalize supported MAC address formats."""
    cleaned = re.sub(r"[:.\-\s]", "", str(value or ""))

    if not re.fullmatch(r"[0-9A-Fa-f]{12}", cleaned):
        raise ValueError(
            f"Invalid MAC address in Channel/Duration sync: {value!r}"
        )

    cleaned = cleaned.upper()

    return ":".join(
        cleaned[i:i + 2] for i in range(0, 12, 2)
    )


def sync_extra_fields(session_factory, fetch_rows):
    """Update Channel and Duration without deleting inventory."""

    # Fetch and validate before opening a write transaction.
    source_rows = fetch_rows()

    values_by_mac = {}

    for row in source_rows:
        mac = normalize_mac(row.get("mac_address"))

        if mac in values_by_mac:
            raise ValueError(
                f"Duplicate MAC address in source: {mac}"
            )

        values_by_mac[mac] = {
            "channel": str(row.get("channel") or "").strip(),
            "duration": str(row.get("duration") or "").strip(),
        }

    changed_devices = 0
    changed_fields = 0

    with session_factory() as db:
        try:
            devices = (
                db.query(Device)
                .filter(
                    Device.mac_address.in_(
                        list(values_by_mac.keys())
                    )
                )
                .all()
            )

            for device in devices:
                incoming = values_by_mac[device.mac_address]
                device_changed = False

                for field_name in ("channel", "duration"):
                    old_value = getattr(device, field_name) or ""
                    new_value = incoming[field_name]

                    if old_value == new_value:
                        continue

                    db.add(
                        DeviceChange(
                            device_id=device.id,
                            field_name=field_name,
                            previous_value=old_value,
                            new_value=new_value,
                        )
                    )

                    setattr(device, field_name, new_value)

                    changed_fields += 1
                    device_changed = True

                if device_changed:
                    changed_devices += 1

            db.commit()

        except Exception:
            db.rollback()
            raise

    logger.info(
        "Channel/Duration sync succeeded: "
        "devices_changed=%s fields_changed=%s",
        changed_devices,
        changed_fields,
    )

    return {
        "devices_changed": changed_devices,
        "fields_changed": changed_fields,
    }
