# Contributing to LabStash

Thanks for your interest in contributing! This guide covers everything you need to get started.

## Security Warning

> **Never commit real credentials.** `backend/.env` is gitignored and must stay
> that way — do not force-add it, and do not paste live Cloudflare R2, Upstash
> Redis or Neon PostgreSQL secrets into any file that will be committed.
> Copy `backend/.env.example` to `backend/.env` and fill in your own values.
>
> If you find real credentials in the repository, rotate them immediately and
> report it to the maintainers.

## Project Overview

LabStash is a temporary file-sharing service built for computer labs. Users upload files without an account, get a short code (like `ABC-234-XYZ`) and QR code, then download them later. Files auto-expire and have a download limit.

**Architecture:**

```
┌─────────────┐     API calls      ┌──────────────────┐
│  Next.js     │ ────────────────── │  FastAPI backend  │
│  (Vercel)    │                    │  (Render)         │
└─────────────┘                    └────────┬─────────┘
                                            │
                              ┌─────────────┼─────────────┐
                              │             │             │
                        ┌─────▼─────┐ ┌─────▼─────┐ ┌────▼────┐
                        │ PostgreSQL │ │ Cloudflare │ │  Redis  │
                        │ (Neon)     │ │ R2 (S3)   │ │(Upstash)│
                        └───────────┘ └───────────┘ └─────────┘
```

## Prerequisites

- **Backend**: Python 3.14+, [uv](https://docs.astral.sh/uv/)
- **Frontend**: [Bun](https://bun.sh/) (v1.3+)
- **Local services**: Docker + Docker Compose (Redis, PostgreSQL, MinIO)

## Local Development Setup

You have two options: the full Docker stack, or running the app processes
yourself (recommended while developing, for hot reload).

### Option A — full stack in Docker

```bash
docker compose up -d --build
```

This starts everything the app needs:

| Service   | Port (host)          | Purpose                                  |
|-----------|----------------------|------------------------------------------|
| `frontend`| `3000`               | Next.js app                              |
| `api`     | `8000`               | FastAPI backend                          |
| `db`      | `5432` (loopback)    | PostgreSQL (replaces Neon locally)       |
| `minio`   | `9000`/`9001` (loopback) | S3-compatible storage (replaces R2 locally) |
| `redis`   | `6379` (loopback)    | Redis (replaces Upstash locally)         |

Storage and database endpoints are wired up for you by compose
(`R2_ENDPOINT_URL=http://minio:9000`, `NEON_DB_URL` pointing at the `db`
service), so **no `backend/.env` is required for Option A** — `env_file` is
optional. Create one only if you want to override something.

Useful commands:

```bash
docker compose ps            # service status + health
docker compose logs -f api   # backend logs
docker compose down          # stop (data persists in named volumes)
docker compose down -v       # stop and wipe data
```

### Option B — run the processes yourself

#### 1. Start the backing services

```bash
docker compose up -d redis db minio minio-init
```

#### 2. Backend

```bash
cd backend
cp .env.example .env    # fill in your own credentials
uv sync
uv run uvicorn main:app --reload
```

Point `.env` at the containers you just started:

```
NEON_DB_URL=postgresql://postgres:labstash@localhost:5432/labstash-file-manifest
REDIS_URL=redis://localhost:6379/0
R2_ENDPOINT_URL=http://localhost:9000
R2_ACCESS_KEY_ID=r2admin
R2_SECRET_ACCESS_KEY=r2password
R2_BUCKET_NAME=labstash-files
```

Server runs at `http://localhost:8000`. Interactive API docs at `/docs`.
Liveness probe at `/health`.

#### 3. Frontend

```bash
cd frontend
bun install
bun dev
```

App runs at `http://localhost:3000`.

> **Use Bun, not npm.** `bun.lock` is the only frontend lockfile. Do not
> generate a `package-lock.json` — `bun install --frozen-lockfile` (used by the
> Docker build) must stay the single source of truth.

## Project Structure

```
labstash/
├── backend/          # FastAPI API server
│   ├── routes/       # API endpoint handlers
│   ├── services/     # External service clients (R2)
│   ├── lib/          # Shared utilities (Redis)
│   ├── tests/        # Pytest test suite
│   └── .env.example  # Template for local credentials (copy to .env)
├── frontend/         # Next.js App Router frontend
│   ├── app/          # Pages and routes
│   ├── components/   # React components
│   ├── lib/api/      # API client functions
│   └── types/        # TypeScript interfaces
├── docker-compose.yaml  # Local Redis, PostgreSQL, MinIO, api, frontend
```

## Database Schema

Two tables in PostgreSQL:

- **`uploads`** — one row per upload session (id, short_code, expiry, download limits)
- **`files`** — one row per file (references upload, stores R2 path and metadata)

See `backend/README.md` for the full schema and indexes.

## Making Changes

### Branch Naming

Use descriptive branch names:

```
feat/add-bulk-download
fix/rate-limit-overflow
docs/update-api-reference
```

### Backend Changes

1. Create a branch from `main`
2. Make your changes in `backend/`
3. Run tests: `cd backend && uv run pytest tests/ -v`
4. Ensure the dev server starts without errors (`curl http://localhost:8000/health`)

### Frontend Changes

1. Create a branch from `main`
2. Make your changes in `frontend/`
3. Run the linter: `cd frontend && bun lint`
4. Verify the page renders correctly in the browser

If you add or upgrade a frontend dependency, commit the updated `bun.lock`
alongside `package.json`.

### Commit Messages

Follow conventional commits:

```
feat: add bulk download endpoint
fix: handle expired uploads in cleanup sweep
docs: add API reference to README
refactor: extract rate limiter into separate module
```

## Code Style

### Python (Backend)

- Follow existing patterns — the codebase uses dictionary-style DB rows (`conn["column"]`)
- Use `get_connection()` as a context manager for DB access
- Handle errors explicitly in route handlers (raise `HTTPException` with appropriate status codes)
- Tests use `unittest.mock.patch` — follow the existing test patterns in `tests/`

### TypeScript (Frontend)

- ESLint with `eslint-config-next` — run `bun lint` before pushing
- Components use `'use client'` directive where state/effects are needed
- API functions live in `lib/api/` and throw `DownloadApiError` for error handling
- Use explicit status state machines (not scattered booleans) for complex UI states

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/upload` | Upload files |
| `GET` | `/api/files/{id}` | List files (manifest) |
| `GET` | `/api/download/{id}` | Download as ZIP |
| `DELETE` | `/api/delete/{id}` | Delete upload |

Short codes are rate-limited to 10 requests per 60 seconds. See `backend/README.md` for full details.

## Before Submitting a Pull Request

> **New contributors: please ask for an issue to be assigned to you before submitting a PR.**

Do not open a pull request out of the blue. Instead, open or comment on an existing issue and ask a maintainer to assign it to you first. Once assigned, feel free to implement the fix or feature and submit your PR referencing the issue number.

**Why this matters:** Without prior discussion, multiple people may independently work on the same issue, leading to duplicated effort. It also increases the risk of merging changes that don't align with the project's direction or architecture. Assigning issues ensures one person owns each task and maintainers can provide guidance before code is written.

## Open Issues

Check the repository issues for tasks labeled `good first issue` or `help wanted`.

## Found a bug?

You're welcome to open an issue with an appropriate label.

> Note: You cannot submit a PR for an issue that was opened by you.


## Questions?

Open a GitHub issue or reach out to the maintainers.
