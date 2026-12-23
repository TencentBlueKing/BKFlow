"""旧平台 ESB 请求的证书校验与日志回归测试。"""

import logging
from unittest.mock import Mock, patch

import pytest
import requests
from django.test import override_settings

from packages.blueking.component.base import ComponentAPI
from packages.blueking.component.client import (
    BaseComponentClient,
    ComponentClientWithSignature,
)


@pytest.mark.parametrize("client_cls", [BaseComponentClient, ComponentClientWithSignature])
@pytest.mark.parametrize("skip_verify", [False, True])
def test_legacy_esb_verify_and_logs(client_cls, skip_verify, caplog):
    """两种客户端都遵循出站校验开关，日志不包含请求或响应内容。"""
    caplog.set_level(logging.DEBUG, logger="component")
    client = client_cls(app_code="test", app_secret="private-app-secret", language="en")
    api = ComponentAPI(client, "POST", "/test")
    result = {"result": True, "message": "private-response", "request_id": "test-request-id"}
    response = Mock(status_code=200, text="private-body")
    response.json.return_value = result
    with override_settings(SKIP_OUTBOUND_SSL_VERIFY=skip_verify), patch(
        "packages.blueking.component.client.get_signature", return_value="private-signature"
    ), patch("requests.request", return_value=response) as send:
        assert api({"content": "private-content"}) == result
        assert send.call_args.kwargs["verify"] is not skip_verify
        assert "private-content" in send.call_args.kwargs["data"]
    assert "test-request-id" in caplog.text
    assert "private-" not in caplog.text


@pytest.mark.parametrize("network_error", [False, True])
def test_legacy_esb_error_logs(network_error, caplog):
    """网络异常和 HTTP 错误均不记录凭据，服务端错误仍按原协议返回。"""
    caplog.set_level(logging.DEBUG, logger="component")
    api = ComponentAPI(BaseComponentClient(app_secret="private-secret", language="en"), "GET", "/test")
    response = Mock(status_code=500, text="private-body")
    response.json.return_value = {"result": False, "message": "private-response"}
    with patch("requests.request", return_value=response) as send:
        if network_error:
            send.side_effect = requests.ConnectionError("https://example.org/?token=private-token")
        result = api({"query": "private-query"})
    assert result["result"] is False
    if network_error:
        assert "ConnectionError" in result["message"]
        assert "private-" not in result["message"]
    else:
        assert result == response.json.return_value
    assert "private-" not in caplog.text
