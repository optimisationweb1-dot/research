"""Telegram transport (stdlib only). Failures never raise: send() returns False and the caller carries on.

Stub mode (WHALES_TG_STUB=stdout, or no token configured with stub requested) prints the message instead of
sending it; tests and the smoke run use it.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

API = "https://api.telegram.org"
LIMIT = 4000   # Telegram allows 4096 characters per message, 1024 per photo caption


def split_text(text, limit=LIMIT):
    """Split on paragraph boundaries so that every chunk fits one Telegram message."""
    if len(text) <= limit:
        return [text]
    chunks, cur = [], ""
    for para in text.split("\n\n"):
        while len(para) > limit:
            chunks.append(para[:limit])
            para = para[limit:]
        if len(cur) + len(para) + 2 > limit:
            if cur:
                chunks.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        chunks.append(cur)
    return chunks


class Telegram:
    def __init__(self, token="", chat="", stub="", out=None, timeout=20):
        self.token, self.chat, self.stub, self.timeout = token, chat, stub, timeout
        self.out = out or sys.stdout
        self.sent = 0
        self.failed = 0
        self.last_error = ""

    @property
    def configured(self):
        return bool(self.token and self.chat)

    @property
    def mode(self):
        return "stub" if self.stub else "telegram" if self.configured else "off"

    def _post(self, method, data, headers=None):
        req = urllib.request.Request(f"{API}/bot{self.token}/{method}", data=data, headers=headers or {})
        for attempt in (0, 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return bool(json.load(r).get("ok"))
            except urllib.error.HTTPError as e:
                body = e.read()[:500].decode("utf-8", "replace")
                self.last_error = f"HTTP {e.code}: {body[:200]}"
                if e.code == 429 and attempt == 0:
                    try:
                        wait = float(json.loads(body).get("parameters", {}).get("retry_after", 5))
                    except Exception:
                        wait = 5.0
                    time.sleep(min(wait, 30.0))
                    continue
                return False
            except Exception as e:
                # the token is part of the URL: never put the exception's URL into logs
                self.last_error = type(e).__name__
                return False
        return False

    def send(self, text):
        ok = True
        for chunk in split_text(text):
            if self.stub:
                print(f"----- [TG-STUB message, {len(chunk)} chars]\n{chunk}\n-----", file=self.out, flush=True)
                self.sent += 1
                continue
            if not self.configured:
                return False
            data = urllib.parse.urlencode({"chat_id": self.chat, "text": chunk,
                                           "disable_web_page_preview": "true"}).encode()
            if self._post("sendMessage", data):
                self.sent += 1
            else:
                self.failed += 1
                ok = False
        return ok

    def send_photo(self, path, caption=""):
        if self.stub:
            size = os.path.getsize(path) if os.path.exists(path) else -1
            print(f"----- [TG-STUB photo {path} ({size} bytes)] {caption[:200]}\n-----", file=self.out, flush=True)
            self.sent += 1
            return True
        if not self.configured:
            return False
        try:
            with open(path, "rb") as f:
                img = f.read()
        except OSError as e:
            self.last_error = f"photo: {e}"
            self.failed += 1
            return False
        boundary = uuid.uuid4().hex
        parts = []
        for k, v in (("chat_id", self.chat), ("caption", caption[:1000])):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="digest.png"\r\n'
                      f"Content-Type: image/png\r\n\r\n").encode() + img + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        ok = self._post("sendPhoto", b"".join(parts),
                        {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        if ok:
            self.sent += 1
        else:
            self.failed += 1
        return ok


def from_config(cfg, out=None):
    return Telegram(cfg.tg_token, cfg.tg_chat, cfg.tg_stub, out=out)
