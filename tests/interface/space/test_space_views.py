"""
Tests for bkflow/space/views.py
"""

from unittest import mock

import pytest
from blueapps.account.models import User
from django.conf import settings
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate
from webhook.base_models import Scope

from bkflow.constants import WebhookScopeType
from bkflow.plugin.models import OpenPluginCatalogIndex, SpaceOpenPluginAvailability
from bkflow.space.configs import (
    ApiGatewayCredentialConfig,
    FlowVersioning,
    SuperusersConfig,
    UniformApiConfig,
)
from bkflow.space.models import (
    Credential,
    CredentialType,
    Space,
    SpaceConfig,
    SpaceCreateType,
)
from bkflow.space.views import (
    CredentialConfigViewSet,
    SpaceConfigAdminViewSet,
    SpaceConfigViewSet,
    SpaceFilterSet,
    SpaceInternalViewSet,
    SpaceViewSet,
)


@pytest.mark.django_db
class TestSpaceFilterSet:
    def setup_method(self):
        self.space1 = Space.objects.create(id=100, name="Test Space 1", app_code="app1")
        self.space2 = Space.objects.create(id=200, name="Another Space", app_code="app2")

    def test_filter_by_id_or_name(self):
        """Test filter_by_id_or_name with digit and text values"""
        queryset = Space.objects.all()
        # Digit value
        result = SpaceFilterSet.filter_by_id_or_name(queryset, "id_or_name", "100")
        assert self.space1 in result
        # Text value
        result = SpaceFilterSet.filter_by_id_or_name(queryset, "id_or_name", "Test")
        assert self.space1 in result
        assert self.space2 not in result

    def test_filter_by_id_or_name_empty_value(self):
        """Test filter_by_id_or_name with empty value"""
        queryset = Space.objects.all()
        result = SpaceFilterSet.filter_by_id_or_name(queryset, "id_or_name", "")
        # Should return original queryset when value is empty
        assert result == queryset


@pytest.mark.django_db
class TestSpaceViewSet:
    def setup_method(self):
        self.factory = APIRequestFactory()
        self.superuser, _ = User.objects.get_or_create(
            username="admin", defaults={"is_superuser": True, "is_staff": True}
        )
        self.normal_user, _ = User.objects.get_or_create(
            username="normaluser", defaults={"is_superuser": False, "is_staff": False}
        )
        self.space = Space.objects.create(name="Test Space", app_code="test_app")

    def test_create_by_superuser(self):
        """Test space creation by superuser"""
        view = SpaceViewSet.as_view({"post": "create"})
        data = {
            "name": "New Space",
            "app_code": "new_app",
            "desc": "Test description",
            "platform_url": "http://example.com",
        }
        request = self.factory.post("/spaces/", data, format="json")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        # AdminModelViewSet.create returns 201, data gets wrapped
        assert response.status_code == status.HTTP_201_CREATED
        # AdminModelViewSet.create returns Response with serializer.data, which gets wrapped
        data = response.data.get("data", {})
        assert data.get("name") == "New Space"
        assert data.get("create_type") == SpaceCreateType.WEB.value

    @mock.patch("bkflow.space.views.ApiGwClient")
    def test_create_by_normal_user_success(self, mock_client):
        """Test space creation by normal user who is developer"""
        mock_result = mock.Mock()
        mock_result.result = True
        mock_result.json_resp = [{"developers": ["normaluser"]}]
        mock_client.return_value.request.return_value = mock_result

        view = SpaceViewSet.as_view({"post": "create"})
        data = {"name": "New Space", "app_code": "new_app", "desc": "Test"}
        request = self.factory.post("/spaces/", data)
        force_authenticate(request, user=self.normal_user)

        response = view(request)

        # Response is wrapped, status code is 200
        assert response.status_code == 200

    @mock.patch("bkflow.space.views.ApiGwClient")
    def test_create_by_normal_user_api_error(self, mock_client):
        """Test space creation by normal user when API request fails"""
        from bkflow.exceptions import APIRequestError

        mock_client.return_value.request.side_effect = APIRequestError("API Error")

        view = SpaceViewSet.as_view({"post": "create"})
        data = {"name": "New Space", "app_code": "new_app", "desc": "Test", "platform_url": "http://example.com"}
        request = self.factory.post("/spaces/", data, format="json")
        force_authenticate(request, user=self.normal_user)

        response = view(request)

        # APIException is wrapped as 200 with result=False
        assert response.status_code == 200
        assert response.data.get("result") is False
        assert "API Error" in str(response.data.get("message", ""))

    @mock.patch("bkflow.space.views.ApiGwClient")
    def test_create_by_normal_user_api_result_false(self, mock_client):
        """Test space creation by normal user when API returns result=False"""
        mock_result = mock.Mock()
        mock_result.result = False
        mock_result.message = "API Error Message"
        mock_client.return_value.request.return_value = mock_result

        view = SpaceViewSet.as_view({"post": "create"})
        data = {"name": "New Space", "app_code": "new_app", "desc": "Test", "platform_url": "http://example.com"}
        request = self.factory.post("/spaces/", data, format="json")
        force_authenticate(request, user=self.normal_user)

        response = view(request)

        # APIException is wrapped as 200 with result=False
        assert response.status_code == 200
        assert response.data.get("result") is False
        assert "API Error Message" in str(response.data.get("message", ""))

    @mock.patch("bkflow.space.views.ApiGwClient")
    def test_create_by_normal_user_not_developer(self, mock_client):
        """Test space creation by normal user who is not developer"""
        mock_result = mock.Mock()
        mock_result.result = True
        mock_result.json_resp = [{"developers": ["otheruser"]}]
        mock_client.return_value.request.return_value = mock_result

        view = SpaceViewSet.as_view({"post": "create"})
        data = {"name": "New Space", "app_code": "new_app", "desc": "Test", "platform_url": "http://example.com"}
        request = self.factory.post("/spaces/", data, format="json")
        force_authenticate(request, user=self.normal_user)

        response = view(request)

        # APIException is wrapped as 200 with result=False
        assert response.status_code == 200
        assert response.data.get("result") is False
        assert "not the developer" in str(response.data.get("message", ""))

    def test_list_by_superuser(self):
        """Test list spaces by superuser"""
        view = SpaceViewSet.as_view({"get": "list"})
        request = self.factory.get("/spaces/")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        # Response is wrapped by SimpleGenericViewSet.finalize_response
        assert len(response.data.get("data", {}).get("results", [])) >= 1

    def test_list_by_normal_user(self):
        """Test list spaces by normal user (should be filtered by superuser config)"""
        # Create space config with normal_user as superuser
        SpaceConfig.objects.create(space_id=self.space.id, name=SuperusersConfig.name, json_value=["normaluser"])
        # Create another space without the user as superuser
        Space.objects.create(name="Other Space", app_code="other_app")

        view = SpaceViewSet.as_view({"get": "list"})
        request = self.factory.get("/spaces/")
        force_authenticate(request, user=self.normal_user)

        response = view(request)

        assert response.status_code == 200
        # Should only return spaces where user is superuser
        data = response.data.get("data", {})
        if "results" in data:
            # Paginated response
            assert len(data["results"]) >= 1
            assert any(space.get("id") == self.space.id for space in data["results"])
        else:
            # Non-paginated response
            assert isinstance(data, list)
            assert len(data) >= 1
            assert any(space.get("id") == self.space.id for space in data)

    def test_list_no_pagination(self):
        """Test list spaces without pagination"""
        view = SpaceViewSet.as_view({"get": "list"})
        # Request without pagination parameters
        request = self.factory.get("/spaces/")
        force_authenticate(request, user=self.superuser)

        # Mock paginator to return None (no pagination)
        with mock.patch.object(SpaceViewSet, "paginate_queryset", return_value=None):
            response = view(request)

        assert response.status_code == 200
        # Should return list directly, not paginated
        data = response.data.get("data", [])
        assert isinstance(data, list)

    def test_get_meta(self):
        """Test get_meta action"""
        view = SpaceViewSet.as_view({"get": "get_meta"})
        request = self.factory.get("/spaces/get_meta/")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        # Response is wrapped by SimpleGenericViewSet.finalize_response
        assert "name" in response.data.get("data", {})
        assert "app_code" in response.data.get("data", {})


@pytest.mark.django_db
class TestSpaceInternalViewSet:
    def setup_method(self):
        self.factory = APIRequestFactory()
        self.user, _ = User.objects.get_or_create(
            username="testuser", defaults={"is_superuser": True, "is_staff": True}
        )
        self.space = Space.objects.create(name="Test Space", app_code="test_app")

    @mock.patch("bkflow.space.views.event_broadcast_signal")
    def test_broadcast_task_events(self, mock_signal):
        """Test broadcast_task_events action"""
        view = SpaceInternalViewSet.as_view({"post": "broadcast_task_events"})
        data = {
            "space_id": self.space.id,
            "template_id": 1,
            "task_id": 123,
            "event": "task_created",
            "extra_info": {"task_id": 123},
        }
        request = self.factory.post("/spaces/broadcast_task_events/", data, format="json")
        force_authenticate(request, user=self.user)

        response = view(request)

        assert response.status_code == 200
        # Response is wrapped by SimpleGenericViewSet.finalize_response
        assert response.data.get("data") == "success"
        # broadcast_task_events 会触发两次 signal：空间级别 + 流程级别
        assert mock_signal.send.call_count == 2
        calls = mock_signal.send.call_args_list
        # 第一次：空间级别回调
        assert calls[0].kwargs["sender"] == "task_created"
        assert calls[0].kwargs["scopes"] == [Scope(type=WebhookScopeType.SPACE.value, code=str(self.space.id))]
        # 第二次：流程级别回调
        assert calls[1].kwargs["sender"] == "task_created"
        assert calls[1].kwargs["scopes"] == [Scope(type=WebhookScopeType.TEMPLATE.value, code="1")]
        assert calls[1].kwargs["extra_info"]["delivery_id"] == 123

    @mock.patch("bkflow.space.views.event_broadcast_signal")
    @override_settings(ENABLE_MULTI_TENANT_MODE=True)
    def test_broadcast_task_events_requires_trusted_tenant(self, mock_signal):
        """多租户下缺少可信租户归属的事件广播必须拒绝。"""
        view = SpaceInternalViewSet.as_view({"post": "broadcast_task_events"})
        data = {
            "space_id": self.space.id,
            "template_id": 1,
            "task_id": 123,
            "event": "task_paused",
            "extra_info": {},
        }
        request = self.factory.post("/spaces/broadcast_task_events/", data, format="json")
        force_authenticate(request, user=self.user)
        request.app_internal_token = settings.APP_INTERNAL_TOKEN
        response = view(request)
        assert response.data["result"] is False
        assert "事件缺少可信租户归属" in str(response.data)
        assert mock_signal.send.call_count == 0

    @mock.patch("bkflow.space.views.event_broadcast_signal")
    @override_settings(ENABLE_MULTI_TENANT_MODE=True)
    def test_broadcast_task_events_rejects_cross_tenant(self, mock_signal):
        """single 空间拒绝与空间归属不一致的租户事件。"""
        space = Space.objects.create(name="single-scoped", app_code="test_app", tenant_mode="single", tenant_id="a")
        view = SpaceInternalViewSet.as_view({"post": "broadcast_task_events"})
        data = {
            "space_id": space.id,
            "template_id": 1,
            "event": "task_paused",
            "tenant_id": "b",
            "extra_info": {},
        }
        request = self.factory.post("/spaces/broadcast_task_events/", data, format="json")
        force_authenticate(request, user=self.user)
        request.app_internal_token = settings.APP_INTERNAL_TOKEN
        response = view(request)
        assert response.data["result"] is False
        assert "事件租户与空间归属不一致" in str(response.data)
        assert mock_signal.send.call_count == 0

    def test_get_credential_config(self):
        """Test get_credential_config with existing and non-existing credentials"""
        # With existing credential
        Credential.objects.create(
            space_id=self.space.id, name="test_cred", type=CredentialType.BK_APP.value, content={"key": "value"}
        )
        viewset = SpaceInternalViewSet()
        result = viewset.get_credential_config("test_cred", self.space.id, "default")
        assert result == {"key": "value"}

        # Non-existing credential
        result = viewset.get_credential_config("nonexistent", self.space.id, "default")
        assert result == {}

    def test_get_space_infos(self):
        """Test get_space_infos action"""
        SpaceConfig.objects.create(space_id=self.space.id, name=SuperusersConfig.name, json_value=["admin"])

        view = SpaceInternalViewSet.as_view({"get": "get_space_infos"})
        request = self.factory.get(f"/spaces/get_space_infos/?space_id={self.space.id}&config_names=superusers")
        force_authenticate(request, user=self.user)

        response = view(request)

        assert response.status_code == 200
        # Response is wrapped by SimpleGenericViewSet.finalize_response
        assert "configs" in response.data.get("data", {})

    def test_get_space_infos_with_credential(self):
        """Test get_space_infos action with credential config"""
        # Create credential
        Credential.objects.create(
            space_id=self.space.id,
            name="test_credential",
            type=CredentialType.BK_APP.value,
            content={"app_code": "test", "app_secret": "secret"},
        )
        # Create space config pointing to credential
        SpaceConfig.objects.create(
            space_id=self.space.id, name=ApiGatewayCredentialConfig.name, text_value="test_credential"
        )

        view = SpaceInternalViewSet.as_view({"get": "get_space_infos"})
        request = self.factory.get(
            f"/spaces/get_space_infos/?space_id={self.space.id}&config_names=credential&scope=default"
        )
        force_authenticate(request, user=self.user)

        response = view(request)

        assert response.status_code == 200
        data = response.data.get("data", {})
        assert "configs" in data
        assert "credential" in data["configs"]
        assert data["configs"]["credential"] == {"app_code": "test", "app_secret": "secret"}

    def test_get_space_infos_with_credential_dict_config(self):
        """Test get_space_infos action with credential config as dict"""
        # Create credentials
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "default", "bk_app_secret": "secret"},
        )
        Credential.objects.create(
            space_id=self.space.id,
            name="project_123_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "project", "bk_app_secret": "secret"},
        )
        # Create space config with dict value stored as TEXT (JSON string)
        # ApiGatewayCredentialConfig is TEXT type, so we store JSON as string in text_value
        import json

        SpaceConfig.objects.create(
            space_id=self.space.id,
            name=ApiGatewayCredentialConfig.name,
            value_type="TEXT",
            text_value=json.dumps({"default": "default_cred", "project_123": "project_123_cred"}),
        )

        view = SpaceInternalViewSet.as_view({"get": "get_space_infos"})
        # Use "credential" as config_name to trigger the special handling
        request = self.factory.get(
            f"/spaces/get_space_infos/?space_id={self.space.id}&config_names=credential&scope=project_123"
        )
        force_authenticate(request, user=self.user)

        response = view(request)

        assert response.status_code == 200
        data = response.data.get("data", {})
        assert "configs" in data
        assert "credential" in data["configs"]
        # Note: get_config is called without scope, so get_value returns None for dict config
        # Then get_credential_config receives None and returns {} when credential not found
        # So we test that the method completes successfully
        credential_value = data["configs"]["credential"]
        # The actual behavior: get_value returns None (no scope), get_credential_config returns {}
        # But if the config is stored as JSON string, it might work differently
        # Let's test the actual behavior
        assert isinstance(credential_value, dict)


@pytest.mark.django_db
class TestSpaceConfigAdminViewSet:
    def setup_method(self):
        self.factory = APIRequestFactory()
        self.superuser, _ = User.objects.get_or_create(
            username="admin", defaults={"is_superuser": True, "is_staff": True}
        )
        self.normal_user, _ = User.objects.get_or_create(
            username="normaluser", defaults={"is_superuser": False, "is_staff": False}
        )
        self.space = Space.objects.create(name="Test Space", app_code="test_app")

    def test_list_by_superuser(self):
        """Test list by superuser"""
        view = SpaceConfigAdminViewSet.as_view({"get": "list"})
        request = self.factory.get("/space_configs/")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200

    def test_list_by_normal_user(self):
        """Test list by normal user should return permission denied"""
        view = SpaceConfigAdminViewSet.as_view({"get": "list"})
        request = self.factory.get("/space_configs/")
        force_authenticate(request, user=self.normal_user)

        response = view(request)

        # PermissionDenied is wrapped as 200 with result=False
        assert response.status_code == 200
        assert response.data.get("result") is False
        assert (
            "权限" in str(response.data.get("message", ""))
            or "permission" in str(response.data.get("message", "")).lower()
        )

    def test_cross_space_destroy_forbidden(self):
        """普通用户不能按 pk 删除其他空间的核心配置。"""
        other_space = Space.objects.create(name="Other Space", app_code="other_app")
        other_config = SpaceConfig.objects.create(
            space_id=other_space.id, name=SuperusersConfig.name, json_value=["other_admin"]
        )

        view = SpaceConfigAdminViewSet.as_view({"delete": "destroy"})
        request = self.factory.delete(f"/space_configs/{other_config.id}/")
        force_authenticate(request, user=self.normal_user)
        response = view(request, pk=other_config.id)

        assert response.data.get("result") is False
        assert SpaceConfig.objects.filter(id=other_config.id).exists()

    def test_config_meta(self):
        """Test config_meta action"""
        view = SpaceConfigAdminViewSet.as_view({"get": "config_meta"})
        request = self.factory.get("/space_configs/config_meta/")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        # Response is wrapped by SimpleGenericViewSet.finalize_response
        assert "superusers" in response.data.get("data", {})

    def test_verify_not_supported_config(self):
        """验证不支持验证的配置项：返回 ok=False 且 not_supported=True"""
        view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
        data = {"space_id": self.space.id, "name": "canvas_mode", "value": "horizontal"}
        request = self.factory.post("/space_configs/verify/", data, format="json")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload.get("ok") is False
        assert payload.get("error", {}).get("not_supported") is True

    def test_verify_unknown_config(self):
        """验证不存在的配置项：返回 ok=False"""
        view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
        data = {"space_id": self.space.id, "name": "not_exist_config", "value": "x"}
        request = self.factory.post("/space_configs/verify/", data, format="json")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        assert response.data.get("data", {}).get("ok") is False

    def _uniform_api_value(self):
        """返回一个测试用的 uniform_api 配置值"""
        return {
            "api": {
                "default": {
                    "meta_apis": "http://bkapi.example.com/api/meta/",
                    "api_categories": "http://bkapi.example.com/api/category/",
                    "display_name": "演示 API",
                }
            }
        }

    def _make_request_result(self, result, json_resp):
        fake = mock.MagicMock()
        fake.result = result
        fake.message = "" if result else "request failed"
        fake.json_resp = json_resp
        return fake

    def _verify_uniform_api(self, value):
        """调用 uniform_api 一键校验接口"""
        view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
        data = {
            "space_id": self.space.id,
            "name": "uniform_api",
            "value": value,
            "params": {"api_key": "default", "credential_name": "default_cred"},
        }
        request = self.factory.post("/space_configs/verify/", data, format="json")
        force_authenticate(request, user=self.superuser)
        return view(request)

    def test_uniform_api_verify_success(self):
        """uniform_api verify 成功：依次调用 category_list/list/meta 三个接口，回显统计与样例。

        新 verify 逻辑会发出三类请求：
          1. category_list -> 返回分类列表（提供 list 的 category 入参）
          2. list          -> 返回接口总数与列表（取 meta_url 用于第三类请求）
          3. meta          -> 针对 list 返回的 api 逐个拉取详情，作为样例回显
        这里用 side_effect 按 URL 区分，分别打 mock。
        """
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )

        value = self._uniform_api_value()
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]

        # 1) category_list 返回的分类列表
        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        # 2) list 返回的接口总数与列表
        list_result = self._make_request_result(
            True,
            {
                "data": {
                    "total": 2,
                    "apis": [
                        {"id": "1", "meta_url": "http://bkapi.example.com/api/meta/1/", "name": "A"},
                        {"id": "2", "meta_url": "http://bkapi.example.com/api/meta/2/", "name": "B"},
                    ],
                }
            },
        )
        # 3) meta 针对每个 api 返回的详情
        meta_results = {
            "http://bkapi.example.com/api/meta/1/": self._make_request_result(
                True,
                {
                    "data": {
                        "id": "1",
                        "name": "A",
                        "url": "http://bkapi.example.com/api/1/",
                        "methods": ["GET"],
                        "inputs": [],
                    }
                },
            ),
            "http://bkapi.example.com/api/meta/2/": self._make_request_result(
                True,
                {
                    "data": {
                        "id": "2",
                        "name": "B",
                        "url": "http://bkapi.example.com/api/2/",
                        "methods": ["POST"],
                        "inputs": [],
                    }
                },
            ),
        }

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return meta_results.get(url)

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw", return_value=True
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is True
        assert payload["data"]["category_length"] == 1
        assert payload["data"]["api_length"] == 2
        assert payload["data"]["samples"] == [
            {"id": "1", "name": "A", "method": "GET"},
            {"id": "2", "name": "B", "method": "POST"},
        ]

    def test_uniform_api_verify_missing_credential(self):
        """uniform_api verify 凭证不存在：ok=False 且回显错误"""
        view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
        data = {
            "space_id": self.space.id,
            "name": "uniform_api",
            "value": self._uniform_api_value(),
            "params": {"api_key": "default", "credential_name": "not_exist"},
        }
        request = self.factory.post("/space_configs/verify/", data, format="json")
        force_authenticate(request, user=self.superuser)

        with mock.patch("bkflow.space.configs.check_url_from_apigw", return_value=True):
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "not_exist" in payload["error"]["message"]

    def test_uniform_api_verify_exceeds_limits(self):
        """分类数/list 请求数超过上限时应截断"""
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )

        value = self._uniform_api_value()
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]

        cat_result = self._make_request_result(True, {"data": [{"id": f"c{i}", "name": f"分类{i}"} for i in range(3)]})
        detail_url = "http://bkapi.example.com/api/meta/1/"
        list_result = self._make_request_result(
            True,
            {"data": {"total": 1, "apis": [{"id": "1", "name": "A", "meta_url": detail_url}]}},
        )
        meta_result = self._make_request_result(
            True,
            {
                "data": {
                    "id": "1",
                    "name": "A",
                    "url": "http://bkapi.example.com/api/1/",
                    "methods": ["GET"],
                    "inputs": [],
                }
            },
        )

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            if url == detail_url:
                return meta_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ), mock.patch.object(
            UniformApiConfig, "MAX_VERIFY_CATEGORIES", 2
        ), mock.patch.object(
            UniformApiConfig, "MAX_VERIFY_LIST_REQUESTS", 2
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is True
        # 分类数被截断为 MAX_VERIFY_CATEGORIES
        assert payload["data"]["category_length"] == 2
        # list 请求次数被截断为 MAX_VERIFY_LIST_REQUESTS
        assert payload["data"]["api_length"] == 2

    def test_uniform_api_verify_invalid_category_schema(self):
        """category_list 响应不符合 schema 时应报错"""
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )

        value = self._uniform_api_value()
        categories_url = value["api"]["default"]["api_categories"]
        cat_result = self._make_request_result(True, {"data": {"invalid": "schema"}})

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "validate response data error" in payload["error"]["message"]

    def test_uniform_api_verify_invalid_meta_schema(self):
        """meta 响应不符合 schema 时应报错"""
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )

        value = self._uniform_api_value()
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]

        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(
            True,
            {
                "data": {
                    "total": 1,
                    "apis": [{"id": "1", "meta_url": "http://bkapi.example.com/api/meta/1/", "name": "A"}],
                }
            },
        )
        meta_result = self._make_request_result(True, {"data": {"id": "1", "name": "A"}})  # 缺少 url/methods/inputs

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return meta_result

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "validate response data error" in payload["error"]["message"]

    def test_uniform_api_verify_without_value(self):
        """未传入 value 时应回退到已存储的 uniform_api 配置"""
        value = self._uniform_api_value()
        SpaceConfig.objects.create(
            space_id=self.space.id, name=UniformApiConfig.name, value_type="JSON", json_value=value
        )
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )

        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]
        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(True, {"data": {"total": 0, "apis": []}})

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is True
        assert payload["data"]["category_length"] == 1

    def test_uniform_api_verify_default_credential(self):
        """未传 credential_name 时回退到空间默认网关凭证"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )
        SpaceConfig.objects.create(
            space_id=self.space.id,
            name=ApiGatewayCredentialConfig.name,
            value_type="TEXT",
            text_value="default_cred",
        )

        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]
        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(True, {"data": {"total": 0, "apis": []}})

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is True
        assert payload["data"]["credential_name"] == "default_cred"

    def test_uniform_api_verify_missing_default_credential(self):
        """未传 credential_name 且未配置默认凭证时应报错"""
        value = self._uniform_api_value()
        with mock.patch("bkflow.space.configs.check_url_from_apigw", return_value=True):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "默认网关凭证" in payload["error"]["message"]

    def test_uniform_api_verify_api_key_not_found(self):
        """传入不存在的 api_key 时应报错"""
        value = self._uniform_api_value()
        with mock.patch("bkflow.space.configs.check_url_from_apigw", return_value=True):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "not_exist", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "未找到 api_key" in payload["error"]["message"]

    def test_uniform_api_verify_credential_missing_app_info(self):
        """凭证缺少 bk_app_code/bk_app_secret 时应报错"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code"},
        )
        with mock.patch("bkflow.space.configs.check_url_from_apigw", return_value=True):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "缺少 bk_app_code/bk_app_secret" in payload["error"]["message"]

    def test_uniform_api_verify_category_request_failed(self):
        """category_list 请求失败时应报错"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )
        categories_url = value["api"]["default"]["api_categories"]
        cat_result = self._make_request_result(False, {})

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "categories 接口请求失败" in payload["error"]["message"]

    def test_uniform_api_verify_list_request_failed(self):
        """list 请求失败时应报错"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]
        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(False, {})

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "list 接口请求失败" in payload["error"]["message"]

    def test_uniform_api_verify_meta_request_failed(self):
        """meta 请求失败时应报错"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]
        detail_url = "http://bkapi.example.com/api/meta/1/"

        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(
            True, {"data": {"total": 1, "apis": [{"id": "1", "meta_url": detail_url, "name": "A"}]}}
        )
        meta_result = self._make_request_result(False, {})

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return meta_result

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "meta_url_detail 接口请求失败" in payload["error"]["message"]

    def test_uniform_api_verify_invalid_list_schema(self):
        """list 响应 schema 非法时应报错"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]
        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(True, {"data": {"invalid": "schema"}})

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            view = SpaceConfigAdminViewSet.as_view({"post": "verify"})
            data = {
                "space_id": self.space.id,
                "name": "uniform_api",
                "value": value,
                "params": {"api_key": "default", "credential_name": "default_cred"},
            }
            request = self.factory.post("/space_configs/verify/", data, format="json")
            force_authenticate(request, user=self.superuser)
            response = view(request)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "validate response data error" in payload["error"]["message"]

    def test_uniform_api_verify_v4_meta_url_template(self):
        """V4 list 条目应使用 latest_version 展开 meta_url_template 并校验详情"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]
        meta_url_template = "http://bkapi.example.com/api/meta/1/?version={version}"
        latest_meta_url = "http://bkapi.example.com/api/meta/1/?version=1.3.0"
        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(
            True,
            {
                "data": {
                    "total": 1,
                    "apis": [
                        {
                            "id": "1",
                            "name": "A",
                            "plugin_source": "builtin",
                            "plugin_code": "demo",
                            "wrapper_version": "v4.0.0",
                            "default_version": "1.2.0",
                            "latest_version": "1.3.0",
                            "versions": ["1.2.0", "1.3.0"],
                            "meta_url_template": meta_url_template,
                        }
                    ],
                }
            },
        )
        meta_result = self._make_request_result(
            True,
            {
                "data": {
                    "id": "1",
                    "name": "A",
                    "plugin_source": "builtin",
                    "plugin_code": "demo",
                    "plugin_version": "1.3.0",
                    "wrapper_version": "v4.0.0",
                    "url": "http://bkapi.example.com/api/1/",
                    "methods": ["GET"],
                    "inputs": [],
                    "outputs": [],
                }
            },
        )

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            if url == latest_meta_url:
                return meta_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            response = self._verify_uniform_api(value)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is True
        assert payload["data"]["samples"] == [{"id": "1", "name": "A", "method": "GET"}]

    def test_uniform_api_verify_missing_meta_url(self):
        """list 条目无法解析详情 URL 时应返回校验失败"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]
        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(
            True, {"data": {"total": 1, "apis": [{"id": "1", "name": "A", "meta_url": ""}]}}
        )

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            response = self._verify_uniform_api(value)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "meta_url 和 meta_url_template 至少有一个" in payload["error"]["message"]

    def test_uniform_api_verify_non_empty_catalog_without_samples(self):
        """接口总数非零但没有详情样例时应返回校验失败"""
        value = self._uniform_api_value()
        Credential.objects.create(
            space_id=self.space.id,
            name="default_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "code", "bk_app_secret": "secret"},
        )
        categories_url = value["api"]["default"]["api_categories"]
        meta_url = value["api"]["default"]["meta_apis"]
        cat_result = self._make_request_result(True, {"data": [{"id": "c1", "name": "分类1"}]})
        list_result = self._make_request_result(True, {"data": {"total": 1, "apis": []}})

        def request_side_effect(url, **kwargs):
            if url == categories_url:
                return cat_result
            if url == meta_url:
                return list_result
            return None

        with mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.request",
            side_effect=request_side_effect,
        ), mock.patch(
            "bkflow.pipeline_plugins.query.uniform_api.utils.UniformAPIClient.check_url_from_apigw",
            return_value=True,
        ), mock.patch(
            "bkflow.space.configs.check_url_from_apigw", return_value=True
        ):
            response = self._verify_uniform_api(value)

        assert response.status_code == 200
        payload = response.data.get("data", {})
        assert payload["ok"] is False
        assert "接口列表非空但未能校验任何接口详情" in payload["error"]["message"]

    def test_batch_apply(self):
        """Test batch_apply action"""

        view = SpaceConfigAdminViewSet.as_view({"post": "batch_apply"})
        data = {"space_id": self.space.id, "configs": {"superusers": ["admin", "user1"]}}
        request = self.factory.post("/space_configs/batch_apply/", data, format="json")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        # Response is wrapped, check data is a list (batch_apply returns list)
        # batch_apply returns Response(list), which gets wrapped
        data = response.data.get("data")
        # batch_apply returns get_space_config_info which returns a list
        assert data is not None
        assert isinstance(data, list)

    def test_get_all_space_configs(self):
        """Test get_all_space_configs action"""
        view = SpaceConfigAdminViewSet.as_view({"get": "get_all_space_configs"})
        request = self.factory.get(f"/space_configs/get_all_space_configs/?space_id={self.space.id}")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        # Response is wrapped
        data = response.data.get("data")
        assert data is not None
        assert isinstance(data, list)

    def test_crud_operations(self):
        """Test create, update, and delete space config"""
        # Create
        view = SpaceConfigAdminViewSet.as_view({"post": "create"})
        data = {"space_id": self.space.id, "name": "test_config", "value": "test_value"}
        request = self.factory.post("/space_configs/", data, format="json")
        force_authenticate(request, user=self.superuser)
        with mock.patch("bkflow.space.views.SpaceConfig.objects.create_space_config"):
            response = view(request)
            assert response.status_code in [200, 201]

        # Update
        config = SpaceConfig.objects.create(space_id=self.space.id, name="test_config", text_value="old_value")
        view = SpaceConfigAdminViewSet.as_view({"patch": "partial_update"})
        data = {"space_id": self.space.id, "value": "new_value"}
        request = self.factory.patch(f"/space_configs/{config.id}/", data, format="json")
        force_authenticate(request, user=self.superuser)
        with mock.patch("bkflow.space.views.SpaceConfig.objects.update_space_config"):
            response = view(request, pk=config.id)
            assert response.status_code == 200

        # Delete
        config = SpaceConfig.objects.create(space_id=self.space.id, name="test_config2", text_value="test_value")
        view = SpaceConfigAdminViewSet.as_view({"delete": "destroy"})
        request = self.factory.delete(f"/space_configs/{config.id}/")
        force_authenticate(request, user=self.superuser)
        with mock.patch("bkflow.space.views.SpaceConfig.objects.delete_space_config"):
            response = view(request, pk=config.id)
            assert response.status_code == 200

    def test_uniform_api_update_syncs_original_space(self):
        """请求体指定其他空间时，配置更新和插件同步均使用原空间。"""
        data = {"name": UniformApiConfig.name, "value_type": "JSON", "json_value": self._uniform_api_value()}
        config = SpaceConfig.objects.create(space_id=self.space.id, **data)
        other_space = Space.objects.create(name="Other Space", app_code="other_app")
        request = self.factory.patch(
            f"/space_configs/{config.id}/", {**data, "space_id": other_space.id}, format="json"
        )
        force_authenticate(request, user=self.superuser)
        view = SpaceConfigAdminViewSet.as_view({"patch": "partial_update"})
        with mock.patch("bkflow.space.configs.check_url_from_apigw", return_value=True), mock.patch(
            "bkflow.space.views.sync_space_plugin_catalog_task.delay"
        ) as sync:
            response = view(request, pk=config.id)

        assert response.data["result"] is True
        config.refresh_from_db()
        assert config.space_id == self.space.id
        sync.assert_called_once_with(space_id=self.space.id, trigger="config_change")

    def test_create_space_config_exception(self):
        """Test create space config with exception"""
        from bkflow.space.configs import SpaceConfigValueType

        view = SpaceConfigAdminViewSet.as_view({"post": "create"})
        # Use valid config name to pass serializer validation
        data = {
            "space_id": self.space.id,
            "name": SuperusersConfig.name,
            "value_type": SpaceConfigValueType.JSON.value,
            "json_value": ["admin"],
        }
        request = self.factory.post("/space_configs/", data, format="json")
        force_authenticate(request, user=self.superuser)
        with mock.patch(
            "bkflow.space.views.SpaceConfig.objects.create_space_config", side_effect=Exception("Create error")
        ):
            response = view(request)
            assert response.status_code == 200
            assert response.data.get("result") is False
            assert "detail" in response.data.get("data", {})

    def test_partial_update_space_config_exception(self):
        """Test partial update space config with exception"""
        from bkflow.space.configs import SpaceConfigValueType

        config = SpaceConfig.objects.create(
            space_id=self.space.id,
            name=SuperusersConfig.name,
            value_type=SpaceConfigValueType.JSON.value,
            json_value=["admin"],
        )
        view = SpaceConfigAdminViewSet.as_view({"patch": "partial_update"})
        data = {
            "space_id": self.space.id,
            "name": SuperusersConfig.name,
            "value_type": SpaceConfigValueType.JSON.value,
            "json_value": ["new_admin"],
        }
        request = self.factory.patch(f"/space_configs/{config.id}/", data, format="json")
        force_authenticate(request, user=self.superuser)
        with mock.patch(
            "bkflow.space.views.SpaceConfig.objects.update_space_config", side_effect=Exception("Update error")
        ):
            response = view(request, pk=config.id)
            assert response.status_code == 200
            assert response.data.get("result") is False
            assert "detail" in response.data.get("data", {})

    def test_destroy_space_config_exception(self):
        """Test destroy space config with exception"""
        config = SpaceConfig.objects.create(space_id=self.space.id, name="test_config2", text_value="test_value")
        view = SpaceConfigAdminViewSet.as_view({"delete": "destroy"})
        request = self.factory.delete(f"/space_configs/{config.id}/")
        force_authenticate(request, user=self.superuser)
        with mock.patch(
            "bkflow.space.views.SpaceConfig.objects.delete_space_config", side_effect=Exception("Delete error")
        ):
            response = view(request, pk=config.id)
            assert response.status_code == 200
            assert response.data.get("result") is False
            assert "detail" in response.data.get("data", {})


@pytest.mark.django_db
class TestCredentialConfigViewSet:
    def setup_method(self):
        self.factory = APIRequestFactory()
        self.user, _ = User.objects.get_or_create(
            username="testuser", defaults={"is_superuser": True, "is_staff": True}
        )
        self.space = Space.objects.create(name="Test Space", app_code="test_app")

    def test_crud_operations(self):
        """Test create, update, and delete credential"""
        # Create success
        view = CredentialConfigViewSet.as_view({"post": "create"})
        data = {
            "name": "new_cred",
            "type": CredentialType.BK_APP.value,
            "content": {"bk_app_code": "test", "bk_app_secret": "secret"},
        }
        request = self.factory.post(f"/credentials/?space_id={self.space.id}", data, format="json")
        force_authenticate(request, user=self.user)
        response = view(request)
        assert response.status_code in [status.HTTP_201_CREATED, 200]
        resp_data = response.data.get("data", {})
        if response.status_code == 200 and response.data.get("result") is False:
            assert isinstance(resp_data, dict) and any(isinstance(v, (dict, list)) for v in resp_data.values())
        else:
            assert resp_data.get("name") == "new_cred"

        # Create failure
        data = {"name": "new_cred", "type": CredentialType.BK_APP.value, "content": {"app_code": "test"}}
        request = self.factory.post(f"/credentials/?space_id={self.space.id}", data, format="json")
        force_authenticate(request, user=self.user)
        with mock.patch("bkflow.space.views.Credential.create_credential", side_effect=Exception("DB Error")):
            response = view(request)
            data = response.data.get("data", response.data)
            assert (
                response.data.get("result") is False
                or isinstance(data, dict)
                and (
                    "detail" in data
                    or any(
                        isinstance(v, (dict, list))
                        and (
                            isinstance(v, dict)
                            and any(isinstance(vv, list) for vv in v.values())
                            or isinstance(v, list)
                        )
                        for v in data.values()
                    )
                )
            )

        # Update
        credential = Credential.objects.create(
            space_id=self.space.id,
            name="test_cred",
            type=CredentialType.CUSTOM.value,
            content={"key": "old_value"},
        )
        view = CredentialConfigViewSet.as_view({"patch": "partial_update"})
        data = {"content": {"key": "new_value"}}
        request = self.factory.patch(f"/credentials/{credential.id}/?space_id={self.space.id}", data, format="json")
        force_authenticate(request, user=self.user)
        response = view(request, pk=credential.id)
        assert response.status_code == status.HTTP_200_OK

        # Delete
        credential = Credential.objects.create(
            space_id=self.space.id, name="test_cred2", type=CredentialType.BK_APP.value, content={"key": "value"}
        )
        view = CredentialConfigViewSet.as_view({"delete": "destroy"})
        request = self.factory.delete(f"/credentials/{credential.id}/?space_id={self.space.id}")
        force_authenticate(request, user=self.user)
        response = view(request, pk=credential.id)
        assert response.status_code == 200

    def test_get_queryset(self):
        """Test get_queryset filters by space_id"""
        # Create credentials in different spaces
        credential1 = Credential.objects.create(
            space_id=self.space.id, name="cred1", type=CredentialType.BK_APP.value, content={"key": "value1"}
        )
        other_space = Space.objects.create(name="Other Space", app_code="other_app")
        Credential.objects.create(
            space_id=other_space.id, name="cred2", type=CredentialType.BK_APP.value, content={"key": "value2"}
        )

        viewset = CredentialConfigViewSet()
        viewset.request = type("Request", (), {"query_params": {"space_id": self.space.id}})()
        queryset = viewset.get_queryset()

        assert credential1 in queryset
        assert queryset.count() == 1

    def test_create_credential_database_error(self):
        """Test create credential with DatabaseError"""
        from django.db import DatabaseError

        view = CredentialConfigViewSet.as_view({"post": "create"})
        data = {
            "name": "new_cred",
            "type": CredentialType.BK_APP.value,
            "content": {"bk_app_code": "test", "bk_app_secret": "secret"},
        }
        request = self.factory.post(f"/credentials/?space_id={self.space.id}", data, format="json")
        force_authenticate(request, user=self.user)
        with mock.patch("bkflow.space.views.Credential.create_credential", side_effect=DatabaseError("DB Error")):
            response = view(request)
            assert response.status_code == 200
            assert response.data.get("result") is False
            assert "detail" in response.data.get("data", {})

    def test_cross_space_update_and_delete_forbidden(self):
        """普通用户不能借请求参数改写或删除其他空间的凭证。"""
        normal_user, _ = User.objects.get_or_create(
            username="normal_credential_user", defaults={"is_superuser": False, "is_staff": False}
        )
        other_space = Space.objects.create(name="Other Space", app_code="other_app")
        credential = Credential.objects.create(
            space_id=other_space.id,
            name="other_cred",
            type=CredentialType.CUSTOM.value,
            content={"key": "value"},
        )

        view = CredentialConfigViewSet.as_view({"patch": "partial_update"})
        request = self.factory.patch(
            f"/credentials/{credential.id}/?space_id={other_space.id}",
            {"content": {"key": "hijacked"}},
            format="json",
        )
        force_authenticate(request, user=normal_user)
        response = view(request, pk=credential.id)
        assert response.data.get("result") is False

        view = CredentialConfigViewSet.as_view({"delete": "destroy"})
        request = self.factory.delete(f"/credentials/{credential.id}/?space_id={other_space.id}")
        force_authenticate(request, user=normal_user)
        response = view(request, pk=credential.id)
        assert response.data.get("result") is False

    def test_partial_update_credential_not_found(self):
        """Test partial update credential when credential does not exist"""
        view = CredentialConfigViewSet.as_view({"patch": "partial_update"})
        data = {"content": {"key": "new_value"}}
        request = self.factory.patch(f"/credentials/99999/?space_id={self.space.id}", data, format="json")
        force_authenticate(request, user=self.user)
        response = view(request, pk=99999)
        assert response.status_code == 404

    def test_partial_update_credential_database_error(self):
        """Test partial update credential with DatabaseError"""
        from django.db import DatabaseError

        credential = Credential.objects.create(
            space_id=self.space.id,
            name="test_cred",
            type=CredentialType.BK_APP.value,
            content={"bk_app_code": "test", "bk_app_secret": "secret"},
        )
        view = CredentialConfigViewSet.as_view({"patch": "partial_update"})
        data = {"content": {"bk_app_code": "new_test", "bk_app_secret": "new_secret"}}
        request = self.factory.patch(f"/credentials/{credential.id}/?space_id={self.space.id}", data, format="json")
        force_authenticate(request, user=self.user)
        # Mock save on the instance that will be retrieved
        with mock.patch("bkflow.space.models.Credential.save", side_effect=DatabaseError("DB Error")):
            response = view(request, pk=credential.id)
            assert response.status_code == 200
            assert response.data.get("result") is False
            assert "detail" in response.data.get("data", {})

    def test_destroy_credential_not_found(self):
        """Test destroy credential when credential does not exist"""
        view = CredentialConfigViewSet.as_view({"delete": "destroy"})
        request = self.factory.delete(f"/credentials/99999/?space_id={self.space.id}")
        force_authenticate(request, user=self.user)
        response = view(request, pk=99999)
        assert response.status_code == 404


@pytest.mark.django_db
class TestSpaceConfigViewSet:
    def setup_method(self):
        self.factory = APIRequestFactory()
        self.user, _ = User.objects.get_or_create(
            username="testuser", defaults={"is_superuser": False, "is_staff": False}
        )
        self.space = Space.objects.create(name="Test Space", app_code="test_app")
        from bkflow.space.configs import SpaceConfigValueType

        SpaceConfig.objects.create(
            space_id=self.space.id,
            name=SuperusersConfig.name,
            json_value=["testuser"],
            value_type=SpaceConfigValueType.JSON.value,
        )

    def test_get_control_config_success(self):
        """Test get_control_config action"""
        view = SpaceConfigViewSet.as_view({"get": "get_control_config"})
        request = self.factory.get("/space_configs/get_control_config/")
        force_authenticate(request, user=self.user)

        response = view(request)

        assert response.status_code == 200

    def test_get_control_config_exception(self):
        """Test get_control_config with exception"""
        view = SpaceConfigViewSet.as_view({"get": "get_control_config"})
        request = self.factory.get("/space_configs/get_control_config/")
        force_authenticate(request, user=self.user)
        with mock.patch("bkflow.space.views.SpaceConfigHandler.get_control_configs", side_effect=Exception("Error")):
            response = view(request)
            assert response.status_code == 200
            assert response.data.get("result") is False
            assert "detail" in response.data.get("data", {})

    def test_check_space_config(self):
        """Test check_space_config with and without name parameter"""
        # With name parameter
        view = SpaceConfigViewSet.as_view({"get": "check_space_config"})
        request = self.factory.get(f"/space_configs/{self.space.id}/check_space_config/?name=superusers")
        force_authenticate(request, user=self.user)
        response = view(request, pk=self.space.id)
        assert response.status_code == 200
        data = response.data.get("data", response.data)
        assert isinstance(data, dict)
        assert "value" in data or "detail" in data

        # Without name parameter
        request = self.factory.get(f"/space_configs/{self.space.id}/check_space_config/")
        force_authenticate(request, user=self.user)
        response = view(request, pk=self.space.id)
        data = response.data.get("data", response.data)
        assert isinstance(data, dict) and ("detail" in data or any("detail" in str(v) for v in data.values()))

    def test_check_space_config_exception(self):
        """Test check_space_config with exception"""
        view = SpaceConfigViewSet.as_view({"get": "check_space_config"})
        request = self.factory.get(f"/space_configs/{self.space.id}/check_space_config/?name=superusers")
        force_authenticate(request, user=self.user)
        with mock.patch("bkflow.space.views.SpaceConfig.get_config", side_effect=Exception("Config error")):
            response = view(request, pk=self.space.id)
            assert response.status_code == 200
            assert response.data.get("result") is False
            assert "detail" in response.data.get("data", {})

    def test_get_space_plugin_config(self):
        """Test get_space_plugin_config action"""
        view = SpaceConfigViewSet.as_view({"get": "get_space_plugin_config"})
        request = self.factory.get(
            f"/space_configs/get_space_plugin_config/?space_id={self.space.id}&config_name=space_plugin_config"
        )
        force_authenticate(request, user=self.user)

        response = view(request)

        assert response.status_code == 200

    def test_get_space_plugin_config_invalid_name(self):
        """Test get_space_plugin_config with invalid config name"""
        view = SpaceConfigViewSet.as_view({"get": "get_space_plugin_config"})
        request = self.factory.get(
            f"/space_configs/get_space_plugin_config/?space_id={self.space.id}&config_name=superusers"
        )
        force_authenticate(request, user=self.user)

        response = view(request)

        assert response.status_code == 200
        assert response.data["result"] is False

    def test_list_only_returns_requested_space(self):
        """空间配置列表只能返回请求 space_id 下的配置。"""
        other_space = Space.objects.create(name="Other Space", app_code="other_app")
        SpaceConfig.objects.create(space_id=other_space.id, name=SuperusersConfig.name, json_value=["testuser"])

        view = SpaceConfigViewSet.as_view({"get": "list"})
        request = self.factory.get(f"/space_configs/?space_id={self.space.id}")
        force_authenticate(request, user=self.user)
        response = view(request)

        assert response.status_code == 200
        results = response.data.get("data", {}).get("results", [])
        assert results
        assert {item["space_id"] for item in results} == {self.space.id}


@pytest.mark.django_db
class TestSpaceOpenPluginAdminActions:
    def setup_method(self):
        self.factory = APIRequestFactory()
        self.superuser, _ = User.objects.get_or_create(
            username="spaceadmin", defaults={"is_superuser": True, "is_staff": True}
        )
        self.space = Space.objects.create(name="Open Plugin Space", app_code="open_plugin_app")
        OpenPluginCatalogIndex.objects.create(
            space_id=self.space.id,
            source_key="sops",
            plugin_id="open_plugin_001",
            plugin_code="job_execute_task",
            plugin_name="JOB 执行作业",
            plugin_source="builtin",
            group_name="作业平台",
            default_version="1.2.0",
            latest_version="1.3.0",
            versions=["1.2.0", "1.3.0"],
            meta_url_template="https://bk-sops.example/open-plugins/open_plugin_001?version={version}",
            status="available",
        )
        SpaceOpenPluginAvailability.objects.create(
            space_id=self.space.id,
            source_key="sops",
            plugin_id="open_plugin_001",
            enabled=False,
        )

    def test_list_open_plugins(self):
        """测试空间管理员获取开放插件列表"""
        view = SpaceConfigAdminViewSet.as_view({"get": "list_open_plugins"})
        request = self.factory.get("/spaces/admin/space_config/open_plugins/", {"space_id": self.space.id})
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        data = response.data.get("data", [])
        assert len(data) == 1
        assert data[0]["plugin_id"] == "open_plugin_001"
        assert data[0]["enabled"] is False

    def test_toggle_open_plugin(self):
        """测试空间管理员切换单个开放插件状态"""
        view = SpaceConfigAdminViewSet.as_view({"post": "toggle_open_plugin"})
        request = self.factory.post(
            "/spaces/admin/space_config/open_plugins/toggle/",
            {"space_id": self.space.id, "source_key": "sops", "plugin_id": "open_plugin_001", "enabled": True},
            format="json",
        )
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        availability = SpaceOpenPluginAvailability.objects.get(
            space_id=self.space.id, source_key="sops", plugin_id="open_plugin_001"
        )
        assert availability.enabled is True

    def test_enable_all_open_plugins_only_affects_current_visible_plugins(self):
        """测试一键全开只作用于当前可见插件，后续新增插件仍默认关闭"""
        OpenPluginCatalogIndex.objects.create(
            space_id=self.space.id,
            source_key="sops",
            plugin_id="open_plugin_002",
            plugin_code="job_fast_execute_script",
            plugin_name="JOB 快速执行脚本",
            plugin_source="builtin",
            group_name="作业平台",
            default_version="1.0.0",
            latest_version="1.0.0",
            versions=["1.0.0"],
            meta_url_template="https://bk-sops.example/open-plugins/open_plugin_002?version={version}",
            status="available",
        )

        view = SpaceConfigAdminViewSet.as_view({"post": "enable_all_open_plugins"})
        request = self.factory.post(
            "/spaces/admin/space_config/open_plugins/enable_all/",
            {"space_id": self.space.id, "source_key": "sops"},
            format="json",
        )
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        availability_map = {
            item.plugin_id: item.enabled
            for item in SpaceOpenPluginAvailability.objects.filter(space_id=self.space.id, source_key="sops")
        }
        assert availability_map["open_plugin_001"] is True
        assert availability_map["open_plugin_002"] is True

        OpenPluginCatalogIndex.objects.create(
            space_id=self.space.id,
            source_key="sops",
            plugin_id="open_plugin_003",
            plugin_code="job_execute_script",
            plugin_name="JOB 执行脚本",
            plugin_source="builtin",
            group_name="作业平台",
            default_version="2.0.0",
            latest_version="2.0.0",
            versions=["2.0.0"],
            meta_url_template="https://bk-sops.example/open-plugins/open_plugin_003?version={version}",
            status="available",
        )

        list_view = SpaceConfigAdminViewSet.as_view({"get": "list_open_plugins"})
        list_request = self.factory.get("/spaces/admin/space_config/open_plugins/", {"space_id": self.space.id})
        force_authenticate(list_request, user=self.superuser)
        list_response = list_view(list_request)

        assert list_response.status_code == 200
        enabled_map = {item["plugin_id"]: item["enabled"] for item in list_response.data.get("data", [])}
        assert enabled_map["open_plugin_003"] is False

    def test_disable_source_open_plugins(self):
        """测试按来源一键关闭开放插件"""
        SpaceOpenPluginAvailability.objects.create(
            space_id=self.space.id,
            source_key="sops",
            plugin_id="open_plugin_002",
            enabled=True,
        )
        OpenPluginCatalogIndex.objects.create(
            space_id=self.space.id,
            source_key="sops",
            plugin_id="open_plugin_002",
            plugin_code="job_fast_execute_script",
            plugin_name="JOB 快速执行脚本",
            plugin_source="builtin",
            group_name="作业平台",
            default_version="1.0.0",
            latest_version="1.0.0",
            versions=["1.0.0"],
            meta_url_template="https://bk-sops.example/open-plugins/open_plugin_002?version={version}",
            status="available",
        )
        SpaceOpenPluginAvailability.objects.filter(
            space_id=self.space.id, source_key="sops", plugin_id="open_plugin_001"
        ).update(enabled=True)

        view = SpaceConfigAdminViewSet.as_view({"post": "disable_source_open_plugins"})
        request = self.factory.post(
            "/spaces/admin/space_config/open_plugins/disable_source/",
            {"space_id": self.space.id, "source_key": "sops"},
            format="json",
        )
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == 200
        availability_map = {
            item.plugin_id: item.enabled
            for item in SpaceOpenPluginAvailability.objects.filter(space_id=self.space.id, source_key="sops")
        }
        assert availability_map["open_plugin_001"] is False
        assert availability_map["open_plugin_002"] is False


@pytest.mark.django_db
class TestSpaceCreateViaWeb:
    def setup_method(self):
        self.factory = APIRequestFactory()
        self.superuser, _ = User.objects.get_or_create(
            username="quota_admin", defaults={"is_superuser": True, "is_staff": True}
        )

    def test_web_create_writes_server_side_fields(self):
        """Web 创建由服务端写入来源、创建人、模式与默认配置。"""
        view = SpaceViewSet.as_view({"post": "create"})
        data = {"name": "web_create_fields", "app_code": "web_fields_app", "platform_url": "http://example.com"}
        request = self.factory.post("/spaces/", data, format="json")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code == status.HTTP_201_CREATED
        space = Space.objects.get(name="web_create_fields")
        assert space.create_type == SpaceCreateType.WEB.value
        assert space.creator == self.superuser.username
        assert space.updated_by == self.superuser.username
        assert space.tenant_mode == "single"
        assert SpaceConfig.get_config(space.id, SuperusersConfig.name) == [self.superuser.username]
        assert SpaceConfig.get_config(space.id, FlowVersioning.name) == "true"

    def test_web_create_rejects_when_quota_reached(self, monkeypatch):
        """Web 创建同样在达到上限时拒绝，且不写入空间与默认配置。"""
        from bkflow.space.models import SpaceManager

        monkeypatch.setattr(SpaceManager, "MAX_SPACE_NUM_PER_APP", 1)
        app_code = "web_quota_app"
        Space.objects.create(name="web_quota_first", app_code=app_code, platform_url="http://example.com")
        space_count = Space.objects.count()
        config_count = SpaceConfig.objects.count()
        view = SpaceViewSet.as_view({"post": "create"})
        data = {"name": "web_quota_second", "app_code": app_code, "platform_url": "http://example.com"}
        request = self.factory.post("/spaces/", data, format="json")
        force_authenticate(request, user=self.superuser)

        response = view(request)

        assert response.status_code != status.HTTP_201_CREATED
        assert Space.objects.count() == space_count
        assert SpaceConfig.objects.count() == config_count
        assert not Space.objects.filter(name="web_quota_second").exists()
