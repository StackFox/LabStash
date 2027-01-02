import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database import init_db, get_connection
from routes import upload, download, delete_now
from scheduler import reconcile_pending_deletions, schedule_deletion
from config import (
    R2_ACCESS_KEY,
    R2_ACCOUNT_ID,
    R2_BUCKET_NAME,
    R2_ENDPOINT_URL,
    R2_SECRET_KEY,
)

logger = logging.getLogger(__name__)

CLEANUP_INTERVAL_SECONDS = 15 * 60  # check for expired files every 15 minutes

# (env var name, value) for everything the storage client needs. Checked once
# at startup so a misconfigured deployment fails loudly instead of on the
# first upload.
_STORAGE_SETTINGS = (
    ("R2_ACCOUNT_ID (or R2_ENDPOINT_URL)", R2_ACCOUNT_ID or R2_ENDPOINT_URL),
    ("R2_ACCESS_KEY_ID", R2_ACCESS_KEY),
    ("R2_SECRET_ACCESS_KEY", R2_SECRET_KEY),
    ("R2_BUCKET_NAME", R2_BUCKET_NAME),
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs once when the server starts up.
    missing_storage = [name for name, value in _STORAGE_SETTINGS if not value]
    if missing_storage:
        logger.warning(
            "Missing storage config: %s — uploads/downloads will fail until "
            "they are set (backend/.env for local runs, the `environment` "
            "block in docker-compose.yaml for containers).",
            ", ".join(missing_storage),
        )
    init_db()
    reconcile_pending_deletions()
    # Periodic sweep for expired files that may have been missed by the
    # in-memory scheduler tasks (e.g. after a crash or restart gap).
    async def _periodic_cleanup():
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
            try:
                with get_connection() as conn:
                    now = int(time.time())
                    expired = conn.execute(
                        "SELECT id, expires_at FROM uploads WHERE expires_at < %s",
                        (now,),
                    ).fetchall()
                for row in expired:
                    schedule_deletion(row["id"], row["expires_at"])
            except Exception:
                logger.warning("Periodic cleanup sweep failed", exc_info=True)
    asyncio.create_task(_periodic_cleanup())
    yield

app = FastAPI(
    title="LabStash API", 
    lifespan=lifespan
)

# CORS origins: comma-separated env var, defaults to allow all for dev.
_cors_env = os.getenv("CORS_ORIGINS", "")
_allowed_origins = [o.strip() for o in _cors_env.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(upload.router)
app.include_router(download.router)
app.include_router(delete_now.router)


@app.get("/")
async def root():
    return {"status": "ok"}


@app.get("/health")
async def health():
    # Liveness probe target — something on the host polls this every ~40s.
    return {"status": "ok"}
