#!/usr/bin/env python3
"""Local preview server for case-page UI screenshots. Not part of the app."""
from __future__ import annotations

import argparse
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
AFTER = Path("/workspace/nook-runpod-bootstrap/nook-local-llm-trial/hybrid-ui/static/case.html")
STILL = ROOT / "preview-still.png"
STILL_END = ROOT / "preview-still-ending.png"

NARRATION = (
    "{nar}海霧莊外，雨打住懸崖。西側練習室嘅門曾經由內鎖住。"
    "裴慎言已被抬走，只餘下一杯已涼嘅茶、一架打開嘅三角琴，"
    "同窗邊那支似乎鬆脫嘅銅杆。大廳燈偏黃，五個人坐喺唔同角落。{/nar}\n\n"
    "程可薇先行一步，把熱毛巾放到你手邊：「柯南……警方因為山泥塌方，"
    "暫時上唔到山。拜託你，先聽佢哋講。」"
)

END_SCENE = (
    "{nar}雨勢將收未收。東邊天空只剩一條淺灰。五個人重新坐回大廳。"
    "呢一次，冇人再打岔。{/nar}"
)

CHARS = [
    {"id": "cheng_kewei", "name": "程可薇", "role": "海霧莊老闆娘"},
    {"id": "su_qinglan", "name": "蘇晴嵐", "role": "裴慎言嘅鋼琴學生"},
    {"id": "yan_zhengheng", "name": "言正衡", "role": "同場作曲家、舊對手"},
    {"id": "fang_nianbai", "name": "方念白", "role": "裴慎言嘅經紀人"},
    {"id": "wei_bei", "name": "韋北", "role": "燈光同場務"},
]

CLUES = [
    {"id": "cold_tea", "name": "已涼嘅茶",
     "detail": "練習室琴邊剩下一杯已經冷咗嘅熱茶，杯沿仲有淡淡水氣。", "found": True},
    {"id": "curtain_rod", "name": "鬆脫嘅窗簾銅杆",
     "detail": "窗邊那支銅杆看似被風暴打鬆，但接口嘅灰塵唔均勻。", "found": True},
    {"id": "locked_inside", "name": "由內反鎖嘅門",
     "detail": "練習室嘅門曾經由內鎖住，後備用匙一直喺櫃檯。", "found": True},
    {"id": "attic_hatch", "name": "天花活板",
     "detail": "練習室天花有一道只有老闆先知道嘅閣樓活板。", "found": False},
    {"id": "sale_draft", "name": "收購意向草稿",
     "detail": "賬房見到一份尚未簽字嘅收購意向。", "found": False},
]

def case_payload(ended=False):
    found = [c for c in CLUES if (c["found"] if ended else c["id"] == "cold_tea")]
    if not ended:
        found = [ {k:v for k,v in CLUES[0].items() if k != "found"} ]
    else:
        found = [ {k:v for k,v in c.items() if k != "found"} for c in CLUES if c["found"] ]
    return {
        "ok": True,
        "mode": "case",
        "nsfw": False,
        "case": {
            "id": "sea-mist-inn",
            "title": "海霧莊的最後練習",
            "subtitle": "原創密室推理 · 全齡向",
            "rating": "sfw",
            "nsfw": False,
            "characters": CHARS,
        },
        "act_id": "act5" if ended else "act1",
        "act_index": 5 if ended else 1,
        "act_title": "最後一問" if ended else "暴雨叩門",
        "allow_accuse": False,
        "is_final": bool(ended),
        "talking_to": "cheng_kewei",
        "clues": found,
        "branches": [],
        "ended": bool(ended),
        "cleared": False,
        "ending": "unsolved" if ended else None,
        "user_turns_in_act": 0,
    }

def history_payload(ended=False):
    messages = [
        {"role": "scene", "kind": "narration", "act_id": "act1", "text": NARRATION},
    ]
    if ended:
        messages += [
            {"role": "user", "text": "我再問一次。茶係邊個送入練習室？閣樓嗰條通道，邊個用過？"},
            {
                "role": "assistant",
                "name": "程可薇",
                "character_id": "cheng_kewei",
                "text": "熱茶係我送嘅，柯南。喉嚨唔舒服，我先叫老師喝一口。閣樓……平時淨係修理先會上，我今晚應客應到冇停。",
            },
            {"role": "scene", "kind": "narration", "act_id": "act5", "text": END_SCENE},
        ]
    return {"ok": True, "nsfw": False, "messages": messages, "history_turns": len(messages)}

RECAP = {
    "ok": True,
    "cleared": False,
    "intro": "時限已到，或者推論未齊，案件以未破終結。以下仍然可以回看完整劇情同你自己嘅調查紀錄。",
    "culprit": "程可薇",
    "method": "以掺了安眠藥水嘅熱茶令人困倦，再經閣樓維修通道進入已上鎖嘅練習室，將現場佈置成窗框鬆脫擊中嘅意外。",
    "motive": "裴慎言暗中同開發商簽好收購海霧莊，旅店係程可薇亡夫留下嘅家業，佢一力想保住。",
    "timeline": [
        "19:00 韋北將練習室後備匙交還櫃檯並簽收。",
        "20:20 程可薇送熱茶到練習室。",
        "20:40 蘇晴嵐結束合奏離開，當時裴仍然醒。",
        "約 20:58–21:04 程可薇經閣樓進入練習室後離開。",
        "21:10 方念白側窗見到人倒下，呼救。",
    ],
    "clues": CLUES,
    "branches": [],
}


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _qs(self):
        return parse_qs(urlparse(self.path).query)

    def _ended(self):
        qs = self._qs()
        if qs.get("ended", ["0"])[0] in {"1", "true"}:
            return True
        ref = self.headers.get("Referer") or ""
        if "ended=1" in ref or "ended=true" in ref:
            return True
        return False

    def _json(self, payload, code=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path: Path, content_type: str):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        ended = self._ended()
        if path in ("/api/case", "/api/case/"):
            return self._json(case_payload(ended))
        if path == "/api/history":
            return self._json(history_payload(ended))
        if path == "/api/case/recap":
            return self._json(RECAP)
        if path == "/api/case/still":
            url = "/preview-still-ending.png" if ended and STILL_END.exists() else "/preview-still.png"
            return self._json({"image_url": url, "status": "ready", "placeholder": False})
        if path == "/api/ime":
            return self._json({"ok": False})
        if path == "/preview-still.png":
            return self._file(STILL, "image/png")
        if path == "/preview-still-ending.png":
            return self._file(STILL_END if STILL_END.exists() else STILL, "image/png")
        if path in ("/", "/case", "/case.html"):
            html = AFTER.read_text(encoding="utf-8")
            qs = self._qs()
            if qs.get("open", ["0"])[0] in {"1", "true"}:
                html = html.replace(
                    '<details class="notebook" id="notebook">',
                    '<details class="notebook" id="notebook" open>',
                )
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_error(404)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"preview on 127.0.0.1:{args.port}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
