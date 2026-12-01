# Edge AI Fleet Manager

A Dockerized FastAPI and PostgreSQL inventory portal for edge AI devices. Demo mode uses 120 fictional devices with documentation-only IP addresses. No live device connections are made.

## Features
Dashboard, MAC/IP search, license history, inventory synchronization and change history. Single administrator login is implemented; multi-user authentication and remote updates are planned.

## Local setup
Copy `.env.example` to `.env`, set a random database password and session secret (at least 40 characters), then run `docker compose build`. Generate the admin password hash with `docker compose run --rm --no-deps web python -m app.security` and paste the quoted output into `.env`. Run `docker compose up -d` and visit http://127.0.0.1:8089. Keep `.env` private. HTTPS and secure cookies are required for remote deployment.

## Tests
Run `python -m pytest -q tests` after installing requirements.

## Optional Google Sheets integration
Set `FLEET_SOURCE=sheets`, configure your own sheet ID and tab, and mount a read-only service account key in `secrets/`. Password column M is excluded from retrieval. Never commit credentials or real inventory.
