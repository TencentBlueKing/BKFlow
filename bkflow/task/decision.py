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

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from pipeline.eri.imp.serializer import SerializerMixin
from pipeline.eri.models import ExecutionData, State

from bkflow.ai_decision.graph import CODE, bindings, check
from bkflow.ai_decision.inference import available, infer, result_for
from bkflow.task.models import DecisionAttempt, TaskInstance, TaskMockData


def check_ready(task, routes):
    if available(task.space_id):
        return
    mocked = set()
    if task.create_method in ("DEBUG", "MOCK"):
        data = TaskMockData.objects.filter(taskflow_id=task.id).first()
        if data:
            mocked.update(data.data.get("nodes", []))
    check(set(routes) <= mocked, "当前空间未启用内置 AI 决策，请使用模拟分支")


def enqueue(task_id, node_id, values):
    """Replay of a single engine version always observes the original attempt."""
    task = TaskInstance.objects.get(pk=task_id, is_revoked=False, is_finished=False)
    check(node_id in task.extra_info.get(CODE, {}), "未绑定决策节点")
    state = State.objects.get(node_id=node_id, root_id=task.instance_id)
    with transaction.atomic():
        attempt, created = DecisionAttempt.objects.get_or_create(
            task=task,
            node_id=node_id,
            version=state.version,
            defaults={
                "payload": json.dumps(values, ensure_ascii=False),
                "deadline": timezone.now() + timedelta(seconds=120),
            },
        )
        if created:
            transaction.on_commit(lambda: _publish(attempt.pk))
    return attempt.pk


def _publish(pk):
    from bkflow.task.celery.tasks import run_ai_decision

    queue = f"task_common_{settings.BKFLOW_MODULE.code}"
    try:
        run_ai_decision.apply_async(args=[pk], queue=queue, routing_key=queue, retry=False)
    except Exception:
        # The broker may have accepted the message. Never overwrite an already claimed attempt.
        DecisionAttempt.objects.filter(pk=pk, status="pending").update(
            status="failed", error="AI 分析任务投递失败", payload="", finished_at=timezone.now()
        )


def execute_attempt(pk):
    """A duplicate delivery must never send another paid request."""
    rows = DecisionAttempt.objects.filter(pk=pk)
    if not rows.filter(status="pending", deadline__gt=timezone.now()).update(status="running"):
        rows.filter(status="pending", deadline__lte=timezone.now()).update(
            error="AI 分析超时", status="failed", finished_at=timezone.now(), payload=""
        )
        return
    entry = rows.select_related("task").get()
    current = State.objects.filter(
        node_id=entry.node_id, root_id=entry.task.instance_id, version=entry.version, name="RUNNING"
    )
    active = TaskInstance.objects.filter(pk=entry.task_id, is_revoked=False, is_finished=False)
    result, error = {}, ""
    try:
        if not current.exists() or not active.exists():
            raise ValueError("执行已结束")
        route = entry.task.extra_info[CODE][entry.node_id]
        spec = entry.task.execution_data["gateways"][route][CODE]
        result = infer(entry.task.space_id, spec, json.loads(entry.payload))
    except Exception:
        error = "AI 分析失败，请检查空间配置、输入或模型响应"
    if not current.exists() or not active.exists():
        result, error = {}, "本轮已失效"
    if entry.deadline <= timezone.now():
        result, error = {}, "AI 分析超时"
    rows.filter(status="running").update(
        status="failed" if error else "finished", finished_at=timezone.now(), result=result, error=error, payload=""
    )


def poll(pk, node):
    rows = DecisionAttempt.objects.filter(pk=pk, node_id=node)
    rows.filter(status__in=["pending", "running"], deadline__lte=timezone.now()).update(
        status="failed", finished_at=timezone.now(), error="AI 分析超时", payload=""
    )
    return rows.defer("payload").get()


def prepare_mock(tree, mock):
    for node, _, gateway in bindings(tree):
        if node not in mock.get("nodes", []) or node in mock.get("fail_nodes", []):
            continue
        outputs = mock.setdefault("outputs", {})
        key = outputs.get(node, {}).get("selected_branch")
        check(key in {b["key"] for b in gateway[CODE]["branches"]}, "请选择模拟分支")
        outputs[node] = result_for(gateway[CODE], key)


def _decision_outputs(nodes):
    """Read all completed decisions in one query per status poll."""
    rows = ExecutionData.objects.filter(node_id__in=nodes).only("node_id", "outputs", "outputs_serializer")
    serializer = SerializerMixin()
    return {row.node_id: serializer._deserialize(row.outputs, row.outputs_serializer) for row in rows}


def project_states(task, status):
    """The API uses the visible activity ID. Only completed, consistent routes light up."""
    mapping = task.extra_info.get(CODE)
    if not mapping:
        return
    children = status["children"]
    done = [node for node in mapping if children.get(node, {}).get("state") == "FINISHED"]
    tree = task.execution_data if done else None
    results = _decision_outputs(done) if done else {}
    for node, route in mapping.items():
        step = children.get(node)
        gateway = children.pop(route, None) or {}
        if not step:
            continue
        if route in status.get("ex_data", {}):
            status["ex_data"][node] = status["ex_data"].pop(route)
        plugin_state = step["state"]
        route_state = gateway.get("state", "CREATED")
        info = {"analysis": plugin_state, "route": route_state, "phase": "analyzing", "selected_flow_ids": []}
        step[CODE] = info
        if plugin_state == "FAILED":
            info.update(phase="analysis_failed", action="redecide", version=step.get("version"))
        if plugin_state != "FINISHED":
            continue
        values = results.get(node) or {}
        key = values.get("route_key")
        hits = [f for f, c in tree["gateways"][route]["conditions"].items() if c["decision_key"] == key]
        info.update(
            evidence=values.get("evidence", []),
            proposed_branch=key,
            reason=values.get("reason", ""),
            decision_id=values.get("decision_id"),
        )
        info["analysis_elapsed"] = step.get("elapsed_time")
        info["route_elapsed"] = gateway.get("elapsed_time")
        step["elapsed_time"] = (info["analysis_elapsed"] or 0) + (info["route_elapsed"] or 0)
        if any(s.get("skip") or s.get("error_ignored") for s in (step, gateway)) or len(hits) != 1:
            info.update(phase="inconsistent")
            step["state"] = "FAILED"
        elif route_state == "FINISHED":
            step["finish_time"] = gateway.get("finish_time")
            info.update(phase="routed", selected_flow_ids=hits, selected_branch=key)
        elif route_state == "FAILED":
            step["state"] = "FAILED"
            info.update(phase="route_failed", action="retry_route", version=gateway.get("version"))
        else:
            step["state"] = "RUNNING"
            info.update(phase="routing")
        if route_state == "FAILED":
            step["finish_time"] = gateway.get("finish_time")
        elif route_state != "FINISHED":
            step["finish_time"] = ""


def retry_target(task, node, params):
    """Reject stale confirmations and all input overrides before calling retry_node."""
    mapping = task.extra_info.get(CODE, {})
    if node in mapping.values():
        raise ValueError("请通过 AI 决策节点操作")
    if node not in mapping:
        return node
    route = mapping[node]
    states = {s.node_id: s for s in State.objects.filter(root_id=task.instance_id, node_id__in=[node, route])}
    activity = states.get(node)
    gateway = states.get(route)
    if task.is_revoked or task.is_finished or params.get("inputs") or params.get("loop") or not activity:
        raise ValueError("不允许修改决策参数或重试已结束任务")
    target = None
    if (
        params.get("decision_action") == "retry_route"
        and activity.name == "FINISHED"
        and not activity.skip
        and not activity.error_ignored
    ):
        target = gateway
    if params.get("decision_action") == "redecide" and not gateway:
        target = activity
    if not target or target.name != "FAILED" or target.version != params.get("decision_version"):
        raise ValueError("决策状态已变化，请刷新")
    return target.node_id
