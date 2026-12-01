
"""Safely import device inventory from Google Sheets.

Column mapping:
A  Device IP
B  MAC Adreess
C  Licence Name
D  Project Named
E  Start Date
F  Exp Date
G  Channel
H  Duration
I  Storage
J  PERSON OWNER
K  SSH_PORT
L  USER NAME
M  PASSWORD      - NEVER FETCH
N  BOARD TYPE
O  DATE          - not imported
"""

import os

from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account


SPREADSHEET_ID_DEFAULT = (
    ""
)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly"
]

# Column M (PASSWORD) is deliberately excluded.
SHEET_RANGES = ("A1:L", "N1:N")

EXPECTED_HEADERS = [
    "Device IP",
    "MAC Adreess",
    "Licence Name",
    "Project Named",
    "Start Date",
    "Exp Date",
    "Channel",
    "Duration",
    "Storage",
    "PERSON OWNER",
    "SSH_PORT",
    "USER NAME",
    "BOARD TYPE",
]

FIELDS = [
    "ip_address",
    "mac_address",
    "license_name",
    "project_name",
    "license_start",
    "license_expiry",
    "channel",
    "duration",
    "storage",
    "person_owner",
    "ssh_port",
    "ssh_username",
    "board_type",
]


def canonical(value):
    return " ".join(str(value).strip().casefold().split())


def get_sheet_rows():
    if os.getenv("FLEET_SOURCE", "demo") == "demo":
        from app.demo_data import demo_rows
        return demo_rows()
    sheet_id = os.environ.get(
        "GOOGLE_SHEET_ID",
        SPREADSHEET_ID_DEFAULT,
    )

    tab = os.environ.get(
        "GOOGLE_SHEET_TAB",
        "Fleet Inventory",
    )

    credentials = (
        service_account.Credentials.from_service_account_file(
            os.environ.get(
                "GOOGLE_APPLICATION_CREDENTIALS",
                "/run/secrets/google-service-account.json",
            ),
            scopes=SCOPES,
        )
    )

    session = AuthorizedSession(credentials)

    url = (
        f"https://sheets.googleapis.com/v4/"
        f"spreadsheets/{sheet_id}/values:batchGet"
    )

    safe_tab = tab.replace("'", "''")

    params = {
        "ranges": [
            f"'{safe_tab}'!{part}"
            for part in SHEET_RANGES
        ],
        "valueRenderOption": "FORMATTED_VALUE",
    }

    response = session.get(
        url,
        params=params,
        timeout=30,
    )
    response.raise_for_status()

    ranges = response.json().get("valueRanges", [])

    if len(ranges) != 2:
        raise ValueError(
            "Expected Google Sheets ranges A:L and N:N"
        )

    left = ranges[0].get("values", [])
    right = ranges[1].get("values", [])

    if not left or not right:
        raise ValueError(
            "Google Sheet header row not found"
        )

    header = [
        left[0][i] if i < len(left[0]) else ""
        for i in range(12)
    ] + [
        right[0][0] if right[0] else ""
    ]

    actual = [canonical(x) for x in header]
    expected = [canonical(x) for x in EXPECTED_HEADERS]

    if actual != expected:
        columns = list("ABCDEFGHIJKL") + ["N"]
        errors = []

        for column, got, wanted in zip(
            columns, actual, expected
        ):
            if got != wanted:
                errors.append(
                    f"{column}: expected {wanted!r}, "
                    f"found {got!r}"
                )

        raise ValueError(
            "Google Sheet headers changed: "
            + "; ".join(errors)
        )

    rows = []

    total_rows = max(len(left), len(right))

    for i in range(1, total_rows):
        a = left[i] if i < len(left) else []
        b = right[i] if i < len(right) else []

        fields = [
            str(a[j]).strip() if j < len(a) else ""
            for j in range(12)
        ] + [
            str(b[0]).strip() if b else ""
        ]

        if not any(fields):
            continue

        rows.append({
            **dict(zip(FIELDS, fields)),
            "source_row": i + 1,
        })

    return rows
