# RelayMesh — Cross-Team Dev Communication & Observer App

Dual-plane collaborative engineering platform separating operational cross-team issue resolution (**Communication Plane**) from hardened, read-only leadership topology monitoring (**Observation Plane**).

## Architecture

- **Communication Plane** (`/workspace`, `/api/auth`, `/api/teams`, `/api/users`, `/api/tickets`, `/ws/chat`):
  - Separate `USER_JWT_SECRET` and audience (`communication_plane`) with RBAC (`member`, `lead`, `admin`).
  - Cross-team tickets (`bug`, `feature`, `help`), search/filtering, contextual real-time WebSocket threads, atomic `connections[]` ledger updates, and proof-gated resolution via S3/MinIO pre-signed URLs (or signed local filesystem fallback in dev).
- **Observation Plane** (`/observer`, `/api/observer`, `/ws/observer`):
  - Separate `OBSERVER_JWT_SECRET`, audience (`observation_plane`), and hardcoded `scope: "connections_metadata"`.
  - Zero imports or DB access paths to tickets, messages, users, or blob storage inside `app/routers/observer.py` and `app/services/observer_service.py`.
  - DB projection scrubbing exposes only `{ source_team_id, target_team_id, status, timestamp }` and team node ID/name.
  - Interactive **React Flow + `d3-force`** non-overlapping topology graph, **Dependency Matrix**, sliding time windows (`1h`, `24h`, `7d`, `all`), team ego-network filtering, and live sanitized WebSocket ticker.
- **Unidirectional Connection Event Emitter** (`app/events/emitter.py`):
  - Emits a frozen, `extra="forbid"` Pydantic payload (`ConnectionEventPayload`) over Redis Pub/Sub (`observer:connections`) or an in-process pub/sub fallback in dev mode.

## Project Structure

```text
cross-team-observer/
├── backend/              # FastAPI, Motor/PyMongo, Redis Pub/Sub, S3/MinIO, pytest suite
├── frontend/             # React 19, Vite, Tailwind CSS v4, React Flow + d3-force
├── infra/
│   ├── mongo/init-rs.sh  # Single-node MongoDB replica set init for ACID transactions
│   └── nginx/            # TLS 1.3-only reverse proxy & route segregation config
├── docker-compose.yml    # Full production-shaped stack (2 stateless backend replicas)
└── .env.example
```

## Quick Start — Local Dev Mode (No Docker Required)

When MongoDB, Redis, or MinIO are not running locally and `DEV_FALLBACKS_ENABLED=true` (default in dev), the backend gracefully uses an ACID-locked in-memory store, in-process pub/sub broker, and HMAC-signed local filesystem blob store, and auto-seeds sample teams/users/tickets/observer.

> **Note:** Auto-seeded ephemeral dev credentials are printed once in the backend startup log unless you set `SEED_ADMIN_PASSWORD`, `SEED_USER_PASSWORD`, and `SEED_OBSERVER_PASSWORD` in `backend/.env`.

### 1. Backend

```powershell
cd d:\cross-team-observer\backend
py -3.13 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

### 2. Frontend

```powershell
cd d:\cross-team-observer\frontend
npm.cmd install
npm.cmd run dev
```

Open `http://localhost:5173`.

- Team Workspace: `/workspace` (sample emails: `admin@acme.internal`, `priya.nair@acme.internal`)
- Observer Console: `/observer` (sample handle: `observer@acme.internal`)

## Production-Shaped Stack (Docker Compose + TLS 1.3)

```bash
cp .env.example .env
# Edit .env with strong random secrets (e.g., openssl rand -hex 32)
bash infra/nginx/generate-dev-certs.sh
docker compose up --build -d

# Run idempotent seed against MongoDB replica set + MinIO
docker compose exec backend python -m app.seed
```

Access via `https://localhost` (HTTP redirects to HTTPS; Nginx enforces TLS 1.3 exclusively and blocks mutation verbs on `/api/observer/`).

## MongoDB Indexes

Created automatically on startup in `app/db/mongo.py`:

- `teams`: unique `(name)`
- `users`: unique `(email)`, compound `(team_id, role)`
- `tickets`: compound `(team_ids, resolved)`, `(source_team_id, target_team_id)`, `(source_team_id, resolved)`, `(target_team_id, resolved)`, `(created_at, -1)`
- `messages`: compound `(ticket_id, sent_at)`
- `observers`: unique `(name)`
- `connection_events`: `(timestamp, -1)`, `(source_team_id, target_team_id, timestamp, -1)`

## Verification & Tests

```powershell
cd d:\cross-team-observer\backend
.\.venv\Scripts\pytest -v
```

Tests verify FR-01 through FR-10, dual-plane JWT rejection, read-only Observer HTTP verb denial, proof-gated resolution, XSS extension blocking, sub-second sanitized `/ws/observer` propagation, bi-directional `/ws/chat`, and static AST isolation of Observer modules.
