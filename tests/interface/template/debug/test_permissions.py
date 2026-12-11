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

from unittest.mock import MagicMock

import pytest
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIRequestFactory

from bkflow.permission.models import ResourceType, TokenPermissionType
from bkflow.template.models import Template, TemplateSnapshot
from bkflow.template.permissions import (
    TemplateRelatedResourcePermission,
    resolve_scoped_request_data,
)
from bkflow.template.views.debug import DebugViewSet
from tests.utils.token import create_token


@pytest.mark.django_db
class TestDebugTokenPermission:
    def setup_method(self):
        self.factory = APIRequestFactory()
        self.permission = TemplateRelatedResourcePermission()

    def _request(self, token):
        request = self.factory.get("/debug/context/")
        request.user = MagicMock(username="testuser")
        request.token = token
        request.query_params = {"space_id": "1", "template_id": "407"}
        request.data = {}
        return request

    def _create_token(self, token, permission_type, resource_id="407"):
        create_token(
            token=token,
            space_id=1,
            user="testuser",
            resource_type=ResourceType.TEMPLATE.value,
            resource_id=resource_id,
            permission_type=permission_type,
            expired_time=timezone.now() + timezone.timedelta(hours=1),
        )

    @pytest.mark.parametrize("action", ["context", "input_schema", "history", "reset_impact"])
    def test_mock_token_can_access_debug_read_action(self, action):
        self._create_token("mock_token", TokenPermissionType.MOCK.value)
        view = DebugViewSet()
        view.action = action

        assert self.permission.has_permission(self._request("mock_token"), view) is True

    @pytest.mark.parametrize("action", ["global_run", "reset", "terminate", "step_run", "node_mock", "context_var"])
    def test_view_token_cannot_access_debug_write_action(self, action):
        self._create_token("view_token", TokenPermissionType.VIEW.value)
        view = DebugViewSet()
        view.action = action

        assert self.permission.has_permission(self._request("view_token"), view) is False

    def test_mock_token_cannot_access_another_template(self):
        self._create_token("other_template_token", TokenPermissionType.MOCK.value, resource_id="408")
        view = DebugViewSet()
        view.action = "context"

        assert self.permission.has_permission(self._request("other_template_token"), view) is False

    def test_debug_service_rejects_template_from_other_space(self):
        """请求空间与模板归属不一致时，不能构造调试服务。"""
        snapshot = TemplateSnapshot.objects.create(template_id=0, data={}, md5sum="", version="v1")
        template = Template.objects.create(name="other-space", space_id=2, snapshot_id=snapshot.id)
        request = self.factory.post("/debug/global_run/", {"space_id": 1, "template_id": template.id}, format="json")
        request.user = MagicMock(username="testuser", is_superuser=False)

        view = DebugViewSet()
        with pytest.raises(PermissionDenied):
            view._build_service(request, template.id)

    def test_scoped_request_rejects_query_body_mismatch(self):
        """query 与 body 指向不同空间/模板时直接拒绝。"""
        request = MagicMock()
        request.query_params = {"space_id": "1", "template_id": "407"}
        request.data = {"space_id": 2, "template_id": 408}

        with pytest.raises(PermissionDenied):
            resolve_scoped_request_data(request)
