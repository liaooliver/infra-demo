# 地端網頁自動化部署工具 POC

這個專案提供一套雙網頁、雙系統的 POC：

- Control Plane：在 MacOS 開發者主機執行 FastAPI Dashboard、SQLite、Ansible 與 Kubernetes SDK。
- Data Plane：在 Multipass VM 內執行 K3s、Garage 物件儲存（取代 MinIO），以及被部署的 TodoList 業務應用。

## 系統架構圖

```
┌─────────────────────────────────────────────────────────────────────┐
│  MacOS 開發者主機（Control Plane）                                    │
│                                                                     │
│  ┌─────────────────────────────────┐                                │
│  │  瀏覽器 http://localhost:8000   │                                │
│  └────────────────┬────────────────┘                                │
│                   │ HTTP                                             │
│  ┌────────────────▼────────────────┐    ┌────────────────────────┐  │
│  │       FastAPI (main.py)         │    │   SQLite deployer.db   │  │
│  │  /             → index.html     │◄──►│  • host_status         │  │
│  │  /api/init-env → Ansible        │    │  • deploy_logs         │  │
│  │  /api/deploy-todo-app → K8s SDK │    └────────────────────────┘  │
│  │  /api/dashboard → DB 查詢       │                                │
│  └──────┬──────────────┬───────────┘                                │
│         │ ansible-runner│ kubernetes SDK                             │
│         │              │ (kubeconfig)                                │
└─────────┼──────────────┼─────────────────────────────────────────────┘
          │ SSH           │ HTTPS :6443
          ▼              ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Multipass VM local-k3s 192.168.252.2（Data Plane）                  │
│                                                                     │
│  ┌──────────────────────── K3s 叢集 ─────────────────────────────┐  │
│  │                                                                │  │
│  │  namespace: default                namespace: demo-apps        │  │
│  │  ┌─────────────────────┐          ┌──────────────────────┐    │  │
│  │  │ Deployment: garage  │          │ Deployment:          │    │  │
│  │  │  ├ garage (S3/Admin)│          │  todo-frontend       │    │  │
│  │  │  └ garage-init-     │          │  (nginx:1.27)        │    │  │
│  │  │    sidecar (busybox)│          └──────────┬───────────┘    │  │
│  │  └──────────┬──────────┘                     │ /api/* proxy   │  │
│  │             │                      ┌──────────▼───────────┐   │  │
│  │  ┌──────────▼──────────┐          │ Deployment:          │   │  │
│  │  │ garage-internal     │◄─────────│  todo-backend        │   │  │
│  │  │ (ClusterIP)         │  S3 API  │  (FastAPI + MinioSDK)│   │  │
│  │  │  :3900 S3 API       │  :3900   └──────────┬───────────┘   │  │
│  │  │  :3903 Admin API    │                      │ SQLite PVC    │  │
│  │  └──────────┬──────────┘          ┌───────────▼──────────┐   │  │
│  │             │                     │ PVC: todo-sqlite-pvc │   │  │
│  │  ┌──────────▼──────────┐          │ todos.db             │   │  │
│  │  │ Deployment:         │          └──────────────────────┘   │  │
│  │  │  garage-webui       │                                      │  │
│  │  └─────────────────────┘                                      │  │
│  │                                                                │  │
│  │  NodePort Services:                                            │  │
│  │   minio-service       :30000 → S3 API  (Garage :3900)         │  │
│  │   garage-webui-service:30001 → WebUI   (garage-webui :3909)   │  │
│  │   todo-frontend-service:30080 → TodoList (nginx :80)          │  │
│  └────────────────────────────────────────────────────────────────┘  │
│                                                                     │
│  HostPath Volume: /mnt/garage_data (Garage 物件儲存持久化)           │
└─────────────────────────────────────────────────────────────────────┘
```

## 部署流程圖

```
使用者                 Dashboard           Ansible          K3s (VM)
  │                      │                   │                │
  │  輸入 VM IP           │                   │                │
  │  點擊「初始化環境」    │                   │                │
  │─────────────────────►│                   │                │
  │                      │ POST /api/init-env │                │
  │                      │ status→initializing│               │
  │                      │──────────────────►│                │
  │                      │                   │ SSH 連入 VM    │
  │                      │                   │ 安裝 K3s       │
  │                      │                   │ 拉回 kubeconfig│
  │                      │                   │───────────────►│
  │                      │                   │◄───────────────│
  │                      │ status→deploying_  │                │
  │                      │        minio       │                │
  │                      │ K8s SDK apply      │                │
  │                      │  deploy_minio.yml  │                │
  │                      │───────────────────────────────────►│
  │                      │                   │  Garage pod    │
  │                      │                   │  啟動 Running  │
  │  狀態燈號轉綠         │◄───────────────────────────────────│
  │◄─────────────────────│ status→k8s_and_   │                │
  │                      │        minio_ready │               │
  │                      │                   │                │
  │  [手動] build images  │                   │                │
  │  import 到 K3s        │                   │                │
  │                      │                   │                │
  │  選版本 v1.0          │                   │                │
  │  點擊「執行部署」      │                   │                │
  │─────────────────────►│                   │                │
  │                      │ POST /api/deploy-  │                │
  │                      │      todo-app      │                │
  │                      │ K8s SDK apply      │                │
  │                      │  todo-namespace    │                │
  │                      │  todo-backend      │                │
  │                      │  todo-frontend     │                │
  │                      │───────────────────────────────────►│
  │                      │                   │  demo-apps     │
  │                      │                   │  pods Running  │
  │  部署成功             │◄───────────────────────────────────│
  │◄─────────────────────│ deploy_logs 寫入   │               │
  │                      │                   │                │
  │  開啟 TodoList        │                   │                │
  │  :30080              │                   │                │
  │─────────────────────────────────────────────────────────►│
  │◄─────────────────────────────────────────────────────────│
  │  上傳圖片 → 後端 →    │                   │                │
  │  Garage S3 :3900     │                   │                │
  │─────────────────────────────────────────────────────────►│
  │◄─────────────────────────────────────────────────────────│
  │  圖片出現在卡片清單    │                   │                │
```

## 網路連線對照表

| 來源 | 目的地 | 協定 / 埠 | 用途 |
|------|--------|----------|------|
| 瀏覽器 | localhost:8000 | HTTP | 部署工具 Dashboard |
| FastAPI | VM :22 | SSH | Ansible 初始化 K3s |
| FastAPI | VM :6443 | HTTPS | K8s SDK 部署 Manifest |
| 瀏覽器 | VM :30001 | HTTP | Garage WebUI 管理介面 |
| 瀏覽器 | VM :30080 | HTTP | TodoList 業務應用 |
| todo-backend | garage-internal:3900 | HTTP | S3 圖片上傳 / 讀取 |
| todo-frontend | todo-backend-service:8000 | HTTP | Nginx 反向代理 /api/* |
| 外部 | VM :30000 | HTTP | Garage S3 API (NodePort) |

## 專案結構

```text
local-deployer-poc/
├── requirements.txt
├── hosts.ini          # Ansible inventory：目標 VM 的 IP、SSH 使用者等連線資訊
├── init_k8s.yml       # Ansible playbook：初始化 K3s + 安裝 k9s
├── deploy_minio.yml   # K8s manifest：Garage 物件儲存 + garage-webui
├── main.py
├── templates/
│   └── index.html
└── todo-app-demo/
    ├── frontend/
    │   ├── src/
    │   ├── nginx.conf
    │   └── Dockerfile
    ├── backend/
    │   ├── main.py
    │   └── Dockerfile
    └── k8s-manifests/
        ├── todo-namespace.yaml
        ├── todo-backend.yaml
        └── todo-frontend.yaml
```

## 前端工程師 Step-by-Step 演示劇本

### 1. 建立 Multipass 目標機器

```bash
multipass launch 24.04 --name local-k3s --cpus 2 --memory 4G --disk 20G
multipass info local-k3s
```

記下輸出的 IPv4，例如 `192.168.64.10`。

### 2. 讓 Ansible 可以 SSH 到 VM

如果本機沒有 SSH key，先建立一組：

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""
```

把公鑰放進 Multipass VM 的 `ubuntu` 使用者：

```bash
multipass exec local-k3s -- bash -lc "mkdir -p ~/.ssh && chmod 700 ~/.ssh"
multipass transfer ~/.ssh/id_ed25519.pub local-k3s:/home/ubuntu/id_ed25519.pub
multipass exec local-k3s -- bash -lc "cat ~/id_ed25519.pub >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

確認可以從 MacOS 連線：

```bash
ssh ubuntu@<虛擬機IP> "hostname"
```

### 3. 啟動部署工具控制端

```bash
cd local-deployer-poc
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

打開部署工具網頁：

```text
http://localhost:8000
```

### 4. 一鍵初始化 K3s 與 Garage 物件儲存

在 Dashboard 的「環境初始化」區塊輸入 `<虛擬機IP>`，點擊「一鍵初始化環境」。

畫面會依序看到狀態變化：

```text
queued -> initializing -> deploying_minio -> k8s_and_minio_ready
```

狀態成為 `k8s_and_minio_ready` 後，VM 上已完成安裝：

| 元件 | 說明 |
|------|------|
| K3s | 輕量 Kubernetes，kubeconfig 已自動拉回本機 |
| Garage | S3 相容物件儲存，NodePort 30000 |
| garage-webui | Web 管理介面，NodePort 30001 |
| k9s | Terminal UI，`sudo k9s` 即可使用 |

```text
Web 管理介面 (garage-webui): http://<虛擬機IP>:30001
S3 API:                       http://<虛擬機IP>:30000
預設 bucket:                  poc-bucket
```

進入 VM 使用 k9s：

```bash
multipass shell local-k3s
sudo k9s
```

> 物件儲存已由 MinIO 改為開源免費的 **Garage**（S3 相容）搭配 MIT 授權的
> **garage-webui** 管理介面。原因：MinIO 社群版於 2025 年移除了開源版的
> Web Console（改為付費 AIStor 功能），而本 POC 需要可用的 Web 管理介面。
> S3 存取金鑰請於首次部署後，從 garage-webui 介面或 `garage key create` 產生。

### 5. 建置 TodoList 業務應用映像檔

K3s 在 VM 內使用 containerd，且 Multipass VM 為 **arm64** 架構。為確保映像檔架構相符，需在 VM 上進行建置，而非 MacOS 本機。

**首次建置前，在 VM 安裝 Docker：**

```bash
multipass exec local-k3s -- bash -lc "curl -fsSL https://get.docker.com | sudo sh"
```

**將原始碼傳入 VM，並在 VM 上建置並匯入：**

```bash
multipass transfer -r todo-app-demo local-k3s:/home/ubuntu/todo-app-demo

multipass exec local-k3s -- bash -lc "
  cd /home/ubuntu/todo-app-demo/backend
  sudo docker build -t todo-backend:v1.0 .
  sudo docker save todo-backend:v1.0 | sudo k3s ctr images import -

  cd /home/ubuntu/todo-app-demo/frontend
  sudo docker build -t todo-frontend:v1.0 .
  sudo docker save todo-frontend:v1.0 | sudo k3s ctr images import -
"
```

確認映像檔已匯入：

```bash
multipass exec local-k3s -- sudo k3s ctr images list | grep todo
```

### 6. 從 Dashboard 部署 TodoList

回到 `http://localhost:8000`。

在「日常應用部署」選擇 `v1.0`，點擊「執行部署」。部署完成後，歷史看板會新增一筆成功紀錄。

檢查 Pod 狀態：

```bash
cd local-deployer-poc
KUBECONFIG=./kubeconfig kubectl get pods,svc -n demo-apps
```

### 7. 打開業務網頁並完成閉環 DEMO

開啟：

```text
http://<虛擬機IP>:30080
```

在 TodoList 業務網頁輸入待辦標題、選擇圖片、送出。完成後會看到圖片卡片出現在清單中。

這個流程同時驗證：

- 業務前端使用相對路徑 `/api/*`，沒有寫死後端 IP。
- Nginx 將 `/api/` 反向代理到 `http://todo-backend-service:8000/`。
- 業務後端透過 K8s 內部 DNS 存取 Garage S3 API `http://minio-service.default.svc.cluster.local:3900`（Service 名稱沿用 `minio-service` 以維持相容）。
- Todo metadata 存在 `demo-apps` Namespace 內的 PVC-backed SQLite，而不是控制端的 `deployer.db`。
- garage-webui 管理介面可透過 `http://<虛擬機IP>:30001` 查看 bucket 與物件。

## 常用排查指令

```bash
KUBECONFIG=./kubeconfig kubectl get pods -A
KUBECONFIG=./kubeconfig kubectl describe pod -n demo-apps -l app=todo-backend
KUBECONFIG=./kubeconfig kubectl logs -n demo-apps -l app=todo-backend
KUBECONFIG=./kubeconfig kubectl logs -n demo-apps -l app=todo-frontend
KUBECONFIG=./kubeconfig kubectl get svc -n default minio-service
```
