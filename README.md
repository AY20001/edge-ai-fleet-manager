# Edge AI Fleet Manager

**Centralized inventory and lifecycle visibility for distributed edge AI infrastructure.**

[![Tests](https://github.com/AY20001/edge-ai-fleet-manager/actions/workflows/tests.yml/badge.svg)](https://github.com/AY20001/edge-ai-fleet-manager/actions/workflows/tests.yml)

A personal engineering project by [AY20001](https://github.com/AY20001), inspired by practical challenges in managing distributed edge AI deployments.

## The problem

As edge AI fleets grow across sites, spreadsheets and manual device-by-device workflows make it difficult to answer basic operational questions: Which devices are deployed where? Which licenses are expiring? What changed, and when? Maintaining reliable inventory and deployment history becomes increasingly difficult.

## The solution

Edge AI Fleet Manager consolidates inventory, license records and observed deployment changes into a searchable web portal backed by PostgreSQL. It can reconcile a read-only Google Sheets inventory or run entirely with fictional demo data.

| Operational challenge | Current capability |
| --- | --- |
| Fragmented device inventory | Central dashboard and MAC/IP search |
| License tracking | License dates and assignment history |
| Lost deployment context | Project and field-change history |
| Repeated manual reconciliation | Scheduled inventory synchronization |
| Risk of exposing operational data | Isolated synthetic demo and environment-based secrets |

## Architecture (implemented)

```mermaid
flowchart LR
    A[120 synthetic devices] --> C[Sync worker]
    B[Optional Google Sheets] --> C
    C --> D[(PostgreSQL)]
    D --> E[FastAPI web portal]
    E --> F[Authenticated browser]
```

Docker Compose runs the web service, synchronization worker and database as separate services. Demo mode does not contact live devices.

## Run locally

1. Clone this repository and enter its directory.
2. Copy `.env.example` to `.env`. Set a strong random database password and session secret of at least 40 characters.
3. Run `docker compose build`.
4. Generate the administrator password hash:

   ```bash
   docker compose run --rm --no-deps web python -m app.security
   ```

5. Paste the quoted hash into `.env`, then run `docker compose up -d`.
6. Open http://127.0.0.1:8089 and sign in with the configured administrator credentials.

The default demo contains 120 fictional devices across six fictional sites. The default web binding is localhost. Remote deployments require HTTPS, secure cookies and appropriate access controls.

## Account approval and password recovery

Users request an account from the sign-in page. Administrators verify the requester and
their email address, then approve or reject the request from **Account requests**.
The portal supports two roles. Admins review account requests. Viewers can read fleet data.
Approval grants the Viewer role. Each decision records the administrator and time.

To enable the **Forgot password?** link, set these values in the server's local `.env`:

- `PORTAL_GMAIL_USER` is the Gmail sender address.
- `PORTAL_GMAIL_APP_PASSWORD` is that account's app password.
- `PORTAL_RESET_SECRET` is a random secret of at least 32 characters. Generate one with `openssl rand -hex 32`.

Apply the configuration with `docker compose up -d --no-deps --force-recreate web`.
Recovery uses the email on the approved account request. Accounts created outside that
workflow, including the bootstrap administrator, use administrator-assisted recovery.
Codes expire after 10 minutes and a successful reset signs out existing sessions. Automated tests
simulate email delivery. Live Gmail delivery requires your own sender configuration.

## Engineering and validation

- Python / FastAPI, Jinja templates, SQLAlchemy and PostgreSQL
- Docker Compose for reproducible local deployment
- Pytest and GitHub Actions for regression testing
- Eight tests passed in the local baseline, covering reconciliation, history, password hashing and synthetic inventory

The demo is a functional baseline, not a benchmark of production fleet capacity.

## Roadmap

- [x] Searchable inventory and dashboard
- [x] License and deployment history
- [x] Scheduled synchronization
- [x] Synthetic demo and automated tests
- [x] Multi-user accounts and role-based authorization
- [x] Administrator approval and decision history
- [x] Password recovery for accounts with an administrator-approved email
- [ ] Self-service email verification
- [ ] Device availability and health telemetry
- [ ] Controlled remote update jobs with audit trails
- [ ] Load testing, backup/restore validation and deployment hardening

## Optional Google Sheets integration

Set `FLEET_SOURCE=sheets`, configure your own sheet ID and tab, and mount a read-only service account key in `secrets/`. Password column M is excluded from retrieval. Never commit credentials or real inventory.

## Data and security

This public portfolio version contains synthetic inventory, not company records. Keep `.env`, service-account keys and database backups private. Remote device management and production deployment hardening remain future work.
