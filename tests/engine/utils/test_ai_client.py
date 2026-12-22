"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import json
from unittest.mock import patch

import pytest
import requests

from bkflow.utils.ai_client import (
    AiAgentClient,
    AiLlmClient,
    AiNotConfigured,
    AiResponseError,
)


@pytest.fixture
def ai_settings(settings):
    """按测试用例设置接入参数，避免使用本机凭证。"""
    settings.APP_CODE = "bkflow"
    settings.SECRET_KEY = "test-secret"
    settings.BKFLOW_AI_APP_CODE = ""
    settings.BKFLOW_AI_APP_SECRET = ""
    settings.BKFLOW_AI_AGENT_APP_CODE = "target-agent"
    settings.BKFLOW_AI_APIGW_URL_TMPL = "https://{api_name}.example.com/"
    settings.BKFLOW_AI_LLM_URL = ""
    settings.BKFLOW_AI_LLM_MODEL = "test-model"
    settings.SKIP_OUTBOUND_SSL_VERIFY = False
    return settings


@pytest.fixture
def post():
    """使用真实的 requests 响应对象，拦截外部请求。"""
    with patch("bkflow.utils.ai_client.requests.post") as mock:
        response = requests.Response()
        response.status_code = 200
        response._content = b"{}"
        mock.return_value = response
        yield mock


@pytest.mark.parametrize("call", [AiAgentClient.chat, AiLlmClient.chat_llm])
@pytest.mark.parametrize("field", ["APP_CODE", "SECRET_KEY"])
def test_missing_credentials(ai_settings, post, field, call):
    """默认复用 BKFlow 凭证，缺失时两种协议都应在请求前报错。"""
    setattr(ai_settings, field, "")
    assert not AiAgentClient.is_configured()
    assert not AiLlmClient.is_configured()
    with pytest.raises(AiNotConfigured, match="应用凭证"):
        call("hello", username="tester")
    post.assert_not_called()


@pytest.mark.parametrize("call", [AiAgentClient.chat, AiLlmClient.chat_llm])
@pytest.mark.parametrize("username", [None, "", "   "])
def test_missing_username(ai_settings, post, call, username):
    """没有实际用户时不得以固定用户发出请求。"""
    with pytest.raises(ValueError, match="username"):
        call("hello", username=username)
    post.assert_not_called()


@pytest.mark.parametrize("call", [AiAgentClient.chat, AiLlmClient.chat_llm])
def test_common_request(ai_settings, post, call):
    """共享应用认证、调用身份、超时和出站证书设置。"""
    call("hello", username="test-user", timeout=7)
    kwargs = post.call_args.kwargs
    assert kwargs["timeout"] == 7
    assert kwargs["verify"] is True
    assert kwargs["allow_redirects"] is False
    assert json.loads(kwargs["headers"]["X-Bkapi-Authorization"]) == {
        "bk_app_code": "bkflow",
        "bk_app_secret": "test-secret",
    }
    assert kwargs["headers"]["X-BKAIDEV-USER"] == "test-user"
    ai_settings.SKIP_OUTBOUND_SSL_VERIFY = True
    call("hello", username="other-user")
    assert post.call_args.kwargs["verify"] is False
    assert post.call_args.kwargs["headers"]["X-BKAIDEV-USER"] == "other-user"


def test_llm_credentials_are_isolated(ai_settings, post):
    """独立凭证只用于模型网关，不改变智能体路由、调用身份和用户。"""
    ai_settings.BKFLOW_AI_APP_CODE = "llm-agent"
    ai_settings.BKFLOW_AI_APP_SECRET = "llm-secret"
    AiLlmClient.chat_llm("hello", username="alice")
    AiAgentClient.chat("hello", username="bob")
    llm, agent = post.call_args_list
    assert llm.args[0].startswith("https://bkaidev.example.com/")
    assert agent.args[0].startswith("https://bp-target-agent.example.com/")
    assert json.loads(llm.kwargs["headers"]["X-Bkapi-Authorization"]) == {
        "bk_app_code": "llm-agent",
        "bk_app_secret": "llm-secret",
    }
    assert json.loads(agent.kwargs["headers"]["X-Bkapi-Authorization"]) == {
        "bk_app_code": "bkflow",
        "bk_app_secret": "test-secret",
    }
    assert llm.kwargs["headers"]["X-BKAIDEV-USER"] == "alice"
    assert agent.kwargs["headers"]["X-BKAIDEV-USER"] == "bob"


@pytest.mark.parametrize("field", ["BKFLOW_AI_APP_CODE", "BKFLOW_AI_APP_SECRET"])
def test_incomplete_llm_credentials(ai_settings, post, field):
    """只配置一项时拒绝直调，不拼接或回退到 BKFlow 凭证。"""
    setattr(ai_settings, field, "partial")
    assert not AiLlmClient.is_configured()
    with pytest.raises(AiNotConfigured, match="BKFLOW_AI_APP_CODE.*BKFLOW_AI_APP_SECRET"):
        AiLlmClient.chat_llm("hello", username="alice")
    post.assert_not_called()
    assert AiAgentClient.is_configured()
    AiAgentClient.chat("hello", username="bob")
    post.assert_called_once()


def test_llm_credentials_without_bkflow_identity(ai_settings, post):
    """配置独立凭证后，模型直调无需读取 BKFlow 密钥或目标智能体。"""
    ai_settings.BKFLOW_AI_APP_CODE = "llm-agent"
    ai_settings.BKFLOW_AI_APP_SECRET = "llm-secret"
    ai_settings.BKFLOW_AI_AGENT_APP_CODE = ""
    ai_settings.SECRET_KEY = ""
    assert AiLlmClient.is_configured()
    assert not AiAgentClient.is_configured()
    AiLlmClient.chat_llm("hello", username="alice")
    post.assert_called_once()


def test_agent_target_is_independent(ai_settings, post):
    """切换目标只改变网关地址，不改变认证凭证。"""
    assert AiAgentClient.is_configured()
    AiAgentClient.chat("hello", username="tester")
    ai_settings.BKFLOW_AI_AGENT_APP_CODE = "another-agent"
    AiAgentClient.chat("hello", username="tester")
    first, second = post.call_args_list
    assert first.args[0].startswith("https://bp-target-agent.example.com/")
    assert second.args[0].startswith("https://bp-another-agent.example.com/")
    assert first.kwargs["headers"] == second.kwargs["headers"]


def test_llm_does_not_require_agent(ai_settings, post):
    """目标未配置时拒绝猜测智能体地址，LLM 仍可独立使用。"""
    ai_settings.BKFLOW_AI_AGENT_APP_CODE = ""
    assert not AiAgentClient.is_configured()
    assert AiLlmClient.is_configured()
    with pytest.raises(AiNotConfigured, match="BKFLOW_AI_AGENT_APP_CODE"):
        AiAgentClient.chat("hello", username="tester")
    post.assert_not_called()
    AiLlmClient.chat_llm("hello", username="tester")
    post.assert_called_once()


def test_agent_conversation(ai_settings, post):
    """会话标识由调用方持有，后续请求沿用首次生成的标识。"""
    reply = {"result": True, "data": {"threadId": "server", "choices": [{"delta": {"content": "你好"}}]}}
    post.return_value._content = json.dumps(reply, ensure_ascii=False).encode()
    first = AiAgentClient.chat("第一轮", username="tester")
    assert post.call_args.args[0] == "https://bp-target-agent.example.com/prod/bk_plugin/openapi/agent/chat_completion/"
    assert post.call_args.kwargs["timeout"] == 120
    assert first["text"] == "你好"
    assert first["thread_id"] and first["thread_id"] != "server"
    assert post.call_args.kwargs["json"]["thread_id"] == first["thread_id"]
    assert AiAgentClient.chat("第二轮", username="tester", thread_id=first["thread_id"]) == first
    assert post.call_args.kwargs["json"] == {
        "input": "第二轮",
        "execute_kwargs": {"stream": False},
        "thread_id": first["thread_id"],
    }
    assert AiAgentClient.chat("另一次请求", username="tester")["thread_id"] != first["thread_id"]


def test_llm_request(ai_settings, post):
    """LLM 接口发送单轮 messages，使用对应环境的网关和模型。"""
    post.return_value._content = json.dumps({"choices": [{"message": {"content": "收到"}}]}).encode()
    assert AiLlmClient.chat_llm("输入", username="tester") == {"text": "收到"}
    assert post.call_args.args[0] == "https://bkaidev.example.com/prod/openapi/aidev/gateway/llm/v1/chat/completions"
    assert post.call_args.kwargs["timeout"] == 60
    assert post.call_args.kwargs["json"] == {
        "model": "test-model",
        "stream": False,
        "messages": [{"role": "user", "content": "输入"}],
    }


def test_llm_url_override(ai_settings, post):
    """独立的 LLM 地址不改变智能体的地址。"""
    ai_settings.BKFLOW_AI_LLM_URL = "https://llm.example.com/chat"
    ai_settings.BKFLOW_AI_APIGW_URL_TMPL = ""
    assert not AiAgentClient.is_configured()
    assert AiLlmClient.is_configured()
    AiLlmClient.chat_llm("hello", username="tester")
    assert post.call_args.args[0] == ai_settings.BKFLOW_AI_LLM_URL
    with pytest.raises(AiNotConfigured):
        AiAgentClient.chat("hello", username="tester")
    post.assert_called_once()


@pytest.mark.parametrize(
    "client, frame",
    [
        (AiAgentClient, '{"type":"TEXT_MESSAGE_CONTENT","delta":"%s"}'),
        (AiLlmClient, '{"choices":[{"delta":{"content":"%s"}}]}'),
    ],
)
def test_sse(client, frame):
    """两种协议按各自的字段拼接增量文本，忽略心跳和结束帧。"""
    raw = "\n".join(["data: ping", "data: " + frame % "你", "data: {}", "data: " + frame % "好", "data: [DONE]"])
    assert client.parse_response_text(raw) == "你好"


@pytest.mark.parametrize("client", [AiAgentClient, AiLlmClient])
def test_response_errors(client):
    """区分正常空结果与 JSON、SSE 中的网关错误。"""
    assert client.parse_response_text('{"data":{"choices":[]},"choices":[]}') == ""
    for error in (
        "<html>error</html>",
        '{"result":false}',
        '{"error":{"message":"invalid"}}',
        'data: {"error":"failed"}',
    ):
        with pytest.raises(AiResponseError):
            client.parse_response_text(error)


def test_no_redirect(ai_settings, post):
    """网关要求重定向时终止请求。"""
    post.return_value.status_code = 302
    post.return_value.headers["location"] = "https://other.example.com"
    with pytest.raises(AiResponseError):
        AiAgentClient.chat("hello", username="tester")
    post.assert_called_once()


def test_http_error(ai_settings, post):
    """HTTP 失败沿用 requests 异常，由业务层决定如何重试。"""
    post.return_value.status_code = 503
    with pytest.raises(requests.HTTPError):
        AiLlmClient.chat_llm("hello", username="tester")
    post.assert_called_once()
