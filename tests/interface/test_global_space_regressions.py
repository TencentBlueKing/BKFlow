# -*- coding: utf-8 -*-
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

We undertake not to change the open source license (MIT license) applicable

to the current version of the project delivered to anyone in the future.
"""

import json
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from blueapps.account.models import User
from django.contrib.auth.models import AnonymousUser
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIRequestFactory, force_authenticate

from bkflow.apigw.decorators import check_jwt_and_space, check_template_bk_app_code, return_json_response
from bkflow.apigw.serializers.template import CreateTemplateApigwSerializer
from bkflow.apigw.views.apply_token import _resolve_apply_tenant
from bkflow.apigw.views.create_space import _verify_global_space_request
from bkflow.apigw.views.create_task_without_template import create_task_without_template
from bkflow.apigw.views.get_template_list import get_template_list
from bkflow.label.models import TemplateLabelRelation
from bkflow.space.configs import SuperusersConfig
from bkflow.space.models import Space, SpaceConfig
from bkflow.space.views import SpaceViewSet
from bkflow.template.models import Template, TemplateSnapshot, Trigger
from bkflow.template.views.template import AdminTemplateViewSet
from bkflow.utils.pipeline import build_default_pipeline_tree


@pytest.fixture
def owner_space(db, settings):
    """建立 system 空间和有效的非平台超管用户。"""
    settings.ENABLE_MULTI_TENANT_MODE = True
    settings.ENABLE_GLOBAL_TENANT_SPACE_CREATE = True
    settings.BLOCK_ADMIN_PERMISSION = False
    settings.BK_APIGW_REQUIRE_EXEMPT = False
    owner = User.objects.create(username="owner", is_active=True, tenant_id="system")
    space = Space.objects.create(name="global", tenant_mode="global", tenant_id="system", app_code="flow")
    SpaceConfig.objects.batch_update(space.pk, {SuperusersConfig.name: [owner.username]})
    return owner, space


def gateway_request(user, space):
    app = dict(verified=True, tenant_mode="global", tenant_id="", bk_app_code=space.app_code)
    identity = dict(verified=True, tenant_id="system", username=user.username)
    return SimpleNamespace(
        app=SimpleNamespace(**app),
        headers={"X-Bk-Tenant-Id": "system"},
        user=user,
        GET={},
        jwt=SimpleNamespace(payload=dict(app=app, user=identity)),
    )


def published(space, tenant):
    snapshot = TemplateSnapshot.create_snapshot(build_default_pipeline_tree(), "owner", "1.0.0")
    template = Template.objects.create(
        space_id=space.pk,
        name=tenant,
        tenant_id=tenant,
        snapshot_id=snapshot.pk,
        notify_config={"notify_receivers": {"more_receiver": "private"}},
        extra_info={"marker": "private"},
    )
    snapshot.template_id = template.pk
    snapshot.save(update_fields=["template_id"])
    return template


@pytest.mark.parametrize("full", [False, True])
def test_batch_delete_only_owned_templates_and_relations(owner_space, full):
    """显式和全选删除只能触及本租户的模板、标签、Webhook 与触发器。"""
    owner, space = owner_space
    templates = [published(space, tenant) for tenant in ("system", "test", "other")]
    triggers = []
    for template in templates:
        TemplateLabelRelation.objects.create(template_id=template.pk, label_id=1)
        triggers.append(Trigger.objects.create(space_id=space.pk, template_id=template.pk, config={}, name="trigger"))
    data = dict(space_id=space.pk, is_full=full, template_ids=[templates[0].pk])
    request = APIRequestFactory().post("/", data, format="json")
    force_authenticate(request, user=owner)
    with (
        patch("bkflow.template.views.template.clear_scope_webhooks", return_value={"result": True}) as clear,
        patch("bkflow.template.models.TaskComponentClient") as client,
    ):
        client.return_value.batch_delete_periodic_task.return_value = {"result": True}
        view = AdminTemplateViewSet.as_view({"post": "batch_delete"}, basename="admin_template")
        response = view(request)
    assert response.status_code == 200
    clear.assert_called_once_with([str(templates[0].pk)])
    client.return_value.batch_delete_periodic_task.assert_called_once_with(data={"trigger_ids": [triggers[0].pk]})
    remaining = {t.pk for t in templates[1:]}
    assert set(Template.objects.filter(is_deleted=False).values_list("pk", flat=True)) == remaining
    assert set(TemplateLabelRelation.objects.values_list("template_id", flat=True)) == remaining
    assert set(Trigger.objects.values_list("template_id", flat=True)) == remaining


@pytest.mark.parametrize("mode", ["global", "single"])
def test_application_only_list_fields(owner_space, settings, mode):
    """应用态无需登录用户，global 只额外公开生效的 system 流程元数据。"""
    settings.ENABLE_GLOBAL_TENANT_SPACE_CREATE = False
    owner, space = owner_space
    if mode == "single":
        space.tenant_mode, space.tenant_id = mode, "test"
        space.save(update_fields=["tenant_mode", "tenant_id"])
    published(space, "test")
    published(space, "other")
    published(space, "system")
    draft = published(space, "system")
    TemplateSnapshot.objects.filter(pk=draft.snapshot_id).update(draft=True)
    request = gateway_request(owner, space)
    request.headers["X-Bk-Tenant-Id"] = "test"
    request.user = AnonymousUser()
    request.jwt.payload["user"] = {"verified": False}
    view = check_jwt_and_space(return_json_response(unwrap(get_template_list)))
    rows = json.loads(view(request, space_id=space.pk).content)["data"]
    assert sorted(row["tenant_id"] for row in rows) == (["system", "test"] if mode == "global" else ["test"])
    for row in rows:
        if row["tenant_id"] == "system":
            assert row["id"] != draft.pk
            assert "private" not in str(row) and "extra_info" not in row and "notify_config" not in row
    request.jwt.payload["user"] = {"verified": True, "tenant_id": "other", "username": "alice"}
    with pytest.raises(PermissionDenied):
        view(request, space_id=space.pk)


@pytest.mark.parametrize("change", [{"verified": "false"}, {"verified": False}, {"username": ""}, {"username": "bob"}])
def test_gateway_identity_must_match(owner_space, change):
    """真实布尔认证标记、用户名和租户必须一致。"""
    owner, space = owner_space
    request = gateway_request(owner, space)
    assert _verify_global_space_request(request) == owner.username
    assert _resolve_apply_tenant(request, True) == "system"
    request.jwt.payload["user"].update(change)
    with pytest.raises(PermissionDenied):
        _verify_global_space_request(request)
    with pytest.raises(PermissionDenied):
        _resolve_apply_tenant(request, True)


@pytest.mark.parametrize("change,failed", [({"verified": False}, "verified"), ({"username": "bob"}, "user_name_match")])
def test_gateway_denial_logs_only_boolean_checks(owner_space, change, failed):
    """相同的拒绝响应可用布尔值定位不同失败条件，日志不得带身份原文。"""
    request = gateway_request(*owner_space)
    request.jwt.payload["user"].update(change)
    with patch("bkflow.utils.tenant.logger.warning") as warning, pytest.raises(PermissionDenied):
        _resolve_apply_tenant(request, True)
    warning.assert_called_once()
    message, checks = warning.call_args.args
    assert message == "Gateway user identity check failed: %s"
    assert checks[failed] is False
    assert all(type(value) is bool for value in checks.values())


def test_creator_must_be_authenticated_user(owner_space):
    """无法确认代办人时拒绝向 Engine 下发任务。"""
    request = gateway_request(*owner_space)
    body = dict(name="task", creator="unverified", pipeline_tree=build_default_pipeline_tree())
    request.body = json.dumps(body).encode()
    with patch("bkflow.apigw.views.create_task_without_template.TaskComponentClient") as client:
        with pytest.raises(PermissionDenied):
            unwrap(create_task_without_template)(request, owner_space[1].pk)
        client.assert_not_called()


@pytest.mark.parametrize("app_code", ["flow", "unrelated"])
def test_web_global_creation_checks_paas_identity(owner_space, app_code):
    """PaaS 只返回其他应用时不允许写入。"""
    owner, space = owner_space
    data = dict(
        name="new", tenant_id="system", tenant_mode="global", app_code="flow", platform_url="https://example.com"
    )
    request = APIRequestFactory().post("/spaces/", data, format="json")
    force_authenticate(request, user=owner)
    info = dict(app_code=app_code, app_tenant_mode="global", app_tenant_id="", developers=[owner.username])
    with patch("bkflow.space.views.ApiGwClient") as client:
        client.return_value.request.return_value = SimpleNamespace(result=True, json_resp=[info])
        response = SpaceViewSet.as_view({"post": "create"}, basename="space")(request)
    assert (response.status_code == 201) == (app_code == space.app_code)
    assert Space.objects.filter(name="new", app_code="flow").exists() == (app_code == space.app_code)


def test_global_binding_protected_for_space_and_template(owner_space):
    """空间编辑、模板创建以及访问存量模板时均不得绕过空间应用绑定。"""
    owner, space = owner_space
    request = APIRequestFactory().patch("/spaces/", {"app_code": "other"}, format="json")
    force_authenticate(request, user=owner)
    SpaceViewSet.as_view({"patch": "partial_update"}, basename="space")(request, pk=space.pk)
    space.refresh_from_db()
    assert space.app_code == "flow"
    gateway = gateway_request(owner, space)
    serializer = CreateTemplateApigwSerializer(
        data=dict(name="t", bind_app_code="other"), context=dict(request=gateway, space_id=space.pk)
    )
    assert not serializer.is_valid()
    template = published(space, "system")
    Template.objects.filter(pk=template.pk).update(bk_app_code="other")
    gateway.app.bk_app_code = gateway.jwt.payload["app"]["bk_app_code"] = "other"
    gateway.resolver_match = SimpleNamespace(kwargs={"template_id": template.pk})
    with pytest.raises(PermissionDenied):
        check_template_bk_app_code(lambda req: True)(gateway)


@pytest.mark.parametrize("key", ["tenant_id", "bk_app_code", "verified"])
def test_global_raw_identity_must_be_present(owner_space, key):
    """网关解析对象的默认值不得替代缺失的原始应用字段。"""
    owner, space = owner_space
    request = gateway_request(owner, space)
    request.jwt.payload["app"].pop(key)
    with pytest.raises(PermissionDenied):
        _verify_global_space_request(request)
    with pytest.raises(PermissionDenied):
        check_jwt_and_space(lambda req, **kwargs: True)(request, space_id=space.pk)
