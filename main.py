from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import ansible_runner
import yaml
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from kubernetes import config, dynamic
from kubernetes.client import ApiException
from kubernetes.dynamic.exceptions import NotFoundError
from pydantic import BaseModel
from starlette.requests import Request

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "deployer.db"
KUBECONFIG_PATH = BASE_DIR / "kubeconfig"
RUNTIME_INVENTORY_PATH = BASE_DIR / "runtime_hosts.ini"
ANSIBLE_HOME = BASE_DIR / ".ansible"
ANSIBLE_TMP = ANSIBLE_HOME / "tmp"
VENV_BIN = BASE_DIR / ".venv" / "bin"

app = FastAPI(title="Local Deployer POC", version="1.0.0")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
db_lock = threading.Lock()


class InitEnvRequest(BaseModel):
    ip: str


class DeployTodoRequest(BaseModel):
    version: str = "v1.0"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with db_lock, db_connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS host_status (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                ip TEXT NOT NULL,
                status TEXT NOT NULL,
                message TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS deploy_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                version TEXT NOT NULL,
                result TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO host_status (id, ip, status, message, updated_at)
            VALUES (1, '', 'not_initialized', '尚未初始化', ?)
            """,
            (utc_now(),),
        )
        conn.commit()


def set_host_status(ip: str, status: str, message: str = "") -> None:
    with db_lock, db_connect() as conn:
        conn.execute(
            """
            INSERT INTO host_status (id, ip, status, message, updated_at)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                ip = excluded.ip,
                status = excluded.status,
                message = excluded.message,
                updated_at = excluded.updated_at
            """,
            (ip, status, message, utc_now()),
        )
        conn.commit()


def add_deploy_log(version: str, result: str, message: str) -> None:
    with db_lock, db_connect() as conn:
        conn.execute(
            """
            INSERT INTO deploy_logs (version, result, message, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (version, result, message, utc_now()),
        )
        conn.commit()


def get_dashboard_data() -> dict[str, Any]:
    with db_lock, db_connect() as conn:
        host = conn.execute("SELECT ip, status, message, updated_at FROM host_status WHERE id = 1").fetchone()
        logs = conn.execute(
            """
            SELECT id, version, result, message, created_at
            FROM deploy_logs
            ORDER BY id DESC
            LIMIT 30
            """
        ).fetchall()

    host_dict = dict(host) if host else {
        "ip": "",
        "status": "not_initialized",
        "message": "尚未初始化",
        "updated_at": utc_now(),
    }
    return {"host": host_dict, "deploy_logs": [dict(row) for row in logs]}


def write_runtime_inventory(ip: str) -> None:
    ansible_user = os.environ.get("TARGET_SSH_USER", "ubuntu")
    private_key = os.environ.get("TARGET_SSH_KEY", "")
    key_part = f" ansible_ssh_private_key_file={private_key}" if private_key else ""
    RUNTIME_INVENTORY_PATH.write_text(
        "\n".join(
            [
                "[target]",
                f"target-vm ansible_host={ip} ansible_user={ansible_user} ansible_python_interpreter=/usr/bin/python3{key_part}",
                "",
                "[target:vars]",
                "ansible_ssh_common_args='-o StrictHostKeyChecking=no'",
                "",
            ]
        ),
        encoding="utf-8",
    )


def load_kubernetes_client() -> dynamic.DynamicClient:
    if not KUBECONFIG_PATH.exists():
        raise RuntimeError("找不到 kubeconfig，請先完成環境初始化")
    api_client = config.new_client_from_config(config_file=str(KUBECONFIG_PATH))
    return dynamic.DynamicClient(api_client)


def apply_manifest_file(path: Path, image_tag: str | None = None) -> None:
    dyn_client = load_kubernetes_client()
    with path.open("r", encoding="utf-8") as file:
        documents = [doc for doc in yaml.safe_load_all(file) if doc]

    for document in documents:
        if image_tag and document.get("kind") == "Deployment":
            deployment_name = document.get("metadata", {}).get("name")
            containers = document["spec"]["template"]["spec"].get("containers", [])
            for container in containers:
                if deployment_name == "todo-backend" and container.get("name") == "todo-backend":
                    container["image"] = f"todo-backend:{image_tag}"
                if deployment_name == "todo-frontend" and container.get("name") == "todo-frontend":
                    container["image"] = f"todo-frontend:{image_tag}"

        api_version = document["apiVersion"]
        kind = document["kind"]
        metadata = document.setdefault("metadata", {})
        name = metadata["name"]
        namespace = metadata.get("namespace")
        resource = dyn_client.resources.get(api_version=api_version, kind=kind)

        try:
            if getattr(resource, "namespaced", False):
                resource.get(name=name, namespace=namespace)
                resource.patch(body=document, name=name, namespace=namespace, content_type="application/merge-patch+json")
            else:
                resource.get(name=name)
                resource.patch(body=document, name=name, content_type="application/merge-patch+json")
        except NotFoundError:
            if getattr(resource, "namespaced", False):
                resource.create(body=document, namespace=namespace)
            else:
                resource.create(body=document)


def run_ansible_init(ip: str) -> None:
    set_host_status(ip, "initializing", "正在安裝 K3s 並取回 kubeconfig")
    write_runtime_inventory(ip)
    ANSIBLE_TMP.mkdir(parents=True, exist_ok=True)
    envvars = {
        "ANSIBLE_HOME": str(ANSIBLE_HOME),
        "ANSIBLE_LOCAL_TEMP": str(ANSIBLE_TMP),
        "ANSIBLE_REMOTE_TEMP": "/tmp/.ansible-ubuntu",
        "PATH": f"{VENV_BIN}:{os.environ.get('PATH', '')}",
    }
    result = ansible_runner.run(
        private_data_dir=str(BASE_DIR),
        playbook=str(BASE_DIR / "init_k8s.yml"),
        inventory=str(RUNTIME_INVENTORY_PATH),
        envvars=envvars,
        quiet=True,
    )

    if result.rc != 0:
        message = f"Ansible 初始化失敗，狀態碼 {result.rc}"
        set_host_status(ip, "failed", message)
        return

    try:
        # 註：status 值維持 'deploying_minio' / 'k8s_and_minio_ready' 不變，
        # 因為它被 /api/deploy-todo-app 用作 gating 條件；僅訊息文字改為 Garage。
        set_host_status(ip, "deploying_minio", "K3s 已就緒，正在部署 Garage 物件儲存")
        apply_manifest_file(BASE_DIR / "deploy_minio.yml")
        set_host_status(ip, "k8s_and_minio_ready", "K3s 與 Garage 物件儲存已完成部署")
    except (ApiException, RuntimeError, yaml.YAMLError) as exc:
        set_host_status(ip, "failed", f"Garage 部署失敗：{exc}")


def apply_todo_manifests(version: str) -> str:
    manifest_dir = BASE_DIR / "todo-app-demo" / "k8s-manifests"
    manifest_files = [
        manifest_dir / "todo-namespace.yaml",
        manifest_dir / "todo-backend.yaml",
        manifest_dir / "todo-frontend.yaml",
    ]

    for manifest_file in manifest_files:
        if not manifest_file.exists():
            raise RuntimeError(f"找不到部署檔案：{manifest_file}")

    for manifest_file in manifest_files:
        apply_manifest_file(manifest_file, image_tag=version)

    return f"版本 {version} 已送出到 K3s，前端服務將暴露於 NodePort 30080"


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/api/init-env")
def init_env(payload: InitEnvRequest, background_tasks: BackgroundTasks) -> dict[str, str]:
    ip = payload.ip.strip()
    if not ip or len(ip) > 64:
        raise HTTPException(status_code=400, detail="請提供目標機器 IP")

    set_host_status(ip, "queued", "初始化工作已排入背景執行")
    background_tasks.add_task(run_ansible_init, ip)
    return {"status": "queued", "message": "初始化已開始"}


@app.post("/api/deploy-todo-app")
def deploy_todo_app(payload: DeployTodoRequest) -> dict[str, str]:
    version = payload.version.strip()
    if not version or len(version) > 32:
        raise HTTPException(status_code=400, detail="請提供有效版本號")

    dashboard = get_dashboard_data()
    host_status = dashboard["host"]["status"]
    if host_status != "k8s_and_minio_ready":
        raise HTTPException(status_code=409, detail="環境尚未就緒，請先完成初始化")

    try:
        message = apply_todo_manifests(version)
        add_deploy_log(version, "success", message)
        return {"result": "success", "message": message}
    except Exception as exc:
        message = f"部署失敗：{exc}"
        add_deploy_log(version, "failed", message)
        raise HTTPException(status_code=500, detail=message) from exc


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    return get_dashboard_data()
