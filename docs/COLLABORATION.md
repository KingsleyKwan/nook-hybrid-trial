# 協作說明 — Grok Bot 與 Antigravity 經 GitHub 合作

**English summary.** How Grok Bot and Antigravity collaborate on the private **Nook hybrid trial** through this GitHub repository (`https://github.com/KingsleyKwan/nook-hybrid-trial`). This guide is for a collaborator who was not in the earlier chats. [VISION.md](../VISION.md) is the highest rule; the handoff state lives in the root [HANDOFF.md](../HANDOFF.md).

## 開始之前讀甚麼

1. [VISION.md](../VISION.md) — 產品願景與審查循環：使用者要感覺走進與林晚晴同在的夜間 VIP 病房現場。
2. [HANDOFF.md](../HANDOFF.md) — 已知狀態 / Current State、踩坑紀錄 / Lessons Learned、待辦清單 / Next Actions。
3. [README.md](../README.md) — 倉庫結構與運行概要。

## 四條合作規則（Antigravity 提出，Kingsley 已同意）

1. **根目錄交接文件。** 每次整理完「學到、知道、想做」的事，都更新根目錄 [HANDOFF.md](../HANDOFF.md)，並保持三節：
   - **已知狀態 / Current State**：哪一張 Pod ID 是唯一主卡、已部署的 Worker 版本、哪些功能只在程式碼而未部署。
   - **踩坑紀錄 / Lessons Learned**：包括五張 A40 重複開卡的原因，以及巡查沒有權限讀日誌時應怎樣處理，避免重複犯錯。
   - **待辦清單 / Next Actions**：分清哪些適合 Antigravity 在本機／前端接手，哪些留在 Grok Bot。
2. **零秘密。** 寫入本倉庫之前，確保絕不把 `ACCESS_PIN`、`RUNPOD_API_KEY`、`XAI_API_KEY`、`UPDATE_KEY`、`JUPYTER_PASSWORD`，或任何真實通行碼、密碼、token 寫進任何 Markdown 或原始碼。只可以寫變數名稱與識別用的 ID（例如 pod／volume ID `caibw5rf7f`）。推送前 grep 一次。
3. **VISION.md 是最高準則。** 兩邊都遵守：
   - 絕不改動、發布或替換正式版 Nook 1.0.1（https://aurora-bolt-royal-prairie.grok.me）。
   - 保持 CA-MTL-1 單卡上限與 $5.00/hr USD 時薪上限。
   - 永不觸碰流浪 pod `hupmwssi0x66u7`；永不終止網路磁碟 `caibw5rf7f`；永不開啟 Auto-Pay。
   - 非必要時不要只為測試而開 GPU。
4. **分支與 commit 慣例。**
   - 兩邊改動前都先 `git pull`。
   - 每個獨立任務用一個清楚的 commit message，並標明是哪個 agent 做的改動，例如 `[grok-bot]` 或 `[antigravity]`。
   - 不要 force-push `main`。

## 範圍

- **範圍內：** 本 hybrid trial — `nook-local-llm-trial/`（混合寫作、陪伴／案件介面、開場、樣貌鎖定）、`worker/`（試驗書籤 Cloudflare Worker）、`image-gen/`、`box/`（輔助腳本與花費巡查）、`docs/`。
- **範圍外：** 正式版 Nook 1.0.1；經濟系統／內購；公開 Clips／讚／留言／分享；即時語音／視訊通話；第二／三期公開創作目錄；使用 Cursor 雲端 agent。除非 Kingsley 後來明確確認。

## 建議流程

1. `git pull` 取得最新 `origin/main`。
2. 讀 `VISION.md` 與 `HANDOFF.md`，確認要做的項目在待辦清單內，而且是 Kingsley 批准的（包括 Kingsley 帶回的 Gemini 審查計劃）。
3. 從 `origin/main` 開工作分支，或直接在最新 `origin/main` 上做小改動。
4. 改程式前留意 `HANDOFF.md` 的保留項與紅線；廣東話文案從原始檔案複製，不要憑記憶重打。
5. 執行測試：`cd worker && npm test`；`python -m pytest nook-local-llm-trial/hybrid-ui/tests/ box/test_runpod_spend_patrol.py`。
6. 推送前檢查：`git status` 不含 `secrets/`、`.env*`、`.dev.vars`、`demo.pins`、`logs/`；grep 新增內容沒有秘密值或 `$file:` 佔位。
7. 用帶 agent 標籤的清楚 commit message 提交；以 fast-forward 推送到 `origin/main`，或開 Pull Request 供審查。
8. 如有新的現況、教訓或待辦，更新根目錄 `HANDOFF.md`。
9. 部署試驗 Worker、任何 Runpod 操作都不是預設步驟：只在 Kingsley 要求下進行，而且部署只用 content-only PUT（見 `HANDOFF.md`）。

## 遠端與身份

- 遠端 URL 保持不含憑證：`https://github.com/KingsleyKwan/nook-hybrid-trial.git`。不要把 token 寫進 remote 或 git config。
- 不要更改倉庫的公開／私人設定，除非 Kingsley 要求。
