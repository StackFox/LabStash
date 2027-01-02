import json
import re
import time
from pathlib import PurePath
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from redis.exceptions import RedisError
from lib.redis import redis_client as redis_client

from compressor import create_zip, stream_zip
from database import get_connection
from services.r2 import delete_object, iter_object_stream, object_exists, open_object_stream

router = APIRouter()

_attempt_counts: dict[str, list[float]] = {}
MAX_ATTEMPTS = 10
WINDOW_SECONDS = 60
_RATE_LIMITER_SWEEP_INTERVAL = 300  # prune stale entries every 5 minutes
_last_sweep = 0.0

UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)


def _check_rate_limit(code: str):
    global _last_sweep
    now = time.time()

    # Periodic cleanup of stale entries to prevent unbounded memory growth.
    if now - _last_sweep > _RATE_LIMITER_SWEEP_INTERVAL:
        _last_sweep = now
        stale = [
            key for key, attempts in _attempt_counts.items()
            if not attempts or now - attempts[-1] > WINDOW_SECONDS
        ]
        for key in stale:
            _attempt_counts.pop(key, None)

    attempts = _attempt_counts.setdefault(code, [])
    attempts[:] = [t for t in attempts if now - t < WINDOW_SECONDS]
    if len(attempts) >= MAX_ATTEMPTS:
        raise HTTPException(
            status_code=429, detail={"message": "Too many attempts", "retry_after": WINDOW_SECONDS}
        )
    attempts.append(now)


def resolve_session(conn, identifier: str):
    if UUID_PATTERN.match(identifier):
        # id — normalize to lowercase to match stored UUIDs
        return conn.execute(
            """SELECT * FROM uploads WHERE id = %s""", (identifier.lower(),)
        ).fetchone()
    # short_code
    code = identifier.strip().upper()
    _check_rate_limit(code)
    return conn.execute(
        "SELECT * FROM uploads WHERE short_code = %s", (code,)
    ).fetchone()


@router.get("/api/files/{identifier}")
async def list_files(identifier: str):
    with get_connection() as conn:
        session = resolve_session(conn, identifier)

        if session is None:
            raise HTTPException(status_code=404, detail="Not found")

        if session["expires_at"] < int(time.time()):
            raise HTTPException(status_code=410, detail="This upload has expired")

        normalized_code = identifier.strip().upper()
        cache_key = f"manifest:v1:{normalized_code}"
        manifest = None

        try:
            cached_manifest = await redis_client.get(cache_key)
            if cached_manifest:
                manifest = json.loads(cached_manifest)
        except (RedisError, json.JSONDecodeError):
            manifest = None

        if manifest is None:
            files = conn.execute(
                "SELECT id, original_filename, size_bytes FROM files WHERE upload_id = %s",
                (session["id"],),
            ).fetchall()

            manifest = {
                "files": [
                    {
                        "file_id": row["id"],
                        "filename": row["original_filename"],
                        "size_bytes": row["size_bytes"],
                    }
                    for row in files
                ]
            }

            try:
                await redis_client.set(cache_key, json.dumps(manifest), ex=300)
            except RedisError:
                pass

        current = conn.execute(
            """
      SELECT download_count, max_downloads
      FROM uploads
      WHERE id = %s
      """,
            (session["id"],),
        ).fetchone()

        response_data = {
            **manifest,
            "upload_id": session["id"],
            "download_count": current["download_count"],
            "max_downloads": current["max_downloads"],
            "downloads_remaining": max(
                0,
                current["max_downloads"] - current["download_count"],
            ),
        }

    return response_data


def _resolve_storage_path(storage_path: str) -> str | None:
    if object_exists(storage_path):
        return storage_path
    # Support uploads created before storage paths were namespaced by upload.
    legacy_path = storage_path.rsplit("/", 1)[-1]
    if object_exists(legacy_path):
        return legacy_path
    return None


def _consume_download_credit(conn, upload_id: str) -> dict:
    updated = conn.execute(
        """
      UPDATE uploads
      SET download_count = download_count + 1
      WHERE id = %s
        AND download_count < max_downloads
        AND expires_at >= %s
      RETURNING download_count, max_downloads
        """,
        (upload_id, int(time.time())),
    ).fetchone()
    if updated is None:
        raise HTTPException(status_code=410, detail="Download limit reached")
    return updated


def _safe_attachment_disposition(filename: str) -> str:
    # Normalize Windows separators too, then take only the final path component.
    candidate = PurePath(filename.replace("\\", "/")).name
    # Strip control characters (CR, LF, NUL, etc.) to prevent header injection.
    cleaned = "".join(ch for ch in candidate if ord(ch) >= 32 and ord(ch) != 127).strip()
    if not cleaned or cleaned in (".", ".."):
        cleaned = "download"

    ascii_fallback = (
        cleaned.encode("ascii", "ignore")
        .decode("ascii")
        .replace('"', "_")
        .replace("\\", "_")
        .replace(";", "_")
        .strip()
    )
    if not ascii_fallback or ascii_fallback in (".", ".."):
        ascii_fallback = "download"

    if cleaned.isascii():
        return f'attachment; filename="{ascii_fallback}"'
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(cleaned, safe='')}"


@router.get("/api/download/{identifier}")
async def download_file(identifier: str):
    with get_connection() as conn:
        session = resolve_session(conn, identifier)

        if session is None:
            raise HTTPException(status_code=404, detail="Not found")

        session = conn.execute(
            "SELECT * FROM uploads WHERE id = %s FOR UPDATE",
            (session["id"],),
        ).fetchone()
        if session is None:
            raise HTTPException(status_code=404, detail="Not found")

        if session["expires_at"] < int(time.time()):
            raise HTTPException(status_code=410, detail="This upload has expired")

        file_rows = conn.execute(
            "SELECT storage_path, original_filename FROM files WHERE upload_id = %s",
            (session["id"],),
        ).fetchall()
        if not file_rows:
            raise HTTPException(status_code=404, detail="No files found for this upload")

        zip_files = []
        for row in file_rows:
            storage_path = _resolve_storage_path(row["storage_path"])
            if storage_path is None:
                raise HTTPException(
                    status_code=404,
                    detail="A file in this upload is no longer available",
                )
            zip_files.append((storage_path, row["original_filename"]))

        _consume_download_credit(conn, session["id"])

        try:
            zip_stream = create_zip(zip_files)
        except Exception:
            # Roll back the download credit and release the row lock so the
            # user isn't penalized for a zip-creation failure.
            conn.rollback()
            raise

        conn.commit()

    return StreamingResponse(
        stream_zip(zip_stream),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="labstash-{session["short_code"]}.zip"'
        },
    )


@router.get("/api/download/{identifier}/{file_id}")
async def download_single_file(identifier: str, file_id: str):
    normalized_file_id = file_id.strip().lower() if UUID_PATTERN.match(file_id.strip()) else file_id.strip()

    with get_connection() as conn:
        session = resolve_session(conn, identifier)

        if session is None:
            raise HTTPException(status_code=404, detail="Not found")

        session = conn.execute(
            "SELECT * FROM uploads WHERE id = %s FOR UPDATE",
            (session["id"],),
        ).fetchone()
        if session is None:
            raise HTTPException(status_code=404, detail="Not found")

        if session["expires_at"] < int(time.time()):
            raise HTTPException(status_code=410, detail="This upload has expired")

        file_row = conn.execute(
            "SELECT storage_path, original_filename FROM files WHERE id = %s AND upload_id = %s",
            (normalized_file_id, session["id"]),
        ).fetchone()
        if file_row is None:
            raise HTTPException(status_code=404, detail="File not found in this upload")

        storage_path = _resolve_storage_path(file_row["storage_path"])
        if storage_path is None:
            raise HTTPException(
                status_code=404,
                detail="This file is no longer available",
            )

        _consume_download_credit(conn, session["id"])

        try:
            body = open_object_stream(storage_path)
        except Exception:
            # Roll back the download credit and release the row lock if R2 fails.
            conn.rollback()
            raise

        conn.commit()

    return StreamingResponse(
        iter_object_stream(body),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": _safe_attachment_disposition(file_row["original_filename"])
        },
    )
