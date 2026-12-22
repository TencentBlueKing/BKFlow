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
    is_ai_configured,
)


@pytest.fixture
def ai_settings(settings):
    """按测试用例设置接入参数，避免使用本机凭证。"""
    settings.BKFLOW_AI_APP_CODE = "demo"
    settings.BKFLOW_AI_APP_SECRET = "test-secret"
    settings.BKFLOW_AI_USERNAME = "test-user"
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
@pytest.mark.parametrize("field", ["BKFLOW_AI_APP_CODE", "BKFLOW_AI_APP_SECRET", "BKFLOW_AI_USERNAME"])
def test_missing_credentials(ai_settings, post, field, call):
    """任意凭证缺失时两种协议都应在请求前报错。"""
    setattr(ai_settings, field, "")
    assert not is_ai_configured()
    with pytest.raises(AiNotConfigured, match=field):
        call("hello")
    post.assert_not_called()


@pytest.mark.parametrize("call", [AiAgentClient.chat, AiLlmClient.chat_llm])
def test_common_request(ai_settings, post, call):
    """共享应用认证、调用身份、超时和出站证书设置。"""
    assert is_ai_configured()
    call("hello", timeout=7)
    kwargs = post.call_args.kwargs
    assert kwargs["timeout"] == 7
    assert kwargs["verify"] is True
    assert kwargs["allow_redirects"] is False
    assert json.loads(kwargs["headers"]["X-Bkapi-Authorization"]) == {
        "bk_app_code": "demo",
        "bk_app_secret": "test-secret",
    }
    assert kwargs["headers"]["X-BKAIDEV-USER"] == "test-user"
    ai_settings.SKIP_OUTBOUND_SSL_VERIFY = True
    call("hello")
    assert post.call_args.kwargs["verify"] is False


def test_agent_conversation(ai_settings, post):
    """会话标识由调用方持有，后续请求沿用首次生成的标识。"""
    reply = {"result": True, "data": {"threadId": "server", "choices": [{"delta": {"content": "你好"}}]}}
    post.return_value._content = json.dumps(reply, ensure_ascii=False).encode()
    first = AiAgentClient.chat("第一轮")
    assert post.call_args.args[0] == "https://bp-demo.example.com/prod/bk_plugin/openapi/agent/chat_completion/"
    assert post.call_args.kwargs["timeout"] == 120
    assert first["text"] == "你好"
    assert first["thread_id"] and first["thread_id"] != "server"
    assert post.call_args.kwargs["json"]["thread_id"] == first["thread_id"]
    assert AiAgentClient.chat("第二轮", thread_id=first["thread_id"]) == first
    assert post.call_args.kwargs["json"] == {
        "input": "第二轮",
        "execute_kwargs": {"stream": False},
        "thread_id": first["thread_id"],
    }
    assert AiAgentClient.chat("另一次请求")["thread_id"] != first["thread_id"]


def test_llm_request(ai_settings, post):
    """LLM 接口发送单轮 messages，使用对应环境的网关和模型。"""
    post.return_value._content = json.dumps({"choices": [{"message": {"content": "收到"}}]}).encode()
    assert AiLlmClient.chat_llm("输入") == {"text": "收到"}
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
    AiLlmClient.chat_llm("hello")
    assert post.call_args.args[0] == ai_settings.BKFLOW_AI_LLM_URL
    with pytest.raises(AiNotConfigured):
        AiAgentClient.chat("hello")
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
        AiAgentClient.chat("hello")
    post.assert_called_once()


def test_http_error(ai_settings, post):
    """HTTP 失败沿用 requests 异常，由业务层决定如何重试。"""
    post.return_value.status_code = 503
    with pytest.raises(requests.HTTPError):
        AiLlmClient.chat_llm("hello")
    post.assert_called_once()
