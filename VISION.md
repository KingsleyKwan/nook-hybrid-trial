# Nook 產品願景說明

This file is the product-vision brief for the **Nook hybrid trial**. Nook is a private, Only-you AI companion and story chat: the reader should feel they have walked into a lived scene with the character, not into an abstract messenger. This repository is the box-local / Runpod trial at https://hybrid-ui.ksl-nook-box.workers.dev — not the live Nook 1.0.1 app at https://aurora-bolt-royal-prairie.grok.me. Please review and plan against that lived-scene purpose. Write a concrete, prioritized plan (what to keep, what to change, what not to touch). Do not propose cloning another product’s logo, brand, CSS, art, composition, or character names. Do not expand into the out-of-scope list unless you flag it as a question for Kingsley.

---

## 這份文件給誰看

這是 Kingsley 交給 Gemini 審查與規劃用的說明，寫明他想要的理想效果。請先讀這份文件，再看倉庫裡的程式與畫面。

預期的合作循環如下：

1. Gemini 審查本倉庫與這份願景說明。
2. Gemini 就寫作、介面、美術、出圖、GPU／花費，以及手機體驗，提出邁向「走進現場」的計劃。不要建議仿製其他產品的品牌或角色；範圍外的項目除非先向 Kingsley 發問，否則不要寫進計劃。
3. Kingsley 會把計劃帶回負責這個試驗的 Grok Bot／AI Chatroom，在這裡實作。
4. 改動再次放到 GitHub，由 Gemini 再審查。
5. 如此重複，直到產品達到理想效果。

評審時，請以「使用者是否走進與角色同在的現場」作為判斷介面與文案的首要標準，並盡量提出具體、有優先次序的計劃：保留什麼、改什麼、不要動什麼。

## 這是什麼，不是什麼

產品名稱是 **Nook**。本倉庫是箱內本機／Runpod 的 **hybrid trial**（書籤：https://hybrid-ui.ksl-nook-box.workers.dev），用來試驗陪伴對話、開場、出圖與花費控制。

這不是已上線的 Only-you **Nook 1.0.1**。正式版在 https://aurora-bolt-royal-prairie.grok.me（齒輪頁顯示版本 1.0.1）。除非 Kingsley 後來明確要求發布，否則不要改動、發布或替換正式版。

## 最重要的目的

Nook 是私人的 Only-you AI 陪伴／故事對話：使用者要感覺自己走進了角色正在生活的現場，而不是打開一個抽象圖示的即時通訊介面。這是判斷介面與文案好壞的標準。

感覺上可以接近某些現有陪伴產品的「人在現場」氛圍，但必須是原創內容與原創外殼。禁止仿製 Saylo、Emochi、Polybuzz、NariYume 的標誌、品牌、CSS、素材、構圖或角色名稱（例如韓書妍、羅沛欣），也禁止逐字抄襲他們的文案。

## 使用範圍、語言與安全

- 只給自己用的私人產品，不是公開產品。較早時曾允許 10 組安全示範碼（SFW demo）；後來有一項「把故事創作開放給其他人」的想法仍暫停，在 Kingsley 確認之前不要實作，也不要 Publish。
- 通行碼登入：每一組通行碼等於一個帳戶。本文件與倉庫說明都不應寫出真實通行碼。
- 語言：英文，及／或香港繁體中文（zh-Hant）。除非他明確要求，否則不要用簡體中文。
- 所有角色與畫面中的人物都必須是 18 歲或以上。涉及兒童或青少年時，NSFW 必須關閉。官方試煙（smoke）只做 SFW。不可越獄或迴避 Grok／xAI 的安全政策。

## 寫作、記憶與排版

- 主筆是 Grok。若 Grok 無法生成某句的一部分，該部分交由本機模型；若整段對白方向都無法由 Grok 生成，則由本機起草、Grok 校對。不要在同一句裡做 token 拼接。
- 本機對話模型：`bartowski/Qwen2.5-7B-Instruct-GGUF` 的 Q4_K_M，由 `llama-server` 監聽 `127.0.0.1:9931`。
- 沒有顯示卡時，只用 Grok 寫作也必須能用，不必為了傾計而啟動 GPU。Worker 使用秘密名稱 `XAI_API_KEY` 或 `GROK_API_KEY`（只提名稱，不寫值）。
- 對白應像香港口語廣東話，自然，不要把世界觀設定當成台詞朗讀。
- 角色與長期記憶對使用者隱藏，不應出現在氣泡裡當說明書。
- 旁白要有層次分明的排版。
- 對話中的人偶／場面靜態圖要跟住當下故事節奏，而不是一張固定頭像。

## 現時試驗種子：林晚晴 · 頂樓 VIP 病房

開場是圖文冷開場：只有海報、說明，以及「開始／跳過」。在開始或跳過之前，隱藏模型載入／「開新對話」狀態、「Grok 主筆」、輸入框與「現場手記」。開始後應落在一個可回覆的節拍，並提供簡短芯片，用來回答角色的提問。

返回或續玩時，不要重播冷開場。「開新對話」則應重播開場。

以下文案必須保持用字（含指定漢字）：

- 標題：林晚晴 · 頂樓 VIP 病房
- 開始：開始傾
- 跳過：跳過開場（不是「略過開場」）
- 第一幅說明：夜雨拍住頂樓玻璃。病房燈偏暖，走廊再遠啲就好靜。
- 第二幅說明必須是：林晚晴喺病床側停低，細聲問：「仲醒？有咩要幫手，而家講得㗎。」
  - 「喺」用 U+55BA（如「喺度」），不要寫成「喉」或「喎」
  - 「咩」用 U+54A9（如「咩事」），不要用 U+54A5，也不要寫成「哪」
  - 「㗎」用 U+35CE，不要寫成「嘅」
- 芯片是玩家回答「仲醒？」的短句：
  - 「嗯，仲醒。」（「嗯」用 U+55EF，不要寫成「嘴」）
  - 「外面仲落緊雨。」
  - 「你可唔可以坐低一陣？」
- 輸入框提示：你想講咩……

開場文案的審查意見見 [`docs/opening-林晚晴-廣東話PR大師.md`](docs/opening-林晚晴-廣東話PR大師.md)。

樣貌鎖定：臉、頭髮、眼鏡以咖啡店插畫為參考（波浪銅色／赤褐髮、圓框眼鏡、粉玫瑰色眼睛、成年 28 歲）。預設服裝是立領白色護士制服加淺藍色開襟毛衣，徽章空白；場景是夜間 VIP 病房。倉庫內已有鎖定肖像與開場靜態圖；咖啡店參考圖見 [`docs/references/lin-wanqing-cafe-look-reference.jpg`](docs/references/lin-wanqing-cafe-look-reference.jpg)。

官方試煙角色是銀白頭髮、藍眼睛、蕾絲上衣，不得把那套身份覆寫成林晚晴的預設鎖定。

## 出圖與顯示卡

- 對話中的「呢個場面」應畫出環境，以及當下的動作、姿勢與衣著，而不是只有特寫肖像。
- 另有「生成樣貌」與上傳樣貌。
- 預設畫風是「柔光細緻動漫」，也有「真實系」。
- 圖像後端是 Animagine XL 3.1。
- 控制 Runpod 花費：不用或閒置的 pod 應停止（stop），不要刪除（delete）。單用 Grok 寫作不可因此開卡。只有在出圖，或使用者選擇「本機 7B」時，才在背景啟動 GPU；不要用整頁「開緊機」、等待或空白載入把畫面卡住。
- 網路磁碟 `caibw5rf7f` 已鎖定，不可終止。自動建卡的時薪上限是 5.00 美元。優先使用費用較溫和、約 48GB 的 A40 級卡片，並且只在 CA-MTL-1。不要開啟 Auto-Pay。不要把流浪的 A5000（`hupmwssi0x66u7`）當成替代方案來啟動。
- 官方拼寫是 Runpod（只有 R 大寫）。費用以美元計算。

## 目前技術狀態

> 2026-12-04 更新：以下一段是 2026-11-29 的紀錄。最新的已知狀態、踩坑紀錄與待辦清單，以及經 GitHub 合作的規則，見根目錄 [HANDOFF.md](HANDOFF.md) 與 [docs/COLLABORATION.md](docs/COLLABORATION.md)。

截至 2026 年 11 月 29 日約 01:28（香港時間，Asia/Hong_Kong）：

- Worker `hybrid-ui` 第 18 版內容部署已上線。延後開卡的路徑已修好：「呢個場面」、「生成樣貌」或「本機 7B」應在背景開卡，並在頁首維持「顯示卡開緊」。
- 無卡時的 Grok 寫作可用，前提是 Worker 已設定秘密 `XAI_API_KEY`。
- 開場靜態圖與床邊背景已使用第 3 版咖啡店樣貌的護士。
- 磁碟上 KEEP 的肖像可能仍是舊的官方試煙樣貌，要等到在已運行的 pod 上覆寫後才會更新。
- 六段式手機陪伴版面，以及 `/case` 的修飾，已包在這個套件裡，仍待 Kingsley 目視確認。未確認的修飾，不要當成已完成的產品質素。

## 現階段不要做的事

除非 Kingsley 後來明確確認，否則不要做：

- 經濟系統或應用內購買
- 公開的 Clips、讚、留言、分享
- 儲值、金幣、廣告
- 即時語音或視訊通話
- 第二、三期的創作工具或公開目錄
- 發布或改動正式版 Nook 1.0.1
- 在圖像或劇情中使用官方柯南 IP
- 開啟 Auto-Pay
- 終止上述網路磁碟
- 使用 Cursor 雲端 agent（他不想在這項工作上消耗 Cursor tokens）

## 案件示範須同時可用

另有一條案件示範路徑：《海霧莊的最後練習》，入口是 `/case`，內容為 SFW。陪伴模式必須繼續可用，不能因為案件示範而壞掉。
