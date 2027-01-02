import asyncio
import time
from unittest.mock import Mock, patch

import pytest
from fastapi import HTTPException

from routes.download import _safe_attachment_disposition, download_file, download_single_file


class ConnectionContext:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def make_single_download_connection(locked_session, file_row, updated_session):
    connection = Mock()
    lock_result = Mock()
    lock_result.fetchone.return_value = locked_session
    file_result = Mock()
    file_result.fetchone.return_value = file_row
    update_result = Mock()
    update_result.fetchone.return_value = updated_session
    connection.execute.side_effect = [lock_result, file_result, update_result]
    return connection


def run_single_download(identifier: str, file_id: str):
    return asyncio.run(download_single_file(identifier, file_id))


async def _collect_stream(response) -> bytes:
    chunks = []
    async for chunk in response.body_iterator:
        chunks.append(chunk)
    return b"".join(chunks)


def test_single_file_download_streams_and_increments_once():
    now = int(time.time())
    session = {"id": "upload-1", "short_code": "ABC-234-XYZ", "expires_at": now + 60}
    file_row = {"storage_path": "upload-1/file-1", "original_filename": "report.pdf"}
    connection = make_single_download_connection(
        session,
        file_row,
        {"download_count": 1, "max_downloads": 3},
    )

    body = Mock()
    body.iter_chunks.return_value = [b"hello ", b"world"]

    with patch("routes.download.get_connection", return_value=ConnectionContext(connection)), patch(
        "routes.download.resolve_session", return_value=session
    ), patch("routes.download.object_exists", return_value=True), patch(
        "routes.download.open_object_stream", return_value=body
    ) as open_stream, patch("routes.download.time.time", return_value=now):
        response = run_single_download("ABC-234-XYZ", "file-1")
        payload = asyncio.run(_collect_stream(response))

    assert payload == b"hello world"
    assert response.media_type == "application/octet-stream"
    assert response.headers["content-disposition"] == 'attachment; filename="report.pdf"'
    open_stream.assert_called_once_with("upload-1/file-1")
    body.close.assert_called_once_with()
    assert connection.execute.call_args_list[0].args == (
        "SELECT * FROM uploads WHERE id = %s FOR UPDATE",
        ("upload-1",),
    )
    assert connection.execute.call_args_list[1].args == (
        "SELECT storage_path, original_filename FROM files WHERE id = %s AND upload_id = %s",
        ("file-1", "upload-1"),
    )
    connection.commit.assert_called_once_with()


def test_single_file_download_rejects_cross_upload_or_missing_file_without_consuming_credit():
    now = int(time.time())
    session = {"id": "upload-1", "short_code": "ABC-234-XYZ", "expires_at": now + 60}
    connection = make_single_download_connection(session, None, None)

    with patch("routes.download.get_connection", return_value=ConnectionContext(connection)), patch(
        "routes.download.resolve_session", return_value=session
    ), patch("routes.download.time.time", return_value=now):
        with pytest.raises(HTTPException) as error:
            run_single_download("ABC-234-XYZ", "other-upload-file")

    assert error.value.status_code == 404
    assert connection.execute.call_count == 2
    assert not any("UPDATE uploads" in call.args[0] for call in connection.execute.call_args_list)
    connection.commit.assert_not_called()


def test_single_file_download_rejects_missing_upload():
    connection = Mock()

    with patch("routes.download.get_connection", return_value=ConnectionContext(connection)), patch(
        "routes.download.resolve_session", return_value=None
    ):
        with pytest.raises(HTTPException) as error:
            run_single_download("MISSING", "file-1")

    assert error.value.status_code == 404
    connection.commit.assert_not_called()


def test_single_file_download_rejects_expired_upload():
    now = int(time.time())
    session = {"id": "upload-1", "short_code": "ABC-234-XYZ", "expires_at": now - 10}
    connection = make_single_download_connection(session, None, None)

    with patch("routes.download.get_connection", return_value=ConnectionContext(connection)), patch(
        "routes.download.resolve_session", return_value=session
    ), patch("routes.download.time.time", return_value=now):
        with pytest.raises(HTTPException) as error:
            run_single_download("ABC-234-XYZ", "file-1")

    assert error.value.status_code == 410
    assert error.value.detail == "This upload has expired"
    assert connection.execute.call_count == 1
    connection.commit.assert_not_called()


def test_single_file_download_rejects_exhausted_limit():
    now = int(time.time())
    session = {"id": "upload-1", "short_code": "ABC-234-XYZ", "expires_at": now + 60}
    file_row = {"storage_path": "upload-1/file-1", "original_filename": "report.pdf"}
    connection = make_single_download_connection(session, file_row, None)

    with patch("routes.download.get_connection", return_value=ConnectionContext(connection)), patch(
        "routes.download.resolve_session", return_value=session
    ), patch("routes.download.object_exists", return_value=True), patch(
        "routes.download.open_object_stream"
    ) as open_stream, patch("routes.download.time.time", return_value=now):
        with pytest.raises(HTTPException) as error:
            run_single_download("ABC-234-XYZ", "file-1")

    assert error.value.status_code == 410
    assert error.value.detail == "Download limit reached"
    open_stream.assert_not_called()
    connection.commit.assert_not_called()


def test_single_file_download_concurrent_last_credit_allows_only_one():
    now = int(time.time())
    state = {"download_count": 0, "max_downloads": 1, "expires_at": now + 60}

    def make_atomic_connection():
        connection = Mock()

        def execute(sql, params=()):
            result = Mock()
            if "FOR UPDATE" in sql:
                result.fetchone.return_value = {
                    "id": "upload-1",
                    "short_code": "ABC-234-XYZ",
                    **state,
                }
            elif "FROM files" in sql:
                result.fetchone.return_value = {
                    "storage_path": "upload-1/file-1",
                    "original_filename": "notes.txt",
                }
            elif "UPDATE uploads" in sql:
                if state["download_count"] < state["max_downloads"]:
                    state["download_count"] += 1
                    result.fetchone.return_value = {
                        "download_count": state["download_count"],
                        "max_downloads": state["max_downloads"],
                    }
                else:
                    result.fetchone.return_value = None
            return result

        connection.execute.side_effect = execute
        return connection

    conn1 = make_atomic_connection()
    conn2 = make_atomic_connection()
    body = Mock()
    body.iter_chunks.return_value = [b"data"]

    with patch(
        "routes.download.get_connection",
        side_effect=[ConnectionContext(conn1), ConnectionContext(conn2)],
    ), patch(
        "routes.download.resolve_session",
        return_value={"id": "upload-1", "expires_at": now + 60},
    ), patch("routes.download.object_exists", return_value=True), patch(
        "routes.download.open_object_stream", return_value=body
    ), patch("routes.download.time.time", return_value=now):
        first_response = run_single_download("ABC-234-XYZ", "file-1")
        with pytest.raises(HTTPException) as second_error:
            run_single_download("ABC-234-XYZ", "file-1")

    assert first_response.status_code == 200
    assert second_error.value.status_code == 410
    assert state["download_count"] == 1


def test_single_file_download_r2_failure_rolls_back_credit():
    now = int(time.time())
    session = {"id": "upload-1", "short_code": "ABC-234-XYZ", "expires_at": now + 60}
    file_row = {"storage_path": "upload-1/file-1", "original_filename": "report.pdf"}
    connection = make_single_download_connection(
        session,
        file_row,
        {"download_count": 1, "max_downloads": 2},
    )

    with patch("routes.download.get_connection", return_value=ConnectionContext(connection)), patch(
        "routes.download.resolve_session", return_value=session
    ), patch("routes.download.object_exists", return_value=True), patch(
        "routes.download.open_object_stream", side_effect=RuntimeError("R2 unavailable")
    ), patch("routes.download.time.time", return_value=now):
        with pytest.raises(RuntimeError, match="R2 unavailable"):
            run_single_download("ABC-234-XYZ", "file-1")

    connection.rollback.assert_called_once_with()
    connection.commit.assert_not_called()


def test_single_file_download_supports_legacy_storage_path():
    now = int(time.time())
    session = {"id": "upload-1", "short_code": "ABC-234-XYZ", "expires_at": now + 60}
    file_row = {"storage_path": "upload-1/file-1", "original_filename": "legacy.txt"}
    connection = make_single_download_connection(
        session,
        file_row,
        {"download_count": 1, "max_downloads": 1},
    )
    body = Mock()
    body.iter_chunks.return_value = [b"legacy"]

    with patch("routes.download.get_connection", return_value=ConnectionContext(connection)), patch(
        "routes.download.resolve_session", return_value=session
    ), patch("routes.download.object_exists", side_effect=[False, True]), patch(
        "routes.download.open_object_stream", return_value=body
    ) as open_stream, patch("routes.download.time.time", return_value=now):
        response = run_single_download("ABC-234-XYZ", "file-1")
        payload = asyncio.run(_collect_stream(response))

    assert payload == b"legacy"
    open_stream.assert_called_once_with("file-1")


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        ("report.pdf", 'attachment; filename="report.pdf"'),
        ("../../etc/passwd", 'attachment; filename="passwd"'),
        (r"C:\secret\notes.txt", 'attachment; filename="notes.txt"'),
        ('bad"\r\n;name.txt', 'attachment; filename="bad__name.txt"'),
        ("..", 'attachment; filename="download"'),
        ("résumé.pdf", "attachment; filename=\"rsum.pdf\"; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf"),
    ],
)
def test_safe_attachment_disposition(raw_name, expected):
    assert _safe_attachment_disposition(raw_name) == expected


def test_zip_download_regression():
    now = int(time.time())
    session = {"id": "upload-1", "short_code": "ABC-234-XYZ", "expires_at": now + 60}
    connection = Mock()
    lock_result = Mock()
    lock_result.fetchone.return_value = session
    files_result = Mock()
    files_result.fetchall.return_value = [
        {"storage_path": "upload-1/file-1", "original_filename": "a.txt"},
        {"storage_path": "upload-1/file-2", "original_filename": "b.txt"},
    ]
    update_result = Mock()
    update_result.fetchone.return_value = {"download_count": 1, "max_downloads": 2}
    connection.execute.side_effect = [lock_result, files_result, update_result]

    with patch("routes.download.get_connection", return_value=ConnectionContext(connection)), patch(
        "routes.download.resolve_session", return_value=session
    ), patch("routes.download.object_exists", return_value=True), patch(
        "routes.download.create_zip", return_value=Mock(name="zip_stream")
    ) as create_zip, patch("routes.download.stream_zip", return_value=iter([b"zip-bytes"])), patch(
        "routes.download.time.time", return_value=now
    ):
        response = asyncio.run(download_file("ABC-234-XYZ"))

    assert response.media_type == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="labstash-ABC-234-XYZ.zip"'
    create_zip.assert_called_once_with(
        [("upload-1/file-1", "a.txt"), ("upload-1/file-2", "b.txt")]
    )
    connection.commit.assert_called_once_with()
