# Nook 混合對話 Only-you 試驗頁（本機）

獨立試驗，跑喺 Grok Bot 呢部電腦嘅 localhost。

**未改動 live Nook**（https://aurora-bolt-royal-prairie.grok.me），亦無貼入 Grok Build、無 Publish。

Live Nook 係 grok.me 上面嘅 SPA，打唔到呢部機嘅 `llama-server`（127.0.0.1:9931），所以先開呢個本機試驗頁做接線實驗。

## 啟動／停止

啟動（只開輕量 UI，**唔會**預先載入本地模型）：

```bash
/workspace/nook-local-llm-trial/hybrid-ui/start.sh
```

喺呢部電腦／Grok Bot 桌面嘅瀏覽器打開：

**http://127.0.0.1:9932/**

停止 UI，並一併停本地模型（若有行緊）：

```bash
/workspace/nook-local-llm-trial/hybrid-ui/stop.sh
```

所有服務只綁 `127.0.0.1`，無公開或隧道網址。唔好改 `NOOK_HYBRID_UI_HOST` 去非迴環位址，腳本會拒絕啟動。

## 私人書籤（Worker）

書籤 https://hybrid-ui.ksl-nook-box.workers.dev 喺輸入正確通行碼之後會即時進入畫面，**唔會**因為入碼就開 Runpod 顯示卡。用 Grok 主筆傾計可以喺無卡時進行（Worker 需要 secret `XAI_API_KEY` 或 `GROK_API_KEY`）。出圖（呢個場面、案件靜態圖、自動出圖、樣貌）或者揀「本機 7B」先會喺背景開 CA-MTL-1 卡；畫面繼續可用，只會喺對話入面提示「顯示卡開緊」或「出緊圖」，唔會成頁停喺開機等待。閒置停機只喺卡已經開咗嘅時候生效。Live Nook 唔會郁。

## 行為

- 角色：林晚晴（二十八歲成年女性護士），場景：頂樓 VIP 病房。呢個示範只做成人向。
- Grok 主寫（沿用 `/workspace/nook-local-llm-trial/hybrid/pipeline.py`）。
- 只有被分類為政策拒絕／生成唔到，先會啟動本地 Qwen2.5-7B 起草成段，再交 Grok 校對。角色對白入面嘅「我不能」唔會當政策拒絕。唔會做一句入面逐段拼接。
- 用到後備時，畫面會標示「後備／已校對」（或「後備（未校對）」），並顯示各階段用時。
- 未成年／違法內容由守衛攔截，兩邊模型都唔會呼叫。
- 本地模型只喺後備需要時先啟動；閒置約 2.5 分鐘會自動停，避免佔住大約 8 GiB RAM。停止 UI 亦會停模型。

## 日誌

每輪產物喺 `logs/turns/`。UI 自身日誌喺 `logs/hybrid-ui.log`。

## 呢個場面（身份先行）

出圖前要先有林晚晴嘅視覺身份錨：用「生成樣貌」出 2–4 幅 3:4 頭肩肖像再 KEEP，或「上傳樣貌」。之後「呢個場面」會對呢張臉做 image-edit，而唔係純用文字重新生成。畫風預設「柔光細緻動漫」，只改光影同畫法，唔會改眼色或髮長。後端未安裝時會温地提示，唔會令對話失敗。詳情見 `/workspace/nook-runpod-bootstrap/image-gen/RUNBOOK.md`。

## 記憶、旁白同人偶（試驗包裝，尚未上線到 volume）

- **短期記憶**：`logs/scene-state.json`（位置、衣著、姿勢、未完成步驟、心情、數值等）。開新對話／`/api/reset` 會封存再重置。
- **長期記憶**：`logs/memory/lin_wanqing.json`，精選最多 12 條事實（承諾、喜好、重要事件、更正）同跨場關係階段。開新對話後仍然保留，但唔會出現喺氣泡。
- **旁白排版**：可見回覆可用 `{nar}`、`{thought}`、`{act}` 同「」分開層次；無標記就按普通正文顯示。
- **人偶畫面**：對話區上方嘅場面圖會喺位置／衣著／姿勢或未完成步驟改變後，用而家嘅 Animagine／IP-Adapter 後端自動出一幅 mid-shot 靜態圖。對話回覆唔會被擋住。失敗時保留上一幅（或身份肖像），只喺狀態行輕輕提示。「呢個場面」掣仍然保留。唔會自己開 Runpod。
- 試驗機公開入口仍然用 `start-runpod.sh`（`0.0.0.0:9932`，PIN 閘）。唔好用 `start.sh` 去做公開綁定。

## 私人故事試驗（第一期）

案件頁同陪伴頁而家有：邊寫邊出（`/api/chat` 可回 `text/event-stream`）、現場／查案手記、輸入框旁邊揀「Grok 主筆」或「本機 7B」、圖文開場，以及每句回覆後喺背景自動出圖（可閂）。有 xAI API key 就用可串流嘅 HTTP API；冇 key 就仍然用 Grok 指令列，畫面路徑一樣。Live Nook 唔會郁。公開目錄同創作發布唔屬於呢一期。
