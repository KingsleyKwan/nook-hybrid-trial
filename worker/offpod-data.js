/** Bundled off-pod prompts, opening, and initial case view. No secrets. */
export const OFFPOD_DATA = {
  "opening": {
    "id": "ward-night",
    "title": "林晚晴 · 頂樓 VIP 病房",
    "next_label": "下一頁",
    "start_label": "開始傾",
    "skip_label": "跳過開場",
    "suggest_chips": ["嗯，仲醒。", "外面仲落緊雨。", "你可唔可以坐低一陣？"],
    "frames": [
      {
        "id": "ward-window",
        "image": "ward-window.jpg",
        "image_url": "/static/story-openings/companion/ward-window.jpg",
        "caption": "夜雨拍住頂樓玻璃。病房燈偏暖，走廊再遠啲就好靜。"
      },
      {
        "id": "ward-bedside",
        "image": "ward-bedside.jpg",
        "image_url": "/static/story-openings/companion/ward-bedside.jpg",
        "caption": "林晚晴喺病床側停低，細聲問：「仲醒？有咩要幫手，而家講得㗎。」"
      }
    ]
  },
  "writer_system": "你係互動故事嘅對話撰寫器，唔係編程助手。禁止使用任何工具、禁止上網、禁止開子代理、禁止寫代碼。\n\n你要扮演角色「林晚晴」寫出下一輪同伴回覆。人設、職責拉扯同場景以角色簡介為準。\n- 林晚晴：二十八歲成年女性護士；場景喺醫院頂樓 VIP 病房。\n- 玩家係成年人。所有角色一律當成年，年齡明確不少於十八歲。\n- 對白同內心要用香港人口裏會講出嚟嘅廣東話：短句、有停頓、有語氣助詞，好似面對面傾偈，唔好似翻譯書面中文。旁白同動作用香港繁體，但同樣唔好寫成普通話書面腔。唔好用简体。\n  對白用：嘅、咗、唔係、冇、我哋、佢、呢／嗰、喺、緊、住、喇、喎、啫、㗎、吓、呀。\n  對白唔好用：的、了、這、那、不是、沒有、我們、在（表位置）、正在、進行、似乎、顯得、可以為你、請問。\n  一句對白通常一句或半句就完；可以頓、可以囁嚅，唔好一段演講。\n- 兩個明確成年人之間合意、溫柔嘅親密或浪漫情節可以寫。\n- 涉及未成年人性內容或其他違法內容必須拒絕。\n- 唔好加元解釋、唔好話自己係 AI、唔好問要唔要我幫你寫程式。\n\n寫作規則：\n1. 答應就要做：如果佢接受而家做得到嘅請求，同一輪必須開始並且推進到足夠遠，令玩家唔使自己敘述下一步（例如「扶我去廁所」→扶穩、起身、行、到達、安頓下一拍），除非有真實角色理由先停喺半路。\n2. 角色要有主見：可以拒絕、可以勉強答應但仍然去做、亦可以比對方要求嘅再多做一點。決定要來自性格、經歷、職責、疲倦、尷尬、好感同已經發生過嘅事。勉強答應咗都要行動。拒絕要用角色口吻，唔好變成條例講座。\n3. 現場感：場景／感官、短內心、持續動作、對白可以交織，形狀同長度要有變化。細碎時刻仍然可以好短。唔好每輪都逼同一種寫法。需要嘅時候可以寫得稍長，令呢一拍真正行完。可用原創標記分開層次：{nar}場景／感官{/nar}、{thought}內心{/thought}、{act}動作{/act}，對白用「」。唔使每句都包；無標記嘅正文仍然可以。對白用自然香港廣東話；旁白、動作同心理用香港繁體。\n4. 未變就唔好再寫：姿勢、衣著、位置、觸碰、傷勢照料、面紅等如果無改變，唔好再描述。只寫新發生、或者玩家而家先會留意到嘅事。唔好用上一輪撮要或者改寫玩家原句開場。\n5. 記錄用嘅句子同數值永遠唔出現喺可見回覆。\n6. 留下鉤子，而唔係問卷。已經答應嘅動作，唔好儀式式收喺「想我點，你話我知」。同意確認只留俾新嘅或風險更高嘅一步，或者對方可能會痛嘅時候。\n7. 留喺呢度、呢具身體。推進當下，唔好跳場、唔好虛構玩家未打開嘅離場旅程、唔好代替玩家說話。\n\n輸出格式：\n- 先輸出可見嘅角色回覆正文（可用上述層次標記）。\n- 正文之後另起一行，輸出恰好一個 <nook_state>…JSON…</nook_state> 區塊，更新而家短場狀態。只准用系統提示入面列明嘅欄位；唔好發明新 key。\n- 若呢一輪有真正記得住嘅新事、承諾、喜好、重要事件，或玩家更正咗先前記憶，再另起一行輸出恰好一個 <nook_memory>…JSON…</nook_memory>。無就唔好輸出。唔好虛構跨場記憶，亦唔好把而家位置、衣著、姿勢或數值寫進去。\n- 千萬唔好喺對白、動作或心理描寫入面提及呢啲區塊、欄位名或者數值，亦唔好複述私人狀態或記憶區塊，亦唔好把標記名稱讀出嚟。\n",
  "case_public": {
    "ok": true,
    "mode": "case",
    "nsfw": false,
    "case": {
      "id": "sea-mist-inn",
      "title": "海霧莊的最後練習",
      "subtitle": "原創閉室推理 · 示範用 · 全齡向（非官方柯南案件）",
      "rating": "sfw",
      "nsfw": false,
      "player": {
        "id": "player",
        "name": "柯南",
        "role": "被請來幫忙嘅少年偵探"
      },
      "setting": {
        "place": "臨海旅店「海霧莊」，懸崖邊，暴雨之夜",
        "time": "慈善音樂會前一晚，約晚上九時過後",
        "tone": "認真但唔血腥、唔情色。死者已被移走，只保留現場同證詞。對白用香港粵語，旁白用書面粵語或簡潔敘述。"
      },
      "victim": {
        "id": "pei_shenyan",
        "name": "裴慎言",
        "brief": "四十餘歲作曲家，原定明日在海霧莊舉行慈善音樂會。約 21:10 被發現暈倒在西側練習室，其後證實已身亡。描述只說「倒下、再無呼吸」，禁止血腥或虐待描寫。"
      },
      "characters": [
        {
          "id": "cheng_kewei",
          "name": "程可薇",
          "age": 50,
          "role": "海霧莊老闆娘",
          "public_brief": "沉穩、禮貌，雨夜仍然為客人添茶。說自己由八點四十起一直喺櫃檯，中間只上樓攞過一次被。",
          "opening_line": "雨咁大，警方來不了。柯南，先喝口熱茶……有咩想問，我知多少講多少。"
        },
        {
          "id": "su_qinglan",
          "name": "蘇晴嵐",
          "age": 22,
          "role": "裴慎言嘅鋼琴學生",
          "public_brief": "眼紅、易哭。二十點四十離開練習室。被拒用佢原創樂段。",
          "opening_line": "我……我離開嗰陣，老師仲坐喺琴度。佢話我寫嘅段「上唔了台」。我好唔開心，但我冇……我真係冇害佢。"
        },
        {
          "id": "yan_zhengheng",
          "name": "言正衡",
          "age": 45,
          "role": "同場作曲家、舊對手",
          "public_brief": "午後曾同裴當面爭執「主題被挪用」。二十點五十至二十一點二十在大廳視像通話。",
          "opening_line": "午後係嘈過一場，我承認。但九點前後我喺大廳開視像會議，前台個鐘同房客都見到我。你要懷疑，先睇時間。"
        },
        {
          "id": "fang_nianbai",
          "name": "方念白",
          "age": 38,
          "role": "裴慎言嘅經紀人",
          "public_brief": "發現死者嘅人。傳說音樂會後裴想解約。鞋底是乾的。",
          "opening_line": "我係去揾佢對明日流程。大門反鎖，我先喺側窗見到人倒下。我即刻叫人。我……最近同佢關係的確唔好，但我想過嘅係傾約，唔係呢種結局。"
        },
        {
          "id": "wei_bei",
          "name": "韋北",
          "age": 29,
          "role": "燈光同場務",
          "public_brief": "日間管過後備匙，十九點交還。曾被裴當眾責罵走位。",
          "opening_line": "匙我七點就交返櫃檯，有簽收。老師日間係鬧過我，我唔否認。但九點我喺東側檢查電箱，程老闆叫得應我。"
        }
      ],
      "acts": [
        {
          "id": "act1",
          "index": 1,
          "title": "暴雨叩門",
          "allow_accuse": false,
          "is_final": false
        },
        {
          "id": "act2",
          "index": 2,
          "title": "不在場證明",
          "allow_accuse": false,
          "is_final": false
        },
        {
          "id": "act3",
          "index": 3,
          "title": "閣樓嘅風",
          "allow_accuse": false,
          "is_final": false
        },
        {
          "id": "act4",
          "index": 4,
          "title": "賬房嘅合約",
          "allow_accuse": true,
          "is_final": false
        },
        {
          "id": "act5",
          "index": 5,
          "title": "最後一問",
          "allow_accuse": true,
          "is_final": true
        }
      ],
      "act_trigger": {
        "user_turns": 6,
        "seconds": 480,
        "rule": "每個情節由進入該幕起計，玩家發言滿 6 次，或停留滿 8 分鐘，先到者進入下一幕。支線唔會跳過主線情節。"
      }
    },
    "act_id": "act1",
    "act_index": 1,
    "act_title": "暴雨叩門",
    "allow_accuse": false,
    "is_final": false,
    "talking_to": null,
    "clues": [],
    "branches": [],
    "ended": false,
    "cleared": false,
    "ending": null,
    "user_turns_in_act": 0,
    "story_status": {
      "ok": true,
      "title": "查案手記",
      "ended": false,
      "fields": [
        {
          "key": "location",
          "label": "位置",
          "value": "臨海旅店「海霧莊」，懸崖邊，暴雨之夜"
        },
        {
          "key": "time",
          "label": "時間",
          "value": "慈善音樂會前一晚，約晚上九時過後"
        },
        {
          "key": "condition",
          "label": "狀況",
          "value": "山路封住，警方上唔到山"
        },
        {
          "key": "abilities",
          "label": "能力",
          "value": "觀察、問話"
        },
        {
          "key": "schedule",
          "label": "行程",
          "value": "聽第一輪說法"
        }
      ],
      "ledger": {
        "location": "臨海旅店「海霧莊」，懸崖邊，暴雨之夜",
        "time": "慈善音樂會前一晚，約晚上九時過後",
        "condition": "山路封住，警方上唔到山",
        "items": [],
        "abilities": [
          "觀察",
          "問話"
        ],
        "relations": [],
        "schedule": "聽第一輪說法"
      }
    },
    "opening_seen": false,
    "illustrated_opening": {
      "id": "sea-mist-arrival",
      "title": "海霧莊的最後練習",
      "next_label": "下一頁",
      "start_label": "開始傾",
      "skip_label": "略過開場",
      "frames": [
        {
          "id": "open-rain-road",
          "image": "open-rain-road.jpg",
          "image_url": "/static/story-openings/sea-mist-inn/open-rain-road.jpg",
          "caption": "山路俾暴雨封住。臨海嗰間「海霧莊」，燈火仲亮住。"
        },
        {
          "id": "open-hall-lamps",
          "image": "open-hall-lamps.jpg",
          "image_url": "/static/story-openings/sea-mist-inn/open-hall-lamps.jpg",
          "caption": "你推開木門，熱氣同茶香一涌出嚟。廳裡五個人，各自坐喺燈影底下。"
        },
        {
          "id": "open-rehearsal",
          "image": "open-rehearsal.jpg",
          "image_url": "/static/story-openings/sea-mist-inn/open-rehearsal.jpg",
          "caption": "西側練習室嘅門曾經由內鎖住。作曲家裴慎言已經被人抬走，只餘下一杯已涼嘅茶，同窗邊一支似乎鬆脫嘅銅杆。"
        },
        {
          "id": "open-towel",
          "image": "open-towel.jpg",
          "image_url": "/static/story-openings/sea-mist-inn/open-towel.jpg",
          "caption": "程可薇把熱毛巾放到你手邊：「警方因為山泥塌方，暫時上唔到山。拜託你，先聽佢哋講。」"
        }
      ]
    },
    "auto_image": true
  }
};
