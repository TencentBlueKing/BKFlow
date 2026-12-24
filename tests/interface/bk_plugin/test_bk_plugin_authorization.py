import json
from unittest import TestCase
from unittest.mock import MagicMock, patch

import pytest
from blueapps.account.models import User
from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError
from django.test import override_settings
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIRequestFactory

from bkflow.apigw.serializers.template import (
    CreateTemplateSerializer,
    UpdateTemplateSerializer,
)
from bkflow.apigw.views.create_task_without_template import create_task_without_template
from bkflow.apigw.views.create_template_with_a2flow import create_template_with_a2flow
from bkflow.bk_plugin.models import (
    AuthStatus,
    BKPlugin,
    BKPluginAuthorization,
    extract_remote_plugin_codes,
)
from bkflow.bk_plugin.serializer import BKPluginAuthSerializer
from bkflow.bk_plugin.views import BKPluginManagerViewSet, BKPluginViewSet
from bkflow.constants import WHITE_LIST
from bkflow.exceptions import PluginUnAuthorization
from bkflow.plugin.handlers import BluekingPluginHandler
from bkflow.plugin.services.plugin_detail import PluginDetailService
from bkflow.plugin.services.plugin_schema_service import PluginSchemaService
from bkflow.space.models import Space
from bkflow.template.serializers.template import TemplateSerializer
from tests.interface.bk_plugin.plugins import remote_plugin_one, remote_plugin_two


@pytest.mark.django_db
class TestBKPlugin(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.admin_user = User.objects.create_superuser(username="test_admin", password="password")
        self.normal_user = User.objects.create_user(username="normal_user", password="password")
        self.visitor_user = User.objects.create_user(username="visitor_user", password="password")
        self.space = Space.objects.create(name="test_space", platform_url="xxxx", app_code="test", desc="test")
        self.plugin_one = BKPlugin.objects.create(
            name="plugin1",
            code="plugin1",
            tag=1,
            managers=["normal_user", "test_admin"],
        )
        self.plugin_two = BKPlugin.objects.create(
            name="plugin2",
            code="plugin2",
            tag=1,
            managers=["test_admin"],
        )
        self.plugin_one_authorization = BKPluginAuthorization.objects.create(
            code=self.plugin_one.code,
            status=AuthStatus.authorized.value,
            status_update_time="2025-01-01 00:00:00",
            status_updator=self.admin_user.username,
        )
        self.plugin_two_authorization = BKPluginAuthorization.objects.create(
            code=self.plugin_two.code,
            status=AuthStatus.authorized.value,
            status_update_time="2025-01-01 00:00:00",
            config={WHITE_LIST: ["1"]},
            status_updator=self.admin_user.username,
        )

    def test_list(self):
        """测试拉取插件列表以及二次授权使用范围过滤"""

        url = "/api/bk_plugin/"
        request = self.factory.get(url)
        request.user = self.admin_user
        view_func = BKPluginViewSet.as_view({"get": "list"})
        response = view_func(request=request)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["data"]["count"] == 2

        # 测试二次授权使用范围过滤
        filtered_request = self.factory.get(url, data={"tag": 1, "space_id": 2})
        filtered_request.user = self.normal_user
        filtered_response = view_func(filtered_request)
        assert filtered_response.status_code == status.HTTP_200_OK
        assert filtered_response.data["data"]["data"]["count"] == 1
        assert filtered_response.data["data"]["data"]["plugins"][0]["code"] == self.plugin_one.code

    def test_is_manager(self):
        """测试空间管理员判断"""

        url = "/api/bk_plugin/is_manager/"
        request = self.factory.get(url)
        request.user = self.visitor_user
        view_func = BKPluginViewSet.as_view({"get": "is_manager"})
        response = view_func(request=request)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["data"]["is_manager"] is False

    def test_authorization_list(self):
        """测试拉取包含授权记录的插件列表"""
        url = "/api/bk_plugin/manager/"
        self.plugin_without_authorization_record = BKPlugin.objects.create(
            name="plugin3",
            code="plugin3",
            tag=1,
            managers=["test_admin"],
        )
        request = self.factory.get(url)
        request.user = self.admin_user
        view_func = BKPluginManagerViewSet.as_view({"get": "list"})
        response = view_func(request=request)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["count"] == 3

        request.user = self.normal_user
        response = view_func(request=request)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["count"] == 1

    def test_authorization_partial_update(self):
        """测试更新授权记录"""

        url = f"/api/bk_plugin/manager/{self.plugin_one.code}/"
        request = self.factory.patch(
            url, data={"status": AuthStatus.unauthorized.value, "config": {WHITE_LIST: ["1", "2", "3"]}}, format="json"
        )
        request.user = self.admin_user
        view_func = BKPluginManagerViewSet.as_view({"patch": "partial_update"})
        response = view_func(request=request, code=self.plugin_one.code)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["status"] == AuthStatus.unauthorized.value
        assert response.data["data"]["config"][WHITE_LIST] == ["1", "2", "3"]

    def test_non_manager_cannot_update_authorization(self):
        """单租户下非插件负责人不能改授权白名单。"""
        url = f"/api/bk_plugin/manager/{self.plugin_one.code}/"
        request = self.factory.patch(
            url, data={"status": AuthStatus.unauthorized.value, "config": {WHITE_LIST: ["1"]}}, format="json"
        )
        request.user = self.visitor_user
        view_func = BKPluginManagerViewSet.as_view({"patch": "partial_update"})

        response = view_func(request=request, code=self.plugin_one.code)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_fill_plugin_info(self):
        plugin = BKPlugin.objects.fill_plugin_info(remote_plugin_one)
        assert plugin.managers == ["test_user1", "test_user2"]
        assert plugin.code == "plugin1"
        assert plugin.tag == 1

    def test_is_same_plugin(self):
        fields_to_compare = [f.name for f in BKPlugin._meta.fields if not f.primary_key]
        assert BKPlugin.objects.is_same_plugin(self.plugin_one, self.plugin_two, fields_to_compare) is False

    def test_sync_bk_plugins(self):
        plugins_dict = {
            "test-plugin": remote_plugin_one,
            "test-plugin2": remote_plugin_two,
        }
        BKPlugin.objects.sync_bk_plugins(plugins_dict)
        assert BKPlugin.objects.count() == 2
        plugin_one = BKPlugin.objects.get(code="plugin1")
        assert plugin_one.managers == ["test_user1", "test_user2"]

    def test_get_codes_by_space_id(self):
        codes = BKPluginAuthorization.objects.get_codes_by_space_id("1")
        assert codes == ["plugin1", "plugin2"]
        codes = BKPluginAuthorization.objects.get_codes_by_space_id(1)
        assert codes == ["plugin1", "plugin2"]
        codes = BKPluginAuthorization.objects.get_codes_by_space_id("2")
        assert codes == ["plugin1"]

    def test_batch_check_authorization(self):
        exist_codes = ["plugin1", "plugin2"]
        with self.assertRaises(PluginUnAuthorization) as context:
            BKPluginAuthorization.objects.batch_check_authorization(exist_codes, 2)
        self.assertEqual(str(context.exception), "流程中存在未授权插件：['plugin2']")

        # 传入 int space_id=1 应正常通过
        BKPluginAuthorization.objects.batch_check_authorization(exist_codes, 1)
        # 空列表应直接通过
        BKPluginAuthorization.objects.batch_check_authorization([], 2)
        # 关闭开关时应全部放行
        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False):
            BKPluginAuthorization.objects.batch_check_authorization(exist_codes, 2)

    def test_non_manager_and_anonymous_list_authorization(self):
        """已登录非负责人查询我的插件列表返回空列表；未认证用户返回 403。"""
        url = "/api/bk_plugin/manager/"
        view_func = BKPluginManagerViewSet.as_view({"get": "list"})

        request = self.factory.get(url)
        request.user = self.visitor_user
        response = view_func(request=request)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["data"]["count"] == 0
        assert response.data["data"]["plugins"] == []

        anon_request = self.factory.get(url)
        anon_request.user = AnonymousUser()
        anon_response = view_func(request=anon_request)
        assert anon_response.status_code == status.HTTP_403_FORBIDDEN

    def test_is_authorized_for_space_and_white_list_sanitization(self):
        """单插件点查支持开关、int/str space_id，且 white_list 忽略 None 和空串。"""
        assert BKPluginAuthorization.objects.is_authorized_for_space(self.plugin_one.code, 2) is True
        assert BKPluginAuthorization.objects.is_authorized_for_space(self.plugin_two.code, 1) is True
        assert BKPluginAuthorization.objects.is_authorized_for_space(self.plugin_two.code, 2) is False
        assert BKPluginAuthorization.objects.is_authorized_for_space("missing_plugin", 1) is False

        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False):
            assert BKPluginAuthorization.objects.is_authorized_for_space(self.plugin_two.code, 2) is True
            assert BKPluginAuthorization.objects.is_authorized_for_space("missing_plugin", 1) is True

        dirty_auth = BKPluginAuthorization(code="dirty", config={WHITE_LIST: [None, "", 1, {"id": "2"}, {"id": None}]})
        assert dirty_auth.white_list == ["1", "2"]

    def test_authorization_code_unique_constraint(self):
        """授权记录 code 唯一约束生效，不允许插入重复记录。"""
        with pytest.raises(IntegrityError):
            BKPluginAuthorization.objects.create(code=self.plugin_one.code, status=AuthStatus.unauthorized.value)

    def test_serializer_validates_wildcard_and_sets_aware_time(self):
        """校验白名单 * 与具体空间互斥，且更新状态时间使用 timezone.now。"""
        bad_ser = BKPluginAuthSerializer(
            self.plugin_one_authorization,
            data={"config": {WHITE_LIST: ["*", "1"]}},
            partial=True,
        )
        assert not bad_ser.is_valid()

        ser = BKPluginAuthSerializer(
            self.plugin_one_authorization,
            data={"status": AuthStatus.unauthorized.value},
            partial=True,
            context={"username": self.admin_user.username},
        )
        assert ser.is_valid(), ser.errors
        updated = ser.save()
        assert updated.status_update_time is not None
        assert timezone.is_aware(updated.status_update_time)

    def test_extract_remote_plugin_codes_recursive_and_exact_component(self):
        """递归提取顶层与子流程中的 remote_plugin，忽略非 remote_plugin 组件。"""
        pipeline_tree = {
            "activities": {
                "node1": {
                    "type": "ServiceActivity",
                    "component": {
                        "code": "remote_plugin",
                        "data": {"plugin_code": {"hook": False, "value": "plugin1"}},
                    },
                },
                "node_other": {
                    "type": "ServiceActivity",
                    "component": {
                        "code": "uniform_api",
                        "data": {"plugin_code": {"hook": False, "value": "not_a_bk_plugin"}},
                    },
                },
                "subproc": {
                    "type": "SubProcess",
                    "pipeline": {
                        "activities": {
                            "sub_node": {
                                "type": "ServiceActivity",
                                "component": {
                                    "code": "remote_plugin",
                                    "data": {"plugin_code": {"hook": False, "value": "plugin2"}},
                                },
                            }
                        }
                    },
                },
            }
        }
        assert extract_remote_plugin_codes(pipeline_tree) == ["plugin1", "plugin2"]
        assert extract_remote_plugin_codes(None) == []

    def test_authorization_toggle_consistency_across_plugin_services(self):
        """关闭 ENABLE_BK_PLUGIN_AUTHORIZATION 时，所有插件查询/详情入口口径一致放行；开启时一致拦截。"""
        unauthorized_plugin = BKPlugin.objects.create(
            name="unauth_plugin",
            code="unauth_plugin",
            tag=1,
            managers=["test_admin"],
        )
        space_id = self.space.id

        # 1. BluekingPluginHandler
        handler = BluekingPluginHandler(
            {
                "space_id": space_id,
                "blueking": [{"plugin_code": unauthorized_plugin.code}],
                "target_fields": ["name"],
            }
        )
        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=True):
            with pytest.raises(PermissionDenied):
                handler.get_plugin_detail()
        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False):
            assert handler.get_plugin_detail()[unauthorized_plugin.code]["name"] == "unauth_plugin"

        # 2. PluginSchemaService._list_remote_plugins
        schema_service = PluginSchemaService(space_id=space_id)
        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=True):
            codes_on = {item["code"] for item in schema_service._list_remote_plugins()}
            assert unauthorized_plugin.code not in codes_on
        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False):
            codes_off = {item["code"] for item in schema_service._list_remote_plugins()}
            assert unauthorized_plugin.code in codes_off

        # 3. PluginDetailService._get_remote_plugin_detail
        detail_service = PluginDetailService(space_id=space_id, template_id=None, operator="test_admin")
        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=True):
            with pytest.raises(PermissionDenied):
                detail_service._get_remote_plugin_detail(unauthorized_plugin.code, "1.0.0", "bkflow")
        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False), patch(
            "bkflow.plugin.services.plugin_detail.PluginServiceApiClient"
        ) as mock_client:
            mock_client.return_value.get_meta.return_value = {"result": True, "data": {"versions": ["1.0.0"]}}
            mock_client.return_value.get_detail.return_value = {
                "result": True,
                "data": {"name": "unauth_plugin", "forms": {}, "inputs": [], "outputs": []},
            }
            detail = detail_service._get_remote_plugin_detail(unauthorized_plugin.code, "1.0.0", "bkflow")
            assert detail["plugin_code"] == unauthorized_plugin.code

    def test_template_and_apigw_entries_check_remote_plugin_authorization(self):
        """模板新建/更新及 APIGW 入口统一校验蓝鲸插件二次授权（含嵌套子流程）。"""
        tree_with_unauth = {
            "id": "root",
            "start_event": {"id": "start", "type": "EmptyStartEvent", "incoming": "", "outgoing": "f1"},
            "end_event": {"id": "end", "type": "EmptyEndEvent", "incoming": "f2", "outgoing": ""},
            "activities": {
                "node1": {
                    "id": "node1",
                    "type": "ServiceActivity",
                    "name": "unauth",
                    "incoming": ["f1"],
                    "outgoing": "f2",
                    "component": {
                        "code": "remote_plugin",
                        "version": "1.0.0",
                        "data": {
                            "plugin_code": {"hook": False, "value": "unauth_remote"},
                            "plugin_version": {"hook": False, "value": "1.0.0"},
                        },
                    },
                }
            },
            "flows": {
                "f1": {"id": "f1", "source": "start", "target": "node1"},
                "f2": {"id": "f2", "source": "node1", "target": "end"},
            },
            "gateways": {},
            "constants": {},
            "outputs": [],
        }
        other_space = Space.objects.create(name="other_space", platform_url="xxxx", app_code="test2", desc="test2")
        request = MagicMock(method="POST", user=self.admin_user)

        # 1. TemplateSerializer.validate_pipeline_tree (新建与更新共用)
        template_ser = TemplateSerializer(
            data={"space_id": other_space.id},
            context={"request": request},
        )
        with patch("bkflow.template.serializers.template.ValidatorHandler.validate"), patch(
            "bkflow.template.serializers.template.validate_pipeline_tree_gateway_expression"
        ), patch(
            "bkflow.template.serializers.template.PipelineTemplateWebPreviewer.is_circular_reference",
            return_value={"has_cycle": False},
        ), override_settings(
            ENABLE_BK_PLUGIN_AUTHORIZATION=True
        ):
            with pytest.raises(serializers.ValidationError, match="unauth_remote"):
                template_ser.validate_pipeline_tree(tree_with_unauth)

        # 2. APIGW CreateTemplateSerializer & UpdateTemplateSerializer
        with patch("bkflow.apigw.serializers.template.ValidatorHandler.validate"), patch(
            "bkflow.apigw.serializers.template.validate_pipeline_tree_gateway_expression"
        ), override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=True):
            create_ser = CreateTemplateSerializer(
                data={"name": "tpl", "creator": "admin", "pipeline_tree": tree_with_unauth},
                context={"space_id": other_space.id, "request": request},
            )
            assert not create_ser.is_valid()
            assert "unauth_remote" in str(create_ser.errors)

            update_ser = UpdateTemplateSerializer(
                data={"operator": "admin", "pipeline_tree": tree_with_unauth},
                context={"space_id": other_space.id, "request": request},
            )
            assert not update_ser.is_valid()
            assert "unauth_remote" in str(update_ser.errors)

        # 3. APIGW create_template_with_a2flow
        a2flow_req = self.factory.post(
            f"/space/{other_space.id}/create_template_with_a2flow/",
            data=json.dumps({"name": "a2", "a2flow": [{"type": "StartEvent", "id": "s"}]}),
            content_type="application/json",
        )
        a2flow_req.user = self.admin_user
        with override_settings(BK_APIGW_REQUIRE_EXEMPT=True, ENABLE_BK_PLUGIN_AUTHORIZATION=True), patch(
            "bkflow.apigw.views.create_template_with_a2flow.A2FlowConverter.convert",
            return_value=tree_with_unauth,
        ):
            resp = create_template_with_a2flow(a2flow_req, space_id=str(other_space.id))
            body = json.loads(resp.content)
            assert body["result"] is False
            assert "unauth_remote" in body["message"]

        # 4. APIGW create_task_without_template
        task_req = self.factory.post(
            f"/space/{other_space.id}/create_task_without_template/",
            data=json.dumps({"name": "t1", "creator": "admin", "pipeline_tree": tree_with_unauth}),
            content_type="application/json",
        )
        task_req.user = self.admin_user
        with override_settings(BK_APIGW_REQUIRE_EXEMPT=True, ENABLE_BK_PLUGIN_AUTHORIZATION=True), patch(
            "bkflow.apigw.serializers.task.ValidatorHandler.validate"
        ), patch("bkflow.apigw.views.create_task_without_template.TaskComponentClient") as mock_task_client:
            resp = create_task_without_template(task_req, space_id=str(other_space.id))
            body = json.loads(resp.content)
            assert body["result"] is False
            assert "unauth_remote" in body["message"]
            mock_task_client.assert_not_called()
