"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from unittest.mock import patch

from bkflow.plugin_catalog.services.ai_classify_service import AiClassifyService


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
        """单插件分类 / 新插件策略的 AI 分类 → LLM 网关，透传前端 username。"""
        mock_chat_llm.return_value = {
            "text": '{"classifications": [{"key": "bk_plugin::code", "directory_id": 3}]}'
        }

        result = AiClassifyService._request_classification(
            space_id=1, plugin_keys=["bk_plugin::code"], ai_scope="increment", request_id="req-1",
            username="alice",
        )

        mock_chat_llm.assert_called_once_with("prompt", username="alice")
        assert result["result"] == AiClassifyService.RESULT_PATCH
        assert result["patch"] == {"bk_plugin::code": 3}

    @patch("bkflow.plugin_catalog.services.ai_classify_service.get_admin_username", return_value="admin-default")
    @patch("bkflow.plugin_catalog.services.ai_classify_service.AiLlmClient.chat_llm")
    @patch(
        "bkflow.plugin_catalog.services.ai_classify_service.AiClassifyService._build_prompt",
        return_value="prompt",
    )
    def test_background_classify_defaults_to_admin_username(self, mock_build_prompt, mock_chat_llm, mock_admin):
        """后台自动分类不传 username 时用默认管理员身份。"""
        mock_chat_llm.return_value = {"text": "{}"}

        AiClassifyService.classify(space_id=1, plugin_keys=["bk_plugin::code"], ai_scope="increment")

        mock_chat_llm.assert_called_once_with("prompt", username="admin-default")
        mock_admin.assert_called_once_with()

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
        """目录批量管理（AI 整理）→ 仍走智能体，透传前端 username 与会话 id。"""
        mock_chat.return_value = {"text": "{}", "thread_id": "tid-1"}

        AiClassifyService._request_manage_plan(
            space_id=1, plugin_keys=["bk_plugin::code"], thread_id="tid-1", username="bob"
        )

        mock_chat.assert_called_once_with("prompt", username="bob", timeout=290, thread_id="tid-1")
