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

from bkflow.plugin_catalog.services.ai_agent_client import AiLlmClient
from bkflow.plugin_catalog.services.ai_classify_service import AiClassifyService


class TestAiLlmClientPayload:
    """请求体：OpenAI 兼容格式 + 关闭流式。"""

    def test_build_payload(self):
        payload = AiLlmClient.build_payload("hello")

        assert payload["model"] == AiLlmClient.LLM_MODEL
        assert payload["stream"] is False
        assert payload["messages"] == [{"role": "user", "content": "hello"}]

    def test_llm_url_and_model_are_pinned(self):
        """地址与模型是写死的（临时方案），但要显式暴露成常量便于后续改成环境变量。"""
        assert AiLlmClient.LLM_CHAT_COMPLETION_URL.startswith("https://")
        assert AiLlmClient.LLM_MODEL == "aidev-chat-fast"


class TestAiLlmClientParse:
    """响应解析：非流式 JSON 为主，SSE 兜底。"""

    def test_parse_json_response(self):
        """非流式响应：内容在 choices[0].message.content（OpenAI 标准）。"""
        raw = json.dumps(
            {
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "model": "aidev-chat-fast",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "收到"}}],
            }
        )

        assert AiLlmClient.parse_response_text(raw) == "收到"

    def test_parse_json_response_without_content(self):
        raw = json.dumps({"choices": []})

        assert AiLlmClient.parse_response_text(raw) == ""

    def test_fallback_to_sse(self):
        """兜底：流式 SSE 里拼接 choices[0].delta.content（role 帧/结束帧没有 content，要跳过）。"""
        raw = "\n".join(
            [
                'data: {"choices": [{"index": 0, "delta": {"role": "assistant"}}]}',
                'data: {"choices": [{"index": 0, "delta": {"content": "收"}}]}',
                'data: {"choices": [{"index": 0, "delta": {"content": "到"}}]}',
                'data: {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}',
                "data: [DONE]",
            ]
        )

        assert AiLlmClient.parse_response_text(raw) == "收到"


class TestAiLlmClientChat:
    """chat_llm：非流式响应能取出文本；没有会话所以不返回 thread_id。"""

    @patch("bkflow.plugin_catalog.services.ai_agent_client.requests.post")
    @patch(
        "bkflow.plugin_catalog.services.ai_agent_client.get_ai_config",
        return_value={"app_code": "a", "app_secret": "s", "username": "u"},
    )
    def test_chat_llm_returns_text(self, mock_get_config, mock_post):
        mock_post.return_value = MagicMock(
            content=json.dumps(
                {"choices": [{"index": 0, "message": {"role": "assistant", "content": "你好"}}]}
            ).encode("utf-8")
        )

        resp = AiLlmClient.chat_llm("prompt")

        assert resp["text"] == "你好"
        # 没有会话能力，不返回 thread_id
        assert "thread_id" not in resp
        # 请求体必须是关流式的，且用 messages 格式
        payload = mock_post.call_args.kwargs["json"]
        assert payload["stream"] is False
        assert payload["messages"] == [{"role": "user", "content": "prompt"}]
        # url 是位置参数
        assert mock_post.call_args.args[0] == AiLlmClient.LLM_CHAT_COMPLETION_URL


class TestAiClassifyServiceClientRouting:
    """模型接口分流：单插件分类 / 新插件策略走 LLM 网关，目录批量管理仍走智能体。

    这条分流是**能力差异**决定的：LLM 网关是单轮接口、没有会话历史，
    而目录批量管理的"回退到上一版"依赖对话历史，只能走智能体。
    """

    @patch("bkflow.plugin_catalog.services.ai_classify_service.AiLlmClient.chat_llm")
    @patch(
        "bkflow.plugin_catalog.services.ai_classify_service.AiClassifyService._validate_patch",
        return_value={"bk_plugin::code": 3},
    )
    @patch(
        "bkflow.plugin_catalog.services.ai_classify_service.AiClassifyService._build_prompt",
        return_value="prompt",
    )
    def test_classification_uses_llm_client(self, mock_build_prompt, mock_validate, mock_chat_llm):
        """单插件分类 / 新插件策略的 AI 分类 → LLM 网关，且不碰智能体。"""
        mock_chat_llm.return_value = {
            "text": '{"classifications": [{"key": "bk_plugin::code", "directory_id": 3}]}'
        }

        result = AiClassifyService._request_classification(
            space_id=1, plugin_keys=["bk_plugin::code"], ai_scope="increment", request_id="req-1"
        )

        mock_chat_llm.assert_called_once_with("prompt")
        assert result["result"] == AiClassifyService.RESULT_PATCH
        assert result["patch"] == {"bk_plugin::code": 3}

    @patch("bkflow.plugin_catalog.services.ai_classify_service.AiAgentClient.chat")
    @patch(
        "bkflow.plugin_catalog.services.ai_classify_service.AiClassifyService._validate_manage_plan",
        return_value={
            "result": "patch",
            "message": "",
            "new_directories": [],
            "assignments": {},
            "omit_directory_ids": [],
        },
    )
    @patch(
        "bkflow.plugin_catalog.services.ai_classify_service.AiClassifyService._build_manage_prompt",
        return_value="prompt",
    )
    def test_manage_plan_still_uses_agent_client(self, mock_build_prompt, mock_validate, mock_chat):
        """目录批量管理（AI 整理）→ 仍走智能体，且要把会话 id 传给下一轮。"""
        mock_chat.return_value = {"text": "{}", "thread_id": "tid-1"}

        AiClassifyService._request_manage_plan(space_id=1, plugin_keys=["bk_plugin::code"], thread_id="tid-1")

        mock_chat.assert_called_once_with("prompt", thread_id="tid-1")
