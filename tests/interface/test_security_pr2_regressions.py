"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND,
either express or implied. See the License for the
specific language governing permissions and limitations under the License.
"""

import json
import os
import subprocess
import sys
from base64 import urlsafe_b64encode
from unittest import mock

import pytest
from django.test import RequestFactory, override_settings

from bkflow.apigw.views.apply_webhook_configs import apply_webhook_configs
from bkflow.pipeline_plugins.query.select import variable_select_source_data_proxy
from bkflow.utils.validate import DomainValidator
from bkflow.utils.views import _sanitize_log_value
from plugin_service.api import _safe_data_api_path
from plugin_service.exceptions import PluginServiceException
from plugin_service.plugin_client import _safe_path_segment


class TestSecurityPR2Regressions:
    """出站请求校验、插件路径规范、布尔环境变量与日志脱敏回归测试。"""

    def test_domain_validator_respects_allow_http_plugin_private_ip_toggle(self):
        """默认拒绝私网 IP，显式开启 ALLOW_HTTP_PLUGIN_PRIVATE_IP 后允许白名单内私网 IP，但始终拒绝回环与云元数据。"""
        with mock.patch("bkflow.utils.validate.resolve_host_ips") as mock_resolve:
            import ipaddress

            mock_resolve.return_value = [ipaddress.ip_address("10.0.0.8")]
            with override_settings(
                ENABLE_HTTP_PLUGIN_DOMAINS_CHECK=True,
                ALLOWED_HTTP_PLUGIN_DOMAINS="bk.internal.com",
                ALLOW_HTTP_PLUGIN_PRIVATE_IP=False,
            ):
                assert DomainValidator.validate("https://api.bk.internal.com/v1")[0] is False

            with override_settings(
                ENABLE_HTTP_PLUGIN_DOMAINS_CHECK=True,
                ALLOWED_HTTP_PLUGIN_DOMAINS="bk.internal.com",
                ALLOW_HTTP_PLUGIN_PRIVATE_IP=True,
            ):
                assert DomainValidator.validate("https://api.bk.internal.com/v1")[0] is True

            # 即便开启私网开关，也始终拒绝云元数据与回环地址
            mock_resolve.return_value = [ipaddress.ip_address("169.254.169.254")]
            with override_settings(
                ENABLE_HTTP_PLUGIN_DOMAINS_CHECK=True,
                ALLOWED_HTTP_PLUGIN_DOMAINS="bk.internal.com",
                ALLOW_HTTP_PLUGIN_PRIVATE_IP=True,
            ):
                assert DomainValidator.validate("https://api.bk.internal.com/v1")[0] is False

    def test_select_source_data_proxy_disables_redirects(self):
        """variable_select_source_data_proxy 请求禁用自动重定向。"""
        rf = RequestFactory()
        request = rf.get("/select/?url=https://api.example.com/data")
        fake_resp = mock.Mock()
        fake_resp.json.return_value = [{"text": "ok", "value": "1"}]

        with mock.patch(
            "bkflow.pipeline_plugins.query.select.DomainValidator.validate", return_value=(True, [])
        ), mock.patch("bkflow.pipeline_plugins.query.select.requests.get", return_value=fake_resp) as mock_get:
            variable_select_source_data_proxy(request)

        assert mock_get.call_args.kwargs.get("allow_redirects") is False

    @pytest.mark.django_db
    @override_settings(
        BK_APIGW_REQUIRE_EXEMPT=True,
        ENABLE_OUTBOUND_CALLBACK_DOMAINS_CHECK=True,
        ALLOWED_OUTBOUND_CALLBACK_DOMAINS="bk.example.com",
        ALLOW_OUTBOUND_CALLBACK_PRIVATE_IP=False,
    )
    def test_apigw_apply_webhook_configs_rejects_disallowed_endpoint(self):
        """空间级 apply_webhook_configs 拒绝不在允许范围内的 endpoint。"""
        rf = RequestFactory()
        payload = {
            "webhooks": [
                {
                    "code": "wh1",
                    "name": "wh1",
                    "endpoint": "http://169.254.169.254/latest/meta-data/",
                    "token": "tok",
                    "events": ["*"],
                }
            ]
        }
        request = rf.post(
            "/apigw/space/1/apply_webhook_configs/",
            data=json.dumps(payload),
            content_type="application/json",
        )
        resp = apply_webhook_configs(request, space_id=1)
        data = json.loads(resp.content)
        assert data["result"] is False
        assert "not allowed" in data["message"]

    def test_plugin_client_safe_path_segment_rejects_dotdot_and_slashes(self):
        """_safe_path_segment 拒绝非法路径段（.、.. 与路径分隔符）。"""
        for bad in ("..", ".", "../secret", "a/b", "a\\b", "", "a b", "..%2f"):
            with pytest.raises(PluginServiceException):
                _safe_path_segment(bad, "version")
        assert _safe_path_segment("1.0.0", "version") == "1.0.0"
        assert _safe_path_segment("my_plugin-01", "plugin_code") == "my_plugin-01"

    def test_safe_data_api_path_rejects_double_encoded_traversal_and_query_crlf(self):
        """_safe_data_api_path 拒绝二次编码特殊段与查询串控制字符。"""
        assert _safe_data_api_path("%252e%252e/secret") is None
        assert _safe_data_api_path("data/users?a=1\r\nX-Injected: 1") is None
        assert _safe_data_api_path("data/users?a=1") == "data/users?a=1"

    def test_sanitize_log_value_masks_sensitive_fields_recursively(self):
        """异常日志递归脱敏敏感字段。"""
        payload = {
            "name": "cred1",
            "content": {"bk_app_secret": "s3cr3t", "bk_app_code": "app"},
            "nested": [{"password": "p1", "safe": "ok", "api_token": "t1"}],
        }
        sanitized = _sanitize_log_value(payload)
        assert sanitized["name"] == "cred1"
        assert sanitized["content"] == "******"
        assert sanitized["nested"][0]["password"] == "******"
        assert sanitized["nested"][0]["api_token"] == "******"
        assert sanitized["nested"][0]["safe"] == "ok"

    def test_env_prod_rejects_security_bypass_flags_and_parses_false_strings(self):
        """布尔环境变量 'false'/'0' 解析为 False，非开发环境校验跳过开关合法性。"""
        base_env = os.environ.copy()
        base_env.update(
            {
                "BKPAAS_ENVIRONMENT": "development",
                "BKFLOW_DEFAULT_CALLBACK_KEY": urlsafe_b64encode(os.urandom(32)).decode(),
                "APP_INTERNAL_TOKEN": "test-only-internal-token",
                "CELERY_SEND_EVENTS": "false",
                "DISABLE_REGISTER_BKFLOW_TO_BKNOTICE": "0",
                "AUTO_SAVE_SNAPSHOT_CLEAN_ENABLED": "false",
                "ENABLE_CLEAN_TASK": "false",
                "APP_INTERNAL_VALIDATION_SKIP": "false",
                "SKIP_APIGW_CHECK": "0",
                "BK_APIGW_REQUIRE_EXEMPT": "false",
            }
        )
        check = subprocess.run(
            [
                sys.executable,
                "-c",
                "import env; assert not any([env.CELERY_SEND_EVENTS, env.DISABLE_REGISTER_BKFLOW_TO_BKNOTICE, "
                "env.AUTO_SAVE_SNAPSHOT_CLEAN_ENABLED, env.ENABLE_CLEAN_TASK, env.APP_INTERNAL_VALIDATION_SKIP, "
                "env.SKIP_APIGW_CHECK, env.BK_APIGW_REQUIRE_EXEMPT])",
            ],
            env=base_env,
            capture_output=True,
            text=True,
        )
        assert check.returncode == 0, check.stderr

        prod_env = base_env.copy()
        # 补齐模拟生产环境的前置配置，确保断言覆盖跳过鉴权开关的校验。
        prod_env.update(
            {
                "BKPAAS_ENVIRONMENT": "prod",
                "BKFLOW_DEFAULT_CALLBACK_KEY": "unit-test-callback-key",
                "APP_INTERNAL_TOKEN": "unit-test-internal-token",
                "SKIP_APIGW_CHECK": "1",
            }
        )
        blocked = subprocess.run(
            [sys.executable, "-c", "import env"],
            env=prod_env,
            capture_output=True,
            text=True,
        )
        assert blocked.returncode != 0
        assert "SKIP_APIGW_CHECK" in blocked.stderr
