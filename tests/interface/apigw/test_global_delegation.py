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
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, TestCase, override_settings
from django.urls import resolve
from requests import Response

from bkflow.permission.models import Token
from bkflow.space.models import Space
from bkflow.template.models import Template


@override_settings(
    BK_APIGW_REQUIRE_EXEMPT=False,
    ENABLE_MULTI_TENANT_MODE=True,
    TOKEN_COMPOSITE_ENABLED=True,
    BK_API_URL_TMPL="https://gateway.example.test/api/{api_name}",
    BK_APIGW_STAGE_NAME="stage",
    BK_APP_CODE="test-flow",
    BK_APP_SECRET="dummy",
)
class TestGlobalTokenDelegation(TestCase):
    """模拟用户目录和 Engine，使用真实网关装饰器、SDK 请求构造及票据服务。"""

    @classmethod
    def setUpTestData(cls):
        """创建绑定全租户应用的公共空间。"""
        cls.space = Space.objects.create(
            name="global", app_code="bound", tenant_mode="global", tenant_id="system", platform_url="https://test"
        )

    def setUp(self):
        """仅拦截目录网络出口和 Engine 查询。"""
        self.send = self._mock("requests.sessions.Session.send")
        self.engine = self._mock("bkflow.apigw.serializers.token.TaskComponentClient")
        self.task = {"id": 123, "space_id": self.space.pk, "tenant_id": "a"}
        self.page = {"result": True, "data": {"count": 1, "results": [self.task]}}
        self.engine.return_value.task_list.return_value = self.page
        self.user = {"tenant_id": "a", "bk_username": "bob", "status": "enabled"}
        self.grant = {"resource_type": "TASK", "resource_id": "123", "permission_type": "OPERATE"}
        self._directory({"data": self.user})

    def _mock(self, target):
        patcher = patch(target)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _directory(self, body, status=200):
        response = Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        self.send.return_value = response

    def _apply(self, *, tenant="a", user="bob", app="bound", grants=None, actor_tenant=None):
        path = f"/apigw/space/{self.space.pk}/apply_token_by_app/"
        body = {"user": user, **(self.grant if grants is None else {"grants": grants})}
        request = RequestFactory().post(path, body, content_type="application/json", HTTP_X_BK_TENANT_ID=tenant)
        identity = dict(verified=True, bk_app_code=app, tenant_mode="global", tenant_id="")
        request.app = SimpleNamespace(**identity)
        request.jwt = SimpleNamespace(payload={"app": identity})
        if actor_tenant:
            request.jwt.payload["user"] = {"verified": True, "tenant_id": actor_tenant, "username": "alice"}
        match = resolve(path)
        return match.func(request, **match.kwargs)

    def test_verified_target_and_reuse(self):
        """可为同租户他人授权，复用前仍检查目录，票据不可跨人或跨租户使用。"""
        single = json.loads(self._apply(actor_tenant="a").content)["data"]
        composite = json.loads(self._apply(grants=[self.grant]).content)["data"]
        self.assertEqual(single["user"], "bob")
        self.assertEqual(single["token"], composite["token"])
        self.assertEqual(self.send.call_count, 2)
        prepared = self.send.call_args.args[0]
        self.assertEqual(prepared.url, "https://gateway.example.test/api/bk-user/stage/api/v3/open/tenant/users/bob/")
        self.assertEqual(prepared.headers["X-Bk-Tenant-Id"], "a")
        self.assertFalse(self.send.call_args.kwargs["allow_redirects"])
        self.assertTrue(self.send.call_args.kwargs["verify"])
        self.engine.assert_called_with(space_id=str(self.space.pk), tenant_id="a")
        self.assertEqual(Token.objects.get().tenant_id, "a")
        for user, tenant, expected in (("bob", "a", True), ("alice", "a", False), ("bob", "b", False)):
            self.assertEqual(
                Token.verify(self.space.pk, user, "TASK", "123", "OPERATE", single["token"], tenant_id=tenant),
                expected,
            )
        expiry = Token.objects.get().expired_time
        self._directory({"data": {**self.user, "status": "disabled"}})
        self.assertEqual(self._apply().status_code, 403)
        self.assertEqual(Token.objects.get().expired_time, expiry)

    def test_reject_unverified_target(self):
        """跨租户、停用、过期、身份错配及不完整响应都拒绝，不能透露目标是否存在。"""
        outcomes = set()
        for change in ({"tenant_id": "b"}, {"status": "expired"}, {"status": "disabled"}, {"bk_username": "eve"}):
            self._directory({"data": {**self.user, **change}})
            response = self._apply()
            self.assertEqual(response.status_code, 403)
            outcomes.add(json.loads(response.content)["message"])
        for body in (
            {},
            {"data": []},
            {"data": {"tenant_id": "a", "bk_username": "bob"}},
            {"result": False, "data": self.user},
            {"code": 500, "data": self.user},
        ):
            self._directory(body)
            response = self._apply(grants=[self.grant])
            self.assertEqual(response.status_code, 403)
            outcomes.add(json.loads(response.content)["message"])
        self.assertEqual(len(outcomes), 1)
        self.engine.assert_not_called()
        self.assertFalse(Token.objects.exists())

    def test_directory_unavailable(self):
        """目录故障或重定向时不签发且不暴露内部错误。"""
        for status in (302, 403, 404, 503):
            self._directory({"data": self.user}, status)
            self.assertEqual(self._apply().status_code, 403)
        self.send.side_effect = TimeoutError("directory-internal-error")
        response = self._apply()
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b"directory-internal-error", response.content)
        self.engine.assert_not_called()
        self.assertFalse(Token.objects.exists())

    def test_reject_before_lookup(self):
        """身份冲突、未绑定应用和非法路径不能触发目录查询。"""
        for options in ({"app": "other"}, {"actor_tenant": "b"}, {"user": "../another"}, {"user": ".."}):
            self.assertEqual(self._apply(**options).status_code, 403)
        self.send.assert_not_called()
        self.engine.assert_not_called()
        self.assertFalse(Token.objects.exists())

    def test_mixed_resources_denied(self):
        """目标用户合法也不得替越界任务签发组合票据。"""
        self.engine.return_value.task_list.side_effect = [
            self.page,
            {"result": True, "data": {"count": 0}},
        ]
        response = self._apply(grants=[self.grant, {**self.grant, "resource_id": "124"}])
        self.assertEqual(json.loads(response.content)["code"], "not_found")
        self.assertFalse(Token.objects.exists())

    def test_target_and_task_must_both_match(self):
        """即使目录确认用户有效，错误的任务、空间或租户也不能获得授权。"""
        for change in ({"id": 124}, {"space_id": self.space.pk + 1}, {"tenant_id": "b"}):
            self.page["data"]["results"] = [{**self.task, **change}]
            self.assertEqual(json.loads(self._apply().content)["code"], "not_found")
        self.engine.return_value.task_list.return_value = {"result": False, "code": 500}
        self.assertEqual(json.loads(self._apply().content)["code"], 500)
        self.assertFalse(Token.objects.exists())

    def test_two_request_tenants(self):
        """不同请求租户的任务可以分别授权，但不允许交叉指定用户或任务。"""
        self.assertTrue(json.loads(self._apply().content)["result"])
        self.assertEqual(self._apply(tenant="b").status_code, 403)
        self._directory({"data": {**self.user, "tenant_id": "b", "bk_username": "carol"}})
        self.assertEqual(self._apply(user="carol").status_code, 403)
        self.assertEqual(json.loads(self._apply(tenant="b", user="carol").content)["code"], "not_found")
        self.task.update(id=456, tenant_id="b")
        self.grant.update(resource_id="456")
        self.assertTrue(json.loads(self._apply(tenant="b", user="carol").content)["result"])
        self.assertEqual(set(Token.objects.values_list("tenant_id", "user")), {("a", "bob"), ("b", "carol")})

    @patch("bkflow.template.tenant.has_readable_published_snapshot", return_value=True)
    def test_shared_template_read_only(self, published):
        """代申请仍限制共享正式模板只读，组合中的写授权导致整组拒绝。"""
        template = Template.objects.create(space_id=self.space.pk, name="S", tenant_id="system", snapshot_id=1)
        self.grant = {"resource_type": "TEMPLATE", "resource_id": str(template.pk), "permission_type": "VIEW"}
        for action in ("EDIT", "MOCK"):
            response = self._apply(grants=[self.grant, {**self.grant, "permission_type": action}])
            self.assertEqual(response.status_code, 403)
        self.assertFalse(Token.objects.exists())
        self.assertTrue(json.loads(self._apply().content)["result"])
        self.assertTrue(published.called)
        self.assertEqual(Token.objects.get().tenant_id, "a")
