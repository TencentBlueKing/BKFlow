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
from unittest import mock

import pytest
from django.test import TestCase, override_settings

from bkflow.apigw.serializers.space import CreateSpaceSerializer


class TestCreateSpace(TestCase):
    url = "/apigw/create_space/"

    @override_settings(BK_APIGW_REQUIRE_EXEMPT=True)
    def test_create_space_serializer_failed(self):
        data = {"name": "test_space", "platform_url": "xxxx", "app_code": "test", "desc": "test"}
        resp = self.client.post(path=self.url, data=json.dumps(data), content_type="application/json")
        resp_data = json.loads(resp.content)
        self.assertEqual(resp_data["result"], False)
        err_message = json.loads(resp_data["message"])
        self.assertEqual(err_message["platform_url"], "请输入合法的URL。")

    @override_settings(BK_APIGW_REQUIRE_EXEMPT=True)
    def test_create_space_success(self):
        from bkflow.space.models import Space

        data = {"name": "test_space", "platform_url": "http://abc.com", "app_code": "test", "desc": "test"}

        resp = self.client.post(path=self.url, data=json.dumps(data), content_type="application/json")
        resp_data = json.loads(resp.content)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp_data["result"], True)
        # 验证返回的 space id 是有效的，并且与数据库中创建的 space 一致
        space_id = resp_data["data"]["space"]["id"]
        self.assertIsInstance(space_id, int)
        self.assertGreater(space_id, 0)
        space = Space.objects.get(id=space_id)
        self.assertEqual(space.name, "test_space")
        self.assertEqual(resp_data["data"]["space"]["name"], "test_space")

    @override_settings(BK_APIGW_REQUIRE_EXEMPT=True)
    def test_create_space_rejects_when_quota_reached(self):
        """达到应用空间上限时拒绝创建，提示实际上限且不残留空间或配置。"""
        from bkflow.space.models import Space, SpaceConfig, SpaceManager

        app_code = "api_quota_app"
        with mock.patch.object(SpaceManager, "MAX_SPACE_NUM_PER_APP", 1):
            existing = Space.objects.create(name="api_quota_first", app_code=app_code, platform_url="http://abc.com")
            data = {
                "name": "api_quota_second",
                "platform_url": "http://abc.com",
                "app_code": app_code,
                "desc": "test",
            }
            resp = self.client.post(path=self.url, data=json.dumps(data), content_type="application/json")
            resp_data = json.loads(resp.content)
            self.assertFalse(resp_data["result"])
            self.assertIn("1", resp_data["message"])
            self.assertNotIn("MAX_APP_CODE_LIMIT", resp_data["message"])
            self.assertEqual(Space.objects.filter(app_code=app_code).count(), 1)
            self.assertFalse(Space.objects.filter(name="api_quota_second").exists())
            self.assertFalse(SpaceConfig.objects.filter(space_id=existing.id).exists())


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True)
@pytest.mark.parametrize(
    "mode, tenant, expected_mode",
    [
        ("global", "system", "global"),
        ("global", "", None),
        ("global", "test", None),
        ("global", "default", None),
        ("single", "system", "single"),
        (None, "system", "single"),
    ],
)
def test_space_mode_and_owner(mode, tenant, expected_mode):
    """区分全租户空间与 system 所有的单租户空间。"""
    data = {
        "name": f"global-space-{mode}-{tenant or 'empty'}",
        "app_code": "flow-platform",
        "platform_url": "https://flow.example.com",
        "tenant_id": tenant,
    }
    if mode is not None:
        data["tenant_mode"] = mode
    serializer = CreateSpaceSerializer(data=data)
    if expected_mode is None:
        assert not serializer.is_valid()
        assert "tenant_id" in serializer.errors
        return
    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["tenant_mode"] == expected_mode
    assert serializer.validated_data["tenant_id"] == tenant


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=False)
def test_global_space_rejected_when_multi_tenant_disabled():
    """关闭多租户时拒绝全租户空间请求，错误定位到 tenant_id。"""
    serializer = CreateSpaceSerializer(
        data={
            "name": "disabled-global-space",
            "app_code": "flow-platform",
            "platform_url": "https://flow.example.com",
            "tenant_mode": "global",
            "tenant_id": "system",
        }
    )
    assert not serializer.is_valid()
    assert "tenant_id" in serializer.errors


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_global_space_rejects_superusers_config():
    """创建全租户空间时拒绝通过 config 指定初始管理员。"""
    serializer = CreateSpaceSerializer(
        data={
            "name": "global-space-superusers",
            "app_code": "flow-platform",
            "platform_url": "https://flow.example.com",
            "tenant_mode": "global",
            "tenant_id": "system",
            "config": {"superusers": ["someone"]},
        }
    )
    assert not serializer.is_valid()
    assert "config" in serializer.errors


@pytest.mark.django_db
def test_create_space_quota_error_reports_actual_limit(monkeypatch):
    """空间配额校验提示读取实际上限，不再引用不存在常量。"""
    from bkflow.space.models import Space, SpaceManager

    monkeypatch.setattr(SpaceManager, "MAX_SPACE_NUM_PER_APP", 2)
    app_code = "quota_serializer_app"
    for index in range(1):
        Space.objects.create(
            name=f"quota-serializer-{index}", app_code=app_code, platform_url="https://example.com"
        )
    serializer = CreateSpaceSerializer(
        data={
            "name": "quota-serializer-next",
            "app_code": app_code,
            "platform_url": "https://example.com",
        }
    )
    assert serializer.is_valid(), serializer.errors

    Space.objects.create(name="quota-serializer-second", app_code=app_code, platform_url="https://example.com")
    serializer = CreateSpaceSerializer(
        data={
            "name": "quota-serializer-overflow",
            "app_code": app_code,
            "platform_url": "https://example.com",
        }
    )
    assert not serializer.is_valid()
    error_message = str(serializer.errors["app_code"])
    assert "2" in error_message
    assert "MAX_APP_CODE_LIMIT" not in error_message
