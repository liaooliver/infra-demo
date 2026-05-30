交接提示詞如下。我把完整脈絡、已驗證事實、未完成事項、可直接執行的指令都寫進去，讓下一棒 AI 能無縫接手。

```markdown
# 交接提示詞：local-deployer-poc — MinIO 換 Garage 後的部署驗收

## 語言要求
- 全部回覆使用繁體中文 zh-TW。專有名詞可保留英文。
- 根據事實回答，不要附和使用者或前一棒的不精確前提；自行稽核答案是否有誤區。
- 開始執行前先列出 TODO LIST。

## 專案位置
/Users/oliver/Desktop/projects/POC/local-deployer-poc
（此目錄不是 git repo。修改檔案請小心，勿破壞使用者既有變更。）

## 環境關鍵事實（已驗證，勿重新假設）
1. Multipass VM 名稱 `local-k3s`，IPv4 `192.168.252.2`，Ubuntu 24.04，2C/2G/10G。
2. Mac 已能 SSH 到 VM（key 在 ~/.ssh/id_ed25519，pubkey 已加入 VM authorized_keys）。
3. **K3s 與 kubeconfig 早已成功完成**（Ansible failed=0，kubeconfig 存在，server 已改為
   https://192.168.252.2:6443）。先前「K3s 沒下載完成」是過時觀察，已不成立。
4. SQLite `deployer.db` 的 host_status 目前是 `k8s_and_minio_ready`。
   注意：這是程式自報，**不等於 Garage 實際已部署**（見下方「目前真正未完成的事」）。

## 沙箱限制（很重要，避免重複踩坑）
- 你的 bash 工具跑在隔離 Linux 沙箱：**沒有 multipass、沒有 kubectl，且網路無法連到
  192.168.252.2**（實測 Network is unreachable）。
- 因此你**無法**從沙箱直接 apply manifest 或連 K3s API。
- 實際套用與驗收**必須在 Mac host 或 VM 內**執行。目前可行方式：
  (A) 請使用者在 Mac 終端機貼指令、把輸出貼回來由你判讀；或
  (B) 若 Cowork 的 Computer use 已啟用，才有途徑操作 Mac。
- 狀態檢查請優先用本機檔案，**不要反覆 curl http://127.0.0.1:8000**（會反覆觸發沙箱授權，
  使用者已抱怨過）。沙箱無 sqlite3 指令，改用 python3 的 sqlite3 模組讀 deployer.db。

## 已完成的變更（檔案層級，已寫入磁碟）
把物件儲存從 MinIO 改為 **Garage（開源免費、S3 相容）+ garage-webui（MIT 授權 Web UI）**。
原因：MinIO 社群版 2025 年移除開源版 Web Console，推往付費 AIStor；本 POC 需要可用的
Web 管理介面。（MinIO 社群版本身仍免費，所以「MinIO 要付費」是不精確說法。）

- `deploy_minio.yml`（檔名沿用，勿改名，main.py 有引用）已改寫為 6 份 K8s 文件：
  ConfigMap garage-config、Deployment garage（含 garage + garage-init 兩個 container）、
  Service garage-internal(ClusterIP)、Service minio-service(NodePort 30000→S3 API 3900)、
  Deployment garage-webui、Service garage-webui-service(NodePort 30001→webui 3909)。
  - garage image: dxflrs/garage:v1.0.1；garage-webui image: khairul169/garage-webui:1.0.9
  - rpc_secret 與 admin_token 已寫死在 ConfigMap（POC 用）。
  - **garage-init sidecar**：因 Garage v1.x 必須手動配置 layout 才能寫入，sidecar 與 garage
    同 pod（localhost RPC），自動跑 layout assign/apply 並建立 bucket `poc-bucket`，
    完成後 sleep 不退出。全程 idempotent。
- `main.py`：只改訊息文字（MinIO→Garage）。**刻意保留 status 值 `deploying_minio` /
  `k8s_and_minio_ready` 不變**，因為 /api/deploy-todo-app 用它做 gating，改了會壞流程。
- `README.md`：同步更新 MinIO→Garage 說明與埠號。
- 原始 MinIO manifest 備份於 `deploy_minio.yml.minio.bak`。
- YAML 已用 python yaml.safe_load_all 驗證合法（6 份文件，garage pod 含 2 個 container）。

## 目前真正未完成的事
新 manifest **尚未實際套用到 K3s**，Garage 是否真的 Running **尚未驗收**。
deployer.db 的 k8s_and_minio_ready 是舊 MinIO 流程留下的自報狀態，不代表 Garage 已起來。

## 下一步：請使用者在 Mac 執行（或經 Computer use 執行），然後判讀輸出
舊 MinIO Deployment 要先刪，再套新 manifest（minio-service 名稱沿用會被覆蓋）。

若 Mac 有 kubectl：
```bash
cd ~/Desktop/projects/POC/local-deployer-poc
KUBECONFIG=./kubeconfig kubectl delete deployment minio -n default --ignore-not-found
KUBECONFIG=./kubeconfig kubectl apply -f deploy_minio.yml
sleep 30
KUBECONFIG=./kubeconfig kubectl get pods -n default -o wide
KUBECONFIG=./kubeconfig kubectl logs -n default deploy/garage -c garage-init --tail=40
KUBECONFIG=./kubeconfig kubectl get svc -n default
```

若 Mac 無 kubectl，改用 VM 內建 k3s kubectl：
```bash
cd ~/Desktop/projects/POC/local-deployer-poc
multipass transfer deploy_minio.yml local-k3s:/home/ubuntu/deploy_minio.yml
multipass exec local-k3s -- sudo k3s kubectl delete deployment minio -n default --ignore-not-found
multipass exec local-k3s -- sudo k3s kubectl apply -f /home/ubuntu/deploy_minio.yml
sleep 30
multipass exec local-k3s -- sudo k3s kubectl get pods -n default -o wide
multipass exec local-k3s -- sudo k3s kubectl logs -n default deploy/garage -c garage-init --tail=40
multipass exec local-k3s -- sudo k3s kubectl get svc -n default
```

## 驗收成功標準（要實證，不可只憑 DB 自報）
- garage pod 為 **2/2 Running**（garage + garage-init），garage-webui pod **1/1 Running**。
- garage-init log 末尾出現「完成，進入閒置狀態」，且 `bucket list` 含 `poc-bucket`。
- `kubectl get svc` 顯示 minio-service NodePort 30000、garage-webui-service NodePort 30001。
- 瀏覽器可開 **http://192.168.252.2:30001**（garage-webui 介面）。
- 全部達成後，host_status 維持 k8s_and_minio_ready 才算名實相符。

## 已知風險 / 若失敗的排查方向
- garage-init 取 node id：用 `garage node id -q`，失敗則 fallback 解析 `garage status`。
  若 layout 沒配置成功，S3 寫入會失敗 → 檢查 init sidecar log。
- garage-webui 連不到後端：檢查 env API_BASE_URL=http://garage-internal:3903、
  S3_ENDPOINT_URL=http://garage-internal:3900、API_ADMIN_KEY 是否與 ConfigMap admin_token 一致。
- arm64 平台：兩個 image 都需支援 arm64（VM 是 aarch64）；若 ImagePullBackOff 先確認 tag/arch。
- 若要 S3 存取金鑰：部署後用 garage-webui 介面或 `garage key create` 產生（manifest 未預建 key）。

## 後續（驗收通過後才做）
TodoList 業務應用部署：後端透過 K8s 內部 DNS 存取
`http://minio-service.default.svc.cluster.local:3900`（已從 MinIO 9000 改為 Garage 3900，
service 名稱沿用 minio-service）。詳見 README 第 5–7 節。
```

需要的話我可以把這份交接也存成 `HANDOFF.md` 放進專案目錄。要嗎？