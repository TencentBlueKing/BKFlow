"""成员精确匹配、出站证书校验配置开关与默认凭证加密回归测试。"""

import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests
from blueapps.account.models import User
from django.conf import settings
from django.test import RequestFactory, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from bkflow.bk_plugin.models import BKPlugin
from bkflow.bk_plugin.views import BKPluginManagerViewSet, BKPluginViewSet
from bkflow.contrib.api import http as api_http
from bkflow.contrib.api.client import BaseComponentClient, BKComponentClient
from bkflow.interface.views import is_admin_or_current_space_superuser
from bkflow.pipeline_plugins.query.select import variable_select_source_data_proxy
from bkflow.space.configs import SpaceConfigValueType, SuperusersConfig
from bkflow.space.models import Space, SpaceConfig
from bkflow.utils.api_client import HttpRequestMixin
from bkflow.utils.crypt import BaseCrypt, CredentialCrypt
from bkflow.utils.models import SecretField
from bkflow.utils.ssl import resolve_outbound_ssl_verify


@pytest.mark.django_db
class TestExactMemberMatching:
    """验证空间超管与插件负责人均采用精确列表成员匹配。"""

    def test_space_superuser_exact_matching(self):
        space = Space.objects.create(name="exact-match-space", app_code="test")
        SpaceConfig.objects.create(
            space_id=space.id,
            name=SuperusersConfig.name,
            value_type=SpaceConfigValueType.JSON.value,
            json_value=["alice_admin"],
        )

        assert SpaceConfig.objects.get_space_ids_of_superuser("alice") == []
        assert SpaceConfig.objects.get_space_ids_of_superuser("alice_admin") == [space.id]

        factory = RequestFactory()
        for username, expected in (("alice", False), ("alice_admin", True)):
            request = factory.get("/is_current_space_admin/", data={"space_id": str(space.id)})
            request.user = SimpleNamespace(username=username, is_superuser=False, tenant_id="default")
            response = is_admin_or_current_space_superuser(request)
            assert response.status_code == 200
            import json

            payload = json.loads(response.content.decode("utf-8"))
            assert payload["data"]["is_space_superuser"] is expected

    def test_bk_plugin_manager_exact_matching(self):
        alice = User.objects.create_user(username="alice", password="password")
        alice_admin = User.objects.create_user(username="alice_admin", password="password")
        BKPlugin.objects.create(code="plugin_exact", name="plugin_exact", tag=1, managers=["alice_admin"])

        factory = APIRequestFactory()

        # FilterSet (?manager=...)
        list_view = BKPluginViewSet.as_view({"get": "list"})
        req_prefix = factory.get("/api/bk_plugin/", data={"manager": "alice"})
        force_authenticate(req_prefix, user=alice)
        resp_prefix = list_view(req_prefix)
        assert resp_prefix.data["data"]["data"]["count"] == 0

        req_exact = factory.get("/api/bk_plugin/", data={"manager": "alice_admin"})
        force_authenticate(req_exact, user=alice_admin)
        resp_exact = list_view(req_exact)
        assert resp_exact.data["data"]["data"]["count"] == 1

        # is_manager action
        is_mgr_view = BKPluginViewSet.as_view({"get": "is_manager"})
        req_is_mgr_prefix = factory.get("/api/bk_plugin/is_manager/")
        force_authenticate(req_is_mgr_prefix, user=alice)
        assert is_mgr_view(req_is_mgr_prefix).data["data"]["data"]["is_manager"] is False

        req_is_mgr_exact = factory.get("/api/bk_plugin/is_manager/")
        force_authenticate(req_is_mgr_exact, user=alice_admin)
        assert is_mgr_view(req_is_mgr_exact).data["data"]["data"]["is_manager"] is True

        # BKPluginManagerViewSet.list
        mgr_list_view = BKPluginManagerViewSet.as_view({"get": "list"})
        req_mgr_prefix = factory.get("/api/bk_plugin/manager/")
        force_authenticate(req_mgr_prefix, user=alice)
        assert mgr_list_view(req_mgr_prefix).data["data"]["count"] == 0

        req_mgr_exact = factory.get("/api/bk_plugin/manager/")
        force_authenticate(req_mgr_exact, user=alice_admin)
        assert mgr_list_view(req_mgr_exact).data["data"]["count"] == 1


class TestOutboundSslVerifySwitch:
    """验证出站 HTTP 请求默认 verify=True，并可通过配置开关关闭。"""

    def test_resolve_outbound_ssl_verify_modes(self):
        with override_settings(SKIP_OUTBOUND_SSL_VERIFY=False):
            assert resolve_outbound_ssl_verify() is True
            assert resolve_outbound_ssl_verify(False) is False
            assert resolve_outbound_ssl_verify("/etc/ssl/custom-ca.pem") == "/etc/ssl/custom-ca.pem"

        with override_settings(SKIP_OUTBOUND_SSL_VERIFY=True):
            assert resolve_outbound_ssl_verify() is False
            assert resolve_outbound_ssl_verify(True) is True

    @patch("bkflow.utils.api_client.requests.get")
    def test_http_request_mixin_respects_ssl_switch(self, mock_get):
        mock_resp = requests.Response()
        mock_resp.status_code = 200
        mock_resp._content = b'{"result": true}'
        mock_get.return_value = mock_resp

        with override_settings(SKIP_OUTBOUND_SSL_VERIFY=False):
            HttpRequestMixin.http_request(url="https://example.com/api", method="GET")
            assert mock_get.call_args.kwargs["verify"] is True

        with override_settings(SKIP_OUTBOUND_SSL_VERIFY=True):
            HttpRequestMixin.http_request(url="https://example.com/api", method="GET")
            assert mock_get.call_args.kwargs["verify"] is False

    @patch("bkflow.contrib.api.http.curlify.to_curl", return_value="curl ...")
    @patch("bkflow.contrib.api.http.requests.post")
    def test_contrib_api_client_and_http_respect_ssl_switch(self, mock_post, mock_to_curl):
        mock_resp = MagicMock(ok=True)
        mock_resp.json.return_value = {"result": True}
        mock_resp.request = MagicMock()
        mock_post.return_value = mock_resp

        with override_settings(SKIP_OUTBOUND_SSL_VERIFY=False):
            api_http.post("https://example.com/api", {"k": "v"})
            assert mock_post.call_args.kwargs["verify"] is True
            assert mock_to_curl.call_args.kwargs["verify"] is True

            BKComponentClient(username="admin")._request("POST", "https://example.com/api", {"k": "v"})
            assert mock_post.call_args.kwargs["verify"] is True

            BaseComponentClient(username="admin")._request("POST", "https://example.com/api", {"k": "v"})
            assert mock_post.call_args.kwargs["verify"] is True

        with override_settings(SKIP_OUTBOUND_SSL_VERIFY=True):
            api_http.post("https://example.com/api", {"k": "v"})
            assert mock_post.call_args.kwargs["verify"] is False
            assert mock_to_curl.call_args.kwargs["verify"] is False

    @patch("bkflow.pipeline_plugins.query.select.DomainValidator.validate", return_value=(True, ["example.com"]))
    @patch("bkflow.pipeline_plugins.query.select.requests.get")
    def test_select_proxy_respects_ssl_switch(self, mock_get, _mock_validate):
        mock_resp = MagicMock()
        mock_resp.json.return_value = [{"text": "a", "value": "1"}]
        mock_get.return_value = mock_resp

        request = RequestFactory().get("/select/", data={"url": "https://example.com/data"})
        with override_settings(SKIP_OUTBOUND_SSL_VERIFY=False):
            variable_select_source_data_proxy(request)
            assert mock_get.call_args.kwargs["verify"] is True

        with override_settings(SKIP_OUTBOUND_SSL_VERIFY=True):
            variable_select_source_data_proxy(request)
            assert mock_get.call_args.kwargs["verify"] is False

    def test_env_defaults_for_ssl_and_credential_cipher(self):
        base_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("BKAPP_SKIP_OUTBOUND_SSL_VERIFY", "BKAPP_WEBHOOK_VERIFY_SSL", "BKFLOW_CREDENTIAL_CIPHER")
        }
        code = (
            "import env; " "print(env.SKIP_OUTBOUND_SSL_VERIFY, env.WEBHOOK_VERIFY_SSL, env.BKFLOW_CREDENTIAL_CIPHER)"
        )
        default_out = subprocess.check_output(
            [sys.executable, "-c", code], env=base_env, cwd=settings.BASE_DIR, text=True
        ).strip()
        assert default_out == "False True SM4"

        custom_env = {
            **base_env,
            "BKAPP_SKIP_OUTBOUND_SSL_VERIFY": "1",
            "BKFLOW_CREDENTIAL_CIPHER": "AES",
        }
        custom_out = subprocess.check_output(
            [sys.executable, "-c", code], env=custom_env, cwd=settings.BASE_DIR, text=True
        ).strip()
        assert custom_out == "True False AES"


class TestSecretFieldDefaultCipher:
    """验证基础加密字段默认采用 SM4-GCM 并兼容旧 AES 读写。"""

    def test_secret_field_default_sm4_and_aes_fallback(self):
        field = SecretField()
        legacy_aes = BaseCrypt(instance_key=settings.PRIVATE_SECRET).encrypt("my-secret")

        with override_settings(BKFLOW_CREDENTIAL_CIPHER="SM4"):
            encrypted = field.get_prep_value("my-secret")
            assert encrypted.startswith(CredentialCrypt.SM4_PREFIX)
            assert field.from_db_value(encrypted, None, None) == "my-secret"
            assert field.from_db_value(legacy_aes, None, None) == "my-secret"

        with override_settings(BKFLOW_CREDENTIAL_CIPHER="AES"):
            assert field.get_prep_value("my-secret") == legacy_aes
            assert field.from_db_value(encrypted, None, None) == "my-secret"
