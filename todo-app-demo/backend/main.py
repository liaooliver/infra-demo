from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import suppress
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from minio import Minio
from minio.error import S3Error

DB_PATH = Path(os.environ.get("APP_DB_PATH", "/app/data/todos.db"))
MINIO_ENDPOINT = os.environ.get("MINIO_ENDPOINT", "http://minio-service.default.svc.cluster.local:3900")
MINIO_ACCESS_KEY = os.environ.get("MINIO_ACCESS_KEY", "admin")
MINIO_SECRET_KEY = os.environ.get("MINIO_SECRET_KEY", "supersecret123")
MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "todo-images")
MINIO_REGION = os.environ.get("MINIO_REGION", "garage")

app = FastAPI(title="TodoList Demo API", version="1.0.0")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with connect_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                image_url TEXT NOT NULL,
                object_name TEXT NOT NULL,
                content_type TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def minio_client() -> Minio:
    parsed = urlparse(MINIO_ENDPOINT)
    endpoint = parsed.netloc if parsed.netloc else parsed.path
    secure = parsed.scheme == "https"
    return Minio(endpoint, access_key=MINIO_ACCESS_KEY, secret_key=MINIO_SECRET_KEY, secure=secure, region=MINIO_REGION)


def ensure_bucket(client: Minio) -> None:
    if not client.bucket_exists(MINIO_BUCKET):
        client.make_bucket(MINIO_BUCKET)


@app.on_event("startup")
def startup() -> None:
    init_db()
    ensure_bucket(minio_client())


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/todos")
def list_todos() -> list[dict[str, str | int]]:
    with connect_db() as conn:
        rows = conn.execute(
            """
            SELECT id, title, image_url, created_at
            FROM todos
            ORDER BY id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/todos", status_code=201)
def create_todo(title: Annotated[str, Form(min_length=1)], image: Annotated[UploadFile, File()]) -> dict[str, str | int]:
    if not image.content_type or not image.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="請上傳圖片檔案")

    extension = Path(image.filename or "upload").suffix or ".bin"
    object_name = f"{uuid.uuid4().hex}{extension}"
    client = minio_client()

    try:
        ensure_bucket(client)
        client.put_object(
            MINIO_BUCKET,
            object_name,
            image.file,
            length=-1,
            part_size=10 * 1024 * 1024,
            content_type=image.content_type,
        )
    except S3Error as exc:
        raise HTTPException(status_code=502, detail=f"MinIO 上傳失敗：{exc}") from exc

    created_at = utc_now()
    with connect_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO todos (title, image_url, object_name, content_type, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (title, "", object_name, image.content_type, created_at),
        )
        todo_id = cursor.lastrowid
        image_url = f"/api/todos/{todo_id}/image"
        conn.execute("UPDATE todos SET image_url = ? WHERE id = ?", (image_url, todo_id))
        conn.commit()

    return {"id": todo_id, "title": title, "image_url": image_url, "created_at": created_at}


@app.get("/todos/{todo_id}/image")
def get_todo_image(todo_id: int) -> StreamingResponse:
    with connect_db() as conn:
        row = conn.execute(
            "SELECT object_name, content_type FROM todos WHERE id = ?",
            (todo_id,),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="找不到圖片")

    response = None
    try:
        response = minio_client().get_object(MINIO_BUCKET, row["object_name"])
        data = response.read()
    except S3Error as exc:
        raise HTTPException(status_code=502, detail=f"MinIO 讀取失敗：{exc}") from exc
    finally:
        if response is not None:
            with suppress(Exception):
                response.close()
                response.release_conn()

    return StreamingResponse(BytesIO(data), media_type=row["content_type"])
