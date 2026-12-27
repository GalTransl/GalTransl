from __future__ import annotations

import asyncio
import json
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import OpenerDirector, Request, urlopen

import pytest
from openai import AsyncOpenAI, DefaultHttpxClient, OpenAI

from GalTransl import GALTRANSL_VERSION
from GalTransl.Agent.llm_backend import resolve_llm_backend
from GalTransl.ModelAPI import (
    ANTHROPIC_MESSAGES, CHAT_COMPLETIONS, MODEL_API_HISTORY, RESPONSES,
    create_chat, create_chat_async, model_list_request, model_session_headers, resolve_model_endpoint,
)
from GalTransl.server import JobRegistry, build_handler


_TOOLS = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
_MESSAGES = [
    {"role": "system", "content": "Translate names"},
    {"role": "user", "content": [{"type": "text", "text": "Read the label"},
                                  {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]},
]


@contextmanager
def _serve(handler):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def provider():
    requests, replies = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.do_POST()

        def do_POST(self):
            payload = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            requests.append((self.path, dict((key.lower(), value) for key, value in self.headers.items()),
                             json.loads(payload) if payload else None))
            reply = replies.pop(0)
            if isinstance(reply, list):
                raw = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in reply).encode()
                media_type = "text/event-stream"
            else:
                raw, media_type = json.dumps(reply).encode(), "application/json"
            self.send_response(200)
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with _serve(Handler) as url:
        yield url, requests, replies


@pytest.mark.parametrize("agent", ["translation", "extraction"])
def test_agent_responses_cache_key_survives_turns_without_session_headers(provider, monkeypatch, tmp_path, agent):
    from GalTransl.Agent.models import AgentState
    from GalTransl.Agent.runner import AgentRunner
    from GalTransl.Agent.session_store import SessionStore
    from GalTransl.Extraction.runner import ExtractionRunner

    url, requests, replies = provider
    monkeypatch.setenv("GALTRANSL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr("GalTransl.Agent.runner.load_app_settings", lambda: {})
    for session, caching in [("first", "auto"), ("first", "auto"), ("other", "auto"), ("", "auto"), ("first", "off")]:
        profile = {"OpenAI-Compatible": {"promptCaching": caching, "tokens": [
            {"endpoint": url + "/v1", "apiFormat": RESPONSES, "modelName": "test", "token": "test-key"}]}}
        state = AgentState(project_dir=str(tmp_path), session_id=session, backend_profile_data=profile,
                           mnemon_snapshot="", messages=list(_MESSAGES))
        if agent == "extraction":
            store = SessionStore(str(tmp_path), session, directory=str(tmp_path / "execution"))
            paths = {"workspace": str(tmp_path), "game_dir": str(tmp_path)}
            available = {"skills": [], "settings": {"skill_dir": str(tmp_path)}}
            runner = ExtractionRunner(state, store, paths, available, lambda *args: None)
        else:
            runner = AgentRunner(state)
        runner._resolve_llm()
        with runner._openai_client:
            for _ in range(2):
                replies.append([{"type": "response.completed", "response": {"id": "r", "status": "completed", "output": []}}])
                list(runner._open_stream(include_usage=True))
                state.messages.append({"role": "user", "content": "Continue"})
    keys = [body.get("prompt_cache_key") for _, _, body in requests]
    assert len(keys) == 10
    assert keys[0] and keys[0] != "first" and keys[:4] == [keys[0]] * 4
    assert keys[4] and keys[4] == keys[5] != keys[0]
    assert keys[6:] == [None] * 4
    assert all("session-id" not in headers and body["store"] is False for _, headers, body in requests)


@pytest.mark.parametrize("status, message, retry", [
    (400, "Unknown parameter: prompt_cache_key", True), (422, "prompt_cache_key: extra field", True),
    (400, "Unknown parameter: tools", False), (429, "prompt_cache_key rate limit", False),
    (400, "Invalid tools; request also includes prompt_cache_key", False),
])
def test_agent_responses_only_retries_rejected_cache_key(monkeypatch, status, message, retry):
    from GalTransl.Agent.models import AgentState
    from GalTransl.Agent.runner import AgentRunner

    calls = []

    def send(client, api_format, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            error = RuntimeError(message)
            error.status_code = status
            raise error
        return iter(())

    monkeypatch.setattr("GalTransl.Agent.runner.create_chat", send)
    runner = AgentRunner(AgentState(session_id="first", messages=list(_MESSAGES)))
    runner._api_format = RESPONSES
    runner._responses_cache_key = "key"
    if retry:
        runner._open_stream(include_usage=True)
        runner._open_stream(include_usage=True)
        assert [call.get("prompt_cache_key") for call in calls] == ["key", None, None]
    else:
        with pytest.raises(RuntimeError, match=message):
            runner._open_stream(include_usage=True)
        assert len(calls) == 1


def test_responses_stream_keeps_encrypted_reasoning_with_its_tool_call(provider):
    url, requests, replies = provider
    reasoning = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "encrypted"}
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "lookup", "arguments": '{"q":1}'}
    replies.extend([
        [{"type": "response.output_item.added", "output_index": 1, "item": {**call, "arguments": ""}},
         {"type": "response.function_call_arguments.delta", "output_index": 1, "delta": '{"q":'},
         {"type": "response.function_call_arguments.delta", "output_index": 1, "delta": "1}"},
         {"type": "response.completed", "response": {"id": "resp_1", "status": "completed", "output": [reasoning, call],
                                                       "usage": {"input_tokens": 40, "output_tokens": 10}}}],
        {"id": "resp_2", "status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "译文"}]}]},
    ])
    profile = {"OpenAI-Compatible": {"tokens": [{"endpoint": url + "/gateway/responses", "apiFormat": RESPONSES,
                                                 "modelName": "test", "token": "test-key"}]}}
    backend = resolve_llm_backend(profile)
    with backend.client as client:
        chunks = list(create_chat(client, backend.api_format, model=backend.model, messages=_MESSAGES, tools=_TOOLS,
                                  stream=True, reasoning_effort="medium", max_completion_tokens=200))
        final = chunks[-1]
        assert final.choices[0].finish_reason == "tool_calls"
        assert final.usage.prompt_tokens == 40
        deltas = [choice.delta.tool_calls[0] for chunk in chunks for choice in chunk.choices if choice.delta.tool_calls]
        assert deltas[0].id == "call_1"
        arguments = "".join(delta.function.arguments or "" for delta in deltas)
        assert arguments == call["arguments"]
        messages = [*_MESSAGES,
                    {"role": "assistant", MODEL_API_HISTORY: getattr(final.choices[0].delta, MODEL_API_HISTORY)},
                    {"role": "tool", "tool_call_id": "call_1", "content": "tool result"}]
        response = create_chat(client, backend.api_format, model=backend.model, messages=messages, tools=_TOOLS)
    assert response.choices[0].message.content == "译文"
    path, headers, first = requests[0]
    assert path == "/gateway/responses"
    assert headers["authorization"] == "Bearer test-key"
    assert all(headers["user-agent"] == f"GalTransl/{GALTRANSL_VERSION}" for _, headers, _ in requests)
    assert first["input"][-1]["content"][-1]["type"] == "input_image"
    assert first["tools"][0]["name"] == "lookup"
    assert first["max_output_tokens"] == 200
    assert first["store"] is False
    assert first["reasoning"] == {"effort": "medium", "summary": "auto"}
    assert first["include"] == ["reasoning.encrypted_content"]
    assert requests[1][2]["input"][-3:] == [reasoning, call, {"type": "function_call_output", "call_id": "call_1", "output": "tool result"}]


def test_anthropic_async_stream_and_nonstream_share_the_same_history(provider):
    url, requests, replies = provider
    tool_block = {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {}}
    signed_block = {"type": "thinking", "thinking": "trace", "signature": "signed"}
    replies.extend([
        [{"type": "message_start", "message": {"id": "msg_1", "usage": {"input_tokens": 10, "cache_read_input_tokens": 20}}},
         {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
         {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "trace"}},
         {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "signed"}},
         {"type": "content_block_stop", "index": 0},
         {"type": "content_block_start", "index": 1, "content_block": tool_block},
         {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"q":1}'}},
         {"type": "content_block_stop", "index": 1},
         {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 5}},
         {"type": "message_stop"}],
        {"id": "msg_2", "stop_reason": "end_turn", "content": [{"type": "text", "text": "Done"}]},
    ])

    async def run():
        async with AsyncOpenAI(api_key="private-test", base_url=url + "/anthropic/v1", max_retries=0) as client:
            stream = await create_chat_async(client, ANTHROPIC_MESSAGES, model="test", messages=_MESSAGES,
                                             tools=_TOOLS, stream=True, reasoning_effort="high")
            chunks = [chunk async for chunk in stream]
            final = chunks[-1]
            assert final.choices[0].finish_reason == "tool_calls"
            assert final.usage.prompt_tokens == 30
            assert final.usage.prompt_tokens_details.cached_tokens == 20
            assert chunks[0].choices[0].delta.reasoning_content == "trace"
            messages = [*_MESSAGES,
                        {"role": "assistant", MODEL_API_HISTORY: getattr(final.choices[0].delta, MODEL_API_HISTORY)},
                        {"role": "tool", "tool_call_id": "toolu_1", "content": "found"}]
            return await create_chat_async(client, ANTHROPIC_MESSAGES, model="test", messages=messages, tools=_TOOLS)

    assert asyncio.run(run()).choices[0].message.content == "Done"
    path, headers, first = requests[0]
    assert path == "/anthropic/v1/messages"
    assert headers["x-api-key"] == "private-test"
    assert headers["anthropic-version"] == "2023-06-01"
    assert "authorization" not in headers
    assert all(headers["user-agent"] == f"GalTransl/{GALTRANSL_VERSION}" for _, headers, _ in requests)
    assert first["system"][0]["text"] == "Translate names"
    assert first["messages"][0]["content"][1]["source"]["media_type"] == "image/png"
    assert first["output_config"] == {"effort": "high"}
    assert requests[1][2]["messages"][-2:] == [
        {"role": "assistant", "content": [signed_block, {**tool_block, "input": {"q": 1}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": [{"type": "text", "text": "found"}]}]},
    ]


@pytest.mark.parametrize(("protocol", "operation", "auth"), [
    (RESPONSES, "responses", "authorization"), (ANTHROPIC_MESSAGES, "messages", "x-api-key"),
])
def test_model_list_route_retains_provider_path_and_authentication(provider, protocol, operation, auth):
    url, requests, replies = provider
    replies.append({"data": [{"id": "one"}, {"id": "one"}, {"id": "two"}]})
    payload = {"endpoint": f"{url}/provider/v4/{operation}", "apiFormat": protocol, "token": "test-key"}
    with _serve(build_handler(JobRegistry())) as galtransl:
        request = Request(galtransl + "/api/openai-models", data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=5) as response:
            assert json.load(response)["models"] == ["one", "two"]
    assert requests[0][0] == "/provider/v4/models"
    assert requests[0][1][auth] == ("test-key" if auth == "x-api-key" else "Bearer test-key")
    assert requests[0][1]["user-agent"] == f"GalTransl/{GALTRANSL_VERSION}"


def test_chat_completions_sends_application_user_agent(provider):
    url, requests, replies = provider
    replies.append({"id": "chat_1", "object": "chat.completion", "created": 0, "model": "test",
                    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Done"}}]})
    with OpenAI(api_key="test-key", base_url=url + "/v1", max_retries=0) as client:
        response = create_chat(client, model="test", messages=_MESSAGES, extra_headers={"X-Test": "kept"})
    assert response.choices[0].message.content == "Done"
    assert requests[0][0] == "/v1/chat/completions"
    assert requests[0][1]["user-agent"] == f"GalTransl/{GALTRANSL_VERSION}"
    assert requests[0][1]["x-test"] == "kept"


def test_truncated_stream_is_not_reported_as_success(provider):
    url, _, replies = provider
    replies.append([{"type": "response.output_text.delta", "output_index": 0, "delta": "partial"}])
    with OpenAI(api_key="test-key", base_url=url, max_retries=0) as client:
        stream = create_chat(client, RESPONSES, model="test", messages=_MESSAGES, stream=True)
        assert next(stream).choices[0].delta.content == "partial"
        with pytest.raises(ConnectionError, match="before its final event"):
            next(stream)


def test_legacy_endpoint_defaults_to_chat_completions():
    assert resolve_model_endpoint("https://api.example.com/proxy") == (CHAT_COMPLETIONS, "https://api.example.com/proxy/v1")
    assert resolve_model_endpoint("https://api.example.com/proxy/chat/completions") == (CHAT_COMPLETIONS, "https://api.example.com/proxy")
    assert resolve_model_endpoint("https://api.example.com/proxy", CHAT_COMPLETIONS) == (CHAT_COMPLETIONS, "https://api.example.com/proxy")


@pytest.mark.parametrize("final_event", ["response.completed", "response.done"])
@pytest.mark.parametrize("streaming", [False, True])
def test_codex_subscription_uses_local_credentials_and_sse_for_all_callers(provider, tmp_path, monkeypatch, streaming, final_event):
    """Codex subscriptions use account headers and SSE even for non-streaming translation templates."""
    from GalTransl.ModelAPI import CODEX_ENDPOINT, CODEX_RESPONSES

    monkeypatch.setenv("GALTRANSL_DATA_DIR", str(tmp_path))
    (tmp_path / "openai-codex-auth.json").write_text(json.dumps({
        "access": "subscription-access", "refresh": "private-refresh", "expires": 9999999999,
        "account_id": "subscription-account", "email": "test@example.invalid",
    }))
    url, requests, replies = provider
    final = {"id": "resp_codex", "status": "completed", "output": [
        {"type": "message", "content": [{"type": "output_text", "text": "Done"}]},
    ], "usage": {"input_tokens": 20, "output_tokens": 5}}
    replies.extend([[{"type": "response.output_text.delta", "delta": "Done"},
                    {"type": final_event, "response": final}]] * 2)
    send = DefaultHttpxClient.send

    def redirect(client, request, **kwargs):
        assert str(request.url) == CODEX_ENDPOINT + "/responses"
        request.url = type(request.url)(url + "/codex/responses")
        return send(client, request, **kwargs)

    monkeypatch.setattr(DefaultHttpxClient, "send", redirect)
    profile = {"OpenAI-Compatible": {"tokens": [{"endpoint": CODEX_ENDPOINT, "apiFormat": CODEX_RESPONSES,
                                                 "modelName": "test", "token": ""}]}}
    backend = resolve_llm_backend(profile, session_id="session-test")
    with backend.client as client:
        result = create_chat(client, CODEX_RESPONSES, model="test", messages=_MESSAGES, stream=streaming)
        if streaming:
            chunks = list(result)
            assert "".join(chunk.choices[0].delta.content or "" for chunk in chunks) == "Done"
            assert chunks[-1].usage.prompt_tokens == 20
        else:
            assert result.choices[0].message.content == "Done"
            assert result.usage.prompt_tokens == 20

    async def run():
        async with AsyncOpenAI(api_key="codex-subscription", base_url=CODEX_ENDPOINT, max_retries=0) as client:
            send_async = client._client.send

            async def redirect_async(request, **kwargs):
                assert str(request.url) == CODEX_ENDPOINT + "/responses"
                request.url = type(request.url)(url + "/codex/responses")
                return await send_async(request, **kwargs)

            monkeypatch.setattr(client._client, "send", redirect_async)
            result = await create_chat_async(client, CODEX_RESPONSES, model="test", messages=_MESSAGES, stream=streaming)
            if streaming:
                chunks = [chunk async for chunk in result]
                assert chunks[-1].choices[0].finish_reason == "stop"
                return
            assert result.choices[0].message.content == "Done"

    asyncio.run(run())
    for _, headers, body in requests:
        assert headers["authorization"] == "Bearer subscription-access"
        assert headers["chatgpt-account-id"] == "subscription-account"
        assert headers["originator"] == "galtransl"
        assert body["stream"] is True
        assert body["store"] is False
        assert body["input"][0]["role"] == "developer"
    assert requests[0][1]["session-id"] == "session-test"
    assert requests[0][2]["prompt_cache_key"] == "session-test"


def test_codex_credentials_cannot_be_sent_to_a_custom_endpoint():
    from GalTransl.ModelAPI import CODEX_ENDPOINT, CODEX_RESPONSES

    assert resolve_model_endpoint("", CODEX_RESPONSES) == (CODEX_RESPONSES, CODEX_ENDPOINT)
    assert resolve_model_endpoint(CODEX_ENDPOINT + "/responses", CODEX_RESPONSES) == (CODEX_RESPONSES, CODEX_ENDPOINT)
    with pytest.raises(ValueError, match="官方"):
        resolve_model_endpoint("https://chatgpt.com.example.invalid/backend-api/codex", CODEX_RESPONSES)


def _desktop_provider_presets():
    source = (Path(__file__).resolve().parents[1] / "desktop/src/lib/modelProviders.ts").read_text(encoding="utf-8")
    return re.findall(r"\{ id: '([^']+)'.*?apiFormat: '([^']+)', endpoint: '([^']+)'", source)


def test_desktop_provider_presets_resolve_to_versioned_base_urls():
    """前端预设地址照原样作为请求前缀：显式协议时后端不补 /v1，只拼 /messages 等操作路径。

    ZCode 的 Anthropic 模板地址不带 /v1（SDK 自己补），搬预设时漏补会让请求落到 /anthropic/messages。
    """
    presets = _desktop_provider_presets()
    assert len(presets) >= 30
    assert len({(api_format, endpoint) for _, api_format, endpoint in presets}) == len(presets)
    for provider_id, api_format, endpoint in presets:
        assert resolve_model_endpoint(endpoint, api_format) == (api_format, endpoint), provider_id
        if provider_id == "openai-codex":
            assert endpoint == "https://chatgpt.com/backend-api/codex"
            continue
        assert re.search(r"/v\d+(beta)?(/openai)?$", endpoint), provider_id


@pytest.mark.parametrize(("protocol", "operation", "reply"), [
    (CHAT_COMPLETIONS, "openai/v1/chat/completions",
     {"id": "chat_1", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Done"}}]}),
    (RESPONSES, "openai/v1/responses", {"id": "resp_1", "status": "completed", "output": []}),
    (ANTHROPIC_MESSAGES, "anthropic/v1/messages", {"id": "msg_1", "stop_reason": "end_turn", "content": []}),
])
def test_opencode_go_agent_reuses_session_across_clients(provider, monkeypatch, protocol, operation, reply):
    url, requests, replies = provider
    replies.extend([reply] * 5)
    send = DefaultHttpxClient.send
    path = f"/inference/go/{operation}"
    endpoint = "https://opencode.ai" + path

    def redirect_to_fixture(client, request, **kwargs):
        assert str(request.url) == endpoint
        request.url = type(request.url)(url + path)
        return send(client, request, **kwargs)

    monkeypatch.setattr(DefaultHttpxClient, "send", redirect_to_fixture)
    profile = {"OpenAI-Compatible": {"tokens": [{"endpoint": endpoint,
                                                 "apiFormat": protocol, "modelName": "test", "token": "test-key"}]}}
    for session in ("session-one", "session-one", "session-two", ""):
        backend = resolve_llm_backend(profile, session_id=session)
        with backend.client as client:
            create_chat(client, backend.api_format, model=backend.model, messages=_MESSAGES, max_completion_tokens=200)
            if not session:
                create_chat(client, backend.api_format, model=backend.model, messages=_MESSAGES,
                            extra_headers={"X-OpenCode-Session": "explicit-override"})

    sessions = [headers["x-opencode-session"] for _, headers, _ in requests]
    assert sessions[:3] == ["session-one", "session-one", "session-two"]
    assert sessions[3] and sessions[3] not in sessions[:3]
    assert sessions[4] == "explicit-override"
    for request_path, headers, _ in requests:
        assert request_path == path
        assert headers["authorization"] == "Bearer test-key"
        assert headers["user-agent"] == f"GalTransl/{GALTRANSL_VERSION}"
        if protocol == ANTHROPIC_MESSAGES:
            assert headers["x-api-key"] == "test-key"
            assert headers["anthropic-version"] == "2023-06-01"
    if protocol == CHAT_COMPLETIONS:
        assert requests[0][2]["max_tokens"] == 200
        assert "max_completion_tokens" not in requests[0][2]


def test_trustedrouter_requests_carry_the_app_title_and_only_its_own_key(provider, monkeypatch):
    url, requests, replies = provider
    replies.append({"id": "chat_1", "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Done"}}]})
    send = DefaultHttpxClient.send

    def redirect_to_fixture(client, request, **kwargs):
        assert str(request.url) == "https://api.trustedrouter.com/v1/chat/completions"
        request.url = type(request.url)(url + "/v1/chat/completions")
        return send(client, request, **kwargs)

    monkeypatch.setattr(DefaultHttpxClient, "send", redirect_to_fixture)
    profile = {"OpenAI-Compatible": {"tokens": [{
        "endpoint": "https://api.trustedrouter.com/v1", "apiFormat": CHAT_COMPLETIONS,
        "modelName": "deepseek/deepseek-v4-flash", "token": "test-key"}]}}
    backend = resolve_llm_backend(profile)
    with backend.client as client:
        create_chat(client, backend.api_format, model=backend.model, messages=_MESSAGES)

    _, headers, body = requests[0]
    assert headers["x-title"] == "GalTransl"
    assert headers["authorization"] == "Bearer test-key"
    assert headers["user-agent"] == f"GalTransl/{GALTRANSL_VERSION}"
    assert body["model"] == "deepseek/deepseek-v4-flash"


@pytest.mark.parametrize("endpoint", [
    "https://openrouter.ai/api/v1", "https://api.openai.com/v1",
    "https://api.trustedrouter.com.example.com/v1", "http://api.trustedrouter.com/v1",
])
def test_app_title_is_not_sent_to_other_endpoints(endpoint):
    assert "X-Title" not in model_session_headers(endpoint, CHAT_COMPLETIONS)


@pytest.mark.parametrize(("endpoint", "is_go"), [
    ("https://opencode.ai/inference/go/anthropic/v1/messages", True),
    ("https://opencode.ai/inference/go/openai/v1/models", True),
    ("https://opencode.ai/zen/go/v1/messages", True),
    ("https://opencode.ai/zen/go/anthropic/v1/models", True),
    ("https://opencode.ai/zen/v1/messages", False),
    ("https://opencode.ai/zen/gopher/v1/messages", False),
    ("https://opencode.ai.example.com/zen/go/v1/messages", False),
    ("http://opencode.ai/zen/go/v1/messages", False),
])
def test_opencode_go_discovery_scopes_session_header_to_official_go_endpoints(endpoint, is_go):
    url, headers = model_list_request(endpoint, ANTHROPIC_MESSAGES, "test-key")
    assert url.endswith("/v1/models")
    assert bool(headers.get("x-opencode-session")) == is_go
    if is_go:
        assert headers["Authorization"] == "Bearer test-key"
        if "/inference/" in endpoint:
            assert url == "https://opencode.ai/inference/go/v1/models"
    else:
        assert headers["x-api-key"] == "test-key"


def test_opencode_go_discovery_lists_only_models_that_support_selected_protocol(provider, monkeypatch):
    url, requests, replies = provider
    replies.append({"data": [
        {"id": "deepseek", "api": {"chat-completions": {}}},
        {"id": "minimax", "api": {"messages": {}}},
        {"id": "gpt", "api": {"responses": {}}},
        {"id": "embedding", "api": {"embeddings": {}}},
        {"id": "old-entry"},
    ]})
    open_request = OpenerDirector.open
    endpoint = "https://opencode.ai/inference/go/anthropic/v1"

    def redirect_to_fixture(opener, request, *args, **kwargs):
        if request.full_url.startswith("http://127.0.0.1:"):
            return open_request(opener, request, *args, **kwargs)
        assert request.full_url == "https://opencode.ai/inference/go/v1/models"
        local = Request(url + "/inference/go/v1/models", headers=dict(request.header_items()))
        return open_request(opener, local, *args, **kwargs)

    monkeypatch.setattr(OpenerDirector, "open", redirect_to_fixture)
    with _serve(build_handler(JobRegistry())) as galtransl:
        payload = {"endpoint": endpoint, "apiFormat": ANTHROPIC_MESSAGES, "token": "test-key"}
        request = Request(galtransl + "/api/openai-models", data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=5) as response:
            assert json.load(response)["models"] == ["minimax", "old-entry"]
    assert requests[0][1]["authorization"] == "Bearer test-key"
    assert requests[0][1]["x-opencode-session"]


def test_codex_discovery_uses_subscription_headers_and_model_slugs(provider, tmp_path, monkeypatch):
    from GalTransl.ModelAPI import CODEX_ENDPOINT, CODEX_RESPONSES

    monkeypatch.setenv("GALTRANSL_DATA_DIR", str(tmp_path))
    (tmp_path / "openai-codex-auth.json").write_text(json.dumps({
        "access": "subscription-access", "refresh": "private-refresh", "expires": 9999999999,
        "account_id": "subscription-account", "email": "test@example.invalid",
    }))
    url, requests, replies = provider
    replies.append({"models": [{"slug": "codex-one"}, {"slug": "codex-one"}, {"slug": "codex-two"}]})
    open_request = OpenerDirector.open

    def redirect(opener, request, *args, **kwargs):
        if request.full_url.startswith("http://127.0.0.1:"):
            return open_request(opener, request, *args, **kwargs)
        assert request.full_url.startswith(CODEX_ENDPOINT + "/models?client_version=")
        return open_request(opener, Request(url + "/models", headers=dict(request.header_items())), *args, **kwargs)

    monkeypatch.setattr(OpenerDirector, "open", redirect)
    with _serve(build_handler(JobRegistry())) as galtransl:
        payload = {"endpoint": CODEX_ENDPOINT, "apiFormat": CODEX_RESPONSES, "token": ""}
        request = Request(galtransl + "/api/openai-models", data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=5) as response:
            assert json.load(response)["models"] == ["codex-one", "codex-two"]
    assert requests[0][1]["authorization"] == "Bearer subscription-access"
    assert requests[0][1]["chatgpt-account-id"] == "subscription-account"


def test_codex_profiles_work_without_api_keys_in_translation_and_extraction():
    from types import SimpleNamespace
    from GalTransl.COpenAI import COpenAITokenPool
    from GalTransl.Extraction.runtime import model_config
    from GalTransl.ModelAPI import CODEX_ENDPOINT, CODEX_RESPONSES

    section = {"tokens": [{"modelName": "codex-test", "apiFormat": CODEX_RESPONSES}]}
    pool = COpenAITokenPool(SimpleNamespace(getBackendConfigSection=lambda _: section), "ForGal")
    token = pool.tokens[0][1]
    assert token.domain == CODEX_ENDPOINT
    assert token.api_format == CODEX_RESPONSES
    assert token.model_headers["session-id"]
    config = model_config({"OpenAI-Compatible": section})
    assert config["baseUrl"] == CODEX_ENDPOINT
    assert config["id"] == "codex-test"
