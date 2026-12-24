"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to you for any purpose.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from bkflow.plugin_catalog.services.ai_agent_client import AiAgentClient, AiResponseError


class TestAiAgentClientPayload:
    """请求体：关闭流式；会话 id 放在请求体顶层。"""

    def test_build_payload_disables_stream(self):
        """智能体改成非流式：execute_kwargs.stream 必须是 False。"""
        payload = AiAgentClient.build_payload("hello")

        assert payload == {"input": "hello", "execute_kwargs": {"stream": False}}

    def test_build_payload_keeps_thread_id(self):
        """会话 id 仍放在请求体顶层，且不受流式开关影响。"""
        payload = AiAgentClient.build_payload("hello", thread_id="tid-1")

        assert payload["thread_id"] == "tid-1"
        assert payload["execute_kwargs"]["stream"] is False


class TestAiAgentClientParse:
    """响应解析：非流式 JSON 为主，SSE 兜底。"""

    def test_parse_json_response(self):
        """非流式响应：内容在 data.choices[0].delta.content。"""
        raw = json.dumps(
            {
                "result": True,
                "data": {"choices": [{"delta": {"role": "assistant", "content": "收到"}}]},
                "code": "success",
            }
        )

        assert AiAgentClient.parse_response_text(raw) == "收到"

    def test_parse_json_response_without_content(self):
        """结构是 JSON 但没有内容 → 返回空串（不是解析失败）。"""
        raw = json.dumps({"result": True, "data": {"choices": []}})

        assert AiAgentClient.parse_response_text(raw) == ""

    def test_business_failure_raises(self):
        """业务失败（result=false）要抛错，不能当成空回复糊弄过去。"""
        raw = json.dumps({"result": False, "code": "error", "message": "boom"})

        with pytest.raises(AiResponseError):
            AiAgentClient.parse_response_text(raw)

    def test_fallback_to_sse(self):
        """网关改回流式时仍能解析：拼接 TEXT_MESSAGE_CONTENT 事件的 delta。"""
        raw = "\n".join(
            [
                'data: {"type": "TEXT_MESSAGE_CONTENT", "delta": "收"}',
                'data: {"type": "TEXT_MESSAGE_CONTENT", "delta": "到"}',
                "data: [DONE]",
            ]
        )

        assert AiAgentClient.parse_response_text(raw) == "收到"


class TestAiAgentClientChat:
    """chat：非流式响应能取出文本；会话 id 由调用方侧持有。"""

    @patch("bkflow.plugin_catalog.services.ai_agent_client.requests.post")
    @patch.object(AiAgentClient, "build_url", return_value="http://gw.example.com/chat")
    @patch.object(AiAgentClient, "get_config", return_value={"app_code": "a", "app_secret": "s", "username": "u"})
    def test_chat_returns_text_and_keeps_thread_id(self, mock_get_config, mock_build_url, mock_post):
        """传入的会话 id 原样返回，请求体也是关闭流式的。"""
        mock_post.return_value = MagicMock(
            content=json.dumps({"result": True, "data": {"choices": [{"delta": {"content": "你好"}}]}}).encode("utf-8")
        )

        resp = AiAgentClient.chat("prompt", thread_id="tid-1")

        assert resp["text"] == "你好"
        assert resp["thread_id"] == "tid-1"
        payload = mock_post.call_args.kwargs["json"]
        assert payload["execute_kwargs"] == {"stream": False}
        assert payload["thread_id"] == "tid-1"

    @patch("bkflow.plugin_catalog.services.ai_agent_client.requests.post")
    @patch.object(AiAgentClient, "build_url", return_value="http://gw.example.com/chat")
    @patch.object(AiAgentClient, "get_config", return_value={"app_code": "a", "app_secret": "s", "username": "u"})
    def test_chat_generates_thread_id_when_absent(self, mock_get_config, mock_build_url, mock_post):
        """没传会话 id 时自己生成一个，并原样放进请求体（后续轮次可延续会话）。"""
        mock_post.return_value = MagicMock(
            content=json.dumps({"result": True, "data": {"choices": [{"delta": {"content": "x"}}]}}).encode("utf-8")
        )

        resp = AiAgentClient.chat("prompt")

        assert resp["thread_id"]
        assert mock_post.call_args.kwargs["json"]["thread_id"] == resp["thread_id"]

    @patch("bkflow.plugin_catalog.services.ai_agent_client.requests.post")
    @patch.object(AiAgentClient, "build_url", return_value="http://gw.example.com/chat")
    @patch.object(AiAgentClient, "get_config", return_value={"app_code": "a", "app_secret": "s", "username": "u"})
    def test_chat_uses_configured_timeout(self, mock_get_config, mock_build_url, mock_post, settings):
        """默认超时来自 settings.PLUGIN_CATALOG_AI_AGENT_TIMEOUT，不再写死 120。"""
        mock_post.return_value = MagicMock(
            content=json.dumps({"result": True, "data": {"choices": [{"delta": {"content": "x"}}]}}).encode("utf-8")
        )

        AiAgentClient.chat("prompt")

        assert mock_post.call_args.kwargs["timeout"] == settings.PLUGIN_CATALOG_AI_AGENT_TIMEOUT

    def test_default_timeout_matches_settings(self, settings):
        """类默认超时与配置项一致（默认值 290，略小于网关 300s）。"""
        assert AiAgentClient.DEFAULT_TIMEOUT == settings.PLUGIN_CATALOG_AI_AGENT_TIMEOUT
