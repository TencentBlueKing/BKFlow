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
from types import SimpleNamespace
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory, override_settings
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from bkflow.apigw.views.grant_apigw_permissions_to_app import (
    grant_apigw_permissions_to_app,
)
from bkflow.bk_plugin.models import AuthStatus, BKPlugin
from bkflow.bk_plugin.views import BKPluginManagerViewSet
from bkflow.label.models import Label, TemplateLabelRelation
from bkflow.label.views import LabelViewSet
from bkflow.permission.models import ResourceType, TokenPermissionType
from bkflow.permission.resource_matching import _matches_scope
from bkflow.permission.views import TokenViewSet
from bkflow.space.configs import SpaceConfigValueType, SuperusersConfig
from bkflow.space.models import Space, SpaceConfig
from bkflow.template.models import Template, TemplateMockScheme, TemplateSnapshot
from bkflow.template.views.template import (
    AdminTemplateViewSet,
    TemplateMockSchemeViewSet,
    TemplateVersionViewSet,
    TemplateViewSet,
)
from tests.utils.token import create_token

pytestmark = pytest.mark.django_db
User = get_user_model()


class TestSecurityPR1Regressions:
    """权限边界、对象归属与空间隔离回归测试。"""

    def setup_method(self):
        self.factory = APIRequestFactory()
        self.normal_user, _ = User.objects.get_or_create(
            username="sec_pr1_normal", defaults={"is_superuser": False, "is_staff": False}
        )
        self.admin_user, _ = User.objects.get_or_create(
            username="sec_pr1_admin", defaults={"is_superuser": True, "is_staff": True}
        )
        self.space_a = Space.objects.create(name="Space A", app_code="app_a")
        self.space_b = Space.objects.create(name="Space B", app_code="app_b")
        SpaceConfig.objects.create(
            space_id=self.space_a.id,
            name=SuperusersConfig.name,
            json_value=[self.normal_user.username],
            value_type=SpaceConfigValueType.JSON.value,
        )
        self.snap_a = TemplateSnapshot.objects.create(template_id=0, data={}, md5sum="", version="1.0.0")
        self.tpl_a = Template.objects.create(
            name="Tpl A", space_id=self.space_a.id, snapshot_id=self.snap_a.id, creator=self.normal_user.username
        )
        self.snap_a.template_id = self.tpl_a.id
        self.snap_a.save(update_fields=["template_id"])

        self.snap_b = TemplateSnapshot.objects.create(template_id=0, data={}, md5sum="", version="1.0.0")
        self.tpl_b = Template.objects.create(
            name="Tpl B", space_id=self.space_b.id, snapshot_id=self.snap_b.id, creator="other_owner"
        )
        self.snap_b.template_id = self.tpl_b.id
        self.snap_b.save(update_fields=["template_id"])

    def test_token_viewset_does_not_expose_list_or_retrieve(self):
        """TokenViewSet 仅暴露续期动作，不暴露 list/retrieve 接口。"""
        assert not hasattr(TokenViewSet, "list")
        assert not hasattr(TokenViewSet, "retrieve")

    @override_settings(ENABLE_MULTI_TENANT_MODE=True)
    def test_multi_tenant_superuser_cannot_update_other_managers_plugin(self):
        """多租户下非插件负责人不能修改其他身份的共享插件授权。"""
        plugin = BKPlugin.objects.create(
            code="shared_plugin_mt",
            name="Shared Plugin",
            tag=1,
            managers=["plugin_owner"],
            introduction="intro",
            tenant_id="tenant-a",
        )
        request = self.factory.patch(
            f"/api/bk_plugin/manager/{plugin.code}/",
            data={"status": AuthStatus.unauthorized.value, "config": {"white_list": ["1"]}},
            format="json",
        )
        self.admin_user.tenant_id = "tenant-a"
        force_authenticate(request, user=self.admin_user)
        view = BKPluginManagerViewSet.as_view({"patch": "partial_update"})
        response = view(request, code=plugin.code)
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_template_mock_scheme_object_permission_blocks_cross_space_update(self):
        """空间 A 模板 Token 不能按 pk 修改空间 B 的 MockScheme。"""
        scheme_b = TemplateMockScheme.objects.create(
            space_id=self.space_b.id, template_id=self.tpl_b.id, data={"node1": 1}, operator="other_owner"
        )
        token_a = create_token(
            space_id=self.space_a.id,
            user=self.normal_user.username,
            resource_type=ResourceType.TEMPLATE.value,
            resource_id=str(self.tpl_a.id),
            permission_type=TokenPermissionType.MOCK.value,
        )
        request = self.factory.patch(
            f"/api/template/template_mock_scheme/{scheme_b.id}/",
            data={"space_id": self.space_a.id, "template_id": self.tpl_a.id, "data": {"hijacked": True}},
            format="json",
        )
        request.token = token_a.token
        force_authenticate(request, user=self.normal_user)
        view = TemplateMockSchemeViewSet.as_view({"patch": "partial_update"})
        response = view(request, pk=scheme_b.id)
        assert response.status_code == status.HTTP_403_FORBIDDEN or response.data.get("result") is False
        scheme_b.refresh_from_db()
        assert scheme_b.space_id == self.space_b.id
        assert scheme_b.data == {"node1": 1}

    def test_detail_false_template_and_version_endpoints_reject_unauthorized_user(self):
        """未授权用户不能访问他空间的模板列表、版本列表与批量版本查询。"""
        outsider, _ = User.objects.get_or_create(
            username="sec_pr1_outsider", defaults={"is_superuser": False, "is_staff": False}
        )

        # list_template
        req = self.factory.get(f"/api/template/list_template/?space_id={self.space_b.id}")
        req.token = ""
        force_authenticate(req, user=outsider)
        resp = TemplateViewSet.as_view({"get": "list_template"})(req)
        assert resp.status_code == status.HTTP_403_FORBIDDEN or resp.data.get("result") is False

        # batch_get_template_version
        req = self.factory.get(
            f"/api/template/batch_get_template_version/?space_id={self.space_b.id}&template_ids={self.tpl_b.id}"
        )
        req.token = ""
        force_authenticate(req, user=outsider)
        resp = TemplateViewSet.as_view({"get": "batch_get_template_version"})(req)
        assert resp.status_code == status.HTTP_403_FORBIDDEN or resp.data.get("result") is False

        # TemplateVersionViewSet.list
        req = self.factory.get(f"/api/template/snapshot/?template_id={self.tpl_b.id}")
        req.token = ""
        force_authenticate(req, user=outsider)
        resp = TemplateVersionViewSet.as_view({"get": "list"})(req)
        assert resp.status_code == status.HTTP_403_FORBIDDEN or resp.data.get("result") is False

    def test_label_create_rejects_non_space_superuser(self):
        """非空间超管不能在其他空间创建标签。"""
        request = self.factory.post(
            "/api/label/",
            data={"space_id": self.space_b.id, "name": "evil_label", "color": "#ffffff", "label_scope": ["task"]},
            format="json",
        )
        request.token = ""
        force_authenticate(request, user=self.normal_user)
        response = LabelViewSet.as_view({"post": "create"})(request)
        assert response.status_code == status.HTTP_403_FORBIDDEN or response.data.get("result") is False
        assert not Label.objects.filter(space_id=self.space_b.id, name="evil_label").exists()

    def test_batch_delete_is_full_does_not_touch_other_space_labels(self):
        """batch_delete(is_full=True) 时不处理其他空间的标签关联。"""
        label_b = Label.objects.create(space_id=self.space_b.id, name="lbl_b", color="#ffffff")
        TemplateLabelRelation.objects.create(template_id=self.tpl_b.id, label_id=label_b.id)

        request = self.factory.post(
            "/api/template/admin/batch_delete/",
            data={"space_id": self.space_a.id, "is_full": True, "template_ids": [self.tpl_b.id]},
            format="json",
        )
        force_authenticate(request, user=self.normal_user)
        with mock.patch("bkflow.template.views.template.clear_scope_webhooks", return_value={"result": True}):
            response = AdminTemplateViewSet.as_view({"post": "batch_delete"})(request)
        assert response.status_code == status.HTTP_200_OK
        assert TemplateLabelRelation.objects.filter(template_id=self.tpl_b.id, label_id=label_b.id).exists()

    @override_settings(BK_APIGW_GRANT_APPS=["trusted_app"], BK_APIGW_REQUIRE_EXEMPT=True)
    def test_grant_apigw_permissions_rejects_unlisted_app(self):
        """grant_apigw_permissions_to_app 仅允许 BK_APIGW_GRANT_APPS 白名单内已验证应用调用。"""
        rf = RequestFactory()
        req = rf.post(
            "/apigw/grant_apigw_permissions_to_app/",
            data=json.dumps({"apps": ["target_app"], "permissions": ["create_task"]}),
            content_type="application/json",
        )
        req.app = SimpleNamespace(bk_app_code="untrusted_app", verified=True)
        resp = grant_apigw_permissions_to_app(req)
        assert resp.status_code == 403

    def test_scope_matching_rejects_task_from_other_space(self):
        """_matches_scope 对任务必须核对返回任务的 space_id 与 Token space_id 一致。"""
        grant = SimpleNamespace(resource_type="SCOPE", resource_id="biz_100")
        with mock.patch(
            "bkflow.permission.resource_matching._task_detail",
            return_value={"id": 999, "space_id": self.space_b.id, "scope_type": "biz", "scope_value": "100"},
        ):
            assert _matches_scope(grant, self.space_a.id, 999, "TASK", False) is False
