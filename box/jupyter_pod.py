#!/usr/bin/env python3
"""Talk to the running Runpod Jupyter over the official HTTP proxy. Never print secrets."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests
import websocket

POD_ID = os.environ.get("NOOK_RUNPOD_POD_ID", "c7bc4h867c1x1q")
BASE = f"https://{POD_ID}-8888.proxy.runpod.net"
API = "https://api.runpod.io"


def _api_key() -> str:
    key = os.environ.get("RUNPOD_API_KEY") or ""
    if not key:
        raise SystemExit("RUNPOD_API_KEY is not set")
    return key


def jupyter_password() -> str:
    req = requests.get(
        f"{API}/v2/pods/{POD_ID}",
        headers={"Authorization": f"Bearer {_api_key()}"},
        timeout=30,
    )
    req.raise_for_status()
    env = (req.json().get("env") or {})
    pw = env.get("JUPYTER_PASSWORD") or ""
    if not pw:
        raise SystemExit("JUPYTER_PASSWORD missing on pod")
    return pw


class PodJupyter:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "nook-hybrid-bootstrap/1.0"
        self.xsrf = ""

    def login(self) -> None:
        r = self.s.get(f"{BASE}/login?next=%2Flab", timeout=30)
        r.raise_for_status()
        self.xsrf = self.s.cookies.get("_xsrf") or ""
        if not self.xsrf:
            m = re.search(r'name="_xsrf"\s+value="([^"]+)"', r.text)
            if m:
                self.xsrf = m.group(1)
        if not self.xsrf:
            raise SystemExit("no _xsrf from Jupyter login page")
        r = self.s.post(
            f"{BASE}/login?next=%2Flab",
            data={"_xsrf": self.xsrf, "password": jupyter_password()},
            timeout=30,
            allow_redirects=False,
        )
        # Refresh xsrf from cookies after login
        self.xsrf = self.s.cookies.get("_xsrf") or self.xsrf
        self.s.headers["X-XSRFToken"] = self.xsrf
        if r.status_code not in (200, 302, 303):
            raise SystemExit(f"Jupyter login failed: HTTP {r.status_code}")
        # Confirm we are in
        chk = self.s.get(f"{BASE}/api/status", timeout=30)
        if chk.status_code != 200:
            # older servers use /api
            chk = self.s.get(f"{BASE}/api/sessions", timeout=30)
        if chk.status_code != 200:
            raise SystemExit(f"Jupyter login did not grant API access: HTTP {chk.status_code}")

    def get(self, path: str, **kw):
        return self.s.get(f"{BASE}{path}", timeout=kw.pop("timeout", 60), **kw)

    def put(self, path: str, **kw):
        return self.s.put(f"{BASE}{path}", timeout=kw.pop("timeout", 120), **kw)

    def post(self, path: str, **kw):
        return self.s.post(f"{BASE}{path}", timeout=kw.pop("timeout", 60), **kw)

    def list_root(self) -> dict:
        r = self.get("/api/contents/")
        r.raise_for_status()
        return r.json()

    def upload_file(self, dest: str, data: bytes, timeout: int = 300) -> None:
        import base64
        body = {
            "type": "file",
            "format": "base64",
            "content": base64.b64encode(data).decode("ascii"),
        }
        # ensure parent exists
        parent = str(Path(dest).parent)
        if parent not in {".", "/", ""}:
            self._ensure_dir(parent)
        r = self.put(f"/api/contents/{dest.lstrip('/')}", json=body, timeout=timeout)
        if r.status_code not in (200, 201):
            raise SystemExit(f"upload {dest} failed: HTTP {r.status_code} {r.text[:300]}")

    def _ensure_dir(self, path: str) -> None:
        parts = [p for p in path.strip("/").split("/") if p]
        cur = []
        for p in parts:
            cur.append(p)
            joined = "/".join(cur)
            # If it exists as a directory, ok; if 404, create
            r = self.get(f"/api/contents/{joined}", timeout=30)
            if r.status_code == 200:
                continue
            body = {"type": "directory"}
            cr = self.put(f"/api/contents/{joined}", json=body, timeout=30)
            if cr.status_code not in (200, 201):
                raise SystemExit(f"mkdir {joined} failed: HTTP {cr.status_code} {cr.text[:300]}")

    def _cookie_header(self) -> str:
        return "; ".join(f"{c.name}={c.value}" for c in self.s.cookies)

    def start_kernel(self) -> str:
        r = self.post("/api/kernels", json={"name": "python3"})
        r.raise_for_status()
        return r.json()["id"]

    def shutdown_kernel(self, kid: str) -> None:
        try:
            self.s.delete(f"{BASE}/api/kernels/{kid}", timeout=15)
        except Exception:
            pass

    def execute(self, code: str, timeout: int = 120, kid: str | None = None) -> dict:
        own = False
        if kid is None:
            kid = self.start_kernel()
            own = True
        session = str(uuid.uuid4())
        ws_url = f"wss://{urlparse(BASE).netloc}/api/kernels/{kid}/channels"
        header = [
            f"X-XSRFToken: {self.xsrf}",
            f"Cookie: {self._cookie_header()}",
            f"Origin: {BASE}",
        ]
        ws = websocket.create_connection(ws_url, header=header, timeout=30)
        try:
            msg_id = str(uuid.uuid4())
            header_msg = {
                "msg_id": msg_id,
                "username": "box",
                "session": session,
                "date": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                "msg_type": "execute_request",
                "version": "5.3",
            }
            payload = {
                "header": header_msg,
                "parent_header": {},
                "metadata": {},
                "content": {
                    "code": code,
                    "silent": False,
                    "store_history": False,
                    "user_expressions": {},
                    "allow_stdin": False,
                    "stop_on_error": True,
                },
                "channel": "shell",
                "buffers": [],
            }
            ws.send(json.dumps(payload))
            stdout: list[str] = []
            stderr: list[str] = []
            ename = ""
            evalue = ""
            done = False
            deadline = time.time() + timeout
            while time.time() < deadline:
                ws.settimeout(max(1, deadline - time.time()))
                try:
                    raw = ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                if not raw:
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                parent = (msg.get("parent_header") or {}).get("msg_id")
                if parent and parent != msg_id:
                    continue
                typ = (msg.get("header") or {}).get("msg_type")
                content = msg.get("content") or {}
                if typ == "stream":
                    text = content.get("text") or ""
                    if content.get("name") == "stderr":
                        stderr.append(text)
                    else:
                        stdout.append(text)
                elif typ in {"execute_result", "display_data"}:
                    data = content.get("data") or {}
                    if "text/plain" in data:
                        stdout.append(str(data["text/plain"]) + "\n")
                elif typ == "error":
                    ename = content.get("ename") or "Error"
                    evalue = content.get("evalue") or ""
                    tb = content.get("traceback") or []
                    # Strip ANSI from traceback
                    ansi = re.compile(r"\x1b\[[0-9;]*m")
                    stderr.append(ansi.sub("", "\n".join(tb)))
                elif typ == "execute_reply":
                    done = True
                    if content.get("status") == "error" and not ename:
                        ename = content.get("ename") or "Error"
                        evalue = content.get("evalue") or ""
                    break
            if not done:
                raise TimeoutError(f"kernel execute timed out after {timeout}s")
            return {
                "stdout": "".join(stdout),
                "stderr": "".join(stderr),
                "ename": ename,
                "evalue": evalue,
                "kernel": kid,
            }
        finally:
            try:
                ws.close()
            except Exception:
                pass
            if own:
                self.shutdown_kernel(kid)


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "probe"
    j = PodJupyter()
    j.login()
    if cmd == "probe":
        root = j.list_root()
        names = [c.get("name") for c in (root.get("content") or []) if isinstance(c, dict)]
        print("login=ok")
        print("root_content=", ",".join(names[:40]))
        res = j.execute(
            "import os, shutil, subprocess, pathlib\n"
            "print('cwd', os.getcwd())\n"
            "print('home', os.environ.get('HOME'))\n"
            "print('whoami', subprocess.check_output(['whoami'], text=True).strip())\n"
            "print('workspace', os.path.isdir('/workspace'), os.listdir('/workspace')[:30] if os.path.isdir('/workspace') else None)\n"
            "print('which', shutil.which('nvidia-smi'), shutil.which('curl'), shutil.which('runpodctl'), shutil.which('python3'))\n"
            "print(subprocess.check_output(['nvidia-smi','-L'], text=True).strip())\n"
            "print('df')\n"
            "print(subprocess.check_output(['df','-h','/workspace','/'], text=True))\n",
            timeout=60,
        )
        # Filter any accidental secret-looking lines
        out = (res["stdout"] or "") + (("\nSTDERR:\n" + res["stderr"]) if res["stderr"] else "")
        out = re.sub(r"(JUPYTER_PASSWORD|api[_-]?key|password|authorization)[^\n]*", r"\1=[redacted]", out, flags=re.I)
        print(out)
        if res["ename"]:
            print("ERROR", res["ename"], res["evalue"])
            return 1
        return 0
    print("unknown command", cmd, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
