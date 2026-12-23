"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import json
import logging
import uuid

import requests
from django.conf import settings

logger = logging.getLogger("root")


class AiNotConfigured(Exception):
    """环境变量未配置（应用凭证 / 调用身份缺失）。"""


class AiResponseError(Exception):
    """模型接口返回了业务失败。"""


def get_ai_config():
    """读 AI 接入配置：应用凭证 + 调用身份。

    智能体接口（`AiAgentClient`）与 LLM 网关接口（`AiLlmClient`）**共用同一套凭证**：

    - `PLUGIN_CATALOG_AI_APP_CODE`：APIGW 侧的应用 code
    - `PLUGIN_CATALOG_AI_APP_SECRET`：该应用的密钥
    - `PLUGIN_CATALOG_AI_USERNAME`：调用身份（写入 `X-BKAIDEV-USER` 头）

    AI 能力是**固定配置**的（不随空间变化），用户侧不暴露、也不允许配置，
    所以统一走环境变量；缺配置直接报错，不静默降级。
    """
    app_code = getattr(settings, "PLUGIN_CATALOG_AI_APP_CODE", "") or ""
    app_secret = getattr(settings, "PLUGIN_CATALOG_AI_APP_SECRET", "") or ""
    username = getattr(settings, "PLUGIN_CATALOG_AI_USERNAME", "") or ""
    missing = [
        name
        for name, value in (
            ("PLUGIN_CATALOG_AI_APP_CODE", app_code),
            ("PLUGIN_CATALOG_AI_APP_SECRET", app_secret),
            ("PLUGIN_CATALOG_AI_USERNAME", username),
        )
        if not value
    ]
    if missing:
        raise AiNotConfigured("AI 接入未配置，缺少环境变量: {}".format(", ".join(missing)))
    return {"app_code": app_code, "app_secret": app_secret, "username": username}


def build_ai_headers(config):
    """APIGW 认证头：应用凭证 + 调用身份（两套接口通用）。"""
    return {
        "Content-Type": "application/json",
        "X-Bkapi-Authorization": json.dumps(
            {"bk_app_code": config["app_code"], "bk_app_secret": config["app_secret"]}
        ),
        "X-BKAIDEV-USER": config["username"],
    }


class AiAgentClient:
    """
    aidev 智能体调用客户端。

    智能体是**固定配置**的（不随空间变化），用户侧不暴露、也不允许配置，
    因此应用凭证与调用身份统一走环境变量：

    - `PLUGIN_CATALOG_AI_APP_CODE`：智能体所在的应用（APIGW 侧的应用 code）
    - `PLUGIN_CATALOG_AI_APP_SECRET`：该应用的密钥
    - `PLUGIN_CATALOG_AI_USERNAME`：调用身份（写入 `X-BKAIDEV-USER` 头）

    网关地址复用系统已有的 `BK_API_URL_TMPL`（与插件网关等其它 APIGW 调用同一个模板），
    只把 `{api_name}` 换成 `bp-{app_code}`。

    响应是**非流式 JSON**（`Content-Type: application/json`），整体结构：
    `{"result": true, "data": {"choices": [{"delta": {"role": "assistant", "content": "..."}}]}}`，
    模型输出在 `data.choices[0].delta.content`。
    （网关万一改回流式，仍有 SSE 兜底解析，见 `parse_response_text`。）

    **会话（多轮对话）**：会话 ID 由调用方自定义并持有，随每次请求放在**请求体顶层**的
    `thread_id`；智能体按它关联历史，同一个 ID 的后续轮次无需重传历史（流式、非流式都生效）。
    """

    # 智能体对话补全接口路径（挂在 `bp-{app_code}` 这个网关应用下）
    CHAT_COMPLETION_PATH = "/prod/bk_plugin/openapi/agent/chat_completion/"

    # 默认略小于网关的 300s，可通过 PLUGIN_CATALOG_AI_AGENT_TIMEOUT 调整。
    DEFAULT_TIMEOUT = getattr(settings, "PLUGIN_CATALOG_AI_AGENT_TIMEOUT", 290)

    TEXT_EVENT_TYPE = "TEXT_MESSAGE_CONTENT"

    @classmethod
    def get_config(cls):
        """读智能体接入配置；缺配置直接报错，不静默降级。"""
        return get_ai_config()

    @classmethod
    def build_url(cls, app_code):
        """拼智能体接口地址。

        默认复用系统已有的 `BK_API_URL_TMPL`（`{api_name}` 填 `bp-{app_code}`），
        与其它 APIGW 调用保持同一套地址来源；`PLUGIN_CATALOG_AI_APIGW_URL_TMPL`
        是**可选覆盖**——智能体所在应用挂在别的网关上时（比如开发环境的网关与
        生产不同），用它单独指定；不配置就回退到 `BK_API_URL_TMPL`。
        """
        url_tmpl = (
            getattr(settings, "PLUGIN_CATALOG_AI_APIGW_URL_TMPL", "")
            or getattr(settings, "BK_API_URL_TMPL", "")
            or ""
        )
        if not url_tmpl:
            raise AiNotConfigured("未配置 BK_API_URL_TMPL，无法拼接智能体接口地址")
        return "{}{}".format(url_tmpl.format(api_name="bp-{}".format(app_code)), cls.CHAT_COMPLETION_PATH)

    @classmethod
    def build_headers(cls, config):
        """APIGW 认证头：应用凭证 + 智能体调用身份。"""
        return build_ai_headers(config)

    @classmethod
    def build_payload(cls, prompt, thread_id=None):
        """请求体：`input` 是发给智能体的内容，`execute_kwargs.stream` **关闭流式**。
        非流式下智能体一次性返回完整 JSON（内容在 `data.choices[0].delta.content`），

        `thread_id` 是**会话 ID**，必须放在**请求体顶层**（与 `input` 同级）：
        智能体按它关联会话历史，同一个 `thread_id` 的后续轮次只需传本轮 `input`，
        服务端会自动延续历史（实测流式、非流式都能延续）。

        另外 `thread_id` 必须是**调用方自定义**的稳定值：智能体只认"自己收到过的那个
        自定义值"，拿它返回的 `threadId`（服务端 session_code）回去找是找不到会话的。
        所以会话 ID 由调用方持有（见 `chat`），不要用智能体返回的值。
        """
        payload = {"input": prompt, "execute_kwargs": {"stream": False}}
        if thread_id:
            payload["thread_id"] = thread_id
        return payload

    @classmethod
    def chat(cls, prompt, timeout=None, thread_id=None):
        """
        调智能体并返回**最终文本 + 会话 id**。

        :param prompt: 发给智能体的内容（自然语言指令）
        :param timeout: 单次请求超时（秒），默认 `DEFAULT_TIMEOUT`
        :param thread_id: 已有会话 id；传了就延续该会话（智能体读取历史记录）
        :return: `{"text": 智能体完整回复, "thread_id": 会话 id}`
        :raises AiNotConfigured: 环境变量未配置
        :raises requests.RequestException: 网络 / 网关异常
        """
        config = cls.get_config()
        url = cls.build_url(config["app_code"])
        # 会话 id 由**调用方侧**持有：没传就生成一个，后续轮次原样带回来即可延续历史。
        # 不能用智能体返回的 threadId —— 它是服务端的 session_code，拿它当自定义
        # thread_id 回去找会话是找不到的（实测每轮都会变成新会话）。
        session_id = thread_id or uuid.uuid4().hex
        logger.info(
            "[智能体] 请求: url=%s, prompt_len=%s, thread_id=%s", url, len(prompt or ""), session_id
        )
        response = requests.post(
            url,
            headers=cls.build_headers(config),
            json=cls.build_payload(prompt, thread_id=session_id),
            timeout=timeout or cls.DEFAULT_TIMEOUT,
        )
        response.raise_for_status()
        # 响应的 Content-Type 是 application/json 且**不带 charset**，requests 会按
        # ISO-8859-1 解码导致中文乱码，这里显式按 UTF-8 解码。
        raw = response.content.decode("utf-8", errors="replace")
        text = cls.parse_response_text(raw)
        logger.info("[智能体] 响应: text_len=%s, thread_id=%s", len(text), session_id)
        # 返回**调用方侧的会话 id**（不是智能体的 session_code）：前端把它带回来，
        # 下一轮就能命中同一个会话，智能体因此能读到历史对话。
        return {"text": text, "thread_id": session_id}

    @classmethod
    def parse_response_text(cls, raw):
        """从响应体里取出模型输出的完整文本。

        主路径是**非流式 JSON**：
        `{"result": true, "data": {"choices": [{"delta": {"role": "assistant", "content": "..."}}]}}`，
        内容在 `data.choices[0].delta.content`。

        兜底是**流式 SSE**（网关哪天改回流式仍能解析）：每个事件一行 `data: {json}`，
        模型输出在 `TEXT_MESSAGE_CONTENT` 事件的顶层 `delta` 字段（增量片段，按顺序拼接）。
        """
        data = cls._load_json(raw)
        if data is None:
            # 不是 JSON 响应体 → 按流式 SSE 兜底
            return cls.parse_sse_text(raw)

        if data.get("result") is False:
            raise AiResponseError(
                "智能体返回失败: code={}, message={}".format(data.get("code"), data.get("message"))
            )

        payload = data.get("data")
        if not isinstance(payload, dict):
            return ""
        for choice in payload.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta")
            if not isinstance(delta, dict):
                continue
            content = delta.get("content")
            if content:
                return content
        return ""

    @classmethod
    def _load_json(cls, raw):
        """把响应体当 JSON 解析；不是 JSON 对象时返回 None（交给 SSE 兜底）。"""
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    @classmethod
    def parse_sse_text(cls, raw):
        """从 SSE 流里提取模型输出的完整文本。

        每个事件是一行 `data: {json}`，模型输出在 `TEXT_MESSAGE_CONTENT` 事件的顶层
        `delta` 字段（增量片段，按出现顺序拼接）。其它事件（快照 / 步骤 / 结束）忽略。
        """
        chunks = []
        for line in (raw or "").splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[len("data:") :].strip())
            except (TypeError, ValueError):
                # 心跳 / 非 JSON 行，忽略
                continue
            if not isinstance(event, dict) or event.get("type") != cls.TEXT_EVENT_TYPE:
                continue
            delta = event.get("delta")
            if delta:
                chunks.append(delta)
        return "".join(chunks)


class AiLlmClient:
    """
    aidev LLM 网关调用客户端（**OpenAI 兼容协议**）。

    与 `AiAgentClient`（智能体编排接口）是**两套独立协议**，差别只在 url / payload / 解析：

    **能力差异（重要）**：LLM 网关是单轮接口，速度快，**没有会话历史**，因此调用方的 prompt
    必须**自包含**（不能依赖"上一轮说过什么"）。需要多轮对话的场景（目录批量整理的
    "回退到上一版"）仍走智能体接口。

    凭证与智能体接口**共用同一套环境变量**（`PLUGIN_CATALOG_AI_APP_CODE` 等），
    差别只在 url / payload / 解析。

    响应是**非流式 JSON**（`Content-Type: application/json`），OpenAI 标准结构：
    `{"choices": [{"index": 0, "message": {"role": "assistant", "content": "..."}}]}`，
    模型输出在 `choices[0].message.content`。
    （网关万一改回流式，仍有 SSE 兜底解析，见 `parse_response_text`。）
    """

    # LLM 网关地址
    LLM_CHAT_COMPLETION_URL = "https://bkaidev.apigw.o.woa.com/prod/openapi/aidev/gateway/llm/v1/chat/completions"

    # 使用的模型
    LLM_MODEL = "aidev-chat-fast"

    # 单次调用超时（秒）。LLM 是单轮推理，比智能体编排快得多。
    DEFAULT_TIMEOUT = 60

    @classmethod
    def build_headers(cls, config):
        """APIGW 认证头：与智能体接口同一套凭证。"""
        return build_ai_headers(config)

    @classmethod
    def build_payload(cls, prompt):
        """请求体：OpenAI 兼容的 `messages` 格式，**关闭流式**。

        非流式下网关一次性返回完整 JSON（`choices[0].message.content`），解析最简单，
        也不会因为长回复中途断流丢内容。
        """
        return {
            "model": cls.LLM_MODEL,
            "stream": False,
            "messages": [{"role": "user", "content": prompt}],
        }

    @classmethod
    def chat_llm(cls, prompt, timeout=None):
        """
        调 LLM 网关并返回**最终文本**。

        :param prompt: 发给模型的内容（自然语言指令，需自包含）
        :param timeout: 单次请求超时（秒），默认 `DEFAULT_TIMEOUT`
        :return: `{"text": 模型完整回复}`
        :raises AiNotConfigured: 环境变量未配置
        :raises requests.RequestException: 网络 / 网关异常
        """
        config = get_ai_config()
        url = cls.LLM_CHAT_COMPLETION_URL
        logger.info("[LLM] 请求: url=%s, prompt_len=%s", url, len(prompt or ""))
        response = requests.post(
            url,
            headers=cls.build_headers(config),
            json=cls.build_payload(prompt),
            timeout=timeout or cls.DEFAULT_TIMEOUT,
        )
        response.raise_for_status()
        raw = response.content.decode("utf-8", errors="replace")
        text = cls.parse_response_text(raw)
        logger.info("[LLM] 响应: text_len=%s", len(text))
        return {"text": text}

    @classmethod
    def parse_response_text(cls, raw):
        """从响应体里取出模型输出的完整文本。

        主路径是**非流式 JSON**（OpenAI 兼容）：内容在 `choices[0].message.content`。

        兜底是**流式 SSE**：内容在 `choices[0].delta.content`（增量片段，按顺序拼接）。
        """
        data = cls._load_json(raw)
        if data is None:
            # 不是 JSON 响应体 → 按流式 SSE 兜底
            return cls.parse_sse_text(raw)

        for choice in data.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message")
            if isinstance(message, dict) and message.get("content"):
                return message["content"]
        return ""

    @classmethod
    def parse_sse_text(cls, raw):
        """从 SSE 流里提取模型输出的完整文本。

        每个事件是一行 `data: {json}`，模型输出在 `choices[0].delta.content`
        （增量片段，按顺序拼接）；没有 content 的帧（role 帧、结束帧、usage 帧）忽略。
        """
        chunks = []
        for line in (raw or "").splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[len("data:") :].strip())
            except (TypeError, ValueError):
                # 心跳 / 非 JSON 行，忽略
                continue
            if not isinstance(event, dict):
                continue
            for choice in event.get("choices") or []:
                if not isinstance(choice, dict):
                    continue
                delta = choice.get("delta")
                if not isinstance(delta, dict):
                    continue
                content = delta.get("content")
                if content:
                    chunks.append(content)
        return "".join(chunks)

    @classmethod
    def _load_json(cls, raw):
        """把响应体当 JSON 解析；不是 JSON 对象时返回 None（交给 SSE 兜底）。"""
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return data if isinstance(data, dict) else None
