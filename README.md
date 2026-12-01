# Edge AI Fleet Manager

A Dockerized FastAPI and PostgreSQL fleet inventory portal for edge AI devices. The demo uses 120 synthetic devices and no company inventory.

## Features
Device inventory, dashboard, license and deployment history, synchronization tracking, a local administrator login, and an optional Google Sheets connector. Remote update execution and multi-user authentication are not yet implemented.

## Local setup

Clone the repository, copy `.env.example` to `.env`, generate strong database and session secrets, then build with `docker compose build`.

Generate an administrator password hash with `docker compose run --rm --no-deps web python -m app.security` and paste the quoted value into `.env`. Launch with `docker compose up -d` and browse to http://127.0.0.1:8089.

Run tests with `python -m pytest -q tests` after installing requirements. For remote access, configure HTTPS, secure cookies and appropriate access controls.

## Data safety
Demo mode supplies synthetic devices; company inventory and credentials must never be committed. `.env`, local demo passwords and `secrets/` are excluded from Git and Docker build context.
