import asyncio
from io import BytesIO
from unittest.mock import Mock, call, patch

import pytest
from fastapi import HTTPException, UploadFile

from routes.upload import upload_files


@pytest.fixture
def services():
    with (
        patch("routes.upload.get_connection") as connect,
        patch("routes.upload.upload_bytes") as put,
        patch("routes.upload.delete_object") as delete,
        patch("routes.upload.schedule_deletion") as schedule,
    ):
        conn = connect.return_value.__enter__.return_value
        conn.execute.return_value.fetchone.return_value = None
        yield connect, conn, put, delete, schedule


def run_upload(*names):
    files = [UploadFile(BytesIO(b"data"), filename=name) for name in names]
    return asyncio.run(upload_files(files, max_downloads=1, expiry_seconds=300))


@pytest.mark.parametrize("filename", [None, "", "   "])
def test_invalid_filename_rejected_before_any_upload(services, filename):
    connect, _, put, _, schedule = services
    with pytest.raises(HTTPException) as error:
        run_upload("valid.txt", filename)

    assert error.value.status_code == 422
    put.assert_not_called()
    connect.assert_not_called()
    schedule.assert_not_called()


def test_upload_timeout_cleans_all_attempted_keys_despite_delete_failure(services, caplog):
    connect, _, put, delete, schedule = services
    timeout = TimeoutError("write timed out")
    put.side_effect = [None, None, timeout]
    delete.side_effect = [RuntimeError("delete failed"), None, None]

    with pytest.raises(TimeoutError) as error:
        run_upload("a", "b", "c")

    assert error.value is timeout
    assert put.call_count == 3
    keys = [c.kwargs["object_key"] for c in put.call_args_list]
    assert delete.call_args_list == [call(key) for key in keys]
    assert keys[0] in caplog.text
    connect.assert_not_called()
    schedule.assert_not_called()


@pytest.mark.parametrize("failure", ["connect", "insert", "commit"])
def test_database_failure_cleans_all_uploaded_keys(services, failure):
    connect, conn, put, delete, schedule = services
    original = RuntimeError(failure)
    if failure == "connect":
        connect.side_effect = original
    elif failure == "insert":
        def execute(sql, params):
            if "INSERT INTO files" in sql:
                raise original
            return conn.execute.return_value

        conn.execute.side_effect = execute
    else:
        conn.commit.side_effect = original
        conn.rollback.side_effect = RuntimeError("connection lost")

    with pytest.raises(RuntimeError) as error:
        run_upload("a", "b")

    assert error.value is original
    assert put.call_count == 2
    assert delete.call_args_list == [call(c.kwargs["object_key"]) for c in put.call_args_list]
    if failure != "connect":
        conn.rollback.assert_called_once_with()
    schedule.assert_not_called()


def test_uploads_before_connecting_and_schedules_after_commit(services):
    connect, conn, put, delete, schedule = services
    events = Mock()
    events.attach_mock(put, "put")
    events.attach_mock(connect, "connect")
    events.attach_mock(conn.commit, "commit")
    events.attach_mock(schedule, "schedule")

    inputs = [("Report 1.pdf", b"pdf"), ("notes.txt", b"hello world")]
    files = [UploadFile(BytesIO(data), filename=name) for name, data in inputs]
    result = asyncio.run(upload_files(files, max_downloads=2, expiry_seconds=300))

    inserts = conn.execute.call_args_list
    upload_rows = [c.args[1] for c in inserts if "INSERT INTO uploads" in c.args[0]]
    assert upload_rows == [
        (result.id, result.short_code, result.expires_at - 300, result.expires_at, 2)
    ]
    file_rows = [c.args[1] for c in inserts if "INSERT INTO files" in c.args[0]]
    for row, write, (name, data) in zip(file_rows, put.call_args_list, inputs, strict=True):
        key = write.kwargs["object_key"]
        upload_id, file_id = key.split("/")
        assert upload_id == result.id
        assert write.kwargs["data"] == data
        assert row == (file_id, result.id, key, name, len(data))

    assert [c[0] for c in events.method_calls] == ["put", "put", "connect", "commit", "schedule"]
    schedule.assert_called_once_with(result.id, result.expires_at)
    delete.assert_not_called()


def test_connection_exit_failure_does_not_delete_committed_files(services):
    connect, conn, _, delete, _ = services
    connect.return_value.__exit__.side_effect = RuntimeError("pool release failed")

    with pytest.raises(RuntimeError, match="pool release failed"):
        run_upload("a")

    conn.commit.assert_called_once_with()
    delete.assert_not_called()
