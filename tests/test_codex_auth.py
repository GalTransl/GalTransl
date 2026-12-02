"""Codex subscription credentials stay local; browser callbacks and refresh use real HTTP."""
from __future__ import annotations

import base64
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import GalTransl.CodexAuth as auth
from GalTransl.server import JobRegistry, build_handler


@pytest.fixture
def codex(tmp_path, monkeypatch):
    monkeypatch.setenv("GALTRANSL_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(auth, "_CALLBACK_PORT", 0)
    forms, replies = [], []
    payload = base64.urlsafe_b64encode(json.dumps({
        "email": "test@example.invalid", "https://api.openai.com/auth": {"chatgpt_account_id": "account-test"},
    }).encode()).decode().rstrip("=")
    token = "header." + payload + ".signature"

    class TokenServer(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            forms.append(parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()))
            status, reply = replies.pop(0) if replies else (200, {
                "access_token": token, "refresh_token": "private-refresh", "expires_in": 3600,
            })
            raw = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    service = auth.CodexAuth()
    monkeypatch.setattr(auth, "CODEX_AUTH", service)
    with ThreadingHTTPServer(("127.0.0.1", 0), TokenServer) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        monkeypatch.setattr(auth, "_TOKEN_URL", f"http://127.0.0.1:{server.server_port}/token")
        try:
            yield service, forms, replies, tmp_path / "openai-codex-auth.json", token
        finally:
            service.cancel()
            server.shutdown()
            worker.join()


def _callback(login):
    state = parse_qs(urlsplit(login["url"]).query)["state"][0]
    return "http://localhost:1455/auth/callback?" + urlencode({"code": "test-code", "state": state})


def test_browser_callback_exchanges_pkce_and_keeps_secrets_out_of_status(codex):
    service, forms, _, path, token = codex
    login = service.start()["login"]
    parameters = parse_qs(urlsplit(login["url"]).query)
    assert parameters["redirect_uri"] == ["http://localhost:1455/auth/callback"]
    assert parameters["code_challenge_method"] == ["S256"]
    assert not login["manual"]
    port = service._server.server_port
    with urlopen(f"http://127.0.0.1:{port}" + urlsplit(_callback(login)).path + "?" + urlsplit(_callback(login)).query) as response:
        assert response.status == 200
    assert service._thread is None
    verifier = forms[0]["code_verifier"][0]
    assert parameters["code_challenge"] == [base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")]
    assert forms[0]["grant_type"] == ["authorization_code"]
    assert service.status() == {"connected": True, "account": "test@example.invalid", "login": None}
    assert token not in json.dumps(service.status())
    assert "private-refresh" not in json.dumps(service.status())
    assert json.loads(path.read_text())["access"] == token
    assert service.headers()["chatgpt-account-id"] == "account-test"
    assert auth.CodexAuth().headers()["Authorization"] == "Bearer " + token


def test_callback_requires_the_current_login_and_matching_state(codex):
    service, forms, _, path, _ = codex
    first = service.start()["login"]
    current = service.start()["login"]
    with pytest.raises(ValueError, match="登录已结束"):
        service.complete(first["id"], _callback(first))
    with pytest.raises(ValueError, match="state"):
        service.complete(current["id"], _callback(first))
    assert forms == []
    assert not path.exists()
    service.complete(current["id"], _callback(current))
    assert service.status()["connected"]


def test_busy_callback_port_supports_pasting_the_redirect_url(codex, monkeypatch):
    service, _, _, _, _ = codex
    with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as occupied:
        monkeypatch.setattr(auth, "_CALLBACK_PORT", occupied.server_port)
        login = service.start()["login"]
        assert login["manual"]
        assert service.complete(login["id"], _callback(login))["connected"]


def test_expired_credentials_refresh_once_for_concurrent_requests(codex):
    service, forms, _, path, token = codex
    login = service.start()["login"]
    service.complete(login["id"], _callback(login))
    stored = json.loads(path.read_text())
    path.write_text(json.dumps({**stored, "expires": 0}))
    with ThreadPoolExecutor(max_workers=4) as executor:
        headers = list(executor.map(lambda _: service.headers(), range(4)))
    assert all(header["Authorization"] == "Bearer " + token for header in headers)
    assert len(forms) == 2
    assert forms[1]["grant_type"] == ["refresh_token"]
    assert forms[1]["refresh_token"] == ["private-refresh"]
    assert json.loads(path.read_text())["expires"] > 0
    service.logout()
    assert not path.exists()
    with pytest.raises(ValueError, match="登录"):
        service.headers()


def test_auth_errors_do_not_echo_the_token_response(codex):
    service, _, replies, path, _ = codex
    login = service.start()["login"]
    replies.append((401, {"access_token": "must-not-leak", "error": "denied"}))
    with pytest.raises(RuntimeError, match="401"):
        service.complete(login["id"], _callback(login))
    assert "must-not-leak" not in json.dumps(service.status())
    assert not path.exists()


def test_local_auth_api_supports_login_cancel_complete_and_logout(codex):
    _, _, _, _, token = codex
    with ThreadingHTTPServer(("127.0.0.1", 0), build_handler(JobRegistry())) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}/api/model-auth/openai-codex"

        def request(action="", payload=None):
            req = Request(url + action, data=json.dumps(payload or {}).encode() if action else None,
                          headers={"Content-Type": "application/json"})
            with urlopen(req, timeout=5) as response:
                return json.load(response)

        try:
            assert request()["connected"] is False
            login = request("/login")["login"]
            assert request("/complete", {"loginId": login["id"], "callbackUrl": _callback(login)})["connected"]
            assert token not in json.dumps(request())
            assert request("/logout")["connected"] is False
            request("/login")
            assert request("/cancel")["login"] is None
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize("payload", [[], {"https://api.openai.com/auth": "invalid"}, {}])
def test_invalid_account_claims_report_an_actionable_error(codex, payload):
    service, _, replies, path, _ = codex
    login = service.start()["login"]
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    replies.append((200, {"access_token": "header." + encoded + ".signature",
                         "refresh_token": "private-refresh", "expires_in": 3600}))
    with pytest.raises(ValueError, match="账号 ID"):
        service.complete(login["id"], _callback(login))
    assert not path.exists()


def test_failed_refresh_keeps_persisted_credentials_and_allows_relogin(codex):
    service, _, replies, path, _ = codex
    login = service.start()["login"]
    service.complete(login["id"], _callback(login))
    stored = {**json.loads(path.read_text()), "expires": 0}
    path.write_text(json.dumps(stored))
    replies.append((401, {"error": "invalid_grant"}))
    with pytest.raises(RuntimeError, match="重新登录"):
        service.headers()
    assert json.loads(path.read_text()) == stored
    login = service.start()["login"]
    service.complete(login["id"], _callback(login))
    assert service.headers()["chatgpt-account-id"] == "account-test"


@pytest.mark.parametrize("path,payload", [
    ("/api/model-auth/openai-codex", None),
    ("/api/model-auth/openai-codex/login", {}),
    ("/api/openai-models", {"apiFormat": "openai-codex-responses"}),
])
def test_websites_cannot_use_the_local_subscription_account(codex, path, payload):
    service, forms, _, _, _ = codex
    with ThreadingHTTPServer(("127.0.0.1", 0), build_handler(JobRegistry())) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        request = Request(f"http://127.0.0.1:{server.server_port}" + path,
                          data=None if payload is None else json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json", "Origin": "https://untrusted.example"})
        try:
            with pytest.raises(HTTPError) as error:
                urlopen(request, timeout=5)
            assert error.value.code == 403
            assert service.status()["login"] is None
            assert forms == []
        finally:
            server.shutdown()
            worker.join()
