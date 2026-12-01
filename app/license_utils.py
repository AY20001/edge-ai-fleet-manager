
from datetime import date, datetime, timedelta

UNLICENSED_NAMES = {
    "no license",
    "without license",
}


def parse_license_date(value):
    """Parse supported Google Sheets license date formats."""

    if not value:
        return None

    value = str(value).strip()

    if not value:
        return None

    formats = (
        "%d-%m-%Y",      # 16-10-2031
        "%Y-%m-%d",      # 2031-10-16
        "%B %d, %Y",    # October 16, 2031
        "%b %d, %Y",    # Oct 16, 2031
        "%d/%m/%Y",      # 16/10/2031
        "%d %b %Y",      # 16 Oct 2031
        "%d %B %Y",      # 16 October 2031
    )

    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    return None


def license_status(license_name, expiry_date_raw, today=None):
    today = today or date.today()

    name = str(license_name or "").strip().casefold()

    # Explicitly unlicensed devices
    if name in UNLICENSED_NAMES:
        return "unlicensed"

    # Missing license name
    if not name:
        return "not_specified"

    expiry = parse_license_date(expiry_date_raw)

    # Invalid or missing expiry date
    if expiry is None:
        return "unknown"

    # Expired
    if expiry < today:
        return "expired"

    # Expiring within 30 days
    if expiry <= today + timedelta(days=30):
        return "expiring"

    # Valid license
    return "active"
