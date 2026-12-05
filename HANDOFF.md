# HANDOFF — Nook hybrid trial 已知狀態、踩坑紀錄與待辦清單

**English summary.** Root-level handoff for the private **Nook hybrid trial**. It records what is known, what went wrong and was learned, and what to do next, so a new collaborator (Antigravity, or a fresh session of Grok Bot) can pick up the project from this repository alone. [VISION.md](VISION.md) is the highest rule and the source of truth for product purpose; this file does not change it. Collaboration process rules are in [docs/COLLABORATION.md](docs/COLLABORATION.md).

- Trial bookmark: https://hybrid-ui.ksl-nook-box.workers.dev
- Live Nook 1.0.1 (Only you; **do not change, publish, or overwrite**): https://aurora-bolt-royal-prairie.grok.me

**閱讀次序：** [VISION.md](VISION.md) → 本文件 `HANDOFF.md` → [docs/COLLABORATION.md](docs/COLLABORATION.md)。需要細節時再看 [`worker/GPU_POLICY.md`](worker/GPU_POLICY.md)、[`worker/README.md`](worker/README.md)、[`docs/opening-林晚晴-廣東話PR大師.md`](docs/opening-林晚晴-廣東話PR大師.md)。

每次整理完「學到、知道、想做」的事，都在本文件按以下三節更新：**已知狀態 / Current State**、**踩坑紀錄 / Lessons Learned**、**待辦清單 / Next Actions**。

---

## 已知狀態 / Current State

截至 2026-12-05 約 09:42（香港時間，Asia/Hong_Kong）。

### 一眼看清

| 項目 | 狀態 |
| --- | --- |
| GitHub `main`（撰寫時） | `[antigravity]` `61d47d2` 修復免費出圖卡死與 Pollinations 503（本次部署紀錄 commit 在其上） |
| 唯一主卡 | Runpod A40 pod `c7bc4h867c1x1q`（2026-11-26 建立，掛住網路磁碟 `caibw5rf7f`），停機 |
| 線上試驗 Worker | `hybrid-ui` **v24**（version id `a22855fe-772d-4238-a014-17cb99210f27`），2026-12-05 09:42 香港時間，100% 流量，content-only PUT；程式內容為 `61d47d2`（esbuild 單一 `worker.js` 模組，與 v21–v23 同一打包方式） |
| 只在程式碼、未部署的功能 | **沒有**：`[antigravity]` `61d47d2` 出圖修復已於 2026-12-05 09:42 香港時間部署為 v24。① `worker/free-image.js` 新增精簡 `buildPollinationsPrompt`（≤420 字元），修復原 1,218 字元長 URL 導致 Pollinations 回傳 HTTP 503（實測已回復 ~4.4 秒 200 JPEG）；② AI Horde 匿名排隊 `wait_time > 180s` 時立即 fail-fast（`queue_too_long`），並縮短逾時（Pollinations 18s、Horde 16s）與 `freeLockUntil`（25s），避免 Cloudflare Worker `ctx.waitUntil` 逾時中斷令出圖卡死；③ `allowGpuWake: false` 輪詢失敗時明確回報錯誤而唔再假裝「顯示卡開緊」卡死，並於前端失敗氣泡加一鍵「再畫呢幕」重試同自動帶入最新劇情提示。已重打包 `worker/static-assets.js`；測試：Worker 85 通過。 線上程式內容含 `buildPollinationsPrompt` 標記 |
| 網路磁碟 | `caibw5rf7f`（`similar_red_grouse`，40GB，鎖定 CA-MTL-1），保留 |
| 流浪卡 | A5000 `hupmwssi0x66u7`（`bitter_pink_gull`），永不啟動 |
| 正式版 Nook | 1.0.1，不動 |

### 這是什麼

- 本倉庫是私人的 **hybrid trial**，用來試驗陪伴對話、開場、出圖與花費控制。它**不是**已上線的 Nook。
- 正式版 Nook 1.0.1：https://aurora-bolt-royal-prairie.grok.me ，只給自己用（Only you）。本項工作絕不改動、發布或替換它。
- 試驗書籤：https://hybrid-ui.ksl-nook-box.workers.dev （Cloudflare Worker `hybrid-ui`，account_id `360d0c7dd7ec7b13dcbf4a8129dd83c9`）。不要對外宣傳原始 proxy URL 或 pod 公開 IP。

### 產品目的與保留項

- 原創的「人在現場」陪伴體驗：讓使用者感覺走進與**林晚晴**同在的夜間頂樓 VIP 病房，而不是打開一個抽象的通訊軟件。
- 禁止仿製 Saylo、Emochi、Polybuzz、NariYume 的品牌、CSS、素材或角色名稱。
- 通行碼即帳戶（PIN-as-account）。語言：香港繁體中文（zh-Hant）及／或英文；除非現有字串必須保留，否則不用簡體中文。
- 所有角色 18 歲或以上。涉及兒童或青少年的情況，以及 Demo PIN，都強制關閉 NSFW。官方試煙（smoke）只做 SFW。不可越獄或迴避 Grok／xAI 的安全政策。
- 混合寫作（`nook-local-llm-trial/hybrid/pipeline.py`）：Grok 是主筆；只有在分類為政策拒絕／無法生成時，本機 Qwen2.5-7B 才整段起草，再由 Grok 校對。禁止在同一句內做 token 拼接。Worker 無卡寫作用的模型在 `worker/offpod.js` 是 `grok-3`；未經要求不要更改。
- 三層記憶：`scene_state.py`（隱藏短期場面狀態）、`long_term_memory.py`（跨場長期記憶，`/api/reset` 時保留）、`story_status.py`（公開「現場手記」側欄，`<nook_status>`）。渲染前剝離所有 `<nook_*>` 標籤。
- 冷開場 `nook-local-llm-trial/hybrid-ui/openings/companion.json`：保持標題 `林晚晴 · 頂樓 VIP 病房`、按鈕 `開始傾`／`跳過開場`、兩幅說明文字、三粒建議芯片，以及輸入框提示 `你想講咩……`（在 `static/index.html`）。指定用字：喺 U+55BA、咩 U+54A9、㗎 U+35CE、嗯 U+55EF；「林晚晴」的「晚」是 U+665A（不是 U+6669 的「晩」）。冷開場期間隱藏頁首狀態、輸入框、功能列與現場手記；續玩不重播，只有「開新對話」才重播。
- 樣貌鎖定 `nook-local-llm-trial/hybrid-ui/looks/lin_wanqing.json`：波浪銅色／赤褐髮、圓框眼鏡、粉玫瑰色眼睛、白色護士制服加淺藍色開襟毛衣。官方 SFW 試煙的銀白髮肖像只可作最後手段的後備。
- 範圍外（除非 Kingsley 確認）：經濟系統／內購、儲值／金幣／廣告、公開 Clips／讚／留言／分享、即時語音／視訊通話、第二／三期公開創作目錄。

### 花費與 GPU 紅線

- 官方拼寫是 **Runpod**（只有 R 大寫）。費用以美元（USD）計算。永不開啟 Auto-Pay。
- 永不終止、刪除、調整大小或搬移網路磁碟 `caibw5rf7f`。永不啟動或使用 `hupmwssi0x66u7`。
- PIN 登入與純 Grok 寫作絕不開 GPU。只有出圖，或選擇寫手「本機 7B」時，才在背景喚醒卡片；不要用整頁等待卡住畫面。
- CA-MTL-1 單卡上限（Hard Cap = 1）；自動建卡時薪上限 $5.00 USD。
- 不要只為了複製檔案或測試而開卡。

### 開卡防重複（Worker，`893f85e`）

- 180 秒開卡進行中鎖（`WAKE_LOCK_TTL_MS = 180_000`）：鎖內後續請求只回報「顯示卡開緊」，不再呼叫 Runpod 開卡。
- 建立或啟動前先 `GET /v2/pods`：
  - 已有 RUNNING／CREATED 等同類試驗 pod → 直接複用。
  - 有掛住 `caibw5rf7f` 的 STOPPED／EXITED A40 → 只對唯一主卡 `c7bc4h867c1x1q` 執行 resume。
  - List Pods 失敗時不建立新卡。
- 綁定：倉庫內 `worker/wrangler.jsonc` 的 `RUNPOD_POD_ID` 已在 `893f85e` 改為 `c7bc4h867c1x1q`。**線上 Worker 的 `RUNPOD_POD_ID` 已在 2026-12-04 15:23 香港時間以 settings PATCH 改為主卡 `c7bc4h867c1x1q`**（Kingsley 確認後執行）。新程式會先列出 pod 並啟動主卡，所以不依賴這個值。如要更改線上綁定，只做「只改設定」的變更，絕不可用會清掉綁定的整份 script PUT。
- 舊說明已更新：`worker/GPU_POLICY.md`、`worker/README.md`、`image-gen/RUNBOOK.md`、`box/jupyter_pod.py` 的預設值已改為主卡 `c7bc4h867c1x1q`。`worker/gpu-policy.test.js` 仍故意用舊 ID 作 `preferredId`，驗證即使偏好 ID 已不存在也只會 resume 主卡。
- **線上綁定已更新（2026-12-04 15:23 香港時間）**：`PATCH /accounts/.../workers/scripts/hybrid-ui/settings`，multipart `settings` = `{ bindings: [ {type:"inherit", name:"IDLE_MS"}, {type:"inherit", name:"ORIGIN"}, {type:"inherit", name:"UPDATE_KEY"}, {type:"inherit", name:"XAI_API_KEY"}, {type:"plain_text", name:"RUNPOD_POD_ID", text:"c7bc4h867c1x1q"} ] }`。這個 PATCH 的回應只列出 `RUNPOD_POD_ID`，但之後 GET settings 與 secrets 列表確認其他綁定仍在（只列名稱）：KV `ORIGIN`（`cced3107b93544668e395675365903a4`）、`IDLE_MS`=`300000`、秘密 `UPDATE_KEY`、`XAI_API_KEY`；cron `* * * * *`。PATCH 會即時建立並部署新版本（v22），它沿用最新上傳的程式（v21，即三項小修補），沒有回到 v20。
- **v24 部署後綁定檢查（2026-12-05 09:42 香港時間，只讀）**：content-only PUT 沒有改任何設定。綁定仍在（只列名稱）：KV `ORIGIN`（`cced3107b93544668e395675365903a4`）、`IDLE_MS`=`300000`、`RUNPOD_POD_ID`=`c7bc4h867c1x1q`、秘密 `UPDATE_KEY`、`XAI_API_KEY`；cron `* * * * *`。
- **v23 部署後綁定檢查（2026-12-05 01:23 香港時間，只讀）**：content-only PUT 沒有改任何設定。綁定仍在（只列名稱）：KV `ORIGIN`（`cced3107b93544668e395675365903a4`）、`IDLE_MS`=`300000`、`RUNPOD_POD_ID`=`c7bc4h867c1x1q`、秘密 `UPDATE_KEY`、`XAI_API_KEY`；cron `* * * * *`。
- **部署打包方式**：content-only PUT 今次上傳的是用 esbuild 把 `worker.js` 及其本機模組（包括新增的 `story-status.js`）打包成**單一** `worker.js` 模組（`metadata.main_module = "worker.js"`）。之前 v20 是 8 個模組。兩者行為相同；之後 content-only 部署可沿用單一打包，或逐個上傳全部模組，但不要漏掉新模組。

### 花費巡查（box）

- 腳本：`box/runpod-spend-patrol.py`；排程每 15 分鐘一次。巡查只會 **Stop**，不會 Terminate。
- 同類卡有多於 1 張同時 RUNNING：即使讀不到日誌，也立即停掉多餘的，只保留 1 張（優先保留掛住磁碟的、其次較早開始的）。
- 讀不到近期日誌（例如權限 403）：套用最長 **35 分鐘**盲測運行上限，超時即 Stop 並記錄通知。
- 全部已停機時保持安靜。白名單：不可刪除 `caibw5rf7f`，不可啟動 `hupmwssi0x66u7`。已有一個巡查，不要再加第二個重疊的巡查。

### 已部署的介面與功能改動

- `a51cc2d` 現場視覺層次：`#puppet-stage` 上方遮罩減暗、早期對話氣泡向下對齊、現場手記改為磨砂玻璃浮動卡（點外部收起）、寫手選擇收進「功能」列並簡化為 `Grok`／`本機 7B`、`#statusline` 在開卡／出圖期間不再被定期輪詢覆蓋、場面圖下加「再畫呢幕」、現場手記「關係」欄反映 `relationship_stage`、`case.html` 結束畫面手機用分頁、桌面放寬 `.shell` 至 1120px。
- `893f85e` 開卡鎖與巡查加固。
- `27cf770` NSFW 免費出圖路徑（見下）。

### 線上試驗 Worker 部署方式

- 部署**不是**用 Wrangler CLI：用 content-only 的 `PUT /accounts/.../workers/scripts/hybrid-ui/content`，令綁定保留。（`worker/README.md` 的 `npx wrangler deploy` 是舊說明，可能改動綁定，不要照做。）
- 綁定（只列名稱）：KV `ORIGIN`；純文字變數 `RUNPOD_POD_ID`、`IDLE_MS`（`300000`）；秘密 `UPDATE_KEY`、`XAI_API_KEY`；cron `* * * * *`。
- 改了 `hybrid-ui` 靜態檔案後，部署前要用現有打包腳本 `node worker/bundle-static-assets.mjs` 重新產生 `worker/static-assets.js`。

### NSFW 免費出圖路徑（只限 owner 陪伴模式且 NSFW 開啟）

模組：`worker/free-image.js`。次序由 Kingsley 確認：先 Pollinations，再 AI Horde，最後才開顯示卡。

1. **Pollinations Classic**：`GET https://image.pollinations.ai/prompt/{prompt}`。只用官方參數；`safe=false` 只在 NSFW 路徑；尺寸 576×768（受 768×768 面積上限限制）；逾時 35 秒；匿名每次一張、間隔 ≥45 秒；非 2xx（包括 503）算失敗。
2. **AI Horde v2**（非同步）：官方匿名公開 key `0000000000`（公開，不是秘密）；場面圖 `nsfw=true`，得體的身份肖像 `nsfw=false`；尺寸 768×1024；排隊等待上限 90 秒。
3. 兩個都失敗才走延後開卡／Animagine 路徑。

- 狀態文字：先「免費出圖緊……」，回退時「免費出圖唔成，顯示卡開緊……」。
- 不會使用免費無審查 API 的情況：SFW／NSFW 關閉、Demo PIN／`/case`、兒童或青少年、純 Grok 文字對話、`wake_only`。
- 免費路徑是文字出圖（txt2img），使用咖啡店樣貌的文字鎖定；人物一致性可能比卡上的 img2img 弱。KEEP 肖像可能存在 Worker KV，稍後未必在 pod 上。
- 已知剩餘風險：Pollinations 可能回 503；AI Horde 匿名排隊可能超過 90 秒；提示詞會送到第三方伺服器；GPU 回退路徑未做線上試煙（除非 Kingsley 要求，不要只為測試而開卡）。
- **Pollinations 匿名冷卻（Kingsley 提示，2026-12-05）**：免費匿名模式同一個 IP 每 45 秒一張。若連續兩句傾得太密撞到冷卻，或同一節點撞 402，等幾十秒再撳氣泡下面嘅「再畫呢幕」就會即出。之後若想喺免費路線完全唔受 45 秒限制，可考慮申請免費 Pollinations API key 放落 Worker secret；**而家未申請、未加 secret、未改設定**。

### 本次三項小修補（`32f07c6`，已部署為 v21／v22）

1. **輪詢不開卡**：`GET`／`HEAD /api/jobs/:id` 及 `/api/image/jobs/:id` 改為只查狀態。`gpu-defer.js` 新增 `isJobStatusPoll()`，`requestNeedsGpu()` 對這些輪詢回傳 false；`worker.js` 在 GPU 分支之前先交給 `handleJobStatusPoll()`，它不會呼叫 `requestGpuWake`。Worker 端有這個工作就回報它的狀態（包括「顯示卡開緊」）；不是 Worker 端的工作而 pod 畫面已就緒時，只轉送這次狀態讀取；否則回 404。免費出圖工作的輪詢仍可在鎖過期後繼續 Pollinations／Horde 流程（不涉及顯示卡），但以 `allowGpuWake: false` 呼叫，輪詢引起的 GPU 回退不會開卡。只有 POST 出圖和切換「本機 7B」才會觸發喚醒。測試：`worker/worker.job-poll.test.js`（在舊程式上會失敗）。
2. **舊 Pod ID**：見上面「舊說明已更新」。線上綁定未改。
3. **無卡模式現場手記**：新增 `worker/story-status.js`，輕量對齊 `scene_state.py` 的 `strip_state_sidecar` 和 `story_status.py` 的 `companion_panel`。`handleGrokChat`（JSON 與 SSE）解析 Grok 回覆尾部的 `<nook_state>` JSON，合併到 KV `offpod:scene:<account>`，從可見文字和歷史中剝離 `<nook_*>` 區塊，並在回覆（SSE 另有 `story_status` 事件）回傳 `story_status`。`/api/status` 在無卡陪伴模式回傳同一格式的 `story_status`（未有紀錄時用預設場面，與 pod 一致）。`/api/reset`（開新對話）會清掉這份 KV 場面狀態。案件模式不變。SSE 的逐字 `delta` 仍可能帶有標籤，但前端 `hideLeakedState()` 在渲染時會剝離。測試：`worker/story-status.test.js`。

### 測試

- Worker：`cd worker && npm test`。
- 混合介面與巡查：`python -m pytest nook-local-llm-trial/hybrid-ui/tests/ box/test_runpod_spend_patrol.py`（需要 `pytest`、`httpx`、`pillow`；缺 `pillow` 時開場圖測試會因 `ModuleNotFoundError` 失敗）。
- 在 `27cf770` 上：pytest 100 通過，worker 72 通過。
- 本次三項小修補：worker 81 通過（新增 9 個），pytest 100 通過。

## 踩坑紀錄 / Lessons Learned

1. **五張 A40 重複開卡（2026-12-02，10:41–10:43 香港時間）。** 原因：
   - 綁定／後備的 pod `bfcqdqgp5b5q6o` 已經不存在；
   - `wakeOrCreate` 沒有先 List Pods 就建立新卡，也沒有啟動 11 月已有、掛住 `caibw5rf7f` 的主卡；
   - Cloudflare KV 鎖不是原子操作；
   - 前端每 2 秒輪詢 `/api/jobs/` 被當成需要 GPU，冷卻一過就再觸發喚醒。
   結果：五張爆發建出的 A40 已 Terminate；主卡 `c7bc4h867c1x1q`、網路磁碟、H100 與流浪 A5000 保留並停機。修補：180 秒鎖 + Hard Cap 1 + 開卡前 List Pods。
2. **不要依賴過時的 `RUNPOD_POD_ID`。** 建立 pod 前一定先 List Pods。
3. **工作輪詢不等於開卡請求。** 可以保留 `/api/jobs/` 輪詢，但 `GET /api/jobs/:id` 與 `GET /api/image/jobs/:id` 本身絕不可呼叫 `requestGpuWake`（本次已在程式層面擋住，不只靠 180 秒鎖）。已有開卡請求進行中、或免費出圖路徑進行中時，也不要再開新卡。
4. **巡查沒有權限讀日誌時，不可無限期放行，也不可因此甚麼都不做。** 當時巡查看不到近期日誌，就選擇先問，結果五張重複卡多開了約 73 分鐘。現在規則：讀不到日誌套用 35 分鐘盲測上限，超時即 Stop 並通知；同類卡同時開多過 1 張，無論能否讀日誌都立即停多餘的（只 Stop，不 Terminate）。
5. **Pollinations 匿名有 45 秒／IP 冷卻。** 連續兩輪出圖太密會撞冷卻或 402；等幾十秒再撳「再畫呢幕」通常即出。可選未來方案：免費 API key 放 Worker secret（未做）。
6. **工具目錄不是出圖工具。** https://paipiange.github.io/uncensored-nsfw-ai-zh/ 只是目錄；我們從中選用 Pollinations 再 AI Horde，而不是接入目錄本身。
7. **不要 force-push 本倉庫的歷史。** 本地 `main` 與 `origin/main` 曾經分叉。
8. **不要把 `$file:` 佔位或秘密提交進 git**（倉庫早期曾有誤存路徑佔位的 commit）。不要把箱內的 `XAI_API_KEY` 複製到 Worker。
9. **廣東話用字是關鍵。** 從原始檔案複製，不要憑記憶重打。
10. **不要用舊存檔覆寫現時的 `history.json`；不要用官方試煙肖像覆寫咖啡店樣貌鎖定。**

## 待辦清單 / Next Actions

只列真實待辦；不自行新增產品功能或第二、三期。所有項目都要先經 Kingsley 批准才實作。

### 適合 Antigravity 接手（本機／前端）

- 六段式手機陪伴版面：仍待 Kingsley 目視確認；確認後按意見修 `nook-local-llm-trial/hybrid-ui/static/index.html`。
- `/case` 三欄版面修飾：仍待 Kingsley 目視確認（`static/case.html`）。
- 冷開場與場面構圖的前端細節：對照 [VISION.md](VISION.md) 與 [`docs/opening-林晚晴-廣東話PR大師.md`](docs/opening-林晚晴-廣東話PR大師.md) 審查，保持指定用字。
- 審查 GitHub 上的 commit 並提出計劃（包括 Gemini 審查計劃，由 Kingsley 帶回）。

### 留在 Grok Bot

- Worker 部署（content-only PUT，保留綁定）與線上綁定檢查。
- 三項小修補已部署（v21），線上 `RUNPOD_POD_ID` 已改為 `c7bc4h867c1x1q`（v22）。Kingsley 可在書籤硬重新載入後目視確認無卡模式的現場手記；未經要求不要開卡。
- 花費巡查 `box/runpod-spend-patrol.py` 的維護（不要另加第二個巡查）。
- Runpod 帳戶盤點；任何 Stop／清理都只在 Kingsley 要求下進行，不開卡。
- 免費出圖路徑（`worker/free-image.js`）：Horde／Pollinations 的速率與 503 回退已實作，只有 Kingsley 回報失敗時才調整；人物一致性與 KEEP 肖像同步到 pod，只在卡片已經運行時才考慮。

### 由 Kingsley 決定或親自確認

- 硬重新載入後，在應用內目視確認 Worker v18／v19／v20 的開卡（「本機 7B」／「呢個場面」／「生成樣貌」），如果仍想確認。
- 可選：在書籤上試 v20 NSFW 免費出圖路徑（由 Kingsley 自己試；未經要求不要開卡）。

### 暫停，除非 Kingsley 確認

- 把試驗開放給更多人／Publish；經濟系統；公開 Clips；語音／視訊通話；再做 H100／orbit／卡通重試；未經要求啟動任何 pod。

## 秘密

絕不把 `ACCESS_PIN`、`RUNPOD_API_KEY`、`XAI_API_KEY`、`UPDATE_KEY`、`JUPYTER_PASSWORD`、`GITHUB_PUSH_TOKEN`、任何真實通行碼、密碼、token、`.env`、`.dev.vars`、`demo.pins` 或 Worker 秘密值寫入任何 Markdown、原始碼、日誌或 commit。只可以寫變數名稱與識別用的 ID（例如 pod／volume ID `caibw5rf7f`）。
