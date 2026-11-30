"""每批独立的工具翻译：通过译文补丁分组写入结果。"""

import json
from GalTransl.ModelAPI import MODEL_API_HISTORY
from contextvars import ContextVar
from copy import copy

from GalTransl import LOGGER
from GalTransl.Backend.BaseTranslate import TranslationParseError
from GalTransl.Backend.ForGalJsonTranslate import ForGalJsonTranslate
from GalTransl.Backend.ForGalMarkdownTranslate import markdown_row
from GalTransl.Backend.Prompts import FORGAL_TOOL_SYSTEM_PROMPT, FORGAL_TOOL_TRANS_PROMPT


TRANSLATION_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "write_translation_result",
            "description": "Apply a translation patch containing 1 to N sentences, where N is the number of sentences in the current input batch: *** Begin Patch, @@ anchor|id, +translation, *** End Patch. All changes are applied atomically. Use only anchors from the current input. Follow the Next patch anchors in each tool response. Do not repeat completed groups. Previously written sentences may be patched only to make actual corrections. Correct and retry failed patches.",
            "parameters": {
                "type": "object",
                "properties": {"patch": {"type": "string", "description": "Complete translation patch text, starting with *** Begin Patch and ending with *** End Patch."}},
                "required": ["patch"],
                "additionalProperties": False,
            },
        },
    },
]


# 改善拒答的预置补全对工具模板没有可预置的回复开头，改成让模型多走一步读取：前文和输入不放进
# user 消息，由模型自己调用这个工具取回。调用是模型真实发出的，思考字段等照常回传。
READ_INPUT_TOOL = {
    "type": "function",
    "function": {
        "name": "read_translation_input",
        "description": "Read the current batch: the <history_result> table of previous translations and the <input> table to translate. Call it once before writing any translation.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
}
READ_INPUT_PLACEHOLDER = "(returned by the read_translation_input tool)"
# 本批要由读取工具返回的内容；None 表示输入照常在 user 消息里。每次组装请求时重设。
# 用 ContextVar 而不是引擎属性：同一个引擎会被并发的多个批次共用。
_READ_INPUT: ContextVar = ContextVar("forgal_tool_read_input", default=None)


def apply_translation_patch(patch, expected, results):
    """Validate the whole patch before updating this batch's in-memory results."""
    lines = patch.strip().splitlines()
    if len(lines) < 4 or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise ValueError("需要完整的 *** Begin Patch / *** End Patch")
    pending = {}
    key = None
    text = []

    def finish():
        if key is None:
            return
        value = "\n".join(text)
        if not text or (expected[key] and not value.strip()):
            raise ValueError(f"{key} 译文为空")
        if "�" in value:
            raise ValueError(f"{key} 译文包含乱码")
        pending[key] = value

    for line in lines[1:-1]:
        if line.startswith("@@ "):
            finish()
            key = line.removeprefix("@@ ")
            if key not in expected:
                raise ValueError(f"未知的 anchor|id：{key}")
            if key in pending:
                raise ValueError(f"重复的 anchor|id：{key}")
            text = []
        elif key is not None and line.startswith("+"):
            text.append(line[1:])
        else:
            raise ValueError("译文行必须以 + 开头，并位于 @@ anchor|id 后")
    finish()
    if not pending:
        raise ValueError("补丁没有译文")
    # 条目必须来自本批且不重复，因此最多可写入本批的全部句子。
    results.update(pending)
    return len(pending)


# 补丁还在流式接收时，每攒够这么多句完整译文就先推一次到工作台「最近译文」
STREAM_PREVIEW_SENTENCES = 8
_ENTRY_BREAK = "\\n@@ "  # arguments 是 JSON 文本，补丁里的换行在其中是字面的反斜杠 + n


def streamed_patch_entries(arguments):
    """从还没收完的工具参数里取出已经写完的条目 [(anchor|id, 译文), ...]。

    一个条目要等下一个 @@ 行出现才算写完，所以最后一个条目永远不取——它可能还在输出。
    认不出格式时返回空列表：这只用于提前显示，补丁收完后照常由 apply_translation_patch 校验。
    """
    start = arguments.find('"patch"')
    start = arguments.find('"', arguments.find(":", start) + 1) if start >= 0 else -1
    end = arguments.rfind(_ENTRY_BREAK)
    if start < 0 or end <= start:
        return []
    try:
        lines = json.loads('"' + arguments[start + 1:end] + '"').splitlines()
    except ValueError:
        return []
    entries = []
    for line in lines[1:]:
        if line.startswith("@@ "):
            entries.append((line.removeprefix("@@ "), []))
        elif entries and line.startswith("+"):
            entries[-1][1].append(line[1:])
        else:
            return []
    return [(key, "\n".join(text)) for key, text in entries]


class ForGalToolTranslate(ForGalJsonTranslate):
    include_speaker = True
    default_trans_prompt = FORGAL_TOOL_TRANS_PROMPT
    default_system_prompt = FORGAL_TOOL_SYSTEM_PROMPT
    image_mode_reply_hint = "submit the translations by calling write_translation_result as usual."

    def _table_header(self, text_column, proofread=False):
        columns = ["ID"] + (["NAME"] if self.include_speaker else []) + [text_column]
        if proofread:
            columns.append("DST")
        return markdown_row(*columns) + "\n" + markdown_row(*(["---"] * len(columns)))

    def _format_translation_input(self, lines, proofread=False):
        rows = [self._table_header("SRC", proofread)]
        for line in lines:
            anchor, payload = line.split("|", 1)
            obj = json.loads(payload)
            cells = [f"{anchor}|{obj['id']}"]
            if self.include_speaker:
                cells.append(obj.get("name", "null"))
            cells.append(obj["src"])
            if proofread:
                cells.append(obj.get("dst", ""))
            rows.append(markdown_row(*cells))
        return "\n".join(rows)

    def _format_restore_context_line(self, current_tran, source=False):
        cells = [str(current_tran.index)]
        if self.include_speaker:
            cells.append(current_tran.get_speaker_name() or "null")
        text = (current_tran.post_src if source else current_tran.pre_dst).replace("\\r\\n", "<br>").replace("\\n", "<br>").replace("\t", "[t]")
        cells.append(text)
        return markdown_row(*cells)

    def _format_restore_context_payload(self, lines, source=False):
        return self._table_header("SRC" if source else "DST") + "\n" + "\n".join(lines)

    def _apply_history_result(self, prompt_req, filename):
        scoped = self._session_scope().get()
        history = (
            scoped["context"].get(filename, "") if scoped is not None
            else self.last_translations.get(filename, "")
        )
        return prompt_req.replace("[history_result]", history or "None")

    def __init__(self, config, eng_type, proxy_pool, token_pool):
        super().__init__(config, eng_type, proxy_pool, token_pool)
        self.multi_turn = False

    def _get_effective_num_per_request(self, configured_value, proofread=False):
        return self._coerce_positive_int(configured_value, 1)

    def _update_dynamic_num_per_request(self, **kwargs):
        # 严格使用用户设置的单次句数，不自动扩缩输入批次。
        pass

    def _prepare_translation_messages(
        self, prompt_template, input_src, gptdict, trans_list, filename,
        proofread=False, assistant_prompt="", image_mode=False,
    ):
        # 结果走工具调用，预置 JSON 开头没有意义，始终不加。预置补全生效时（assistant_prompt 非空）
        # 改为由模型调用 read_translation_input 读取前文和输入；图片方式照常可用：
        # 前文和输入以图片发送，模型读图后照样调用 write_translation_result 提交补丁。
        _READ_INPUT.set(None)
        if assistant_prompt and not image_mode:
            history = self._apply_history_result("[history_result]", filename)
            prompt = self._build_prompt_request(READ_INPUT_PLACEHOLDER, gptdict)
            prompt = prompt.replace("[history_result]", READ_INPUT_PLACEHOLDER).rstrip() + (
                "\n\nNote: the <history_result> and <input> contents are not included in this message. "
                "First call the read_translation_input tool to read them, "
                "then submit the translations by calling write_translation_result as usual."
            )
            _READ_INPUT.set(f"<history_result>\n{history}\n</history_result>\n<input>\n{input_src}\n</input>")
            label = f"{filename}:{self._build_idx_tip(trans_list)}" if trans_list else filename
            self._log_enhance_jailbreak(label, "前文与输入改由 read_translation_input 工具读取")
            return [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": prompt},
            ], None, prompt
        return super()._prepare_translation_messages(
            prompt_template, input_src, gptdict, trans_list, filename,
            proofread=proofread, assistant_prompt="", image_mode=image_mode,
        )

    def _record_tool_error(self, kwargs, message, token=None, attempt=None):
        """把批内的工具错误记进工作台「最近错误」（终端日志之外，前端也能看到）。

        auto 模式下这些错误会先由 _raise_parse_error_for_auto 抛给 auto，由它统一记录，
        所以调用处都放在抛出之后，这里只会在非 auto 模式下执行到。
        """
        try:
            from GalTransl.server import record_runtime_error

            file_name = str(kwargs.get("file_name", ""))
            filename = kwargs.get("progress_file") or file_name.rsplit(":", 1)[0]
            index_range = file_name.rsplit(":", 1)[1] if ":" in file_name else ""
            record_runtime_error(
                getattr(self.pj_config, "runtime_project_dir", None) or self.pj_config.getProjectDir(),
                kind="parse",
                message=f"[{getattr(self, 'eng_type', 'ForGal-tool')}] {message}",
                filename=filename,
                index_range=index_range,
                retry_count=attempt,
                model=getattr(token, "model_name", ""),
                level="warning",
            )
        except Exception:
            LOGGER.debug("工具翻译错误写入运行时记录失败", exc_info=True)

    @staticmethod
    def _messages_have_images(messages):
        return any(
            message.get("role") == "user" and isinstance(message.get("content"), list)
            for message in messages
        )

    def _get_chatbot_state(self):
        # 工具响应在本批完成后统一适配为记录，不走父类的逐行流式解析。
        return False, super()._get_chatbot_state()[1]

    def _format_tool_results(self, results, trans_list, sig_list, proofread):
        # 与 ForGal-json 的部分解析一致：只推进连续的已完成前缀，不能跳过缺句。
        key = "newdst" if proofread else "dst"
        lines = []
        for sig, tran in zip(sig_list, trans_list):
            anchor = f"{sig}|{tran.index}"
            if anchor not in results:
                break
            lines.append(self._encode_sig_jsonline(sig, {"id": tran.index, key: results[anchor]}))
        return "\n".join(lines)

    async def _ask_translation_batch(self, session, *, trans_list, sig_list, proofread, n_symbol="", **kwargs):
        results, last_token = {}, [None]
        try:
            return await self._run_tool_batch(
                results, last_token,
                trans_list=trans_list, sig_list=sig_list, proofread=proofread, n_symbol=n_symbol, **kwargs,
            )
        except TranslationParseError:
            # 自动模式下工具出错会立刻抛出（不在批内让模型修正）。此前的补丁若已写出连续的开头几句，
            # 就交回这几句：外层按部分结果返回，自动模式采用它们并记一次模板失败。
            partial = self._format_tool_results(results, trans_list, sig_list, proofread)
            if not partial:
                raise
            self._clear_chatbot_state()
            return partial, last_token[0]

    async def _run_tool_batch(self, results, last_token, *, trans_list, sig_list, proofread, n_symbol="", **kwargs):
        messages = list(kwargs.pop("messages"))
        kwargs.pop("stream_line_callback", None)
        kwargs.pop("reasoning_holder", None)
        expected = {f"{sig}|{tran.index}": tran.post_src for sig, tran in zip(sig_list, trans_list)}
        sentences_by_key = {f"{sig}|{tran.index}": tran for sig, tran in zip(sig_list, trans_list)}
        reasoning_field = ""
        token = None
        read_input = _READ_INPUT.get()
        tools = TRANSLATION_TOOLS if read_input is None else [READ_INPUT_TOOL, *TRANSLATION_TOOLS]
        input_read = read_input is None
        missing_tool_retries = 0
        no_progress_calls = 0
        failure_reason = "工具调用轮数达到上限"

        def progress_instruction():
            remaining = [key for key in expected if key not in results]
            if not remaining:
                return "All sentences are written."
            next_keys = ", ".join(remaining)
            return (
                f"Progress: {len(results)}/{len(expected)} sentences written. "
                f"Next patch anchors (in order): {next_keys}. "
                f"Each patch may contain 1 to {len(expected)} sentences from this batch. "
                "Translate these unwritten sentences next; do not repeat completed groups. "
                "Only revisit a written sentence to make an actual correction."
            )

        def formatted_results():
            return self._format_tool_results(results, trans_list, sig_list, proofread)

        # 提前显示：大批次的补丁要收很久，不等整份收完，写完的句子每攒够 STREAM_PREVIEW_SENTENCES 句
        # 就先推到「最近译文」。这只是显示——句子本身仍等整份补丁校验通过才写入；补丁最后没通过时，
        # 已显示的那几句不会被采用，重翻后会再出现一次。
        previewed = {}  # anchor|id -> (已显示的译文, 模型名)；补丁通过后同样的译文不重复上报
        preview = {}  # 当前这一次请求的进度，每次请求前清空

        def preview_streamed_patch(call_index, piece, arguments):
            if preview.get("stopped") or "@" not in piece:
                return
            entries = streamed_patch_entries(arguments)
            taken = preview.setdefault("taken", {})
            waiting = preview.setdefault("waiting", [])
            for key, text in entries[taken.get(call_index, 0):]:
                tran = sentences_by_key.get(key)
                if (
                    tran is None or key in results or "�" in text
                    or (expected[key] and not text.strip())
                    or self._has_speaker_column_in_translation(text, tran)
                ):
                    # 这份补丁收完后多半通不过校验，后面的句子不再提前显示
                    preview["stopped"] = True
                    return
                waiting.append((key, tran, text))
            taken[call_index] = len(entries)
            if len(waiting) < STREAM_PREVIEW_SENTENCES:
                return
            model_name = self._get_chatbot_state()[1]
            for key, tran, text in waiting:
                shown = copy(tran)
                shown.pre_dst = self._normalize_parsed_translation_text(text, tran, n_symbol)
                shown.trans_by = model_name
                # 上一份补丁作废后模型重新提交：已显示过的同一句译文不再推一遍
                if previewed.get(key) != (shown.pre_dst, model_name):
                    self._record_runtime_success(kwargs.get("progress_file", ""), shown)
                    previewed[key] = (shown.pre_dst, model_name)
            waiting.clear()

        # 工具往返仅属于当前批次，不保留跨批次对话。设置上限防止模型空转。
        for round_index in range(2 * len(trans_list) + 6):
            attempt = round_index + 1
            self._check_stop_requested()
            response, reasoning = {}, {}
            preview.clear()
            next_tool = "write_translation_result" if input_read else "read_translation_input"
            # 写译文这一轮用 auto：DeepSeek 等接口在强制指定工具（具名或 required）时不返回思考内容，
            # 「文件进度」就看不到思考中，模型也可能根本不思考。读取输入只是取数据，仍强制先读，
            # 免得模型跳过读取直接写、在自动模式下被记成一次模板失败。
            tool_choice = "auto" if input_read else {"type": "function", "function": {"name": next_tool}}
            content, token = await self.ask_chatbot(
                messages=list(messages), tools=tools,
                tool_choice=tool_choice, tool_response_holder=response, reasoning_holder=reasoning,
                tool_arguments_callback=None if proofread else preview_streamed_patch, **kwargs,
            )
            last_token[0] = token
            if response.get("finish_reason") in ("length", "content_filter"):
                failure_reason = f"响应结束原因为 {response['finish_reason']}，未执行本次工具调用"
                self._raise_parse_error_for_auto(
                    failure_reason, content or "" if response["finish_reason"] == "content_filter" else None
                )
                LOGGER.warning("[ForGal-tool][%s] %s；正文=%r", kwargs.get("file_name", ""), failure_reason, content)
                self._record_tool_error(kwargs, failure_reason, token, attempt)
                break  # 截断的工具调用绝不能应用
            calls = response.get("tool_calls", [])
            # 部分兼容接口会省略返回的 function.name，按本轮期望的工具补齐；必须在保存 assistant
            # 历史前修正，避免下一轮把空名称再次发给接口。不同调用 ID 不合并。
            normalized_calls = []
            for call in calls:
                function = call.get("function")
                if (
                    call.get("type") == "function"
                    and isinstance(function, dict)
                    and function.get("name") in (None, "")
                ):
                    LOGGER.warning(
                        "[ForGal-tool][%s][%s] 接口返回的工具名为空，按本轮指定工具补齐为 %s",
                        kwargs.get("file_name", ""), call.get("id", ""), next_tool,
                    )
                    call = {**call, "function": {**function, "name": next_tool}}
                normalized_calls.append(call)
            calls = normalized_calls
            if not calls:
                missing_tool_retries += 1
                failure_reason = f"缺少工具调用，等待 {next_tool}；已写入 {len(results)}/{len(expected)} 句"
                self._raise_parse_error_for_auto(failure_reason, content or "")
                # 正文常是接口的拒绝/拦截说明，一并记下，前端能直接看出原因
                self._record_tool_error(
                    kwargs,
                    f"{failure_reason}；finish_reason={response.get('finish_reason')}；正文：{(content or '').strip() or '（空）'}",
                    token, attempt,
                )
                # 没调工具多半是提示词被拒/被拦：原样重发大概率还是被拦。配置了图片方式、
                # 而这次还是文字请求时，直接交回外层，让解析失败重试改用图片方式重新请求。
                if not self._messages_have_images(messages) and getattr(self, "enhance_jailbreak_mode", "prefill") == "image":
                    LOGGER.warning(
                        "[ForGal-tool][%s] %s；finish_reason=%s；正文=%r；疑似拒答，不再原样重试，改用改善拒答（图片输入）重新请求",
                        kwargs.get("file_name", ""), failure_reason, response.get("finish_reason"), content,
                    )
                    break
                LOGGER.warning(
                    "[ForGal-tool][%s] %s；finish_reason=%s；正文=%r；保留上下文重试 %s/3",
                    kwargs.get("file_name", ""), failure_reason, response.get("finish_reason"), content, missing_tool_retries,
                )
                if missing_tool_retries >= 3:
                    break
                assistant = {"role": "assistant", "content": content or ""}
                if history := reasoning.get(MODEL_API_HISTORY):
                    assistant[MODEL_API_HISTORY] = history
                if reasoning.get("text") and reasoning.get("field"):
                    reasoning_field = reasoning["field"]
                if reasoning_field and reasoning.get("field") != "":
                    assistant[reasoning_field] = reasoning.get("text", "")
                messages.append(assistant)
                messages.append({
                    "role": "user",
                    "content": f"Call {next_tool} now. Do not describe the tool call in text. {progress_instruction()}",
                })
                continue
            missing_tool_retries = 0
            assistant = {"role": "assistant", "content": content or "", "tool_calls": calls}
            if history := reasoning.get(MODEL_API_HISTORY):
                assistant[MODEL_API_HISTORY] = history
            if reasoning.get("text") and reasoning.get("field"):
                reasoning_field = reasoning["field"]
            if reasoning_field and reasoning.get("field") != "":
                assistant[reasoning_field] = reasoning.get("text", "")
            messages.append(assistant)
            for call in calls:
                function = call.get("function", {})
                name, arguments = function.get("name"), function.get("arguments", "")
                log_label = f"[{getattr(self, 'eng_type', 'ForGal-tool')}][{kwargs.get('file_name', '')}][{getattr(token, 'model_name', '')}][{call['id']}][{name}]"
                print(f"{log_label} LLM工具调用：\n{arguments}", flush=True)
                if name == "read_translation_input" and read_input is not None:
                    # 读取不是补丁：不解析参数，也不计入「未新增译文」的次数。
                    output = read_input if not input_read else "The input was already returned above."
                    input_read = True
                    output += "\n" + progress_instruction()
                    print(f"{log_label} 工具返回：\n{output}", flush=True)
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
                    continue
                output = ""
                previous_count = len(results)
                try:
                    # 与 Agent runner 一样，在拼接完 function.arguments 后解析参数，
                    # 参数错误通过配对的 tool 消息返回模型修正。
                    try:
                        args = json.loads(arguments or "{}")
                    except (json.JSONDecodeError, TypeError) as exc:
                        raise ValueError(f"参数 JSON 解析失败：{exc}") from exc
                    if not isinstance(args, dict):
                        raise ValueError("工具参数必须为对象")
                    if name != "write_translation_result":
                        raise ValueError(f"未知工具：{name}")
                    if not input_read:
                        raise ValueError("尚未读取本批输入；请先调用 read_translation_input")
                    payload = args.get("patch")
                    if not isinstance(payload, str):
                        raise ValueError("工具参数 patch 必须为字符串")
                    print(f"{log_label} 工具输入：\n{payload}", flush=True)
                    pending = {}
                    count = apply_translation_patch(payload, expected, pending)
                    for key, text in pending.items():
                        if self._has_speaker_column_in_translation(text, sentences_by_key[key]):
                            raise ValueError(f"{key} 译文包含姓名列；补丁 + 行只能包含译文正文，不要写 NAME|DST")
                    new_count = sum(key not in results for key in pending)
                    corrected_count = sum(key in results and results[key] != text for key, text in pending.items())
                    if not new_count and not corrected_count:
                        raise ValueError("补丁重复提交已完成译文，没有新增或修改；请继续下一组")
                    # 整份 patch 校验、规范化后再发布，失败的 patch 不产生最近译文。
                    normalized = {
                        key: self._normalize_parsed_translation_text(text, sentences_by_key[key], n_symbol)
                        for key, text in pending.items()
                    }
                    results.update(pending)
                    if not proofread:
                        model_name = getattr(token, "model_name", "")
                        for key, text in normalized.items():
                            tran = sentences_by_key[key]
                            already_reported = (
                                getattr(tran, "_runtime_success_recorded", False)
                                and tran.pre_dst == text and tran.trans_by == model_name
                            ) or previewed.get(key) == (text, model_name)
                            tran.pre_dst = tran.post_dst = text
                            tran.trans_by = model_name
                            if not already_reported:
                                self._record_runtime_success(kwargs.get("progress_file", ""), tran)
                            # 整批收尾时复用现有标记，避免再次上报同一句。
                            tran._runtime_success_recorded = True
                    output = f"补丁应用成功：{count} 句（新增 {new_count}，修正 {corrected_count}）；本批已完成 {len(results)}/{len(expected)} 句。"
                except ValueError as exc:
                    self._raise_parse_error_for_auto(str(exc))
                    output = f"补丁应用失败：{exc}"
                    self._record_tool_error(kwargs, f"{output}（已退回模型修正）", token, attempt)
                no_progress_calls = 0 if len(results) > previous_count else no_progress_calls + 1
                output += "\n" + progress_instruction()
                print(f"{log_label} 工具返回：\n{output}", flush=True)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
                if len(results) == len(expected):
                    # 最后一份 patch 成功即完成本批，不再请求模型生成结尾。
                    self._clear_chatbot_state()
                    return formatted_results(), token
            if no_progress_calls >= 3 and len(results) < len(expected):
                failure_reason = "连续 3 次工具调用未新增译文"
                break
        partial = formatted_results()
        self._raise_parse_error_for_auto(failure_reason)
        LOGGER.warning(
            "[ForGal-tool][%s] 未完成本批工具翻译：%s；%s",
            kwargs.get("file_name", ""), failure_reason,
            "保留已完成的连续译文，后续从未完成位置继续" if partial else "无连续译文，按解析失败策略重试",
        )
        self._clear_chatbot_state()
        return partial, token
