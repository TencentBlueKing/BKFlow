"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import json
import logging
from collections import defaultdict
from datetime import timedelta

from bamboo_engine import api as engine_api
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Subquery
from django.utils import timezone
from pipeline.eri.imp.serializer import SerializerMixin
from pipeline.eri.models import ExecutionData, State
from pipeline.eri.runtime import BambooDjangoRuntime
from redis.exceptions import LockNotOwnedError, RedisError
from requests.exceptions import Timeout

from bkflow.ai_decision.graph import CODE, OUTPUTS, ROUTES, bindings, check, expression
from bkflow.ai_decision.inference import (
    InvalidDecisionResponse,
    available,
    infer,
    result_for,
)
from bkflow.task.models import DecisionAttempt, TaskInstance, TaskMockData

logger = logging.getLogger(__name__)
ATTEMPT_TIMEOUT = timedelta(seconds=120)
INTERRUPTED = "本轮已失效"
FORCED = "强制失败"
TIMEOUT = "AI 分析超时"
INVALID_RESPONSE = "模型响应格式无效"
MODEL_ERROR = "模型调用失败"
FAILURE_TYPES = {
    MODEL_ERROR: "model",
    INTERRUPTED: "interrupted",
    FORCED: "forced",
    TIMEOUT: "timeout",
    "timeout": "timeout",
    INVALID_RESPONSE: "invalid_response",
}


def _failure_type(error):
    """兼容旧版固定错误文案与新版校验分类。"""
    if error and error.startswith(INVALID_RESPONSE + "（"):
        return "invalid_response"
    return FAILURE_TYPES.get(error, "analysis")


def _log_failure(stage, pk, exc):
    """仅记录定位信息，异常正文和堆栈可能包含敏感数据。"""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    logger.error(
        "AI decision %s failed attempt_id=%s exception=%s http_status=%s",
        stage,
        pk,
        type(exc).__name__,
        status if isinstance(status, int) else None,
    )


def check_ready(task, routes):
    if available():
        return
    mocked = set()
    if task.create_method in ("DEBUG", "MOCK"):
        data = TaskMockData.objects.filter(taskflow_id=task.id).first()
        if data:
            mocked.update(data.data.get("nodes", []))
    check(set(routes) <= mocked, "平台尚未配置 AI 决策，请使用模拟分支")


def enqueue(task_id, node_id, values):
    """Replay of a single engine version always observes the original attempt."""
    task = TaskInstance.objects.get(pk=task_id, is_revoked=False, is_finished=False)
    check(node_id in task.extra_info.get(ROUTES, {}), "未绑定决策节点")
    with transaction.atomic():
        state = State.objects.select_for_update().get(node_id=node_id, root_id=task.instance_id, name="RUNNING")
        attempt, created = DecisionAttempt.objects.get_or_create(
            task=task,
            node_id=node_id,
            version=state.version,
            defaults={
                "payload": json.dumps(values, ensure_ascii=False),
                "deadline": timezone.now() + ATTEMPT_TIMEOUT,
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
    except Exception as exc:
        _log_failure("publish", pk, exc)
        # The broker may have accepted the message. Never overwrite an already claimed attempt.
        DecisionAttempt.objects.filter(pk=pk, status="pending").update(
            status="failed", error="AI 分析任务投递失败", payload="", finished_at=timezone.now()
        )


def execute_attempt(pk):
    """A duplicate delivery must never send another paid request."""
    rows = DecisionAttempt.objects.filter(pk=pk)
    now = timezone.now()
    if not rows.filter(status="pending", deadline__gt=now).update(status="running", deadline=now + ATTEMPT_TIMEOUT):
        rows.filter(status="pending", deadline__lte=now).update(
            error=TIMEOUT, status="failed", finished_at=now, payload=""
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
        route = entry.task.extra_info[ROUTES][entry.node_id]
        spec = entry.task.execution_data["gateways"][route][CODE]
        result = infer(spec, json.loads(entry.payload), username=entry.task.executor)
    except Exception as exc:
        _log_failure("execute", pk, exc)
        if isinstance(exc, (Timeout, TimeoutError)):
            error = TIMEOUT
        elif isinstance(exc, InvalidDecisionResponse):
            error = str(exc)
        else:
            error = MODEL_ERROR
    # 与引擎切换版本互斥，避免强制失败后迟到的结果写成成功。
    with transaction.atomic():
        if not current.select_for_update().exists() or not active.exists():
            result, error = {}, INTERRUPTED
        elif entry.deadline <= timezone.now():
            result, error = {}, TIMEOUT
        rows.filter(status="running").update(
            status="failed" if error else "finished", finished_at=timezone.now(), result=result, error=error, payload=""
        )


def poll(pk, node):
    rows = DecisionAttempt.objects.filter(pk=pk, node_id=node)
    rows.filter(status__in=["pending", "running"], deadline__lte=timezone.now()).update(
        status="failed", finished_at=timezone.now(), error=TIMEOUT, payload=""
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


def _decision_outputs(done, candidates):
    """批量读取执行输出。强制失败时检查本轮开始时间，排除重试前遗留的输出。"""
    rows = ExecutionData.objects.filter(node_id__in=done | candidates.keys()).only(
        "node_id", "outputs", "outputs_serializer"
    )
    if candidates:
        states = State.objects.filter(node_id=OuterRef("node_id"))
        rows = rows.annotate(
            started_time=Subquery(states.values("started_time")), archived_time=Subquery(states.values("archived_time"))
        )
    serializer = SerializerMixin()
    outputs, forced = {}, {}
    for row in rows:
        values = serializer._deserialize(row.outputs, row.outputs_serializer)
        if row.node_id in done:
            outputs[row.node_id] = values
        elif _forced_attempt(candidates[row.node_id], values, row.started_time):
            forced[row.node_id] = row.archived_time
    return outputs, forced


def _history_item(attempt, now):
    """历史只投影已校验的分析字段，排除输入和内部路由信息。"""
    result = attempt["result"] if attempt["status"] == "finished" else {}
    started = attempt["created_at"]
    end = now if attempt["status"] in ("pending", "running") else attempt["finished_at"]
    item = {
        "started_at": started.isoformat(),
        "elapsed": max(0, (end - started).total_seconds()) if end else None,
        "status": attempt["status"],
        "error": attempt["error"],
        "selected_branch": result.get("selected_branch"),
        "reason": result.get("reason", ""),
        "evidence": result.get("evidence", []),
        "explanation": result.get("explanation"),
    }
    if attempt["status"] == "failed":
        item["failure_type"] = _failure_type(attempt["error"])
    if attempt["finished_at"]:
        item["finished_at"] = attempt["finished_at"].isoformat()
    if attempt["error"] == FORCED:
        item["operator"] = attempt["result"].get("operator")
    if result.get("decision_id"):
        item["decision_id"] = result["decision_id"]
    return item


def _forced_attempt(attempt, outputs, started_time):
    """强制失败刷新版本，但引擎会保留插件本轮写入的尝试 ID。"""
    return (
        isinstance(outputs, dict)
        and outputs.get("_forced_failed") is True
        and type(outputs.get("attempt")) is int
        and outputs["attempt"] == attempt["id"]
        and (not started_time or attempt["created_at"] >= started_time)
    )


def _evidence(task, steps, tree):
    """一次加载所有轮次，仅为完成和疑似强制失败的节点读取执行输出。"""
    done = {node for node, step in steps.items() if step.get("state") == "FINISHED"}
    records = {}
    if task.create_method in ("DEBUG", "MOCK"):
        mock = TaskMockData.objects.filter(taskflow_id=task.id).first()
        if mock:
            for node in set(mock.data.get("nodes", [])) & steps.keys():
                records[node] = {"status": "mock", "result": mock.data.get("outputs", {}).get(node, {})}
    attempts = (
        DecisionAttempt.objects.filter(task_id=task.id, node_id__in=steps.keys() - records.keys())
        .order_by("id")
        .values("id", "node_id", "version", "status", "result", "error", "created_at", "finished_at")
    )
    histories = defaultdict(list)
    for attempt in attempts:
        histories[attempt["node_id"]].append(attempt)
    candidates = {
        node: history[-1]
        for node, history in histories.items()
        if steps[node]["state"] == "FAILED"
        and steps[node].get("version")
        and all(item["version"] != steps[node]["version"] for item in history)
    }
    outputs, forced = _decision_outputs(done, candidates)
    now = timezone.now()
    for node, history in histories.items():
        latest = history[-1]
        if node in forced and latest["status"] != "finished":
            latest.update(status="failed", error=FORCED, finished_at=forced[node] or latest["finished_at"])
        record = latest.copy() if node in forced or latest["version"] == steps[node].get("version") else {}
        if record:
            record["detail"] = _history_item(latest, now)
        if len(history) > 1:
            record["history"] = [_history_item(item, now) for item in history]
        records[node] = record
    if not done:
        return records, {}, {}
    keys = {gate["decision_var"] for node, _, gate in bindings(tree) if node in done}
    context = BambooDjangoRuntime().get_context_values(task.instance_id, keys)
    return records, outputs, {c.key: c.value for c in context}


def _matched_flow(tree, node, route, values, hidden, children, routed):
    gate = tree["gateways"][route]
    var = gate["decision_var"]
    key = values["selected_branch"]
    if not key or key != values["route_key"] or hidden.get(var) != key or not values["decision_id"]:
        return None
    if values["decision_status"] != ("abstained" if key == "review" else "selected"):
        return None
    if gate.get("default_condition") or gate["type"] != "ExclusiveGateway":
        return None
    if tree["flows"][gate["incoming"]]["source"] != node or tree["constants"][var]["source_info"] != {
        node: ["route_key"]
    }:
        return None
    lang = (gate.get("extra_info") or {}).get("parse_lang") or "boolrule"
    branches = {b["key"] for b in gate[CODE]["branches"]}
    conditions = gate["conditions"]
    if set(conditions) != set(gate["outgoing"]) or len(conditions) != len(branches):
        return None
    targets = set()
    hit = None
    for fid, condition in conditions.items():
        branch = condition["decision_key"]
        flow = tree["flows"][fid]
        target = flow["target"]
        if branch not in branches or target in targets or flow["source"] != route or flow.get("is_default"):
            return None
        branches.remove(branch)
        targets.add(target)
        if condition["evaluate"] != expression(lang, var, branch):
            return None
        if key == branch:
            hit = fid
        # A shared join can have been reached by another path.
        if children.get(target, {}).get("state") not in (None, "CREATED") and (not routed or branch != key):
            if sum(edge["target"] == target for edge in tree["flows"].values()) == 1:
                return None
    return hit


def _project_one(task, node, route, children, gateway, tree, evidence, active):
    records, outputs, hidden = evidence
    step = children[node]
    record = records.get(node, {})
    values = outputs.get(node)
    plugin_state = step["state"]
    route_state = gateway.get("state", "CREATED")
    info = step[CODE] = {
        "analysis": plugin_state,
        "route": route_state,
        "phase": "pending",
        "selected_flow_ids": [],
        "analysis_elapsed": step.get("elapsed_time"),
        "route_elapsed": gateway.get("elapsed_time"),
        "route_start_time": gateway.get("start_time"),
        "route_version": gateway.get("version"),
    }
    if record.get("status") == "mock":
        info["is_mock"] = True
    if "detail" in record:
        info["attempt_elapsed"] = record["detail"]["elapsed"]
        info["attempt_started_at"] = record["detail"]["started_at"]
        info["attempt_status"] = record["status"]
        if record["error"] == FORCED:
            info["forced_at"] = record["detail"].get("finished_at")
            info["operator"] = record["detail"]["operator"]
    if "history" in record:
        info["history"] = record["history"]
    if any(s.get("skip") or s.get("error_ignored") for s in (step, gateway)):
        info.update(phase="inconsistent")
        step["state"] = "FAILED"
        return
    if plugin_state == "FAILED":
        if route_state != "CREATED" or record.get("status") == "finished":
            info.update(phase="inconsistent", error="已有执行结果，请核对决策状态")
            return
        info.update(phase="analysis_failed", error=record.get("error") or "AI 分析失败", version=step.get("version"))
        if record.get("status") == "failed":
            info["failure_type"] = _failure_type(record["error"])
            if active and info["version"] and available():
                info["action"] = "redecide"
        return
    if plugin_state != "FINISHED":
        if plugin_state == "RUNNING":
            if record.get("status") in ("finished", "failed"):
                info.update(phase="syncing")
                return
            info.update(phase="analyzing")
            if active and route_state == "CREATED" and record.get("status") in ("pending", "running"):
                info["force_version"] = record["version"]
        return

    step["state"] = "RUNNING"
    step["finish_time"] = gateway.get("finish_time", "")
    step["elapsed_time"] = (info["analysis_elapsed"] or 0) + (info["route_elapsed"] or 0)
    if (
        not values
        or not record.get("status")
        or (route_state != "FINISHED" and tree["gateways"][route]["decision_var"] not in hidden)
    ):
        info.update(phase="syncing")
        return
    original = record["result"]
    routed = route_state == "FINISHED"
    try:
        matches = record["status"] in ("finished", "mock") and all(
            original[k] == values[k] for k in (*OUTPUTS, "route_key")
        )
        hit = matches and _matched_flow(tree, node, route, values, hidden, children, routed)
    except (KeyError, TypeError, ValueError):
        hit = None
    if not hit:
        info.update(phase="inconsistent", error="决策结果与分支不一致")
        step["state"] = "FAILED"
        return
    key = original["selected_branch"]
    info.update(proposed_branch=key, **{k: original[k] for k in OUTPUTS if k != "selected_branch"})
    if record["status"] == "finished" and original.get("explanation"):
        info["explanation"] = original["explanation"]
    if routed:
        step["state"] = "FINISHED"
        info.update(phase="routed", selected_flow_ids=[hit], selected_branch=key, route_source="derived")
    elif route_state == "FAILED":
        step["state"] = "FAILED"
        info.update(phase="route_failed", version=gateway.get("version"), error="选路失败，已保留本次分析结果")
        if active and info["version"]:
            info["action"] = "retry_route"
    else:
        info.update(phase="routing")


def _decision_times(step, plugin, gateway, now):
    """区分分析请求、引擎等待和选路，使用同一时钟，旧无时间数据时沿用原值。"""
    info = step[CODE]
    start, end = plugin
    route_start, route_end = gateway
    if not start:
        return
    if route_start:
        info["route_elapsed"] = max(0, ((route_end or now) - route_start).total_seconds())
    finish = (route_end or now) if route_start else (end or now)
    total = max(0, (finish - start).total_seconds())
    analysis = info.get("attempt_elapsed")
    if analysis is not None:
        info["analysis_elapsed"] = analysis
        measured = analysis + (info.get("route_elapsed") or 0)
        info["wait_elapsed"] = max(0, total - measured)
        total = max(total, measured)
    else:
        info["analysis_elapsed"] = max(0, ((end or now) - start).total_seconds())
    step["elapsed_time"] = total


def project_states(task, status, times=None):
    mapping = (task.extra_info or {}).get(ROUTES)
    if not mapping:
        return
    children = status.get("children", {})
    steps = {node: children[node] for node in mapping if node in children}
    tree = task.execution_data if steps else {}
    evidence = _evidence(task, steps, tree) if steps else ({}, {}, {})
    revoked = task.is_revoked or status.get("state") == "REVOKED"
    paused = status.get("state") in ("SUSPENDED", "NODE_SUSPENDED", "BLOCKED")
    active = not (revoked or paused or task.is_finished or task.is_expired)
    now = timezone.now()
    for node, route in mapping.items():
        gateway = children.pop(route, {})
        errors = status.get("ex_data", {})
        errors.pop(route, None)
        if node not in steps:
            if gateway:
                children[node] = {
                    "id": node,
                    "state": "RUNNING",
                    "children": {},
                    CODE: {"phase": "syncing", "selected_flow_ids": []},
                }
            continue
        step = steps[node]
        _project_one(task, node, route, children, gateway, tree, evidence, active)
        info = step[CODE]
        if times and node in times:
            _decision_times(step, times[node], times.get(route, (None, None)), now)
        step.pop("schedule_type", None)
        if info["phase"] != "routed":
            states = {info["analysis"], info["route"]}
            if revoked or "REVOKED" in states:
                info.update(phase="revoked")
                step["state"] = "REVOKED"
            elif paused or "SUSPENDED" in states:
                info.update(phase="paused")
                step["state"] = "SUSPENDED"
            if info["phase"] in ("paused", "revoked"):
                info.pop("action", None)
        if info["phase"] == "inconsistent" and status.get("state") in ("FINISHED", "RUNNING"):
            status["state"] = "FAILED"
        if "ex_data" in status and step["state"] == "FAILED":
            errors[node] = info.get("error", "AI 决策失败")


@transaction.atomic
def force_fail_decision(task, node, version, operator, runtime):
    """与模型回写按相同顺序锁定状态和本轮记录，拒绝迟到的确认。"""
    route = (task.extra_info or {}).get(ROUTES, {}).get(node)
    if task.is_finished:
        raise ValueError("本轮决策已结束，无法强制失败")
    if not route or task.is_revoked or task.is_expired:
        raise ValueError("任务不可操作")
    states = State.objects.filter(root_id=task.instance_id)
    if not states.filter(node_id=task.instance_id, name="RUNNING").exists():
        raise ValueError("任务不可操作")
    state = states.select_for_update().filter(node_id=node, name="RUNNING", version=version).first()
    if not state or states.filter(node_id=route).exclude(name="CREATED").exists():
        raise ValueError("决策状态已变化，请刷新")
    attempt = (
        DecisionAttempt.objects.select_for_update()
        .only("id")
        .filter(task_id=task.id, node_id=node, version=version, status__in=("pending", "running"))
        .first()
    )
    if not attempt or runtime.get_execution_data_outputs(node).get("attempt") != attempt.pk:
        raise ValueError("决策状态已变化，请刷新")
    result = engine_api.forced_fail_activity(runtime=runtime, node_id=node, ex_data=FORCED)
    if not result.result:
        transaction.set_rollback(True)
        return result
    state.refresh_from_db(fields=["archived_time"])
    DecisionAttempt.objects.filter(pk=attempt.pk).update(
        status="failed",
        error=FORCED,
        payload="",
        finished_at=state.archived_time or timezone.now(),
        result={"operator": operator},
    )
    return result


def retry_target(task, node, params):
    """Only an action offered for the latest, verified logical state may be executed."""
    from bkflow.task.operations import TaskOperation

    mapping = task.extra_info.get(ROUTES, {})
    if node not in mapping or set(params) - {"space_id", "decision_action", "decision_version"}:
        raise ValueError("请通过 AI 决策节点重试，禁止修改参数")
    if not State.objects.filter(node_id=task.instance_id, name="RUNNING").exists():
        raise ValueError("任务不可重试")
    result = TaskOperation(task).get_task_states()
    info = (result.data or {}).get("children", {}).get(node, {}).get(CODE, {}) if result.result else {}
    action = info.get("action")
    if not action or action != params.get("decision_action") or info["version"] != params.get("decision_version"):
        raise ValueError("决策状态已变化，请刷新")
    if action == "retry_route":
        return mapping[node]
    if not available():
        raise ValueError("平台尚未配置 AI 决策")
    return node


def retry_decision(task, node, params, runtime):
    # Serialize confirmations for a failed version without holding a DB transaction over engine dispatch.
    target = retry_target(task, node, params)
    key = f"ai_decision_retry:{task.id}:{target}:{params['decision_version']}"
    # 默认 Django cache 可能是 DummyCache，必须使用引擎各进程共享的 Redis。
    try:
        lock = settings.redis_inst.lock(key, timeout=120)
        acquired = lock.acquire(blocking=False)
    except (AttributeError, RedisError) as exc:
        raise ValueError("重试锁不可用，请稍后重试") from exc
    if not acquired:
        raise ValueError("本轮重试已提交，请刷新")
    accepted = False
    try:
        result = _dispatch_retry(task, node, target, params["decision_version"], runtime)
        accepted = result.result
        return result
    finally:
        if not accepted:
            try:
                lock.release()
            except LockNotOwnedError:
                # 锁已过期，不能释放其他请求的新锁。
                pass
            except RedisError:
                logger.warning("AI decision retry lock release failed, waiting for expiry")


def _close_forced_attempt(states, attempts, outputs):
    """持锁核对强制失败对应的最新尝试，终止尚未返回的分析。"""
    with transaction.atomic():
        state = states.select_for_update().first()
        latest = attempts.select_for_update().values("id", "status", "created_at", "finished_at").first()
        if not state or not latest or not _forced_attempt(latest, outputs, state.started_time):
            raise ValueError("决策状态已变化，请刷新")
        if latest["status"] not in ("pending", "running", "failed"):
            raise ValueError("决策状态已变化，请刷新")
        # 迟到的 worker 可能已将本轮记为失效，重试覆盖执行输出前保留强制失败凭据。
        DecisionAttempt.objects.filter(pk=latest["id"]).update(
            status="failed",
            error=FORCED,
            payload="",
            finished_at=state.archived_time or latest["finished_at"] or timezone.now(),
        )


def _dispatch_retry(task, node, target, version, runtime):
    """持锁复核节点版本，重新分析时复用原执行输入。"""
    state = dict(node_id=target, root_id=task.instance_id, name="FAILED", version=version)
    if target != node:
        if not State.objects.filter(**state).exists():
            raise ValueError("决策状态已变化，请刷新")
        return engine_api.retry_node(runtime=runtime, node_id=target)
    row = ExecutionData.objects.filter(node_id=node).first()
    serializer = SerializerMixin()
    inputs = serializer._deserialize(row.inputs, row.inputs_serializer) if row else {}
    if not isinstance(inputs, dict) or not isinstance(inputs.get("context"), dict):
        raise ValueError("本次分析输入已失效")
    outputs = serializer._deserialize(row.outputs, row.outputs_serializer)
    attempts = DecisionAttempt.objects.filter(task_id=task.id, node_id=node).order_by("-id")
    if isinstance(outputs, dict) and outputs.get("_forced_failed") is True:
        _close_forced_attempt(State.objects.filter(**state), attempts, outputs)
    else:
        latest_failed = attempts.filter(pk=Subquery(attempts.values("pk")[:1]), version=version, status="failed")
        if not State.objects.filter(Exists(latest_failed), **state).exists():
            raise ValueError("决策状态已变化，请刷新")
    return engine_api.retry_node(runtime=runtime, node_id=node, data={"context": inputs["context"]})
