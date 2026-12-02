"""Agent 的模型配置；主代理与子代理使用同一套解析规则。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from GalTransl.Agent.context import _llm_timeout, _profile_context_window, _resolve_prompt_caching, _serialize_for_summary
from GalTransl.Agent.core import SUMMARY_MAX_TOKENS
from GalTransl.Agent.prompts import COMPACT_SUMMARY_PROMPT, _validated_compact_summary
from GalTransl.ModelAPI import ANTHROPIC_MESSAGES, CHAT_COMPLETIONS, CODEX_RESPONSES, create_chat, model_api_key, model_session_headers, resolve_model_endpoint
from GalTransl.Reasoning import apply_reasoning_kwargs, build_reasoning_kwargs


@dataclass
class LLMBackend:
    client: Any
    model: str
    context_window: int
    prompt_caching: bool
    reasoning_kwargs: dict[str, Any] = field(default_factory=dict)
    api_format: str = CHAT_COMPLETIONS


def resolve_llm_backend(profile: dict[str, Any], *, session_id: str = "") -> LLMBackend:
    section = profile.get("OpenAI-Compatible") or {}
    if not isinstance(section, dict):
        raise RuntimeError("backend profile missing OpenAI-Compatible section")
    tokens = section.get("tokens") or []
    if not isinstance(tokens, list) or not tokens:
        raise RuntimeError("backend profile OpenAI-Compatible.tokens is empty")
    first = tokens[0]
    if not isinstance(first, dict):
        raise RuntimeError("first token entry is not an object")
    token = str(first.get("token", "")).strip()
    model = str(first.get("modelName", "")).strip()
    api_format, base_url = resolve_model_endpoint(str(first.get("endpoint") or ""), first.get("apiFormat"))
    if not model or (not token and api_format != CODEX_RESPONSES):
        raise RuntimeError("请先在「翻译后端配置」页填写 token 和 modelName")
    try:
        from openai import OpenAI
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("openai 包未安装，Agent 无法运行") from exc
    return LLMBackend(
        client=OpenAI(api_key=model_api_key(token, api_format), base_url=base_url, max_retries=0, timeout=_llm_timeout(),
                      default_headers=model_session_headers(base_url, api_format, session_id)),
        model=model,
        context_window=_profile_context_window(profile),
        prompt_caching=_resolve_prompt_caching(section.get("promptCaching"), model, base_url)
        if api_format == CHAT_COMPLETIONS else api_format == ANTHROPIC_MESSAGES and str(section.get("promptCaching", "")).lower() not in ("off", "false", "0", "no"),
        reasoning_kwargs=build_reasoning_kwargs(section, first),
        api_format=api_format,
    )


def summarize_messages(
    client: Any, model: str, messages: list[dict[str, Any]],
    reasoning_kwargs: dict[str, Any] | None = None,
    api_format: str = CHAT_COMPLETIONS,
) -> str:
    prompt = COMPACT_SUMMARY_PROMPT.replace("{conversation}", _serialize_for_summary(messages))
    request = apply_reasoning_kwargs(
        dict(
            model=model, messages=[{"role": "user", "content": prompt}],
            temperature=0, max_tokens=SUMMARY_MAX_TOKENS, stream=False,
        ),
        reasoning_kwargs or {},
    )
    response = create_chat(client, api_format, **request)
    if not getattr(response, "choices", None):
        return ""
    choice = response.choices[0]
    message = getattr(choice, "message", None)
    if message is None or getattr(message, "tool_calls", None) or getattr(message, "refusal", None):
        return ""
    return _validated_compact_summary(
        str(getattr(message, "content", None) or ""), getattr(choice, "finish_reason", None),
    )


class SubagentBackendView:
    """工具仍访问同一会话，但模型、压缩、缓存和校对署名使用子代理后端。"""

    def __init__(self, parent: Any, backend: LLMBackend, stop_event: Any) -> None:
        self._parent = parent
        self._openai_client = backend.client
        self._model = backend.model
        self._context_window = backend.context_window
        self._prompt_caching = backend.prompt_caching
        self._reasoning_kwargs = backend.reasoning_kwargs
        self._api_format = backend.api_format
        self.stop_event = stop_event

    def __getattr__(self, name: str) -> Any:
        return getattr(self._parent, name)

    def _summarize_messages(self, messages: list[dict[str, Any]]) -> str:
        return summarize_messages(self._openai_client, self._model, messages, self._reasoning_kwargs, self._api_format)
