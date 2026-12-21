"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pipeline.exceptions import PipelineException
from pipeline.parser.utils import replace_all_id

from bkflow.ai_decision.graph import CODE, bindings, compile_tree, fold
from bkflow.ai_decision.inference import parse, request_text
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
    node, route, _ = next(bindings(tree))
    task = SimpleNamespace(extra_info={CODE: {node: route}}, execution_data=tree)
    status = {"children": {node: {"state": "FINISHED"}, route: {"state": state, "version": "r1"}}}
    with patch("bkflow.task.decision._decision_outputs", return_value={node: {"route_key": "deploy"}}):
        project_states(task, status)
    assert route not in status["children"]
    info = status["children"][node][CODE]
    assert info["phase"] == phase
    assert info["selected_flow_ids"] == (["todeploy"] if phase == "routed" else [])
    if state == "FAILED":
        assert info["version"] == "r1" and info["action"] == "retry_route"


def test_retry():
    task = SimpleNamespace(
        extra_info={CODE: {"node": "route"}}, instance_id="root", is_revoked=False, is_finished=False
    )
    activity = SimpleNamespace(node_id="node", name="FAILED", version="a1", skip=False, error_ignored=False)
    gateway = SimpleNamespace(node_id="route", name="FAILED", version="g1")
    with patch("bkflow.task.decision.State.objects.filter", return_value=[activity]) as states:
        params = {"decision_version": "a1", "decision_action": "redecide"}
        assert retry_target(task, "node", params) == "node"
        activity.name = "FINISHED"
        states.return_value = [activity, gateway]
        with pytest.raises(ValueError):
            retry_target(task, "node", params)
        params = {"decision_version": "g1", "decision_action": "retry_route"}
        assert retry_target(task, "node", params) == "route"
        for overrides in [{"decision_version": "g0"}, {"inputs": {"route_key": "review"}}]:
            with pytest.raises(ValueError):
                retry_target(task, "node", dict(params, **overrides))


@pytest.mark.django_db(transaction=True)
@patch("bkflow.utils.models.BaseSecretField._crypt", BaseCrypt(instance_key="test-only-123456"))
@patch("bkflow.statistics.tasks.task_created_statistics_task.delay")
def test_instance_and_delivery(_stats):
    from pipeline.eri.models import State

    from bkflow.task.decision import enqueue, execute_attempt, poll
    from bkflow.task.models import DecisionAttempt, TaskInstance

    task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=canvas())
    node, route, _ = next(bindings(task.execution_data))
    assert task.extra_info[CODE] == {node: route}
    clone = task.clone("tester")
    new_node, new_route, _ = next(bindings(clone.execution_data))
    assert clone.extra_info[CODE] == {new_node: new_route}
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


@pytest.mark.django_db
@patch("bkflow.statistics.tasks.task_created_statistics_task.delay")
def test_mock_available_without_llm(_stats, settings):
    from bkflow.task.decision import check_ready
    from bkflow.task.models import TaskInstance, TaskMockData

    settings.AI_DECISION_SPACES = []
    mock = {"nodes": ["d"], "outputs": {"d": {"selected_branch": "review"}}}
    task = TaskInstance.objects.create_instance(
        space_id=1, pipeline_tree=canvas(), create_method="DEBUG", mock_data=mock
    )
    node, route, _ = next(bindings(task.execution_data))
    check_ready(task, task.extra_info[CODE])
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
