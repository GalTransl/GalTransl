"""OpenAI Codex subscription login, adapted from Pi's ChatGPT OAuth flow.

Reference: earendil-works/pi 4a5b4a0f05301292954cead3b31c7bfe1b080172.
See plugins/openai-codex/LICENSE for the upstream license.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from GalTransl.RuntimePaths import get_user_data_dir

_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
_AUTHORIZE_URL = "https://auth.openai.com/oauth/authorize"
_TOKEN_URL = "https://auth.openai.com/oauth/token"
# OpenAI registers this redirect URI; it is independent of the application's backend port.
_REDIRECT_URI = "http://localhost:1455/auth/callback"
_CALLBACK_PORT = 1455


@dataclass
class _Credentials:
    access: str
    refresh: str
    expires: float
    account_id: str
    email: str


@dataclass
class _Login:
    id: str
    verifier: str
    state: str
    url: str
    error: str = ""


class CodexAuth:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._login: _Login | None = None
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._timer: threading.Timer | None = None

    def status(self) -> dict:
        with self._lock:
            credentials = self._load()
            login = self._login
            return {
                "connected": credentials is not None,
                "account": credentials.email or credentials.account_id if credentials else "",
                "login": {"id": login.id, "url": login.url, "error": login.error,
                          "manual": self._server is None} if login else None,
            }

    def start(self) -> dict:
        self.cancel()
        verifier = secrets.token_urlsafe(32)
        state = secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        url = _AUTHORIZE_URL + "?" + urlencode({
            "response_type": "code", "client_id": _CLIENT_ID, "redirect_uri": _REDIRECT_URI,
            "scope": "openid profile email offline_access", "code_challenge": challenge,
            "code_challenge_method": "S256", "state": state, "id_token_add_organizations": "true",
            "codex_cli_simplified_flow": "true", "originator": "galtransl",
        })
        login = _Login(secrets.token_hex(16), verifier, state, url)
        owner = self

        class Callback(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                pass  # The callback URL contains an authorization code.

            def do_GET(self) -> None:
                if urlsplit(self.path).path != "/auth/callback":
                    self.send_error(404)
                    return
                try:
                    owner.complete(login.id, self.path)
                    status, body = 200, b"GalTransl: OK. You can close this tab."
                except (ValueError, RuntimeError, httpx.HTTPError):
                    status, body = 400, b"GalTransl: login failed. Return to the app and try again."
                self.send_response(status)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

        class CallbackServer(ThreadingHTTPServer):
            allow_reuse_address = False

        with self._lock:
            self._login = login
            try:
                self._server = CallbackServer(("127.0.0.1", _CALLBACK_PORT), Callback)
            except OSError:
                # Like Pi, allow pasting the redirect URL when Codex CLI owns the callback port.
                self._server = None
            if self._server:
                self._thread = threading.Thread(target=self._server.serve_forever,
                                                kwargs={"poll_interval": 0.01}, daemon=True)
                self._thread.start()
            self._timer = threading.Timer(600, self.cancel, args=(login.id,))
            self._timer.daemon = True
            self._timer.start()
        return self.status()

    def complete(self, login_id: str, callback_url: str) -> dict:
        with self._lock:
            login = self._login
            if login is None or login.id != login_id:
                raise ValueError("登录已结束，请重新点击「登录 OpenAI Codex」。")
            query = parse_qs(urlsplit(callback_url).query)
            state = query.get("state", [""])[0]
            if not secrets.compare_digest(state, login.state):
                raise ValueError("登录回调的 state 不匹配，请粘贴本次登录的完整回调链接。")
            code = query.get("code", [""])[0]
            if not code or query.get("error"):
                raise ValueError("OpenAI 未完成授权，请重新登录。")
            try:
                credentials = self._exchange({"grant_type": "authorization_code", "code": code,
                                              "code_verifier": login.verifier, "redirect_uri": _REDIRECT_URI})
                self._save(credentials)
            except (ValueError, RuntimeError, httpx.HTTPError) as exc:
                login.error = str(exc)
                raise
        self.cancel(login_id)
        return self.status()

    def cancel(self, login_id: str = "") -> None:
        with self._lock:
            if login_id and (self._login is None or self._login.id != login_id):
                return
            server, thread, timer = self._server, self._thread, self._timer
            self._login = self._server = self._thread = self._timer = None
        if timer:
            timer.cancel()
        if server:
            server.shutdown()
            server.server_close()
        if thread:
            thread.join()

    def logout(self) -> dict:
        self.cancel()
        with self._lock:
            (get_user_data_dir() / "openai-codex-auth.json").unlink(missing_ok=True)
        return self.status()

    def headers(self) -> dict[str, str]:
        with self._lock:
            credentials = self._load()
            if credentials is None:
                raise ValueError("请在「模型设置」中登录 OpenAI Codex 订阅账号。")
            if credentials.expires <= time.time() + 60:
                credentials = self._exchange({"grant_type": "refresh_token", "refresh_token": credentials.refresh})
                self._save(credentials)
            return {"Authorization": "Bearer " + credentials.access, "chatgpt-account-id": credentials.account_id,
                    "originator": "galtransl", "OpenAI-Beta": "responses=experimental"}

    def _load(self) -> _Credentials | None:
        path = get_user_data_dir() / "openai-codex-auth.json"
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not all(isinstance(raw.get(key), str) and raw[key]
                for key in ("access", "refresh", "account_id")) or not isinstance(raw.get("expires"), (int, float)):
            raise ValueError("OpenAI Codex 登录信息无效，请退出后重新登录。")
        return _Credentials(raw["access"], raw["refresh"], raw["expires"], raw["account_id"], str(raw.get("email") or ""))

    def _save(self, credentials: _Credentials) -> None:
        path = get_user_data_dir() / "openai-codex-auth.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = output.name
            json.dump(asdict(credentials), output)
        try:
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _exchange(self, form: dict[str, str]) -> _Credentials:
        with httpx.Client(timeout=30) as client:
            response = client.post(_TOKEN_URL, data={"client_id": _CLIENT_ID, **form})
        if not response.is_success:
            raise RuntimeError(f"OpenAI Codex 授权失败（HTTP {response.status_code}），请重新登录。")
        try:
            raw = response.json()
        except (ValueError, UnicodeError) as exc:
            raise ValueError("OpenAI Codex 授权响应不是合法的 JSON，请重新登录。") from exc
        if not isinstance(raw, dict) or not all(isinstance(raw.get(key), str) and raw[key]
                for key in ("access_token", "refresh_token")) or not isinstance(raw.get("expires_in"), (int, float)):
            raise ValueError("OpenAI Codex 授权响应缺少登录信息，请重新登录。")
        parts = raw["access_token"].split(".")
        if len(parts) != 3:
            raise ValueError("OpenAI Codex 返回了无效的登录令牌。")
        try:
            payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        except (ValueError, UnicodeError) as exc:
            raise ValueError("OpenAI Codex 返回了无效的登录令牌。") from exc
        claim = payload.get("https://api.openai.com/auth") if isinstance(payload, dict) else None
        account_id = claim.get("chatgpt_account_id") if isinstance(claim, dict) else None
        if not isinstance(account_id, str) or not account_id:
            raise ValueError("OpenAI Codex 授权响应缺少账号 ID，请重新登录。")
        return _Credentials(raw["access_token"], raw["refresh_token"], time.time() + raw["expires_in"],
                            account_id, str(payload.get("email") or ""))


CODEX_AUTH = CodexAuth()
