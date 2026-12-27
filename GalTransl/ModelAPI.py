"""模型接口边界。调用方继续使用统一的消息、工具和用量结构。"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Iterator
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from openai import NOT_GIVEN, AsyncStream, Omit, Stream
from openai.types.chat import ChatCompletion, ChatCompletionChunk

from GalTransl import GALTRANSL_USER_AGENT

if TYPE_CHECKING:
    from openai import AsyncOpenAI, OpenAI


CHAT_COMPLETIONS = "openai-chat-completions"
RESPONSES = "openai-responses"
ANTHROPIC_MESSAGES = "anthropic-messages"
CODEX_RESPONSES = "openai-codex-responses"
CODEX_ENDPOINT = "https://chatgpt.com/backend-api/codex"
MODEL_API_HISTORY = "model_api_history"
_OPENCODE_SESSION_HEADER = "x-opencode-session"
_OPENCODE_GO_PATH = "/inference/go"
_OPERATIONS = {
    CHAT_COMPLETIONS: "/chat/completions", RESPONSES: "/responses", ANTHROPIC_MESSAGES: "/messages",
    CODEX_RESPONSES: "/responses",
}
_DEFAULT_ENDPOINTS = {
    CHAT_COMPLETIONS: "https://api.openai.com/v1", RESPONSES: "https://api.openai.com/v1",
    ANTHROPIC_MESSAGES: "https://api.anthropic.com/v1", CODEX_RESPONSES: CODEX_ENDPOINT,
}


def resolve_model_endpoint(endpoint: str, api_format: object = None) -> tuple[str, str]:
    """旧配置保留自动补 /v1 的规则，显式选择协议时允许供应商自定义路径。"""
    if not isinstance(api_format, str) and api_format is not None:
        raise ValueError(f"Unsupported model API format: {api_format}")
    protocol = api_format or CHAT_COMPLETIONS
    if protocol not in _OPERATIONS:
        raise ValueError(f"Unsupported model API format: {protocol}")
    if protocol == CODEX_RESPONSES:
        # Subscription credentials must never be sent to an editable/custom API host.
        if endpoint.strip().rstrip("/") not in ("", CODEX_ENDPOINT, CODEX_ENDPOINT + "/responses",
                                               "https://chatgpt.com/backend-api"):
            raise ValueError("OpenAI Codex 订阅只支持官方 ChatGPT 接口地址。")
        return protocol, CODEX_ENDPOINT
    url = urlsplit(endpoint.strip() or _DEFAULT_ENDPOINTS[protocol])
    if url.scheme not in ("http", "https") or not url.netloc:
        raise ValueError("Model endpoint must be an HTTP(S) URL")
    path = url.path.rstrip("/")
    suffixes = _OPERATIONS.values() if api_format else (_OPERATIONS[protocol],)
    if operation := next((suffix for suffix in suffixes if path.endswith(suffix)), None):
        path = path.removesuffix(operation)
    elif not path or (not api_format and not re.search(r"/v\d+", path)):
        path += "/v1"
    return protocol, urlunsplit((url.scheme, url.netloc, path, url.query, ""))


def model_api_key(token: str, api_format: str) -> str:
    # The SDK requires a nonempty key; fresh OAuth headers replace it for every Codex request.
    return "codex-subscription" if api_format == CODEX_RESPONSES else token


def model_operation(api_format: str) -> str:
    return _OPERATIONS[api_format]


def _is_opencode_go(endpoint: str) -> bool:
    url = urlsplit(endpoint)
    return url.scheme == "https" and url.hostname == "opencode.ai" and any(
        url.path == prefix or url.path.startswith(prefix + "/") for prefix in (_OPENCODE_GO_PATH, "/zen/go")
    )


def _is_trustedrouter(endpoint: str) -> bool:
    url = urlsplit(endpoint)
    return url.scheme == "https" and url.hostname == "api.trustedrouter.com"


def opencode_session_headers(endpoint: str, session_id: str = "") -> dict[str, str]:
    if not _is_opencode_go(endpoint):
        return {}
    return {_OPENCODE_SESSION_HEADER: session_id or uuid4().hex}


def model_session_headers(endpoint: str, api_format: str, session_id: str = "") -> dict[str, str]:
    if api_format == CODEX_RESPONSES:
        session = session_id or uuid4().hex
        return {"session-id": session, "x-client-request-id": session}
    if _is_trustedrouter(endpoint):
        return {"X-Title": "GalTransl"}
    return opencode_session_headers(endpoint, session_id)


def model_list_request(endpoint: str, api_format: object, token: str) -> tuple[str, dict[str, str]]:
    if api_format == CODEX_RESPONSES:
        from GalTransl import GALTRANSL_VERSION
        from GalTransl.CodexAuth import CODEX_AUTH
        _, base_url = resolve_model_endpoint(endpoint, api_format)
        return base_url + "/models?client_version=" + GALTRANSL_VERSION, {
            "User-Agent": GALTRANSL_USER_AGENT, **CODEX_AUTH.headers(),
        }
    url = urlsplit(endpoint.strip())
    if not url.path.rstrip("/").endswith("/models"):
        protocol, base_url = resolve_model_endpoint(endpoint, api_format)
        url = urlsplit(base_url)
        url = url._replace(path=url.path + "/models")
    else:
        protocol, _ = resolve_model_endpoint(urlunsplit(url._replace(path=url.path.rstrip("/").removesuffix("/models"))), api_format)
        url = url._replace(path=url.path.rstrip("/"))
    session_headers = opencode_session_headers(url.geturl())
    headers = {"User-Agent": GALTRANSL_USER_AGENT, **session_headers}
    if session_headers and url.path.startswith(_OPENCODE_GO_PATH + "/"):
        url = url._replace(path=_OPENCODE_GO_PATH + "/v1/models")
    if protocol == ANTHROPIC_MESSAGES and not session_headers:
        headers.update(_anthropic_headers(token))
    elif token:
        headers["Authorization"] = f"Bearer {token}"
    return url.geturl(), headers


def model_list_ids(data: object, url: str, api_format: str | None) -> list[str]:
    if isinstance(data, dict):
        data = data.get("data") if isinstance(data.get("data"), list) else data.get("models")
    if not isinstance(data, list):
        return []
    protocol = _OPERATIONS[api_format or CHAT_COMPLETIONS].lstrip("/").replace("/", "-") if _is_opencode_go(url) else ""
    models: list[str] = []
    for item in data:
        if isinstance(item, str):
            models.append(item)
        if isinstance(item, dict):
            if protocol and isinstance(item.get("api"), dict) and protocol not in item["api"]:
                continue
            model = item.get("id") or item.get("slug") or item.get("name") or item.get("model")
            if isinstance(model, str) and model:
                models.append(model)
    return list(dict.fromkeys(models))


def create_chat(client: OpenAI, api_format: str = CHAT_COMPLETIONS, **request) -> ChatCompletion | Iterator[ChatCompletionChunk]:
    if api_format == CHAT_COMPLETIONS:
        return client.chat.completions.create(**_chat_request(client, request))
    if api_format == CODEX_RESPONSES:
        from GalTransl.CodexAuth import CODEX_AUTH
        request["extra_headers"] = {**(request.get("extra_headers") or {}), **CODEX_AUTH.headers()}
    body, options, scope = _native_request(client, api_format, request)
    if request.get("stream") or api_format == CODEX_RESPONSES:
        stream = client.post(_OPERATIONS[api_format], body=body, options=options, cast_to=object, stream=True, stream_cls=Stream[object])
        if request.get("stream"):
            return _stream_chunks(stream, scope)
        converter = _NativeStream(scope)
        with stream:
            for event in stream:
                converter.feed(event)
                if converter.terminal:
                    return _completion(converter.result, scope)
        raise ConnectionError("Model stream disconnected before its final event")
    result = client.post(_OPERATIONS[api_format], body=body, options=options, cast_to=object)
    return _completion(result, scope)


async def create_chat_async(
    client: AsyncOpenAI, api_format: str = CHAT_COMPLETIONS, **request,
) -> ChatCompletion | AsyncIterator[ChatCompletionChunk]:
    if api_format == CHAT_COMPLETIONS:
        return await client.chat.completions.create(**_chat_request(client, request))
    if api_format == CODEX_RESPONSES:
        from GalTransl.CodexAuth import CODEX_AUTH
        request["extra_headers"] = {**(request.get("extra_headers") or {}), **await asyncio.to_thread(CODEX_AUTH.headers)}
    body, options, scope = _native_request(client, api_format, request)
    if request.get("stream") or api_format == CODEX_RESPONSES:
        stream = await client.post(_OPERATIONS[api_format], body=body, options=options, cast_to=object, stream=True, stream_cls=AsyncStream[object])
        if request.get("stream"):
            return _async_stream_chunks(stream, scope)
        converter = _NativeStream(scope)
        async with stream:
            async for event in stream:
                converter.feed(event)
                if converter.terminal:
                    return _completion(converter.result, scope)
        raise ConnectionError("Model stream disconnected before its final event")
    result = await client.post(_OPERATIONS[api_format], body=body, options=options, cast_to=object)
    return _completion(result, scope)


def _request_headers(request: dict) -> dict:
    return {"User-Agent": GALTRANSL_USER_AGENT, **{
        name.lower() if name.lower() == _OPENCODE_SESSION_HEADER else name: value
        for name, value in (request.get("extra_headers") or {}).items()
    }}


def _chat_request(client: OpenAI | AsyncOpenAI, request: dict) -> dict:
    request["extra_headers"] = _request_headers(request)
    if "max_completion_tokens" in request and _is_opencode_go(str(getattr(client, "base_url", ""))):
        request["max_tokens"] = request.pop("max_completion_tokens")
    messages = request["messages"]
    if any(MODEL_API_HISTORY in message for message in messages):
        request["messages"] = [{key: value for key, value in message.items() if key != MODEL_API_HISTORY} for message in messages]
    return request


def _anthropic_headers(token: str) -> dict[str, str]:
    return {"x-api-key": token, "anthropic-version": "2023-06-01"}


def _native_request(client: OpenAI | AsyncOpenAI, api_format: str, request: dict) -> tuple[dict, dict, list[str]]:
    scope = [api_format, str(client.base_url), request["model"]]
    headers = _request_headers(request)
    options = {"timeout": request.get("timeout", NOT_GIVEN), "headers": headers}
    if api_format == ANTHROPIC_MESSAGES:
        headers.update(_anthropic_headers(client.api_key))
        if not _is_opencode_go(str(client.base_url)):
            headers["Authorization"] = Omit()
        return _anthropic_request(request, scope), options, scope
    body = _responses_request(request, scope)
    if api_format == RESPONSES and request.get("prompt_cache_key"):
        body["prompt_cache_key"] = request["prompt_cache_key"]
    if api_format == CODEX_RESPONSES:
        resolve_model_endpoint(str(client.base_url), api_format)
        body["stream"] = True
        body["include"] = ["reasoning.encrypted_content"]
        # Pi sends system prompts as developer input items on the Codex endpoint.
        body["input"] = [{**item, "role": "developer"} if item.get("role") == "system" else item for item in body["input"]]
        if session := headers.get("session-id") or client.default_headers.get("session-id"):
            body["prompt_cache_key"] = session
    return body, options, scope


def _body(request: dict) -> dict:
    return {key: request[key] for key in ("model", "stream", "temperature", "top_p")
            if key in request and request[key] not in (None, NOT_GIVEN)}


def _output_limit(request: dict) -> int | None:
    value = request.get("max_completion_tokens", request.get("max_tokens"))
    return value if isinstance(value, int) else None


def _replay(message: dict, scope: list[str]) -> list[dict]:
    history = message.get(MODEL_API_HISTORY) or {}
    return history.get("items", []) if history.get("scope") == scope else []


def _responses_request(request: dict, scope: list[str]) -> dict:
    body = {**_body(request), "store": False, "input": []}
    if (limit := _output_limit(request)) is not None:
        body["max_output_tokens"] = max(16, limit)
    effort = request.get("reasoning_effort")
    if effort:
        body["reasoning"] = {"effort": effort, **({"summary": "auto"} if effort != "none" else {})}
    # Responses has reasoning models whose default effort is implicit.
    if (request.get("tools") or effort) and effort != "none":
        body["include"] = ["reasoning.encrypted_content"]
    for message in request["messages"]:
        role, content = message["role"], message.get("content")
        if role == "tool":
            body["input"].append({"type": "function_call_output", "call_id": message["tool_call_id"], "output": content or ""})
            continue
        if role == "assistant" and (replayed := _replay(message, scope)):
            body["input"].extend(replayed)
            continue
        if content:
            if isinstance(content, list):
                content = [{"type": "input_image", "image_url": part["image_url"]["url"],
                            "detail": part["image_url"].get("detail", "auto")} if part["type"] == "image_url"
                           else {"type": "input_text", "text": part["text"]} for part in content]
            body["input"].append({"role": role, "content": content})
        for call in message.get("tool_calls") or []:
            body["input"].append({"type": "function_call", "call_id": call["id"], **call["function"]})
    if tools := request.get("tools"):
        body["tools"] = [{"type": "function", "strict": False, **tool["function"]} for tool in tools]
        if choice := request.get("tool_choice"):
            body["tool_choice"] = {"type": "function", **choice["function"]} if isinstance(choice, dict) else choice
    return body


def _anthropic_content(content: str | list[dict] | None) -> list[dict]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    parts = []
    for part in content or []:
        if part["type"] == "image_url":
            url = part["image_url"]["url"]
            if url.startswith("data:"):
                media_type, _, data = url[5:].partition(";base64,")
                source = {"type": "base64", "media_type": media_type, "data": data}
            else:
                source = {"type": "url", "url": url}
            parts.append({"type": "image", "source": source, **_cache_control(part)})
        else:
            parts.append({"type": "text", "text": part["text"], **_cache_control(part)})
    return parts


def _cache_control(value: dict) -> dict:
    return {"cache_control": value["cache_control"]} if "cache_control" in value else {}


def _anthropic_request(request: dict, scope: list[str]) -> dict:
    body = {**_body(request), "max_tokens": _output_limit(request) or 8192, "messages": []}
    system = []
    for message in request["messages"]:
        role = message["role"]
        parts = _anthropic_content(message.get("content"))
        if role in ("system", "developer"):
            system.extend(parts)
            continue
        if role == "tool":
            marker = _cache_control(parts[-1]) if parts else {}
            if marker:
                parts[-1].pop("cache_control")
            parts = [{"type": "tool_result", "tool_use_id": message["tool_call_id"], "content": parts, **marker}]
            role = "user"
        if role == "assistant":
            if replayed := _replay(message, scope):
                if parts and "cache_control" in parts[-1]:
                    replayed = list(replayed)
                    index = next((i for i in reversed(range(len(replayed))) if replayed[i]["type"] == "text"), None)
                    if index is not None:
                        replayed[index] = {**replayed[index], **_cache_control(parts[-1])}
                parts = replayed
            else:
                parts.extend({"type": "tool_use", "id": call["id"], "name": call["function"]["name"],
                              "input": json.loads(call["function"].get("arguments") or "{}")}
                             for call in message.get("tool_calls") or [])
        if parts:
            if "cache_control" in message:
                parts = [*parts[:-1], {**parts[-1], **_cache_control(message)}]
            if body["messages"] and body["messages"][-1]["role"] == role:
                body["messages"][-1]["content"].extend(parts)
            else:
                body["messages"].append({"role": role, "content": list(parts)})
    if system:
        body["system"] = system
    tools = request.get("tools")
    choice = request.get("tool_choice")
    if tools and choice != "none":
        body["tools"] = [{"name": tool["function"]["name"], "description": tool["function"].get("description", ""),
                          "input_schema": tool["function"].get("parameters", {"type": "object"}), **_cache_control(tool)} for tool in tools]
        if choice:
            body["tool_choice"] = ({"type": "tool", "name": choice["function"]["name"]} if isinstance(choice, dict)
                                   else {"type": "any" if choice == "required" else choice})
    if effort := request.get("reasoning_effort"):
        forced_tool = choice == "required" or isinstance(choice, dict)
        if effort == "none":
            body["thinking"] = {"type": "disabled"}
        elif not forced_tool:
            body["thinking"] = {"type": "adaptive"}
            body["output_config"] = {"effort": "low" if effort == "minimal" else effort}
    if "temperature" in body and "top_p" in body:
        body.pop("top_p")
    return body


def _usage(raw: dict, anthropic: bool) -> dict | None:
    if not raw:
        return None
    if anthropic:
        cached = raw.get("cache_read_input_tokens") or 0
        written = raw.get("cache_creation_input_tokens") or 0
        prompt = (raw.get("input_tokens") or 0) + cached + written
        output = raw.get("output_tokens") or 0
        return {"prompt_tokens": prompt, "completion_tokens": output, "total_tokens": prompt + output,
                "prompt_tokens_details": {"cached_tokens": cached, "cache_write_tokens": written}}
    prompt, output = raw.get("input_tokens") or 0, raw.get("output_tokens") or 0
    return {"prompt_tokens": prompt, "completion_tokens": output, "total_tokens": raw.get("total_tokens") or prompt + output,
            "prompt_tokens_details": raw.get("input_tokens_details"), "completion_tokens_details": raw.get("output_tokens_details")}


def _finish(result: dict, calls: bool, refused: bool, anthropic: bool) -> str:
    stop = result.get("stop_reason") if anthropic else result.get("status")
    if stop in ("failed", "cancelled"):
        error = result.get("error") or {}
        raise ValueError(error.get("message") or f"Model response {stop}")
    detail = (result.get("incomplete_details") or {}).get("reason")
    if refused or stop == "refusal" or detail == "content_filter":
        return "content_filter"
    if stop in ("incomplete", "max_tokens", "model_context_window_exceeded"):
        return "length"
    return "tool_calls" if calls or stop == "tool_use" else "stop"


def _tool_call(item: dict, anthropic: bool) -> dict:
    return {"id": item["id"] if anthropic else item["call_id"], "type": "function",
            "function": {"name": item["name"], "arguments": (json.dumps(item["input"], ensure_ascii=False)
                         if anthropic else item["arguments"])}}


def _history(items: list[dict], scope: list[str]) -> dict:
    if scope[0] == ANTHROPIC_MESSAGES:
        if any(item["type"] in ("thinking", "redacted_thinking") for item in items):
            return {MODEL_API_HISTORY: {"scope": scope, "items": items}}
    elif any(item["type"] == "reasoning" and item.get("encrypted_content") for item in items):
        return {MODEL_API_HISTORY: {"scope": scope, "items": [item for item in items
                if item["type"] in ("message", "function_call") or (item["type"] == "reasoning" and item.get("encrypted_content"))]}}
    return {}


def _completion(result: object, scope: list[str]) -> ChatCompletion:
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object from the model API")
    anthropic = scope[0] == ANTHROPIC_MESSAGES
    items = result.get("content" if anthropic else "output") or []
    parts = items if anthropic else [part for item in items if item["type"] == "message" for part in item["content"]]
    text = "".join(part["text"] for part in parts if part["type"] in ("text", "output_text"))
    refusal = "".join(part["refusal"] for part in parts if part["type"] == "refusal")
    reasoning = ("".join(item.get("thinking", "") for item in items if item["type"] == "thinking") if anthropic else
                 "".join(part["text"] for item in items if item["type"] == "reasoning" for part in item.get("summary") or []))
    calls = [_tool_call(item, anthropic) for item in items if item["type"] == ("tool_use" if anthropic else "function_call")]
    finish = _finish(result, bool(calls), bool(refusal), anthropic)
    return ChatCompletion(**{
        "id": result["id"], "model": result.get("model", scope[2]), "created": result.get("created_at", 0),
        "object": "chat.completion", "usage": _usage(result.get("usage") or {}, anthropic),
        "choices": [{"index": 0, "finish_reason": finish, "message": {
            "role": "assistant", "content": text or refusal, "refusal": refusal or None,
            "tool_calls": calls, "reasoning_content": reasoning, **(_history(items, scope) if finish in ("stop", "tool_calls") else {}),
        }}],
    })


class _NativeStream:
    def __init__(self, scope: list[str]) -> None:
        self.scope = scope
        self.anthropic = scope[0] == ANTHROPIC_MESSAGES
        self.result: dict = {}
        self.blocks: dict[int, dict] = {}
        self.sent_text: set[int] = set()
        self.sent_arguments: set[int] = set()
        self.terminal = False

    def _chunk(self, delta: dict, finish: str | None = None, usage: dict | None = None) -> ChatCompletionChunk:
        return ChatCompletionChunk(**{
            "id": self.result.get("id", ""), "model": self.result.get("model", self.scope[2]), "created": self.result.get("created_at", 0),
            "object": "chat.completion.chunk", "usage": usage,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        })

    def feed(self, event: object) -> ChatCompletionChunk | None:
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise ValueError("Expected a typed event from the model stream")
        if self.anthropic:
            return self._anthropic_event(event)
        return self._responses_event(event)

    def _end(self, items: list[dict]) -> ChatCompletionChunk:
        self.terminal = True
        call_type = "tool_use" if self.anthropic else "function_call"
        refused = any(part["type"] == "refusal" for item in items if item["type"] == "message" for part in item["content"])
        finish = _finish(self.result, any(item["type"] == call_type for item in items), refused, self.anthropic)
        history = _history(items, self.scope) if finish in ("stop", "tool_calls") else {}
        return self._chunk(history, finish, _usage(self.result.get("usage") or {}, self.anthropic))

    def _responses_event(self, event: dict) -> ChatCompletionChunk | None:
        kind = event["type"]
        index = event.get("output_index", 0)
        if kind == "response.created":
            self.result = event["response"]
        if kind in ("response.output_text.delta", "response.refusal.delta", "response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
            field = "reasoning_content" if "reasoning" in kind else "content"
            if field == "content":
                self.sent_text.add(index)
            return self._chunk({field: event["delta"]})
        if kind == "response.output_item.added" and event["item"]["type"] == "function_call":
            item = event["item"]
            call = _tool_call(item, False)
            if call["function"]["arguments"]:
                self.sent_arguments.add(index)
            return self._chunk({"tool_calls": [{"index": index, **call}]})
        if kind == "response.function_call_arguments.delta":
            self.sent_arguments.add(index)
            return self._chunk({"tool_calls": [{"index": index, "function": {"arguments": event["delta"]}}]})
        if kind == "response.output_item.done":
            item = event["item"]
            if item["type"] == "message" and index not in self.sent_text:
                return self._chunk({"content": "".join(part.get("text", part.get("refusal", "")) for part in item["content"])})
            if item["type"] == "function_call" and index not in self.sent_arguments:
                return self._chunk({"tool_calls": [{"index": index, "function": {"arguments": item["arguments"]}}]})
        if kind == "response.done" and self.scope[0] == CODEX_RESPONSES:
            self.result = event["response"]
            return self._end(self.result.get("output") or [])
        if kind in ("response.completed", "response.incomplete", "response.failed", "response.cancelled"):
            self.result = event["response"]
            return self._end(self.result.get("output") or [])
        if kind == "error":
            raise ValueError(event.get("message") or "Responses stream error")
        return None

    def _anthropic_event(self, event: dict) -> ChatCompletionChunk | None:
        kind = event["type"]
        if kind == "message_start":
            self.result = event["message"]
        if kind == "message_delta":
            self.result.update(event["delta"])
            self.result["usage"] = {**self.result.get("usage", {}), **event.get("usage", {})}
        if kind == "message_stop":
            return self._end([block for _, block in sorted(self.blocks.items())])
        if kind == "content_block_start":
            index, block = event["index"], dict(event["content_block"])
            self.blocks[index] = block
            if block["type"] == "tool_use":
                call = _tool_call(block, True)
                if not block["input"]:
                    call["function"]["arguments"] = ""
                block["_arguments"] = []
                return self._chunk({"tool_calls": [{"index": index, **call}]})
            if block["type"] == "text" and block.get("text"):
                return self._chunk({"content": block["text"]})
            if block["type"] == "thinking" and block.get("thinking"):
                return self._chunk({"reasoning_content": block["thinking"]})
        if kind == "content_block_delta":
            index, delta = event["index"], event["delta"]
            block = self.blocks[index]
            if delta["type"] == "input_json_delta":
                block["_arguments"].append(delta["partial_json"])
                return self._chunk({"tool_calls": [{"index": index, "function": {"arguments": delta["partial_json"]}}]})
            for field, target in (("text", "content"), ("thinking", "reasoning_content"), ("signature", "")):
                if field in delta:
                    block[field] = block.get(field, "") + delta[field]
                    return self._chunk({target: delta[field]}) if target else None
        if kind == "content_block_stop" and (block := self.blocks[event["index"]])["type"] == "tool_use":
            arguments = "".join(block.pop("_arguments"))
            if arguments:
                try:
                    block["input"] = json.loads(arguments)
                except ValueError:
                    # On max_tokens the last argument fragment may be incomplete.
                    pass
            elif not block["input"]:
                return self._chunk({"tool_calls": [{"index": event["index"], "function": {"arguments": "{}"}}]})
        return None


def _stream_chunks(stream: Stream[object], scope: list[str]) -> Iterator[ChatCompletionChunk]:
    converter = _NativeStream(scope)
    with stream:
        for event in stream:
            if (chunk := converter.feed(event)) is not None:
                yield chunk
            if converter.terminal:
                return
    raise ConnectionError("Model stream disconnected before its final event")


async def _async_stream_chunks(stream: AsyncStream[object], scope: list[str]) -> AsyncIterator[ChatCompletionChunk]:
    converter = _NativeStream(scope)
    async with stream:
        async for event in stream:
            if (chunk := converter.feed(event)) is not None:
                yield chunk
            if converter.terminal:
                return
    raise ConnectionError("Model stream disconnected before its final event")
