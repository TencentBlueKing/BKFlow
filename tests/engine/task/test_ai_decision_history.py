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

import pytest
from bamboo_engine import api
from bamboo_engine.eri import ContextValue, ContextValueType, NodeType
from django.conf import settings
from django.utils import timezone
from pipeline.eri.models import Process, State
from pipeline.eri.runtime import BambooDjangoRuntime
from requests.exceptions import ReadTimeout
from rest_framework.test import APIRequestFactory

from bkflow.ai_decision.graph import CODE, bindings
from bkflow.ai_decision.inference import result_for
from bkflow.exceptions import ValidationError
from bkflow.task import decision
from bkflow.task.models import DecisionAttempt, TaskInstance, TaskMockData
from bkflow.task.views import TaskInstanceViewSet
from bkflow.utils.crypt import BaseCrypt
from tests.decision_canvas import canvas


@pytest.fixture
def running(db, mocker):
    """隔离队列、统计和 Redis，保留引擎状态及执行数据读写。"""
    mocker.patch("bkflow.statistics.tasks.task_created_statistics_task.delay")
    mocker.patch("bkflow.utils.models.BaseSecretField._crypt", BaseCrypt(instance_key="test-only-123456"))
    mocker.patch("bkflow.task.decision.available", return_value=True)
    mocker.patch("bkflow.task.decision.settings.redis_inst", create=True).lock.return_value = Lock()
    task = TaskInstance.objects.create_instance(space_id=1, pipeline_tree=canvas())
    task.is_started = True
    node, route, gate = next(bindings(task.execution_data))
    root = task.instance_id
    State.objects.create(node_id=root, root_id=root, parent_id=root, name="RUNNING", version="root")
    state = State.objects.create(
        node_id=node, root_id=root, parent_id=root, name="RUNNING", version="v1", started_time=timezone.now()
    )
    runtime = BambooDjangoRuntime()
    runtime.set_execution_data_inputs(node, {"context": {"alarm": "private"}, "other": "ignored"})
    pk = decision.enqueue(task.id, node, {"alarm": "private"})
    runtime.set_execution_data_outputs(node, {"attempt": pk})
    return SimpleNamespace(task=task, node=node, route=route, gate=gate, state=state, runtime=runtime, pk=pk)


def prepare_failure(run, mocker):
    """使用引擎原生强制失败逻辑刷新版本并保留执行输出。"""
    runtime = run.runtime
    mocker.patch.object(runtime, "get_node", return_value=SimpleNamespace(id=run.node, type=NodeType.ServiceActivity))
    # 使用真实进程归属，覆盖引擎在强制失败前的二次校验。
    root = run.task.instance_id
    Process.objects.create(
        current_node_id=run.node, root_pipeline_id=root, pipeline_stack=json.dumps([root]), priority=0
    )
    mocker.patch("bamboo_engine.engine.Engine.hook_dispatch")


def force_failure(run, mocker):
    prepare_failure(run, mocker)
    result = api.forced_fail_activity(run.runtime, run.node, "private", send_post_set_state_signal=False)
    assert result.result, result.message
    run.state.refresh_from_db()
    assert run.state.version != "v1"
    return {"decision_action": "redecide", "decision_version": run.state.version}


def project(run):
    """用当前引擎版本投影节点状态。"""
    step = {"state": run.state.name, "version": run.state.version}
    decision.project_states(run.task, {"children": {run.node: step, run.route: {"state": "CREATED"}}})
    return step[CODE]


@pytest.mark.parametrize("status", ["pending", "running", "failed"])
def test_forced_retry(running, mocker, status):
    """强制失败支持单次确认，旧请求、重复请求及迟到的旧调用均不能覆盖重试。"""
    run = running
    dispatch = mocker.patch("bamboo_engine.api.retry_node", return_value=SimpleNamespace(result=True))

    def retry(*args, **kwargs):
        params = force_failure(run, mocker)
        info = project(run)
        assert info["action"] == "redecide" and info["version"] == run.state.version
        assert info["failure_type"] == "forced" and "强制失败" in info["error"]
        assert "history" not in info and "private" not in str(info)
        with pytest.raises(ValueError):
            decision.retry_decision(run.task, run.node, dict(params, decision_version="v1"), run.runtime)
        decision.retry_decision(run.task, run.node, params, run.runtime)
        with pytest.raises(ValueError):
            decision.retry_decision(run.task, run.node, params, run.runtime)
        dispatch.assert_called_once_with(runtime=run.runtime, node_id=run.node, data={"context": {"alarm": "private"}})
        run.state.name, run.state.version = "RUNNING", "v2"
        run.state.save()
        decision.enqueue(run.task.id, run.node, {"alarm": "new"})
        return result_for(run.gate[CODE], "deploy")

    infer = mocker.patch("bkflow.task.decision.infer", side_effect=retry)
    if status != "running":
        DecisionAttempt.objects.filter(pk=run.pk).update(status=status)
        retry()
    decision.execute_attempt(run.pk)
    assert infer.call_count == int(status == "running")
    old = DecisionAttempt.objects.get(pk=run.pk)
    assert old.status == "failed" and not old.result
    assert not old.payload and old.finished_at == run.state.archived_time
    history = project(run)["history"]
    assert [item["status"] for item in history] == ["failed", "pending"]
    assert history[0]["failure_type"] == "forced"
    assert history[0]["elapsed"] == (old.finished_at - old.created_at).total_seconds()
    assert history[1]["elapsed"] >= 0 and "failure_type" not in history[1]


@pytest.mark.parametrize("case", ["no_flag", "wrong_id", "newer", "finished", "stale_output", "old_version"])
def test_reject_unrelated_failure(running, mocker, case):
    """缺少同轮强制失败凭据、版本过旧或已有成功结果时禁止重新决策。"""
    run = running
    DecisionAttempt.objects.filter(pk=run.pk).update(status="failed")
    params = force_failure(run, mocker)
    if case == "no_flag":
        run.runtime.set_execution_data_outputs(run.node, {"attempt": run.pk})
    elif case == "wrong_id":
        run.runtime.set_execution_data_outputs(run.node, {"attempt": run.pk + 1, "_forced_failed": True})
    elif case == "finished":
        DecisionAttempt.objects.filter(pk=run.pk).update(status="finished", result=result_for(run.gate[CODE], "review"))
    elif case == "stale_output":
        run.state.started_time = timezone.now()
        run.state.save()
    else:
        DecisionAttempt.objects.create(
            task=run.task, node_id=run.node, version="newer", status="failed", deadline=timezone.now()
        )
        if case == "old_version":
            run.state.version = params["decision_version"] = "v1"
            run.state.save()
    info = project(run)
    assert "action" not in info and info.get("failure_type") != "forced"
    with pytest.raises(ValueError):
        decision.retry_target(run.task, run.node, params)


def test_history_and_explanation(running, django_assert_num_queries):
    """历史按轮次升序且仅返回展示字段，路由输出无需包含解释。"""
    run = running
    first = DecisionAttempt.objects.get(pk=run.pk)
    DecisionAttempt.objects.filter(pk=run.pk).update(status="failed", error="timeout")
    run.state.name, run.state.version = "FINISHED", "v2"
    run.state.save()
    values = result_for(run.gate[CODE], "deploy", "需要部署", ["alarm"])
    explanation = {
        "facts": [{"source": "alarm", "summary": "发布告警"}],
        "branches": [{"key": "deploy", "matched": True, "reason": "需要部署"}],
    }
    second = DecisionAttempt.objects.create(
        task=run.task,
        node_id=run.node,
        version="v2",
        status="finished",
        deadline=timezone.now(),
        result=dict(values, explanation=explanation, context="private"),
    )
    DecisionAttempt.objects.filter(pk=second.pk).update(finished_at=second.created_at + timedelta(seconds=1.25))
    run.runtime.set_execution_data_outputs(run.node, values)
    key = run.gate["decision_var"]
    run.runtime.upsert_plain_context_values(
        run.task.instance_id, {key: ContextValue(key=key, type=ContextValueType.PLAIN, value="deploy")}
    )
    # 任务快照属性读取两次，另有尝试、执行输出、上下文各一次。
    with django_assert_num_queries(5):
        info = project(run)
    assert info["analysis"] == "FINISHED" and info["phase"] == "routing"
    assert info["explanation"] == explanation
    assert info["history"] == [
        dict(
            started_at=first.created_at.isoformat(),
            elapsed=None,
            failure_type="timeout",
            status="failed",
            error="timeout",
            selected_branch=None,
            reason="",
            evidence=[],
            explanation=None,
        ),
        dict(
            started_at=second.created_at.isoformat(),
            elapsed=1.25,
            finished_at=(second.created_at + timedelta(seconds=1.25)).isoformat(),
            decision_id=values["decision_id"],
            status="finished",
            error="",
            selected_branch="deploy",
            reason="需要部署",
            evidence=["alarm"],
            explanation=explanation,
        ),
    ]
    assert "private" not in str(info)


def test_mock_hides_analysis(running):
    """模拟节点不透出真实分析或历史。"""
    run = running
    run.task.create_method = "DEBUG"
    TaskMockData.objects.create(taskflow_id=run.task.id, data={"nodes": [run.node]})
    info = project(run)
    assert info["is_mock"] and info["analysis"] == "RUNNING"
    assert "history" not in info and "explanation" not in info


def test_late_result_before_retry(running, mocker):
    """强制失败后推理先于重试返回，丢弃旧结果并允许当前失败版本重新决策。"""
    run = running

    def infer(*args, **kwargs):
        force_failure(run, mocker)
        return result_for(run.gate[CODE], "deploy")

    mocker.patch("bkflow.task.decision.infer", side_effect=infer)
    decision.execute_attempt(run.pk)
    attempt = DecisionAttempt.objects.get(pk=run.pk)
    assert attempt.status == "failed" and not attempt.result and not attempt.payload
    info = project(run)
    assert info["action"] == "redecide" and info["failure_type"] == "forced"
    mocker.patch("bamboo_engine.api.retry_node", return_value=SimpleNamespace(result=True))
    decision.retry_decision(
        run.task, run.node, {"decision_action": "redecide", "decision_version": run.state.version}, run.runtime
    )
    attempt.refresh_from_db()
    assert attempt.error == decision.FORCED and attempt.finished_at == run.state.archived_time


@pytest.mark.parametrize("forced", [True, False])
def test_success_before_dispatch(running, mocker, forced):
    """请求通过初检后出现成功结果，持锁派发时仍要拦截。"""
    run = running
    if forced:
        params = force_failure(run, mocker)
    else:
        run.state.name = "FAILED"
        run.state.save()
        params = {"decision_action": "redecide", "decision_version": "v1"}
    DecisionAttempt.objects.filter(pk=run.pk).update(status="failed")
    target = decision.retry_target(run.task, run.node, params)
    DecisionAttempt.objects.filter(pk=run.pk).update(status="finished", result=result_for(run.gate[CODE], "deploy"))
    dispatch = mocker.patch("bamboo_engine.api.retry_node")
    with pytest.raises(ValueError):
        decision._dispatch_retry(run.task, run.node, target, params["decision_version"], run.runtime)
    dispatch.assert_not_called()


@pytest.mark.parametrize(
    "error, expected", [(ReadTimeout(), "timeout"), (ValueError("private"), "model"), (None, "invalid_response")]
)
def test_failure_type(running, mocker, error, expected):
    """模型调用和响应校验失败在当前轮和重试历史中保持一致。"""
    run = running
    mocker.patch("bkflow.ai_decision.inference.available", return_value=True)
    mocker.patch(
        "bkflow.ai_decision.inference.AiLlmClient.chat_llm", side_effect=error, return_value={"text": "private"}
    )
    decision.execute_attempt(run.pk)
    run.state.name = "FAILED"
    run.state.save()
    info = project(run)
    assert info["failure_type"] == expected and info["action"] == "redecide"
    assert "private" not in str(info)
    run.state.name, run.state.version = "RUNNING", "v2"
    run.state.save()
    decision.enqueue(run.task.id, run.node, {"alarm": "new"})
    assert project(run)["history"][0]["failure_type"] == expected


def test_interrupted_history(running):
    """版本切换导致的普通失效不能推断为强制失败。"""
    run = running
    run.state.version = "v2"
    run.state.save()
    decision.execute_attempt(run.pk)
    decision.enqueue(run.task.id, run.node, {"alarm": "new"})
    assert project(run)["history"][0]["failure_type"] == "interrupted"


def test_force_analysis_from_detail(running, mocker):
    run = running
    prepare_failure(run, mocker)
    mocker.patch("bkflow.task.operations.BambooDjangoRuntime", return_value=run.runtime)
    view = TaskInstanceViewSet.as_view({"post": "node_operate"})

    def send(node, **data):
        request = APIRequestFactory().post("/", {"operator": "alice", "space_id": 1, **data}, format="json")
        request.app_internal_token = settings.APP_INTERNAL_TOKEN
        request.META[f"HTTP_{settings.APP_INTERNAL_SPACE_ID_HEADER_KEY}"] = "1"
        return view(request, pk=run.task.pk, node_id=node, operation="forced_fail")

    info = project(run)
    assert info["force_version"] == "v1"
    with pytest.raises(ValueError):
        decision.force_fail_decision(run.task, run.node, "stale", "alice", run.runtime)
    with pytest.raises(ValidationError):
        send(run.node)
    with pytest.raises(ValidationError):
        send(run.node, decision_version="v1", ex_data="invalid")
    with pytest.raises(ValidationError):
        send(run.route, decision_version="v1")
    response = send(run.node, decision_version="v1")
    assert response.data["result"], response.data
    run.state.refresh_from_db()
    info = project(run)
    assert info["operator"] == "alice" and info["forced_at"] == run.state.archived_time.isoformat()
    assert "force_version" not in info and info["action"] == "redecide"
    assert not info["selected_flow_ids"] and "private" not in str(info)
    with pytest.raises(ValueError):
        decision.force_fail_decision(run.task, run.node, "v1", "bob", run.runtime)
    mocker.patch("bamboo_engine.api.retry_node", return_value=SimpleNamespace(result=True))
    decision.retry_decision(
        run.task, run.node, {"decision_action": "redecide", "decision_version": run.state.version}, run.runtime
    )
    run.state.name, run.state.version = "RUNNING", "v2"
    run.state.save()
    decision.enqueue(run.task.id, run.node, {"alarm": "new"})
    old = project(run)["history"][0]
    assert old["operator"] == "alice" and old["finished_at"] == info["forced_at"]
    assert old["failure_type"] == "forced" and not old["selected_branch"]


@pytest.mark.parametrize("case", ["finished", "paused", "route", "stale_output", "gateway"])
def test_force_analysis_guard(running, case):
    run = running
    node = run.node
    if case == "finished":
        DecisionAttempt.objects.filter(pk=run.pk).update(status="finished")
        assert "force_version" not in project(run)
    elif case == "paused":
        State.objects.filter(node_id=run.task.instance_id).update(name="SUSPENDED")
    elif case == "route":
        State.objects.create(
            node_id=run.route, root_id=run.task.instance_id, parent_id=run.task.instance_id, name="RUNNING", version="g"
        )
    elif case == "stale_output":
        run.runtime.set_execution_data_outputs(node, {"attempt": run.pk + 1})
    else:
        node = run.route
    with pytest.raises(ValueError):
        decision.force_fail_decision(run.task, node, "v1", "alice", run.runtime)
    run.state.refresh_from_db()
    assert run.state.name == "RUNNING"


def test_decision_timing_and_sync(running):
    """模型返回后即停止等待模型，亚秒耗时与引擎等待分别展示。"""
    run = running
    attempt = DecisionAttempt.objects.get(pk=run.pk)
    start = attempt.created_at
    end = start + timedelta(milliseconds=160)
    DecisionAttempt.objects.filter(pk=run.pk).update(status="finished", finished_at=end)
    info = project(run)
    assert info["phase"] == "syncing" and "force_version" not in info
    step = {CODE: info}
    decision._decision_times(step, (start, None), (None, None), end + timedelta(seconds=2))
    assert info["analysis_elapsed"] == 0.16 and info["wait_elapsed"] == 2
    assert step["elapsed_time"] == 2.16
    decision._decision_times(step, (start, end), (None, None), end)
    assert step["elapsed_time"] == 0.16
