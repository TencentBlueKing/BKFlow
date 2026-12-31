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

from bkflow.apigw.utils import global_task_result
from bkflow.space.models import Space
from bkflow.template.models import Template, TemplateSnapshot
from bkflow.utils.pipeline import build_default_pipeline_tree


@override_settings(ENABLE_MULTI_TENANT_MODE=True, BK_APIGW_REQUIRE_EXEMPT=False)
class TestGlobalTaskResponses(TestCase):
    """验证已绑定应用在全租户空间的查询与操作响应。"""

    @classmethod
    def setUpTestData(cls):
        """准备仅归属 system 的空间，业务请求来自 a。"""
        cls.space = Space.objects.create(
            name="global", app_code="bound", tenant_mode="global", tenant_id="system", platform_url="https://test"
        )

    def _request(self, action):
        root = f"/apigw/space/{self.space.pk}"
        path = f"{root}/task/123/{action}/"
        factory = RequestFactory()
        if action == "create_task":
            path = f"{root}/create_task/"
            req = factory.post(path, {"creator": "alice", "template_id": 123}, content_type="application/json")
        elif action.startswith("operate_task/"):
            req = factory.post(path, {"operator": "alice"}, content_type="application/json")
        else:
            req = factory.get(path)
        return json.loads(self._dispatch(req).content)

    def _dispatch(
        self,
        req,
        *,
        app_code="bound",
        verified=True,
        username="alice",
        app_tenant_mode="global",
        app_tenant_id="",
    ):
        """通过实际路由及装饰器校验模拟网关身份。"""
        req.META["HTTP_X_BK_TENANT_ID"] = "a"
        app = dict(verified=True, bk_app_code=app_code, tenant_mode=app_tenant_mode, tenant_id=app_tenant_id)
        user = dict(verified=verified, username="alice", tenant_id="a")
        req.app = SimpleNamespace(**app)
        req.jwt = SimpleNamespace(payload={"app": app, "user": user})
        req.user = SimpleNamespace(username=username, tenant_id="a", is_authenticated=verified, is_active=True)
        req.trace_id = "test-trace"
        match = req.resolver_match = resolve(req.path)
        return match.func(req, **match.kwargs)

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_gateway_identity_rejected_before_task_lookup(self, client):
        """绑定不符、用户未验证、登录身份冲突及操作人不符均在归属查询前拒绝。"""
        url = f"/apigw/space/{self.space.pk}/task/123/operate_task/start/"
        for operator, identity in (
            ("alice", {"app_code": "unbound"}),
            ("alice", {"verified": False}),
            ("alice", {"username": "bob"}),
            ("bob", {}),
        ):
            with self.subTest(operator=operator, identity=identity):
                req = RequestFactory().post(url, {"operator": operator}, content_type="application/json")
                response = self._dispatch(req, **identity)
                self.assertEqual(response.status_code, 403)
                body = json.loads(response.content)
                self.assertEqual(body["code"], 403)
                self.assertIs(body["result"], False)
                self.assertIsNone(body["data"])
                self.assertNotIn("unbound", body["message"])
        client.assert_not_called()

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_single_keeps_application_only_operation(self, client):
        """多租户环境中 single 的绑定应用仍可在本租户发起操作。"""
        space = Space.objects.create(name="single", app_code="bound", tenant_mode="single", tenant_id="a")
        url = f"/apigw/space/{space.pk}/task/123/operate_task/start/"
        req = RequestFactory().post(url, {"operator": "bob"}, content_type="application/json")
        client.return_value.operate_task.return_value = {"result": True}
        response = self._dispatch(req, verified=False)
        self.assertTrue(json.loads(response.content)["result"])
        client.return_value.operate_task.assert_called_once()

    def test_unbound_app_is_rejected_across_task_endpoints(self):
        """应用绑定校验异常在任务与票据入口均应返回 HTTP 403。"""
        base = f"/apigw/space/{self.space.pk}"
        factory = RequestFactory()
        for req in (
            factory.post(f"{base}/create_task/"),
            factory.post(f"{base}/apply_token/"),
            factory.post(f"{base}/task/123/node/n1/operate_node/retry/"),
            factory.get(f"{base}/task/123/get_task_detail/"),
            factory.get(f"{base}/task/123/get_task_states/"),
        ):
            with self.subTest(path=req.path):
                response = self._dispatch(req, app_code="unbound")
                self.assertEqual(response.status_code, 403)
                self.assertEqual(json.loads(response.content)["code"], 403)

    def _bound_template(self):
        """建立真实的已发布模板以验证应用绑定。"""
        snapshot = TemplateSnapshot.create_snapshot(build_default_pipeline_tree(), "alice", "1.0.0")
        template = Template.objects.create(
            space_id=self.space.pk, tenant_id="a", snapshot_id=snapshot.pk, name="test", bk_app_code="bound"
        )
        snapshot.template_id = template.pk
        snapshot.save(update_fields=["template_id"])
        return template

    @patch("bkflow.apigw.views.operate_task_by_app.TaskComponentClient")
    @patch("bkflow.apigw.decorators.TaskComponentClient")
    def test_by_app_identity_denied_before_dispatch(self, lookup, client):
        """归属定位成功后仍需验证绑定应用及用户，拒绝时不得转发操作。"""
        template = self._bound_template()
        lookup.return_value.resolve_task_attribution.return_value = {
            "result": True,
            "data": {"id": 123, "tenant_id": "a", "space_id": self.space.pk, "template_id": template.pk},
        }
        for path in (
            f"/apigw/template/{template.pk}/create_task_by_app/",
            "/apigw/task/123/operate_task_by_app/start/",
        ):
            with self.subTest(path=path):
                req = RequestFactory().post(path, {}, content_type="application/json")
                response = self._dispatch(req, verified=False)
                self.assertEqual(response.status_code, 403)
                self.assertIsNone(json.loads(response.content)["data"])
        client.assert_not_called()

    @patch("bkflow.apigw.views.create_task_by_app.event_broadcast_signal.send")
    @patch("bkflow.apigw.views.create_task_by_app.TaskComponentClient")
    @patch("bkflow.apigw.views.create_task.TaskComponentClient")
    def test_creation_failure_skips_event(self, standard, by_app, broadcast):
        """即使失败响应携带任务字段也不能通知创建成功，内部错误信息须脱敏。"""
        template = self._bound_template()
        data = {"id": 123, "name": "test", "template_id": template.pk, "parameters": {}}
        for url, client, payload in (
            (f"/apigw/template/{template.pk}/create_task_by_app/", by_app, {}),
            (f"/apigw/space/{self.space.pk}/create_task/", standard, {"creator": "alice", "template_id": template.pk}),
        ):
            with self.subTest(url=url):
                client.return_value.create_task.return_value = {
                    "result": False,
                    "data": data,
                    "message": "internal",
                    "error_type": "http",
                }
                req = RequestFactory().post(url, payload, content_type="application/json")
                body = json.loads(self._dispatch(req).content)
                client.return_value.create_task.assert_called_once()
                broadcast.assert_not_called()
                self.assertIs(body["result"], False)
                self.assertIsNone(body["data"])
                self.assertNotIn("internal", str(body))

    @patch("bkflow.apigw.views.create_task.TaskComponentClient")
    def test_invisible_template(self, client):
        """不可见模板和没有正式版的模板统一拒绝，不下发任务。"""
        missing = self._request("create_task")
        with patch("bkflow.apigw.views.create_task.get_readable_template") as get_template:
            get_template.return_value.has_published_version.return_value = False
            self.assertEqual(self._request("create_task"), missing)
        self.assertEqual(missing["code"], "not_found")
        self.assertIsNone(missing["data"])
        client.assert_not_called()

    @patch("bkflow.apigw.views.get_task_states.TaskComponentClient")
    @patch("bkflow.apigw.views.get_task_detail.TaskComponentClient")
    def test_invisible_task(self, detail, states):
        """详情与状态的拒绝响应一致，无模型名及任务内容。"""
        failure = {"result": False, "code": "not_found", "data": {"detail": "TaskInstance"}, "message": "TaskInstance"}
        detail.return_value.get_task_detail.return_value = failure
        states.return_value.get_task_states.return_value = failure
        result = self._request("get_task_detail")
        self.assertEqual(result, self._request("get_task_states"))
        self.assertEqual(result["code"], "not_found")
        self.assertIsNone(result["data"])
        self.assertNotIn("TaskInstance", str(result))

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_denied_operations_have_no_side_effects(self, client):
        """找不到任务或返回了错误归属时不得执行任何有效操作。"""
        engine = client.return_value
        for attribution in (
            {"result": False, "status_code": 404, "error_type": "http", "message": "internal"},
            {"result": True, "data": {"tenant_id": "b", "space_id": self.space.pk, "id": 123}},
        ):
            engine.resolve_task_attribution.return_value = attribution
            for action in ("start", "pause", "resume", "revoke"):
                result = self._request("operate_task/" + action)
                self.assertEqual(result["code"], "not_found")
                self.assertNotIn("internal", str(result))
        engine.operate_task.assert_not_called()

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_bad_action_and_downstream_failure(self, client):
        """非法动作不会下发，实际服务错误保留追踪标识并去除内部地址。"""
        result = self._request("operate_task/invalid")
        self.assertEqual(result["code"], 400)
        client.assert_not_called()
        engine = client.return_value
        engine.resolve_task_attribution.return_value = {
            "result": True, "data": {"tenant_id": "a", "space_id": self.space.pk, "id": 123}
        }
        engine.operate_task.return_value = {"result": False, "error_type": "http", "message": "internal"}
        result = self._request("operate_task/pause")
        self.assertEqual(result["code"], 500)
        self.assertEqual(result["trace_id"], "test-trace")
        self.assertNotIn("internal", str(result))
        engine.operate_task.return_value = {"result": True, "data": None}
        self.assertTrue(self._request("operate_task/pause")["result"])

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_downstream_business_failure_is_sanitized(self, client):
        """Engine 返回无 error_type/exc 标记的业务失败时，不得透传业务 data 与原始 message。"""
        engine = client.return_value
        engine.resolve_task_attribution.return_value = {
            "result": True, "data": {"tenant_id": "a", "space_id": self.space.pk, "id": 123}
        }
        engine.operate_task.return_value = {
            "result": False,
            "data": {"id": 123, "name": "secret-business-data"},
            "message": "internal http://engine.internal/models TaskInstance Traceback",
            "code": 400,
        }
        result = self._request("operate_task/pause")
        self.assertIs(result["result"], False)
        self.assertIsNone(result["data"])
        self.assertEqual(result["code"], 500)
        self.assertNotIn("secret-business-data", str(result))
        self.assertNotIn("engine.internal", str(result))
        self.assertNotIn("TaskInstance", str(result))

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_node_invalid_action_rejected_before_engine(self, client):
        """全租户非法节点动作在身份校验后、下发 Engine 前按业务码 400 拒绝。"""
        url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/invalid/"
        req = RequestFactory().post(url, {"operator": "alice"}, content_type="application/json")
        response = self._dispatch(req)
        body = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertIs(body["result"], False)
        self.assertEqual(body["code"], 400)
        self.assertIsNone(body["data"])
        self.assertEqual(json.loads(body["message"])["operation"], "不支持的任务操作")
        client.assert_not_called()

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_valid_node_action_forwarded(self, client):
        """全租户合法节点动作保持原转发行为。"""
        client.return_value.node_operate.return_value = {"result": True, "data": None, "message": "success"}
        url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/retry/"
        req = RequestFactory().post(url, {"operator": "alice"}, content_type="application/json")
        body = json.loads(self._dispatch(req).content)
        self.assertIs(body["result"], True)
        client.return_value.node_operate.assert_called_once_with("123", "n1", "retry", {"operator": "alice"})

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_node_identity_failure_precedes_action_validation(self, client):
        """身份校验失败仍优先返回 403，不暴露动作校验结果。"""
        url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/invalid/"
        req = RequestFactory().post(url, {"operator": "alice"}, content_type="application/json")
        response = self._dispatch(req, verified=False)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(json.loads(response.content)["code"], 403)
        client.assert_not_called()

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_finished_task_pause_returns_state_business_error(self, client):
        """已结束任务暂停按稳定错误码映射为脱敏业务错误，不透传异常细节。"""
        engine = client.return_value
        engine.resolve_task_attribution.return_value = {
            "result": True, "data": {"tenant_id": "a", "space_id": self.space.pk, "id": 123}
        }
        engine.operate_task.return_value = {
            "result": False,
            "data": {"id": 123, "name": "secret-business-data"},
            "message": "task operation error: state transition FINISHED -> SUSPENDED http://engine.internal",
            "exc": "InvalidOperationError",
            "exc_trace": "Traceback (most recent call last): TaskInstance",
            "error_code": "task_state_not_allowed",
        }
        result = self._request("operate_task/pause")
        self.assertIs(result["result"], False)
        self.assertIsNone(result["data"])
        self.assertEqual(result["code"], 400)
        self.assertEqual(result["message"], "当前任务状态不允许该操作")
        self.assertEqual(result["trace_id"], "test-trace")
        self.assertNotIn("secret-business-data", str(result))
        self.assertNotIn("engine.internal", str(result))
        self.assertNotIn("Traceback", str(result))

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_unknown_business_error_code_stays_sanitized(self, client):
        """未识别的机器标识仍按未知故障脱敏，不能借 error_code 透传业务信息。"""
        engine = client.return_value
        engine.resolve_task_attribution.return_value = {
            "result": True, "data": {"tenant_id": "a", "space_id": self.space.pk, "id": 123}
        }
        engine.operate_task.return_value = {
            "result": False,
            "data": None,
            "message": "internal http://engine.internal",
            "error_code": "unknown_error",
        }
        result = self._request("operate_task/pause")
        self.assertIs(result["result"], False)
        self.assertIsNone(result["data"])
        self.assertEqual(result["code"], 500)
        self.assertEqual(result["trace_id"], "test-trace")
        self.assertNotIn("engine.internal", str(result))

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_upstream_fault_shapes_are_sanitized(self, client):
        """超时、空响应、非 JSON 与异常形态均统一脱敏为 500 并保留 trace_id。"""
        engine = client.return_value
        engine.resolve_task_attribution.return_value = {
            "result": True, "data": {"tenant_id": "a", "space_id": self.space.pk, "id": 123}
        }
        failures = (
            {
                "result": False,
                "message": "Request API error, exception: Timeout http://engine.internal",
                "error_type": "request",
                "retryable": True,
            },
            {"result": False, "message": "API return is not a valid json", "error_type": "invalid_response"},
            {
                "result": False,
                "message": "Request API error, status_code: 500, url: http://engine.internal",
                "error_type": "http",
                "status_code": 500,
            },
            None,
            "not-a-dict",
        )
        for failure in failures:
            with self.subTest(failure=failure):
                engine.operate_task.return_value = failure
                result = self._request("operate_task/pause")
                self.assertIs(result["result"], False)
                self.assertEqual(result["code"], 500)
                self.assertIsNone(result["data"])
                self.assertEqual(result["trace_id"], "test-trace")
                self.assertNotIn("engine.internal", str(result))
                self.assertNotIn("Timeout", str(result))

    @patch("bkflow.apigw.views.get_task_states.TaskComponentClient")
    def test_states_downstream_business_failure_is_sanitized(self, client):
        """状态查询同样不向 global 调用方透传 Engine 业务数据与原始 message。"""
        client.return_value.get_task_states.return_value = {
            "result": False,
            "data": {"state": "RUNNING", "internal": "secret"},
            "message": "task state unavailable with internal detail http://engine.internal",
        }
        result = self._request("get_task_states")
        self.assertIs(result["result"], False)
        self.assertIsNone(result["data"])
        self.assertNotIn("RUNNING", str(result))
        self.assertNotIn("engine.internal", str(result))

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_node_business_error_uses_accurate_node_message(self, client):
        """节点能力/类型拒绝映射为节点语义文案，不误报为任务状态错误。"""
        client.return_value.node_operate.return_value = {
            "result": False,
            "data": None,
            "message": "fail",
            "exc": "InvalidOperationError",
            "exc_trace": "Traceback",
            "error_code": "node_operation_not_allowed",
        }
        url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/retry/"
        req = RequestFactory().post(url, {"operator": "alice"}, content_type="application/json")
        body = json.loads(self._dispatch(req).content)
        self.assertEqual(body["code"], 400)
        self.assertEqual(body["message"], "当前节点状态或类型不允许该操作")
        self.assertNotIn("error_code", body)
        self.assertNotIn("Traceback", str(body))

    @patch("bkflow.apigw.views.get_task_states.TaskComponentClient")
    def test_global_success_and_state_query_hide_internal_error_code(self, client):
        """global 成功响应与状态查询不得暴露内部错误码字段。"""
        client.return_value.get_task_states.return_value = {
            "result": True,
            "data": {"state": "RUNNING"},
            "error_code": "internal_marker",
        }
        result = self._request("get_task_states")
        self.assertIs(result["result"], True)
        self.assertEqual(result["data"]["state"], "RUNNING")
        self.assertNotIn("error_code", result)

    def test_single_space_in_multitenant_keeps_legacy_fields(self):
        """开启多租户的 single 空间保持旧协议字段，不暴露内部错误码。"""
        single = Space.objects.create(
            name="single-mt", app_code="bound", tenant_mode="single", tenant_id="a", platform_url="https://test"
        )
        request = RequestFactory().post("/", {}, content_type="application/json")
        request.verified_gateway_space = single
        result = global_task_result(
            request,
            {
                "result": False,
                "data": None,
                "message": "fail",
                "exc": None,
                "exc_trace": None,
                "error_code": "task_state_not_allowed",
            },
        )
        self.assertIs(result["result"], False)
        self.assertEqual(result["message"], "fail")
        self.assertIsNone(result["data"])
        self.assertNotIn("error_code", result)
        success = global_task_result(request, {"result": True, "data": {"state": "RUNNING"}, "error_code": "internal"})
        self.assertNotIn("error_code", success)

    @patch("bkflow.apigw.views.operate_task.TaskComponentClient")
    def test_single_space_endpoint_keeps_legacy_fields(self, client):
        """开启多租户时 single 空间端点响应保持旧字段并剥离内部错误码。"""
        single = Space.objects.create(
            name="single-endpoint", app_code="bound", tenant_mode="single", tenant_id="a", platform_url="https://test"
        )
        client.return_value.operate_task.return_value = {
            "result": False,
            "data": None,
            "message": "fail",
            "exc": None,
            "exc_trace": None,
            "error_code": "task_state_not_allowed",
        }
        url = f"/apigw/space/{single.pk}/task/123/operate_task/pause/"
        req = RequestFactory().post(url, {"operator": "alice"}, content_type="application/json")
        response = self._dispatch(req, app_tenant_mode="single", app_tenant_id="a")
        body = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertIs(body["result"], False)
        self.assertEqual(body["message"], "fail")
        self.assertIsNone(body["data"])
        self.assertNotIn("error_code", body)
        self.assertEqual(body["trace_id"], "test-trace")

    @override_settings(ENABLE_MULTI_TENANT_MODE=False)
    def test_closed_multitenant_response_strips_internal_error_code(self):
        """关闭多租户时响应保持旧字段，不暴露内部错误码。"""
        request = RequestFactory().post("/", {}, content_type="application/json")
        result = global_task_result(
            request,
            {
                "result": False,
                "data": None,
                "message": "fail",
                "exc": None,
                "exc_trace": None,
                "error_code": "task_state_not_allowed",
            },
        )
        self.assertEqual(result["message"], "fail")
        self.assertIsNone(result["data"])
        self.assertNotIn("error_code", result)

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_skip_exg_requires_flow_id(self, client):
        """global skip_exg 缺少 flow_id 时返回业务 400 且不下发 Engine。"""
        url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/skip_exg/"
        req = RequestFactory().post(url, {"operator": "alice"}, content_type="application/json")
        response = self._dispatch(req)
        body = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["code"], 400)
        self.assertIsNone(body["data"])
        self.assertIn("flow_id", body["message"])
        client.assert_not_called()

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_skip_cpg_requires_flow_ids_and_converge_gateway_id(self, client):
        """global skip_cpg 缺少任一必填参数时返回业务 400 且不下发 Engine。"""
        url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/skip_cpg/"
        cases = (
            ({"operator": "alice"}, "flow_ids"),
            ({"operator": "alice", "flow_ids": ["flow_1"]}, "converge_gateway_id"),
        )
        for payload, missing_field in cases:
            with self.subTest(missing=missing_field):
                req = RequestFactory().post(url, payload, content_type="application/json")
                response = self._dispatch(req)
                body = json.loads(response.content)
                self.assertEqual(body["code"], 400)
                self.assertIsNone(body["data"])
                self.assertIn(missing_field, body["message"])
        client.assert_not_called()

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_skip_gateway_params_forwarded(self, client):
        """补齐参数后按原样透传至 Engine 节点操作。"""
        client.return_value.node_operate.return_value = {"result": True, "data": None, "message": "success"}
        cases = (
            ("skip_exg", {"operator": "alice", "flow_id": "flow_1"}),
            (
                "skip_cpg",
                {"operator": "alice", "flow_ids": ["flow_1", "flow_2"], "converge_gateway_id": "gw_1"},
            ),
        )
        for operation, payload in cases:
            with self.subTest(operation=operation):
                url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/{operation}/"
                req = RequestFactory().post(url, payload, content_type="application/json")
                body = json.loads(self._dispatch(req).content)
                self.assertIs(body["result"], True)
                client.return_value.node_operate.assert_called_with("123", "n1", operation, payload)

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_skip_gateway_rejects_non_string_flow_ids(self, client):
        """global 跳过网关动作拒绝非字符串类型的出线 ID，不下发 Engine。"""
        cases = (
            ("skip_exg", {"operator": "alice", "flow_id": 7}),
            ("skip_cpg", {"operator": "alice", "flow_ids": [7], "converge_gateway_id": "gw_1"}),
            ("skip_cpg", {"operator": "alice", "flow_ids": ["flow_1"], "converge_gateway_id": 7}),
        )
        for operation, payload in cases:
            with self.subTest(operation=operation, payload=payload):
                url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/{operation}/"
                req = RequestFactory().post(url, payload, content_type="application/json")
                body = json.loads(self._dispatch(req).content)
                self.assertEqual(body["code"], 400)
                self.assertIsNone(body["data"])
        client.assert_not_called()

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_skip_gateway_forwards_normalized_flow_ids(self, client):
        """字符串出线 ID 去除首尾空白后按规范化值转发。"""
        client.return_value.node_operate.return_value = {"result": True, "data": None, "message": "success"}
        cases = (
            ("skip_exg", {"operator": "alice", "flow_id": " flow_1 "}, {"flow_id": "flow_1"}),
            (
                "skip_cpg",
                {"operator": "alice", "flow_ids": [" flow_1 ", "flow_2"], "converge_gateway_id": " gw_1 "},
                {"flow_ids": ["flow_1", "flow_2"], "converge_gateway_id": "gw_1"},
            ),
        )
        for operation, payload, expected in cases:
            with self.subTest(operation=operation):
                url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/{operation}/"
                req = RequestFactory().post(url, payload, content_type="application/json")
                body = json.loads(self._dispatch(req).content)
                self.assertIs(body["result"], True)
                expected_payload = {**payload, **expected}
                client.return_value.node_operate.assert_called_with("123", "n1", operation, expected_payload)

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_unknown_node_flow_maps_to_business_error(self, client):
        """节点出线不存在或不属于当前节点返回业务 400 与中性文案。"""
        client.return_value.node_operate.return_value = {
            "result": False,
            "data": None,
            "message": "invalid node flow",
            "error_code": "node_flow_invalid",
        }
        url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/skip_exg/"
        req = RequestFactory().post(url, {"operator": "alice", "flow_id": "flow_x"}, content_type="application/json")
        body = json.loads(self._dispatch(req).content)
        self.assertEqual(body["code"], 400)
        self.assertEqual(body["message"], "指定的节点出线不存在或不属于当前节点")
        self.assertIsNone(body["data"])
        self.assertNotIn("error_code", body)

    @patch("bkflow.apigw.views.operate_task_node.TaskComponentClient")
    def test_mismatched_converge_gateway_maps_to_business_error(self, client):
        """汇聚节点与当前节点配置不匹配时返回独立业务 400 文案。"""
        client.return_value.node_operate.return_value = {
            "result": False,
            "data": None,
            "message": "invalid converge gateway",
            "error_code": "node_converge_invalid",
        }
        url = f"/apigw/space/{self.space.pk}/task/123/node/n1/operate_node/skip_cpg/"
        body_payload = {
            "operator": "alice",
            "flow_ids": ["flow_1"],
            "converge_gateway_id": "wrong_gateway",
        }
        req = RequestFactory().post(url, body_payload, content_type="application/json")
        body = json.loads(self._dispatch(req).content)
        self.assertEqual(body["code"], 400)
        self.assertEqual(body["message"], "指定的汇聚网关与当前节点不匹配")
        self.assertIsNone(body["data"])
        self.assertNotIn("error_code", body)

    def test_generic_exception_is_sanitized_for_global(self):
        """global 请求的未识别异常不向调用方透传原始异常消息。"""
        url = f"/apigw/space/{self.space.pk}/task/123/operate_task/start/"
        req = RequestFactory().post(url, "not-json", content_type="application/json")
        response = self._dispatch(req)
        body = json.loads(response.content)
        self.assertIs(body["result"], False)
        self.assertEqual(body["code"], 500)
        self.assertIsNone(body["data"])
        self.assertNotIn("Expecting", body["message"])
        self.assertNotIn("json", body["message"].lower())
