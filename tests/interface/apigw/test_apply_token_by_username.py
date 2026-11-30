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
from unittest.mock import patch

from django.test import TestCase, override_settings

from bkflow.permission.grants import Grant
from bkflow.permission.models import Token
from bkflow.space.models import Space, SpaceConfig


class TestApplyTokenByUsername(TestCase):
    """测试接入应用为指定用户申请 Token。"""

    def setUp(self):
        """设置空间、应用和过期时间配置。"""
        self.space = Space.objects.create(app_code="test", platform_url="http://test.com", name="test_space")
        self.space_id = self.space.id
        SpaceConfig.objects.create(
            space_id=self.space_id,
            name="token_expiration",
            text_value="1h",
            value_type="TEXT",
        )

    def tearDown(self):
        """清理测试数据。"""
        Token.objects.all().delete()
        SpaceConfig.objects.filter(space_id=self.space_id).delete()
        Space.objects.filter(id=self.space_id).delete()

    def _apply_token_by_username(self, data):
        """调用指定用户申请接口。"""
        url = f"/apigw/space/{self.space_id}/apply_token_by_username/"
        return self.client.post(path=url, data=json.dumps(data), content_type="application/json")

    @override_settings(
        BK_APIGW_REQUIRE_EXEMPT=True,
        MIDDLEWARE=("tests.interface.apigw.middlewares.OverrideMiddleware",),
    )
    @patch("bkflow.apigw.serializers.token.TokenResourceValidator.validate")
    def test_creates_legacy_token_for_target_username(self, mock_validate):
        """单项申请应以请求体 username 为票据主体，不受调用用户影响。"""
        mock_validate.return_value = True

        resp = self._apply_token_by_username(
            {
                "username": "product",
                "user": "caller",
                "resource_type": "TASK",
                "resource_id": "123",
                "permission_type": "VIEW",
            }
        )
        resp_data = json.loads(resp.content)

        assert resp.status_code == 200
        assert resp_data["result"] is True
        assert resp_data["code"] == 0
        assert resp_data["data"]["user"] == "product"
        token = Token.objects.get(space_id=self.space_id)
        assert token.user == "product"
        assert token.get_grants() == (Grant("TASK", "123", "VIEW"),)

    @override_settings(
        BK_APIGW_REQUIRE_EXEMPT=True,
        MIDDLEWARE=("tests.interface.apigw.middlewares.OverrideMiddleware",),
        TOKEN_COMPOSITE_ENABLED=True,
    )
    @patch("bkflow.apigw.serializers.token.TokenResourceValidator.validate")
    def test_creates_composite_token_for_target_username(self, mock_validate):
        """组合申请应把整张票据签发给 username 指定的用户。"""
        mock_validate.return_value = True

        resp = self._apply_token_by_username(
            {
                "username": "product",
                "grants": [
                    {"resource_type": "TEMPLATE", "resource_id": "100", "permission_type": "MOCK"},
                    {"resource_type": "TASK", "resource_id": "200", "permission_type": "OPERATE"},
                ],
            }
        )
        resp_data = json.loads(resp.content)

        assert resp.status_code == 200
        assert resp_data["result"] is True
        assert resp_data["code"] == 0
        assert resp_data["data"]["user"] == "product"
        assert len(resp_data["data"]["grants"]) == 2
        token = Token.objects.get(space_id=self.space_id)
        assert token.user == "product"

    @override_settings(
        BK_APIGW_REQUIRE_EXEMPT=True,
        MIDDLEWARE=("tests.interface.apigw.middlewares.OverrideMiddleware",),
    )
    def test_rejects_missing_username(self):
        """未传 username 时返回参数错误。"""
        resp = self._apply_token_by_username(
            {
                "resource_type": "TASK",
                "resource_id": "123",
                "permission_type": "VIEW",
            }
        )
        resp_data = json.loads(resp.content)

        assert resp.status_code == 200
        assert resp_data["result"] is False
        assert resp_data["data"] is None
        assert resp_data["code"] == 400
        assert "username" in resp_data["message"]
        assert not Token.objects.filter(space_id=self.space_id).exists()

    @override_settings(
        BK_APIGW_REQUIRE_EXEMPT=True,
        MIDDLEWARE=("tests.interface.apigw.middlewares.OverrideMiddleware",),
    )
    def test_rejects_invalid_username(self):
        """username 非法时返回参数错误。"""
        resp = self._apply_token_by_username(
            {
                "username": "product:admin",
                "resource_type": "TASK",
                "resource_id": "123",
                "permission_type": "VIEW",
            }
        )
        resp_data = json.loads(resp.content)

        assert resp.status_code == 200
        assert resp_data["result"] is False
        assert resp_data["data"] is None
        assert resp_data["code"] == 400
        assert "username" in resp_data["message"]
        assert not Token.objects.filter(space_id=self.space_id).exists()
