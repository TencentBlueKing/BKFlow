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
    settings.BKFLOW_AI_APP_CODE = "test-agent"
    settings.BKFLOW_AI_APP_SECRET = "agent-secret"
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


@pytest.mark.parametrize("client, call", [(AiAgentClient, AiAgentClient.chat), (AiLlmClient, AiLlmClient.chat_llm)])
def test_no_bkflow_credentials_required(ai_settings, post, client, call):
    """两种调用都不依赖 BKFlow 自身凭证。"""
    ai_settings.APP_CODE = ""
    ai_settings.SECRET_KEY = ""
    assert client.is_configured()
    call("hello", username="tester")
    post.assert_called_once()


@pytest.mark.parametrize("call", [AiAgentClient.chat, AiLlmClient.chat_llm])
@pytest.mark.parametrize("username", [None, "", "   "])
def test_missing_username(ai_settings, post, call, username):
    """没有实际用户时不得以固定用户发出请求。"""
    with pytest.raises(ValueError, match="username"):
        call("hello", username=username)
    post.assert_not_called()


@pytest.mark.parametrize("call", [AiAgentClient.chat, AiLlmClient.chat_llm])
def test_common_request(ai_settings, post, call):
    """两种协议均透传用户并遵循超时和出站证书设置。"""
    call("hello", username="test-user", timeout=7)
    kwargs = post.call_args.kwargs
    assert kwargs["timeout"] == 7
    assert kwargs["verify"] is True
    assert kwargs["allow_redirects"] is False
    assert kwargs["headers"]["X-BKAIDEV-USER"] == "test-user"
    ai_settings.SKIP_OUTBOUND_SSL_VERIFY = True
    call("hello", username="other-user")
    assert post.call_args.kwargs["verify"] is False
    assert post.call_args.kwargs["headers"]["X-BKAIDEV-USER"] == "other-user"


def test_shared_agent_credentials(ai_settings, post):
    """两种协议使用同一套智能体凭证，分别透传实际调用用户。"""
    AiLlmClient.chat_llm("hello", username="alice")
    AiAgentClient.chat("hello", username="bob")
    llm, agent = post.call_args_list
    assert llm.args[0].startswith("https://bkaidev.example.com/")
    assert agent.args[0].startswith("https://bp-test-agent.example.com/")
    for request in (llm, agent):
        assert json.loads(request.kwargs["headers"]["X-Bkapi-Authorization"]) == {
            "bk_app_code": "test-agent",
            "bk_app_secret": "agent-secret",
        }
    assert llm.kwargs["headers"]["X-BKAIDEV-USER"] == "alice"
    assert agent.kwargs["headers"]["X-BKAIDEV-USER"] == "bob"


@pytest.mark.parametrize("app_code, app_secret", [("", ""), ("test-agent", ""), ("", "agent-secret")])
@pytest.mark.parametrize("client, call", [(AiAgentClient, AiAgentClient.chat), (AiLlmClient, AiLlmClient.chat_llm)])
def test_incomplete_agent_credentials(ai_settings, post, app_code, app_secret, client, call):
    """缺少智能体凭证时不发出请求，也不回退到 BKFlow 身份。"""
    ai_settings.BKFLOW_AI_APP_CODE = app_code
    ai_settings.BKFLOW_AI_APP_SECRET = app_secret
    assert not client.is_configured()
    with pytest.raises(AiNotConfigured, match="BKFLOW_AI_APP_CODE|BKFLOW_AI_APP_SECRET"):
        call("hello", username="alice")
    post.assert_not_called()


def test_agent_route_follows_credentials(ai_settings, post):
    """切换应用时对话路由与鉴权身份同步变更。"""
    ai_settings.BKFLOW_AI_APP_CODE = "another-agent"
    ai_settings.BKFLOW_AI_APP_SECRET = "another-secret"
    AiAgentClient.chat("hello", username="tester")
    assert post.call_args.args[0].startswith("https://bp-another-agent.example.com/")
    assert json.loads(post.call_args.kwargs["headers"]["X-Bkapi-Authorization"]) == {
        "bk_app_code": "another-agent",
        "bk_app_secret": "another-secret",
    }


def test_agent_conversation(ai_settings, post):
    """会话标识由调用方持有，后续请求沿用首次生成的标识。"""
    reply = {"result": True, "data": {"threadId": "server", "choices": [{"delta": {"content": "你好"}}]}}
    post.return_value._content = json.dumps(reply, ensure_ascii=False).encode()
    first = AiAgentClient.chat("第一轮", username="tester")
    assert post.call_args.args[0] == "https://bp-test-agent.example.com/prod/bk_plugin/openapi/agent/chat_completion/"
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
