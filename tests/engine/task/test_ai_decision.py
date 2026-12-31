"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import json
from datetime import timedelta
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.utils import timezone
from pipeline.exceptions import PipelineException
from pipeline.parser.utils import replace_all_id

from bkflow.ai_decision.graph import CODE, ROUTES, bindings, compile_tree, fold
from bkflow.ai_decision.inference import available, parse, request_text, result_for
from bkflow.pipeline_validate.validators.general import SchemaValidator
from bkflow.pipeline_web.parser.format import format_web_data_to_pipeline
from bkflow.task.decision import prepare_mock, project_states, retry_target
from bkflow.template.debug.gateway import evaluate_gateway
from bkflow.utils.crypt import BaseCrypt
from tests.decision_canvas import canvas


@pytest.mark.parametrize("lang", ["boolrule", "FEEL", "MAKO"])
def test_roundtrip(lang):
    raw = canvas(lang)
    tree = compile_tree(raw)
    assert raw == canvas(lang)
    valid = SchemaValidator.validate(tree)
    assert valid.is_valid, valid.error
    replace_all_id(tree)
    node, route, gate = next(bindings(tree))
    assert node != "d"
    formatted = format_web_data_to_pipeline(tree)
    assert formatted["activities"][node]["component"]["global_outputs"]["route_key"] == gate["decision_var"]
    for key in ["deploy", "capacity", "review"]:
        result = evaluate_gateway(tree, route, {gate["decision_var"]: key})
        (flow,) = result["selected_flow_ids"]
        assert gate["conditions"][flow]["decision_key"] == key
    view = fold(tree)
    assert route not in view["gateways"] and node not in view["activities"]
    assert all(view["flows"][f]["source"] == node for f in gate["outgoing"])
    assert gate["decision_var"] not in view["constants"]


def test_single_business_branch():
    raw = canvas(keys=("deploy", "review"))
    gateway = raw["gateways"]["d"]
    spec = gateway[CODE]
    spec["branches"][1]["name"] = gateway["conditions"]["toreview"]["name"] = "继续观察"
    prompt = request_text(spec, {"alarm": "未知"})
    assert [b["key"] for b in json.loads(prompt.split("\n")[-1])["choices"]] == ["deploy"]
    tree = compile_tree(raw)
    assert SchemaValidator.validate(tree).is_valid
    _, route, gate = next(bindings(tree))
    for outcome, selected, expected in [("selected", "deploy", "deploy"), ("abstained", None, "review")]:
        response = dict(outcome=outcome, selected_branch=selected, reason="分析结果", evidence=["alarm"])
        result = parse(spec, json.dumps(response))
        assert result["decision_status"] == outcome
        routed = evaluate_gateway(tree, route, {gate["decision_var"]: result["route_key"]})
        assert routed["selected_flow_ids"] == ["to" + expected]
    assert fold(tree)["gateways"]["d"]["conditions"]["toreview"]["name"] == "继续观察"


def test_branch_limits():
    business = [f"b{i}" for i in range(20)]
    compile_tree(canvas(keys=business[:19] + ["review"]))
    for keys in [["review"], business + ["review"], business[:2]]:
        with pytest.raises(PipelineException):
            compile_tree(canvas(keys=keys))


def test_validation():
    from bkflow.constants import ValidateType
    from bkflow.pipeline_validate.handler import ValidatorHandler

    ValidatorHandler.validate(canvas(), ValidateType.TASK)
    assert compile_tree({"activities": {}, "gateways": {}}) == {"activities": {}, "gateways": {}}


@pytest.mark.parametrize("invalid", ["missing", "duplicate", "secret", "injected", "unbound", "cycle"])
def test_invalid(invalid):
    raw = canvas()
    gate = raw["gateways"]["d"]
    if invalid == "missing":
        gate["outgoing"].pop()
    if invalid == "duplicate":
        gate["conditions"]["todeploy"]["decision_key"] = "review"
    if invalid == "secret":
        raw["constants"]["${alarm}"]["is_sensitive"] = True
    if invalid == "injected":
        gate[CODE]["branches"][0]["key"] = "a' or true"
    if invalid == "unbound":
        raw["activities"]["deploy"]["component"]["code"] = CODE
    if invalid == "cycle":
        raw["flows"]["last"]["target"] = "d"
    with pytest.raises(PipelineException):
        compile_tree(raw)


def test_decision_requires_llm_credentials(settings):
    """插件管理和 BKFlow 的凭证不能开启决策直调。"""
    from bkflow.task.decision import check_ready

    settings.BKFLOW_AI_LLM_URL = ""
    settings.PLUGIN_CATALOG_AI_APP_CODE = "catalog"
    settings.PLUGIN_CATALOG_AI_APP_SECRET = "catalog-secret"
    settings.PLUGIN_CATALOG_AI_USERNAME = "catalog-user"
    settings.BKFLOW_AI_APIGW_URL_TMPL = "https://{api_name}.example.com"
    settings.BKFLOW_AI_APP_CODE = ""
    settings.BKFLOW_AI_APP_SECRET = ""
    assert not available()
    settings.BKFLOW_AI_APP_CODE = "test-agent"
    assert not available()
    settings.BKFLOW_AI_APP_SECRET = "test-secret"
    assert available()
    for space_id in (1, 42):
        check_ready(SimpleNamespace(space_id=space_id, create_method="API"), {"d": "route"})
    settings.BKFLOW_AI_APIGW_URL_TMPL = ""
    assert not available()


def test_response_and_mock():
    tree = compile_tree(canvas())
    node, _, gate = next(bindings(tree))
    spec = gate[CODE]
    obj = {"outcome": "abstained", "reason": "信息不足", "evidence": [], "selected_branch": None}
    assert parse(spec, json.dumps(obj))["route_key"] == "review"
    for key in ("review", "invalid", None):
        with pytest.raises(ValueError):
            parse(spec, json.dumps(dict(obj, outcome="selected", selected_branch=key)))
    with pytest.raises(ValueError):
        request_text(spec, {"alarm": "normal", "other": 1})
    with pytest.raises(ValueError):
        request_text(spec, {"alarm": {"token": "secret"}})
    mock = {"nodes": [node], "outputs": {node: {"selected_branch": "deploy", "route_key": "review"}}}
    prepare_mock(tree, mock)
    assert mock["outputs"][node]["route_key"] == "deploy"


@pytest.mark.parametrize("state,phase", [("RUNNING", "routing"), ("FAILED", "route_failed"), ("FINISHED", "routed")])
def test_projection(state, phase):
    tree = compile_tree(canvas())
    node, route, gate = next(bindings(tree))
    task = projection_task(tree)
    status = {"children": {node: {"state": "FINISHED"}, route: {"state": state, "version": "r1"}}}
    with patch("bkflow.task.decision._evidence", return_value=evidence(node, gate)):
        project_states(task, status)
    assert route not in status["children"]
    info = status["children"][node][CODE]
    assert info["phase"] == phase
    assert info["route_version"] == "r1"
    assert info["selected_flow_ids"] == (["todeploy"] if phase == "routed" else [])
    if state == "FAILED":
        assert info["version"] == "r1" and info["action"] == "retry_route"
        assert info["proposed_branch"] == "deploy" and "selected_branch" not in info


def projection_task(tree):
    node, route, _ = next(bindings(tree))
    return SimpleNamespace(
        extra_info={ROUTES: {node: route}},
        execution_data=tree,
        is_revoked=False,
        is_finished=False,
        is_expired=False,
        instance_id="root",
        space_id=1,
    )


def evidence(node, gate):
    values = result_for(gate[CODE], "deploy")
    return {node: {"status": "finished", "result": values}}, {node: dict(values)}, {gate["decision_var"]: "deploy"}


@pytest.mark.parametrize(
    "case", ["changed", "hidden", "skip", "conflict", "expression", "missing", "paused", "revoked"]
)
def test_no_false_hit(case):
    tree = compile_tree(canvas())
    node, route, gate = next(bindings(tree))
    task = projection_task(tree)
    status = {"children": {node: {"state": "FINISHED"}, route: {"state": "FINISHED", "version": "r1"}}}
    records, outputs, hidden = evidence(node, gate)
    if case == "changed":
        outputs[node]["decision_id"] = "changed"
    elif case == "hidden":
        hidden[gate["decision_var"]] = "review"
    elif case == "skip":
        status["children"][route]["skip"] = True
    elif case == "conflict":
        status["children"][tree["flows"]["toreview"]["target"]] = {"state": "RUNNING"}
    elif case == "expression":
        gate["conditions"]["toreview"]["evaluate"] = "True"
    elif case == "missing":
        outputs.clear()
    else:
        status["children"][route]["state"] = "FAILED"
        status["state"] = "SUSPENDED" if case == "paused" else "REVOKED"
    with patch("bkflow.task.decision._evidence", return_value=(records, outputs, hidden)):
        project_states(task, status)
    info = status["children"][node][CODE]
    assert info["phase"] == {"missing": "syncing", "paused": "paused", "revoked": "revoked"}.get(case, "inconsistent")
    assert not info["selected_flow_ids"] and "action" not in info


def test_retry(mocker):
    tree = compile_tree(canvas())
    node, route, _ = next(bindings(tree))
    task = projection_task(tree)
    mocker.patch("bkflow.task.decision.State.objects.filter").return_value.exists.return_value = True
    mocker.patch("bkflow.task.decision.available", return_value=True)
    info = {"action": "redecide", "version": "a1"}
    mocker.patch(
        "bkflow.task.operations.TaskOperation.get_task_states",
        return_value=SimpleNamespace(result=True, data={"children": {node: {CODE: info}}}),
    )
    params = {"decision_version": "a1", "decision_action": "redecide"}
    assert retry_target(task, node, params) == node
    info.update(action="retry_route", version="g1")
    with pytest.raises(ValueError):
        retry_target(task, node, params)
    params = {"decision_version": "g1", "decision_action": "retry_route"}
    assert retry_target(task, node, params) == route
    with pytest.raises(ValueError):
        retry_target(task, route, params)
    for overrides in [{"decision_version": "g0"}, {"inputs": {"route_key": "review"}}, {"loop": True}]:
        with pytest.raises(ValueError):
            retry_target(task, node, dict(params, **overrides))


def test_legacy_decision_metadata_ignored():
    status = {"children": {"d": {"state": "FAILED"}}}
    project_states(SimpleNamespace(extra_info={CODE: "business metadata"}), status)
    assert status == {"children": {"d": {"state": "FAILED"}}}


@pytest.mark.django_db(transaction=True)
@patch("bkflow.utils.models.BaseSecretField._crypt", BaseCrypt(instance_key="test-only-123456"))
@patch("bkflow.statistics.tasks.task_created_statistics_task.delay")
def test_instance_and_delivery(_stats):
    from pipeline.eri.models import State

    from bkflow.task.decision import enqueue, execute_attempt, poll
    from bkflow.task.models import DecisionAttempt, TaskInstance

    task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=canvas(), executor="runner")
    node, route, _ = next(bindings(task.execution_data))
    assert task.extra_info[ROUTES] == {node: route}
    clone = task.clone("tester")
    new_node, new_route, _ = next(bindings(clone.execution_data))
    assert clone.extra_info[ROUTES] == {new_node: new_route}
    assert new_node != node and new_route != route
    State.objects.create(
        node_id=node, root_id=task.instance_id, parent_id=task.instance_id, version="a1", name="RUNNING"
    )
    with patch("bkflow.task.celery.tasks.run_ai_decision.apply_async") as publish:
        pk = enqueue(task.id, node, {"alarm": "event"})
        assert pk == enqueue(task.id, node, {"alarm": "event"})
        publish.assert_called_once()
    assert json.loads(DecisionAttempt.objects.get(pk=pk).payload) == {"alarm": "event"}
    with patch("bkflow.task.decision.infer", return_value={"route_key": "deploy"}) as call:
        execute_attempt(pk)
        execute_attempt(pk)
        call.assert_called_once()
        assert call.call_args.kwargs == {"username": "runner"}
    assert poll(pk, node).status == "finished"
    assert not DecisionAttempt.objects.get(pk=pk).payload

    # A new version can run. An earlier queued request may no longer call the model.
    State.objects.filter(node_id=node).update(version="a2")
    with patch("bkflow.task.celery.tasks.run_ai_decision.apply_async"):
        stale = enqueue(task.id, node, {"alarm": "event"})
    State.objects.filter(node_id=node).update(version="a3")
    with patch("bkflow.task.decision.infer") as call:
        execute_attempt(stale)
        call.assert_not_called()
    assert poll(stale, node).status == "failed"
    assert not DecisionAttempt.objects.get(pk=stale).payload


@pytest.fixture
def running_decision(transactional_db, mocker):
    """创建可投递的决策节点，隔离统计任务与消息队列。"""
    from pipeline.eri.models import State

    from bkflow.task.models import TaskInstance

    mocker.patch("bkflow.statistics.tasks.task_created_statistics_task.delay")
    mocker.patch("bkflow.utils.models.BaseSecretField._crypt", BaseCrypt(instance_key="test-only-123456"))
    publish = mocker.patch("bkflow.task.celery.tasks.run_ai_decision.apply_async")
    task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=canvas())
    node, _, _ = next(bindings(task.execution_data))
    State.objects.create(
        node_id=node, root_id=task.instance_id, parent_id=task.instance_id, version="a1", name="RUNNING"
    )
    return task.id, node, publish


@pytest.mark.parametrize("queued, elapsed, expected", [(120, 0, "failed"), (119, 2, "finished"), (119, 120, "failed")])
def test_attempt_deadlines(running_decision, mocker, queued, elapsed, expected):
    """排队和推理独立计时，重复投递不能延长推理时限。"""
    from bkflow.task.decision import enqueue, execute_attempt, poll

    task_id, node, _ = running_decision
    start = timezone.now()
    clock = mocker.patch("bkflow.task.decision.timezone.now", return_value=start)
    pk = enqueue(task_id, node, {"alarm": "event"})
    clock.return_value = start + timedelta(seconds=queued)

    def infer(*args, **kwargs):
        clock.return_value += timedelta(seconds=elapsed)
        execute_attempt(pk)
        return {"route_key": "deploy"}

    call = mocker.patch("bkflow.task.decision.infer", side_effect=infer)
    execute_attempt(pk)
    entry = poll(pk, node)
    assert entry.status == expected
    assert call.call_count == (0 if queued == 120 else 1)
    assert not entry.payload
    if expected == "failed":
        assert entry.error == "AI 分析超时"
        assert not entry.result


@pytest.mark.parametrize("stage", ["publish", "execute"])
def test_attempt_failure_log(running_decision, mocker, stage):
    """投递和推理失败仅记录 ID、异常类型与可用状态码。"""
    from requests import HTTPError, Response

    from bkflow.task.decision import enqueue, execute_attempt, poll

    task_id, node, publish = running_decision
    log = mocker.patch("bkflow.task.decision.logger.error")
    if stage == "publish":
        publish.side_effect = RuntimeError("secret broker URL")
    else:
        response = Response()
        response.status_code = 503
        mocker.patch("bkflow.task.decision.infer", side_effect=HTTPError("secret response", response=response))
    pk = enqueue(task_id, node, {"alarm": "secret input"})
    if stage == "execute":
        execute_attempt(pk)
    entry = poll(pk, node)
    assert entry.status == "failed"
    assert not entry.payload
    assert "secret" not in entry.error
    log.assert_called_once_with(
        "AI decision %s failed attempt_id=%s exception=%s http_status=%s",
        stage,
        pk,
        "RuntimeError" if stage == "publish" else "HTTPError",
        None if stage == "publish" else 503,
    )


@pytest.mark.django_db
@patch("bkflow.statistics.tasks.task_created_statistics_task.delay")
def test_mock_available_without_llm(_stats, settings):
    from bkflow.task.decision import check_ready
    from bkflow.task.models import TaskInstance, TaskMockData

    settings.BKFLOW_AI_APP_CODE = ""
    settings.BKFLOW_AI_APP_SECRET = ""
    mock = {"nodes": ["d"], "outputs": {"d": {"selected_branch": "review"}}}
    task = TaskInstance.objects.create_instance(
        space_id=1, pipeline_tree=canvas(), create_method="DEBUG", mock_data=mock
    )
    node, route, _ = next(bindings(task.execution_data))
    check_ready(task, task.extra_info[ROUTES])
    assert TaskMockData.objects.get(taskflow_id=task.id).data["outputs"][node]["route_key"] == "review"
    with pytest.raises(PipelineException):
        check_ready(task, {node: route, "real": "another_route"})


@pytest.mark.parametrize("status", ["finished", "failed"])
def test_component_polls_until_terminal(status):
    from pipeline.core.data.base import DataObject

    from bkflow.pipeline_plugins.components.collections.ai_decision.v1_0_0 import (
        DecisionService,
    )

    service = DecisionService()
    service.setup_runtime_attrs(id="decision-node")
    data = DataObject(inputs={"context": {"alarm": "event"}})
    parent = DataObject(inputs={"task_id": 10})
    with patch("bkflow.task.decision.enqueue", return_value=1) as enqueue:
        assert service.plugin_execute(data, parent)
        enqueue.assert_called_once_with(10, service.id, {"alarm": "event"})
    result = SimpleNamespace(status=status, result={"route_key": "deploy"}, error="timeout")
    with patch("bkflow.task.decision.poll", side_effect=[SimpleNamespace(status="running"), result]):
        assert service.plugin_schedule(data, parent)
        assert "route_key" not in data.outputs
        assert service.plugin_schedule(data, parent) == (status == "finished")
    if status == "failed":
        assert data.outputs["ex_data"] == "timeout"
        assert "route_key" not in data.outputs
    else:
        assert data.outputs["route_key"] == "deploy"


@pytest.fixture
def retry_lock(mocker):
    # CI 不启动 Redis，使用同样支持非阻塞 acquire 的互斥锁验证提交与释放。
    redis = mocker.patch("bkflow.task.decision.settings.redis_inst", create=True)
    redis.lock.return_value = Lock()
    return redis.lock


@pytest.mark.django_db
@patch("bkflow.utils.models.BaseSecretField._crypt", BaseCrypt(instance_key="test-only-123456"))
@patch("bkflow.statistics.tasks.task_created_statistics_task.delay")
def test_retry_reads_frozen_outputs_and_preserves_attempt(_stats, mocker, retry_lock):
    from bamboo_engine.eri import ContextValue, ContextValueType
    from pipeline.eri.models import State
    from pipeline.eri.runtime import BambooDjangoRuntime

    from bkflow.task.decision import retry_decision
    from bkflow.task.models import DecisionAttempt, TaskInstance

    task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=canvas())
    task.is_started = True
    root = task.instance_id
    node, route, gate = next(bindings(task.execution_data))
    values = result_for(gate[CODE], "review")
    runtime = BambooDjangoRuntime()
    runtime.set_execution_data_outputs(node, values)
    key = gate["decision_var"]
    runtime.upsert_plain_context_values(root, {key: ContextValue(key=key, type=ContextValueType.PLAIN, value="review")})
    for nid, state, version in [(root, "RUNNING", "t1"), (node, "FINISHED", "p1"), (route, "FAILED", "g1")]:
        State.objects.create(node_id=nid, root_id=root, parent_id=root, name=state, version=version)
    DecisionAttempt.objects.create(
        task=task, node_id=node, version="p1", status="finished", result=values, deadline=timezone.now()
    )
    call = mocker.patch("bamboo_engine.api.retry_node")
    params = {"decision_action": "retry_route", "decision_version": "g1"}
    retry_decision(task, node, params, runtime)
    call.assert_called_once_with(runtime=runtime, node_id=route)
    with pytest.raises(ValueError):
        retry_decision(task, node, params, runtime)
    assert DecisionAttempt.objects.get(task=task).result == values
    runtime.upsert_plain_context_values(root, {key: ContextValue(key=key, type=ContextValueType.PLAIN, value="deploy")})
    with pytest.raises(ValueError):
        retry_target(task, node, params)
    call.assert_called_once()


@pytest.mark.django_db
@patch("bkflow.utils.models.BaseSecretField._crypt", BaseCrypt(instance_key="test-only-123456"))
@patch("bkflow.statistics.tasks.task_created_statistics_task.delay")
def test_redecide_uses_last_execution_input(_stats, mocker, retry_lock):
    from pipeline.eri.models import State
    from pipeline.eri.runtime import BambooDjangoRuntime

    from bkflow.task.decision import retry_decision
    from bkflow.task.models import DecisionAttempt, TaskInstance

    task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=canvas())
    task.is_started = True
    root = task.instance_id
    node, route, _ = next(bindings(task.execution_data))
    runtime = BambooDjangoRuntime()
    runtime.set_execution_data_inputs(node, {"context": {"alarm": "frozen"}, "other": "ignored"})
    State.objects.create(node_id=root, root_id=root, parent_id=root, name="RUNNING", version="t1")
    State.objects.create(node_id=node, root_id=root, parent_id=root, name="FAILED", version="p1")
    attempt = DecisionAttempt.objects.create(
        task=task, node_id=node, version="p1", status="failed", deadline=timezone.now()
    )
    call = mocker.patch("bamboo_engine.api.retry_node")
    enabled = mocker.patch("bkflow.task.decision.available", return_value=False)
    params = {"decision_action": "redecide", "decision_version": "p1"}
    with pytest.raises(ValueError):
        retry_decision(task, node, params, runtime)
    enabled.return_value = True
    retry_decision(task, node, params, runtime)
    call.assert_called_once_with(runtime=runtime, node_id=node, data={"context": {"alarm": "frozen"}})
    attempt.status = "finished"
    attempt.save()
    with pytest.raises(ValueError):
        retry_target(task, node, params)


@pytest.mark.parametrize("failure", ["state", "deserialize", "invalid_input", "rejected", "exception"])
def test_failed_retry_releases_lock(mocker, failure, retry_lock):
    """同版本失败可立即重试，成功后继续去重。"""
    from bkflow.task.decision import retry_decision

    task = SimpleNamespace(id=42, instance_id="root")
    params = {"decision_version": failure, "decision_action": "redecide"}
    mocker.patch("bkflow.task.decision.retry_target", return_value="node")
    state = mocker.patch("bkflow.task.decision.State.objects.filter").return_value.exists
    state.return_value = failure != "state"
    mocker.patch("bkflow.task.decision.ExecutionData.objects.filter")
    deserialize = mocker.patch("bkflow.task.decision.SerializerMixin._deserialize")
    deserialize.return_value = {} if failure == "invalid_input" else {"context": {}}
    dispatch = mocker.patch("bamboo_engine.api.retry_node")
    if failure == "deserialize":
        deserialize.side_effect = ValueError("invalid data")
    if failure == "exception":
        dispatch.side_effect = RuntimeError("engine unavailable")
    if failure == "rejected":
        dispatch.return_value = SimpleNamespace(result=False)
        assert not retry_decision(task, "node", params, None).result
    else:
        with pytest.raises(RuntimeError if failure == "exception" else ValueError):
            retry_decision(task, "node", params, None)

    state.return_value = True
    deserialize.side_effect = None
    deserialize.return_value = {"context": {}}
    dispatch.side_effect = None
    dispatch.return_value = SimpleNamespace(result=True)
    dispatch.reset_mock()
    assert retry_decision(task, "node", params, None).result
    with pytest.raises(ValueError, match="本轮重试已提交"):
        retry_decision(task, "node", params, None)
    retry_lock.assert_called_with(f"ai_decision_retry:42:node:{failure}", timeout=120)
    dispatch.assert_called_once()
