# Nook hybrid trial

這是 **Nook** 的私人 hybrid trial（本機／Runpod），用來試驗陪伴對話、開場、出圖與花費控制。**這不是已上線的 Only-you Nook 1.0.1。**

- 試驗書籤：https://hybrid-ui.ksl-nook-box.workers.dev
- 正式版（請勿改動）：https://aurora-bolt-royal-prairie.grok.me（齒輪頁版本 1.0.1）

想知道這個產品要做成什麼樣子，以及希望 Gemini 如何審查與規劃，請先讀 **[VISION.md](VISION.md)**。那份文件是給審查用的產品願景說明。

新加入的協作者（包括 Antigravity）請按這個次序讀：

1. **[VISION.md](VISION.md)** — 產品願景，最高準則。
2. **[HANDOFF.md](HANDOFF.md)**（根目錄交接文件）— 已知狀態 / Current State、踩坑紀錄 / Lessons Learned、待辦清單 / Next Actions。
3. **[docs/COLLABORATION.md](docs/COLLABORATION.md)** — Grok Bot 與 Antigravity 經 GitHub 合作的規則（零秘密、commit 標明 `[grok-bot]`／`[antigravity]`、不 force-push）。

本倉庫包含試驗用的對話與開場介面（`nook-local-llm-trial/`）、Cloudflare Worker（`worker/`）、出圖腳本（`image-gen/`），以及箱內輔助腳本（`box/`）。官方拼寫是 **Runpod**（只有 R 大寫）。

## 給審查者

請以 [VISION.md](VISION.md) 為準，判斷寫作與介面是否讓人走進與角色同在的現場。計劃應具體、有優先次序：保留什麼、改什麼、不要動什麼。不要建議仿製其他產品的品牌、視覺或角色名稱，也不要自行擴大到願景說明所列的範圍外項目。Kingsley 會把計劃帶回這邊實作，再提交 GitHub 供下一輪審查。

## 這個套件裡有什麼

| 路徑 | 說明 |
| --- | --- |
| `VISION.md` | 產品願景與審查循環（請從這裡開始） |
| `HANDOFF.md` | 根目錄交接文件：現況、教訓與待辦（按協作者分工） |
| `docs/COLLABORATION.md` | 經 GitHub 合作的規則 |
| `nook-local-llm-trial/` | 混合寫作管線、陪伴／案件介面、開場與樣貌鎖定 |
| `worker/` | 書籤用的 Cloudflare Worker：通行碼閘、無卡時的 Grok 寫作、需要時才在背景開卡 |
| `image-gen/` | Animagine XL 3.1 後端的安裝與運行說明 |
| `box/` | 箱內輔助腳本，以及部分介面修飾截圖（待目視確認） |
| `docs/` | 開場文案審查與樣貌參考圖 |

通行碼、API 密鑰與 Worker 秘密值不要寫進倉庫。本地秘密放在 `secrets/` 或 Worker secrets（名稱可以是 `XAI_API_KEY`、`GROK_API_KEY`、`RUNPOD_API_KEY`、`UPDATE_KEY`、`ACCESS_PIN`），不可提交實際值。`.dev.vars` 的佔位範本見 `worker/.dev.vars.example`。

## 運行說明（次要）

詳細步驟見各子目錄的 README。概要如下。

把 `nook-local-llm-trial/` 複製到 CA-MTL-1 網路磁碟的 `/workspace/nook-local-llm-trial`。第一次開機執行 `./install.sh`，之後用 `./start-all.sh` 與 `./stop-all.sh`。本機模型是 `bartowski/Qwen2.5-7B-Instruct-GGUF` 的 Q4_K_M，由 `llama-server` 監聽 `127.0.0.1:9931`。混合介面在 `0.0.0.0:9932`，須輸入通行碼。

穩定入口是上述 Worker 書籤。正確通行碼會進入畫面，**不會**只因為登入就開 GPU。只用 Grok 寫作時不必開卡。出圖（「呢個場面」、樣貌）或選擇「本機 7B」時，才在背景開卡；畫面應繼續可用，頁首可顯示「顯示卡開緊」，不要整頁停在開機等待。閒置的 pod 應停止，不要刪除。不要開啟 Auto-Pay，也不要終止已鎖定的網路磁碟。

出圖相關的應用程式碼在 `nook-local-llm-trial/hybrid-ui/`，安裝與 smoke 腳本在 `image-gen/`。不要只為了改這個套件而下載權重或開卡。Live Nook 保持不動。
