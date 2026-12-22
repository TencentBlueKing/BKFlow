"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import json
import uuid

import requests
from django.conf import settings

from bkflow.utils.api_client import ApigwClientMixin
from bkflow.utils.ssl import resolve_outbound_ssl_verify


class AiNotConfigured(Exception):
    """AI 接入配置缺失。"""


class AiResponseError(Exception):
    """网关返回业务错误或无效响应。"""


def get_ai_config():
    """按调用时的配置读取身份，未配置时不发起请求。"""
    config = {
        "app_code": settings.BKFLOW_AI_APP_CODE,
        "app_secret": settings.BKFLOW_AI_APP_SECRET,
        "username": settings.BKFLOW_AI_USERNAME,
    }
    missing = [f"BKFLOW_AI_{key.upper()}" for key, value in config.items() if not value]
    if missing:
        raise AiNotConfigured("AI 接入未配置，缺少环境变量: {}".format(", ".join(missing)))
    return config


def is_ai_configured():
    """仅检查公共调用凭证，空间开关与使用权限由调用方判断。"""
    try:
        get_ai_config()
    except AiNotConfigured:
        return False
    return True


def build_ai_headers(config):
    """AIDev 通过独立请求头识别用户，网关认证头只携带应用信息。"""
    return ApigwClientMixin.gen_default_apigw_header(
        config["app_code"], config["app_secret"], headers={"X-BKAIDEV-USER": config["username"]}
    )


def _gateway_url(api_name, path):
    template = settings.BKFLOW_AI_APIGW_URL_TMPL
    if not template:
        raise AiNotConfigured("AI 网关地址模板未配置")
    return template.format(api_name=api_name).rstrip("/") + path


def _post(url, config, payload, timeout):
    # 禁止跨地址重定向转发认证头，不记录请求、响应正文和会话标识。
    response = requests.post(
        url,
        headers=build_ai_headers(config),
        json=payload,
        timeout=timeout,
        verify=resolve_outbound_ssl_verify(),
        allow_redirects=False,
    )
    response.raise_for_status()
    if response.is_redirect:
        raise AiResponseError("AI 网关返回重定向")
    # 网关可能未指定 charset，显式使用 UTF-8 解码。
    return response.content.decode("utf-8", errors="replace")


def _parse_json(raw):
    try:
        obj = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def _check_response(data):
    if data.get("result") is False or data.get("error"):
        raise AiResponseError("AI 网关调用失败")


def _sse_events(raw):
    """兼容非流式请求返回 SSE 的情况，按顺序读取完整响应中的数据帧。"""
    received = False
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        value = line[5:].strip()
        if value == "[DONE]":
            break
        event = _parse_json(value)
        if event is not None:
            _check_response(event)
            received = True
            yield event
    if not received:
        raise AiResponseError("AI 网关未返回有效的 JSON 或 SSE 数据")


def _content(data, field):
    for choice in data.get("choices") or []:
        message = choice.get(field) if isinstance(choice, dict) else None
        if isinstance(message, dict) and message.get("content"):
            return message["content"]
    return ""


class AiAgentClient:
    """AIDev 智能体编排接口。调用方持有 thread_id，可继续既有会话。"""

    DEFAULT_TIMEOUT = 120
    CHAT_COMPLETION_PATH = "/prod/bk_plugin/openapi/agent/chat_completion/"

    @classmethod
    def build_url(cls, app_code):
        return _gateway_url(f"bp-{app_code}", cls.CHAT_COMPLETION_PATH)

    @staticmethod
    def build_payload(prompt, thread_id=None):
        payload = {"input": prompt, "execute_kwargs": {"stream": False}}
        if thread_id:
            payload["thread_id"] = thread_id
        return payload

    @classmethod
    def chat(cls, prompt, timeout=None, thread_id=None):
        """省略 thread_id 时新建会话，返回调用方的标识，供下一轮复用。"""
        config = get_ai_config()
        session_id = thread_id or uuid.uuid4().hex
        raw = _post(
            cls.build_url(config["app_code"]),
            config,
            cls.build_payload(prompt, session_id),
            timeout or cls.DEFAULT_TIMEOUT,
        )
        return {"text": cls.parse_response_text(raw), "thread_id": session_id}

    @classmethod
    def parse_response_text(cls, raw):
        data = _parse_json(raw)
        if data is None:
            return cls.parse_sse_text(raw)
        _check_response(data)
        payload = data.get("data")
        return _content(payload, "delta") if isinstance(payload, dict) else ""

    @staticmethod
    def parse_sse_text(raw):
        return "".join(
            event.get("delta") or "" for event in _sse_events(raw) if event.get("type") == "TEXT_MESSAGE_CONTENT"
        )


class AiLlmClient:
    """AIDev LLM 网关，使用 OpenAI 兼容的单轮对话协议。"""

    DEFAULT_TIMEOUT = 60
    CHAT_COMPLETION_PATH = "/prod/openapi/aidev/gateway/llm/v1/chat/completions"

    @classmethod
    def build_url(cls):
        return settings.BKFLOW_AI_LLM_URL or _gateway_url("bkaidev", cls.CHAT_COMPLETION_PATH)

    @staticmethod
    def build_payload(prompt):
        return {
            "model": settings.BKFLOW_AI_LLM_MODEL,
            "stream": False,
            "messages": [{"role": "user", "content": prompt}],
        }

    @classmethod
    def chat_llm(cls, prompt, timeout=None):
        """发起独立推理，返回模型文本，业务输出校验由调用方负责。"""
        config = get_ai_config()
        raw = _post(cls.build_url(), config, cls.build_payload(prompt), timeout or cls.DEFAULT_TIMEOUT)
        return {"text": cls.parse_response_text(raw)}

    @classmethod
    def parse_response_text(cls, raw):
        data = _parse_json(raw)
        if data is None:
            return cls.parse_sse_text(raw)
        _check_response(data)
        return _content(data, "message")

    @staticmethod
    def parse_sse_text(raw):
        return "".join(_content(event, "delta") for event in _sse_events(raw))
