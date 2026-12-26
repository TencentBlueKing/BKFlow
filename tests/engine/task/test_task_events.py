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

from contextlib import contextmanager, nullcontext
from datetime import timedelta
from types import SimpleNamespace

import pytest
from bamboo_engine import states
from bamboo_engine.api import EngineAPIResult
from django.conf import settings
from django.utils import timezone
from pipeline.contrib.diagnostics import recovery, recovery_runner
from pipeline.eri.models import CallbackData, Process, Schedule, State
from pipeline.eri.runtime import BambooDjangoRuntime

from bkflow.task.celery.tasks import auto_retry_node
from bkflow.task.domains.callback import (
    TaskCallBacker,
    reconcile_events,
    register_event,
)
from bkflow.task.engine_patches import restrict_s1_replay
from bkflow.task.models import (
    AutoRetryNodeStrategy,
    TaskFlowRelation,
    TaskInstance,
    TaskNodeEvent,
)
from bkflow.task.operations import TaskNodeOperation, TaskOperation
from bkflow.task.signals.handlers import (
    bamboo_engine_eri_post_set_state_handler,
    task_callback,
)

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def child(mocker):
    """隔离消息和锁，实际使用引擎状态、回调数据和父子关系表。"""
    mocker.patch.object(settings, "redis_inst", create=True)
    mocker.patch("bkflow.task.signals.handlers._node_timeout_info_update")
    mocker.patch("bkflow.task.signals.handlers.send_task_message.apply_async")
    mocker.patch.object(task_callback, "apply_async")
    mocker.patch.object(auto_retry_node, "apply_async")
    mocker.patch("bkflow.task.domains.callback.redis_lock", side_effect=lambda *a, **kw: nullcontext((True, None)))
    parent = TaskInstance.objects.create(instance_id="parent", space_id=1)
    task = TaskInstance.objects.create(instance_id="child", space_id=1, trigger_method="sub_canvas")
    TaskFlowRelation.objects.create(
        task_id=task.id,
        parent_task_id=parent.id,
        root_task_id=parent.id,
        extra_info={
            "node_id": "p",
            "node_version": "pv",
            "trigger_method": task.trigger_method,
            "event_tracking": True,
        },
    )
    State.objects.create(node_id="p", root_id="parent", version="pv", name=states.RUNNING)
    State.objects.create(node_id="child", root_id="child", version="cv", name=states.RUNNING)
    Process.objects.create(root_pipeline_id="child", priority=1, queue=settings.BKFLOW_MODULE.code or "")
    return task


def complete(child):
    """在无信号条件下形成根完成及可读输出。"""
    BambooDjangoRuntime().set_execution_data_outputs(child.instance_id, {"answer": 42})
    State.objects.filter(node_id="child").update(name=states.FINISHED)
    return State.objects.get(node_id="child")


def ready_parent():
    """建立本轮父节点调度与休眠进程。"""
    process = Process.objects.create(
        root_pipeline_id="parent", current_node_id="p", priority=1, pipeline_stack='["parent"]'
    )
    return Schedule.objects.create(node_id="p", version="pv", type=1, process_id=process.id)


def consume(event):
    """模拟到期消息，重复投递仍须经过条件认领。"""
    TaskNodeEvent.objects.filter(pk=event.pk).update(next_check=timezone.now())
    result = task_callback(event_id=event.pk)
    event.refresh_from_db()
    return result


@pytest.mark.parametrize("trigger", ["subprocess", "sub_canvas"])
def test_lost_initial_message_and_early_callback(child, mocker, trigger):
    """首次消息丢失后复核，锁忙、未休眠和未建调度均可补交。"""
    child.trigger_method = trigger
    child.save()
    complete(child)
    reconcile_events()
    event = TaskNodeEvent.objects.get(task_id=child.pk)
    assert task_callback.apply_async.call_args.kwargs["queue"] == f"task_callback_{settings.BKFLOW_MODULE.code}"
    mocker.patch("bkflow.task.domains.callback.redis_lock", return_value=nullcontext((False, None)))
    assert not consume(event)
    assert event.status == event.PENDING and "锁" in event.reason
    mocker.patch("bkflow.task.domains.callback.redis_lock", side_effect=lambda *a, **kw: nullcontext((True, None)))
    assert not consume(event)
    assert "休眠" in event.reason
    schedule = ready_parent()
    schedule.delete()
    assert not consume(event)
    assert "未创建" in event.reason
    Schedule.objects.create(node_id="p", version="pv", type=1, process_id=schedule.process_id)
    mocker.patch("bamboo_engine.engine.Engine.hook_dispatch")
    dispatch = mocker.patch.object(BambooDjangoRuntime, "schedule")
    assert consume(event)
    assert not task_callback(event_id=event.pk)
    assert event.status == event.ACCEPTED
    dispatch.assert_called_once()
    assert CallbackData.objects.count() == 1


def test_unknown_after_persistence_is_not_replayed(child, mocker):
    """落回调数据后发送异常，后台与旧消息均不能重放。"""
    ready_parent()
    event, _ = register_event(child, complete(child), TaskNodeEvent.PENDING)
    mocker.patch("bamboo_engine.engine.Engine.hook_dispatch")
    dispatch = mocker.patch.object(BambooDjangoRuntime, "schedule", side_effect=TimeoutError)
    assert not consume(event)
    assert event.status == event.REVIEW and "回调记录" in event.reason
    task_callback(child.id, 0, task_success=True)
    reconcile_events()
    dispatch.assert_called_once()
    assert CallbackData.objects.count() == 1


def test_legacy_callback_and_exhaustion(mocker, child):
    """无事件 ID 的旧消息按来源去重，耗尽后保留原因。"""
    mocker.patch.object(settings, "REQUEST_RETRY_NUMBER", 0)
    complete(child)
    relation = TaskFlowRelation.objects.get(task_id=child.id)
    relation.extra_info.pop("event_tracking")
    relation.save()
    task_callback(child.id, task_success=True)
    task_callback(task_id=child.id, retry_times=1, task_success=True)
    event = TaskNodeEvent.objects.get(task_id=child.id)
    assert not consume(event)
    assert event.status == event.REVIEW and "耗尽" in event.reason
    assert task_callback.apply_async.call_count == 1


@pytest.mark.parametrize("count", [0, 2])
def test_missing_or_ambiguous_relation(child, count):
    """关系缺失或重复均不能取首条执行。"""
    relation = TaskFlowRelation.objects.get(task_id=child.id)
    if count:
        relation.pk = None
        relation.save()
    else:
        relation.delete()
    assert not TaskCallBacker(child.id).check_record_existence()
    event, _ = register_event(child, complete(child), TaskNodeEvent.PENDING)
    assert event.status == event.REVIEW


@pytest.mark.parametrize("method", ["retry", "skip"])
@pytest.mark.parametrize("outcome", ["accepted", "rejected", "failed_again", "other_branch"])
def test_parent_recovery_after_child_operation(child, method, outcome, mocker):
    """手工操作受理才恢复父节点，极快失败和并行失败均保留原错误。"""
    runtime = BambooDjangoRuntime()
    schedule = ready_parent()
    State.objects.filter(node_id="p").update(name=states.FAILED, archived_time=timezone.now())
    runtime.set_execution_data_outputs("p", {"task_id": child.id, "ex_data": "子任务执行失败，请检查失败节点"})
    source = State.objects.create(root_id="child", node_id="c", name=states.FAILED, version="v1")
    old, _ = register_event(child, source, TaskNodeEvent.PENDING)
    if outcome == "other_branch":
        State.objects.create(root_id="child", node_id="other", name=states.FAILED, version="v1")

    def operate(**kwargs):
        assert runtime.get_state("p").name == states.FAILED
        if outcome != "rejected":
            source.version = "v2"
            source.name = states.FAILED if outcome == "failed_again" else states.RUNNING
            source.save()
        return EngineAPIResult(outcome != "rejected", "test")

    mocker.patch("bamboo_engine.api.get_data", return_value=EngineAPIResult(True, "test"))
    mocker.patch(f"bamboo_engine.api.{method}_node", side_effect=operate)
    result = getattr(TaskNodeOperation(child, "c"), method)(operator="user")
    assert result.result == (outcome != "rejected")
    assert runtime.get_state("p").name == (states.RUNNING if outcome == "accepted" else states.FAILED)
    assert ("ex_data" in runtime.get_execution_data_outputs("p")) == (outcome != "accepted")
    assert Schedule.objects.filter(id=schedule.id).exists()
    if outcome == "accepted":
        assert not consume(old)
        assert old.status == old.STALE
        event, _ = register_event(child, complete(child), TaskNodeEvent.PENDING)
        callback = mocker.patch("bamboo_engine.api.callback", return_value=EngineAPIResult(True, "accepted"))
        assert consume(event)
        callback.assert_called_once()


def fail_signal(version):
    """使用实际失败信号入口。"""
    bamboo_engine_eri_post_set_state_handler(
        sender=None, node_id="c", to_state=states.FAILED, version=version, root_id="child", parent_id="child", loop=1
    )


def test_auto_retry_abandonment(child, mocker):
    """超过短等待后重排，预算耗尽后父回调与失败消息各一次。"""
    mocker.patch.object(settings, "REQUEST_RETRY_NUMBER", 1)
    notify = mocker.patch("bkflow.task.signals.handlers.send_task_message.apply_async")
    strategy = AutoRetryNodeStrategy.objects.create(taskflow_id=child.id, root_pipeline_id="child", node_id="c")
    State.objects.create(node_id="c", root_id="child", name=states.FAILED, version="v1")
    fail_signal("v1")
    fail_signal("v1")
    event = TaskNodeEvent.objects.get()
    task_callback.apply_async.assert_called_once()
    message = task_callback.apply_async.call_args.kwargs
    assert message["queue"] == f"node_auto_retry_{settings.BKFLOW_MODULE.code}"
    assert message["kwargs"] == {"task_id": None, "event_id": event.pk, "event_status": event.AUTO}
    task_callback(**message["kwargs"])
    event.refresh_from_db()
    assert event.status == event.AUTO and event.attempts == 1
    TaskNodeEvent.objects.filter(pk=event.pk).update(next_check=timezone.now())
    auto_retry_node(event_id=event.pk)
    auto_retry_node(event_id=event.pk)
    strategy.refresh_from_db()
    assert strategy.retry_times == 0
    notify.assert_called_once()
    assert [call.kwargs["kwargs"]["event_status"] for call in task_callback.apply_async.call_args_list] == [
        event.AUTO,
        event.AUTO,
        event.PENDING,
    ]


def test_fast_retry_failure(child, mocker):
    """新失败先于第一次调用返回时，等待计数再判断预算。"""
    strategy = AutoRetryNodeStrategy.objects.create(
        taskflow_id=child.id, root_pipeline_id="child", node_id="c", max_retry_times=1
    )
    State.objects.create(node_id="c", root_id="child", name=states.FAILED, version="v1")
    mocker.patch("bkflow.task.celery.tasks._ensure_node_can_retry", return_value=True)

    def retry(**kwargs):
        State.objects.filter(node_id="c").update(version="v2")
        fail_signal("v2")
        auto_retry_node(event_id=TaskNodeEvent.objects.get(version="v2").pk)
        return EngineAPIResult(True, "accepted")

    call = mocker.patch("bkflow.task.celery.tasks.TaskNodeOperation.retry", side_effect=retry)
    fail_signal("v1")
    auto_retry_node(event_id=TaskNodeEvent.objects.get(version="v1").pk)
    event = TaskNodeEvent.objects.get(version="v2")
    TaskNodeEvent.objects.filter(pk=event.pk).update(next_check=timezone.now())
    auto_retry_node(event_id=event.pk)
    strategy.refresh_from_db()
    assert strategy.retry_times == 1
    call.assert_called_once()
    assert (
        sum(call.kwargs["kwargs"]["event_status"] == event.PENDING for call in task_callback.apply_async.call_args_list)
        == 1
    )


def test_child_start_rechecks_process(child):
    """首发不明时保留原实例，已有节点进度时认定启动成功。"""
    operation = TaskOperation(child)
    assert not operation._child_start_result().result
    Process.objects.filter(root_pipeline_id="child").update(current_node_id="first")
    assert operation._child_start_result().result


def test_s1_preview_and_old_plan(mocker):
    """旧包只安装一次，新包使用原生防护，人工确认和旧计划均不得派发。"""
    plan_func = recovery.plan_replay
    restrict_s1_replay()
    assert recovery.plan_replay is recovery_runner.plan_replay is plan_func
    assert bool(getattr(plan_func, "_bkflow_s1_guard", False)) == (not hasattr(recovery, "BLOCKER_S1_COMPLETION"))
    case = SimpleNamespace(status=recovery.DiagnosticCase.STATUS_OPEN, stuck_type=recovery.EXECUTE_DISPATCH_LOST)
    mocker.patch.object(recovery, "_signature_message", return_value=("key", {"kind": "execute"}, []))
    mocker.patch.object(recovery, "_safety_blockers", return_value=[])
    mocker.patch.object(recovery, "_skip_origin", return_value=False)
    mocker.patch.object(recovery, "_in_flight", return_value=False)
    mocker.patch.object(recovery, "record")
    dispatch = mocker.patch.object(recovery, "dispatch")
    plan = recovery.plan_replay(case, confirm_risk=True)
    assert len(plan.blockers) == 1 and "S1" in plan.blockers[0]
    _, error = recovery_runner.apply_plan(plan._replace(blockers=[]), recovery.DiagnosticRecovery.TRIGGER_AUTO)
    assert "S1" in error
    dispatch.assert_not_called()


def test_same_parent_version_retry_and_reconcile(child, mocker):
    """首次失败真实落回调行后，恢复父节点，丢失的成功信号仍可补交。"""
    runtime = BambooDjangoRuntime()
    ready_parent()
    mocker.patch("bamboo_engine.engine.Engine.hook_dispatch")
    schedule = mocker.patch.object(BambooDjangoRuntime, "schedule")
    source = State.objects.create(root_id="child", node_id="c", name=states.FAILED, version="v1")
    event, _ = register_event(child, source, TaskNodeEvent.PENDING)
    assert consume(event)
    State.objects.filter(node_id="p").update(name=states.FAILED, archived_time=timezone.now())
    runtime.set_execution_data_outputs("p", {"task_id": child.id, "ex_data": "子任务执行失败，请检查失败节点"})
    source.delete()
    child.change_parent_task_node_state_to_running()
    complete(child)
    reconcile_events()
    success = TaskNodeEvent.objects.get(state=states.FINISHED)
    assert consume(success)
    assert schedule.call_count == 2
    assert CallbackData.objects.filter(node_id="p", version="pv").count() == 2
    assert not task_callback(event_id=event.pk)


def test_same_version_new_archive_is_distinct(child):
    """多层父链沿用版本，归档时间变化后允许再次传递失败。"""
    source = State.objects.create(root_id="child", node_id="c", name=states.FAILED, version="v1")
    old, _ = register_event(child, source, TaskNodeEvent.PENDING)
    source.archived_time = timezone.now()
    source.save()
    new, created = register_event(child, source, TaskNodeEvent.PENDING)
    assert created and old.pk != new.pk and not old.is_current() and new.is_current()


def test_fast_completion_before_retry_returns(child, mocker):
    """子节点瞬间完成，第一次消息必须等受理结论。"""
    ready_parent()
    runtime = BambooDjangoRuntime()
    State.objects.filter(node_id="p").update(name=states.FAILED, archived_time=timezone.now())
    runtime.set_execution_data_outputs("p", {"task_id": child.id, "ex_data": "子任务执行失败，请检查失败节点"})
    source = State.objects.create(root_id="child", node_id="c", name=states.FAILED, version="v1")

    def retry(**kwargs):
        source.delete()
        event, _ = register_event(child, complete(child), TaskNodeEvent.PENDING)
        assert not consume(event)
        assert event.status == event.PENDING and "子操作" in event.reason
        assert runtime.get_state("p").name == states.FAILED
        return EngineAPIResult(True, "accepted")

    mocker.patch("bamboo_engine.api.get_data", return_value=EngineAPIResult(True, "ok"))
    mocker.patch("bamboo_engine.api.retry_node", side_effect=retry)
    callback = mocker.patch("bamboo_engine.api.callback", return_value=EngineAPIResult(True, "ok"))
    assert TaskNodeOperation(child, "c").retry(operator="user").result
    assert runtime.get_state("p").name == states.RUNNING
    assert consume(TaskNodeEvent.objects.get(state=states.FINISHED))
    callback.assert_called_once()


@pytest.mark.parametrize("service_name", ["subcanvas", "subprocess"])
def test_late_failure_does_not_finish_schedule(child, service_name):
    """引擎已受理但调度晚到时，过期失败不能触发插件结束或写循环输出。"""
    from bamboo_engine.eri import ScheduleType
    from pipeline.core.data.base import DataObject
    from pipeline.eri.imp.service import ServiceWrapper

    from bkflow.pipeline_plugins.components.collections.subcanvas_plugin.v1_0_0 import (
        SubcanvasPluginService,
    )
    from bkflow.pipeline_plugins.components.collections.subprocess_plugin.v1_0_0 import (
        SubprocessPluginService,
    )

    source = State.objects.create(root_id="child", node_id="c", name=states.FAILED, version="v1")
    old, _ = register_event(child, source, TaskNodeEvent.ACCEPTED)
    source.delete()
    service = SubcanvasPluginService() if service_name == "subcanvas" else SubprocessPluginService()
    service.setup_runtime_attrs(id="p", version="pv")
    data = DataObject(inputs={}, outputs={"task_id": child.id})
    payload = {"task_event_id": old.id, "task_success": False}
    assert service.callback_lock_retryable(payload)
    assert service.plugin_schedule(data, DataObject(inputs={}), payload)
    assert not service.is_schedule_finished()
    assert ServiceWrapper(service).schedule_type() == ScheduleType.MULTIPLE_CALLBACK
    assert data.get_one_of_outputs("ex_data") is None


@pytest.mark.parametrize("code, suffix", [(None, "None"), ("", ""), ("default", "default"), ("lts", "lts")])
def test_child_routing_with_legacy_queues(child, monkeypatch, code, suffix):
    """子进程按 ERI 队列筛选，存量回调和补投沿用本模块消息后缀。"""
    monkeypatch.setattr(settings.BKFLOW_MODULE, "code", code)
    process = Process.objects.filter(root_pipeline_id=child.instance_id)
    process.update(queue="other")
    complete(child)
    task_callback(child.id, task_success=True)
    assert not TaskNodeEvent.objects.exists()

    process.update(queue=code or "")
    task_callback(child.id, task_success=True)
    event = TaskNodeEvent.objects.get()
    assert event.module == suffix
    reconcile_events()
    assert task_callback.apply_async.call_count == 2
    for call in task_callback.apply_async.call_args_list:
        assert call.kwargs["queue"] == call.kwargs["routing_key"] == f"task_callback_{suffix}"


def test_reconcile_rotates_and_respects_module(child, mocker, monkeypatch):
    """持续新增关系仍能轮到旧任务，其他模块不接手。"""
    mocker.patch("django.core.cache.cache.get", return_value=None)
    relation = TaskFlowRelation.objects.get(task_id=child.id)
    relation.pk = None
    relation.task_id = child.id + 1
    relation.save()
    seen = mocker.patch("bkflow.task.domains.callback.reconcile_child")
    reconcile_events(batch=1)
    relation.pk = None
    relation.task_id += 1
    relation.save()
    reconcile_events(batch=1)
    assert [call.args[0] for call in seen.call_args_list] == [child.id, child.id + 1]
    reconcile_events(batch=1)
    with monkeypatch.context() as context:
        context.setattr(settings.BKFLOW_MODULE, "code", "another")
        reconcile_events(batch=1)
    reconcile_events(batch=1)
    assert [call.args[0] for call in seen.call_args_list[2:]] == [child.id, child.id, child.id + 1]
    event, _ = register_event(child, complete(child), TaskNodeEvent.PENDING)
    TaskNodeEvent.objects.filter(pk=event.pk).update(module="other")
    assert not consume(event)
    assert event.status == event.PENDING


def test_concurrent_scanners_share_module_progress(child):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connection, connections

    from bkflow.task.domains.callback import _next_child_batch

    if not connection.features.has_select_for_update:
        pytest.skip("requires row locking")
    relation = TaskFlowRelation.objects.get(task_id=child.id)
    relation.pk = None
    relation.task_id = child.id + 1
    relation.save()
    barrier = Barrier(2, timeout=10)

    def scan():
        try:
            barrier.wait()
            return _next_child_batch("parallel", 1)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(scan) for _ in range(2)]
        assert sorted(result.result(timeout=15) for result in results) == [[child.id], [child.id + 1]]
    assert _next_child_batch("parallel", 1) == [child.id]


def test_late_start_completion_cannot_create_second_child(child, mocker):
    """原实例迟到完成后，同轮人工与自动重试都不能再次启动子插件。"""
    parent = TaskInstance.objects.get(instance_id="parent")
    assert not TaskOperation(child)._child_start_result().result
    complete(child)
    TaskInstance.objects.filter(pk=child.pk).update(is_finished=True, is_started=True)
    State.objects.filter(node_id="p").update(name=states.FAILED)
    mocker.patch("bamboo_engine.api.get_data", return_value=EngineAPIResult(True, "ok"))
    retry = mocker.patch("bamboo_engine.api.retry_node", return_value=EngineAPIResult(True, "ok"))
    for operator in ["system", "user"]:
        result = TaskNodeOperation(parent, "p").retry(operator=operator)
        assert not result.result and str(child.pk) in result.message
    retry.assert_not_called()
    State.objects.filter(node_id="p").update(version="next")
    assert TaskNodeOperation(parent, "p").retry(operator="user").result
    retry.assert_called_once()


def test_legacy_history_without_receipt_is_not_replayed(child):
    """历史关系缺少来源证据，按调度核对，禁止扫描无节点索引的回调表。"""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    ready_parent()
    complete(child)
    relation = TaskFlowRelation.objects.get(task_id=child.pk)
    relation.extra_info.pop("event_tracking")
    relation.save()
    with CaptureQueriesContext(connection) as queries:
        reconcile_events()
        reconcile_events()
    assert all(CallbackData._meta.db_table not in item["sql"] for item in queries)
    assert TaskNodeEvent.objects.get(task_id=child.pk).status == TaskNodeEvent.REVIEW
    task_callback.apply_async.assert_not_called()


def test_parallel_failures_submit_only_one_callback(child, mocker):
    """两条分支在第一次回调消费前失败，只交接一次，第二个来源仍可追查。"""
    ready_parent()
    callback = mocker.patch("bamboo_engine.api.callback", return_value=EngineAPIResult(True, "ok"))
    for index in range(2):
        source = State.objects.create(root_id="child", node_id=f"branch{index}", version="v1", name=states.FAILED)
        event, _ = register_event(child, source, TaskNodeEvent.PENDING)
        assert consume(event) == (index == 0)
    for _ in range(settings.REQUEST_RETRY_NUMBER + 1):
        assert not consume(event)
    callback.assert_called_once()
    assert event.status == TaskNodeEvent.PENDING and event.attempts == 0
    # The first failure was skipped before the parent plugin could consume it.
    State.objects.filter(node_id="branch0").update(name=states.FINISHED)
    assert consume(event)
    assert callback.call_count == 2


def test_parallel_claim_during_slow_callback(child, mocker):
    """首条回调尚未返回，即使 Redis 租约失效，另一条分支也只能等候。"""
    ready_parent()
    events = []
    for index in range(2):
        source = State.objects.create(root_id="child", node_id=f"branch{index}", version="v1", name=states.FAILED)
        event, _ = register_event(child, source, TaskNodeEvent.PENDING)
        events.append(event)
    first, second = events

    def slow_callback(**kwargs):
        assert not consume(second)
        assert second.status == TaskNodeEvent.PENDING and second.attempts == 0
        assert second.next_check <= timezone.now()
        return EngineAPIResult(True, "ok")

    callback = mocker.patch("bamboo_engine.api.callback", side_effect=slow_callback)
    assert consume(first)
    callback.assert_called_once()
    State.objects.filter(node_id="branch0").update(name=states.FINISHED)
    reconcile_events()
    assert task_callback.apply_async.call_args.kwargs["kwargs"]["event_id"] == second.pk
    callback.side_effect = None
    callback.return_value = EngineAPIResult(True, "ok")
    assert consume(second)
    assert callback.call_count == 2


def test_due_events_rotate_when_queue_does_not_consume(child):
    """首批消息无人消费也应轮到下一条到期记录。"""
    for index in range(2):
        source = State.objects.create(root_id="child", node_id=f"branch{index}", version="v1", name=states.FAILED)
        register_event(child, source, TaskNodeEvent.PENDING)
    reconcile_events(batch=1)
    reconcile_events(batch=1)
    ids = {call.kwargs["kwargs"]["event_id"] for call in task_callback.apply_async.call_args_list}
    assert len(ids) == 2


def test_child_gateway_skip_records_public_action_name(child, mocker):
    from bamboo_engine.eri import NodeType

    State.objects.create(root_id="child", node_id="gateway", version="v1", name=states.FAILED)
    operation = TaskNodeOperation(child, "gateway")
    gateway = mocker.Mock(type=NodeType.ConditionalParallelGateway, targets={"f": "a"}, converge_gateway_id="join")
    mocker.patch.object(operation.runtime, "get_node", return_value=gateway)
    skip = mocker.patch("bamboo_engine.api.skip_conditional_parallel_gateway", return_value=EngineAPIResult(True, "ok"))
    result = operation.skip_cpg(operator="user", flow_ids=["f"], converge_gateway_id="join")
    assert result.result
    skip.assert_called_once()
    event = TaskNodeEvent.objects.get(task_id=child.pk)
    assert event.state == "skip_cpg"
    assert event.status == TaskNodeEvent.ACCEPTED


@pytest.mark.parametrize("accepted", [True, False])
def test_timeout_skip_waits_for_decision(child, mocker, accepted):
    from bkflow.task.node_timeout import ForcedFailAndSkipStrategy

    def fail(operator):
        State.objects.create(root_id="child", node_id="c", name=states.FAILED, version="v1")
        fail_signal("v1")
        assert not TaskNodeEvent.objects.exists()
        return SimpleNamespace(result=True)

    def skip(operator):
        assert not TaskNodeEvent.objects.exists()
        if accepted:
            State.objects.filter(node_id="c").update(name=states.FINISHED)
        return {"result": accepted}

    operation = mocker.patch("bkflow.task.node_timeout.TaskNodeOperation").return_value
    operation.forced_fail.side_effect = fail
    operation.skip.side_effect = skip
    assert ForcedFailAndSkipStrategy().deal_with_timeout_node(child, "c")["result"] == accepted
    assert TaskNodeEvent.objects.filter(node_id="c", status=TaskNodeEvent.PENDING).count() == int(not accepted)


@pytest.mark.parametrize("auto", [False, True])
def test_old_worker_skips_event_and_scan_redelivers(child, mocker, auto):
    """旧 worker 的首个关系查询安全退出，扫描重投后新入口只能执行一次。"""
    from bkflow.task.domains.callback import enqueue_event

    if auto:
        source = State.objects.create(node_id="c", root_id="child", version="v1", name=states.FAILED)
        AutoRetryNodeStrategy.objects.create(taskflow_id=child.id, root_pipeline_id="child", node_id="c")
        mocker.patch("bkflow.task.celery.tasks._ensure_node_can_retry", return_value=True)
        action = mocker.patch.object(TaskNodeOperation, "retry", return_value=EngineAPIResult(True, "ok"))
        event, _ = register_event(child, source, TaskNodeEvent.AUTO)
    else:
        ready_parent()
        action = mocker.patch("bamboo_engine.api.callback", return_value=EngineAPIResult(True, "ok"))
        event, _ = register_event(child, complete(child), TaskNodeEvent.PENDING)
    enqueue_event(event)
    message = task_callback.apply_async.call_args.kwargs["kwargs"]
    assert message["task_id"] is None
    assert not TaskFlowRelation.objects.filter(task_id=message["task_id"]).first()
    reconcile_events()
    assert task_callback.apply_async.call_count == 2
    for call in task_callback.apply_async.call_args_list:
        task_callback(**call.kwargs["kwargs"])
    action.assert_called_once()


def test_delayed_legacy_message_after_scan(child):
    """先扫描再收到旧成功消息，允许接续一次，历史调度未执行。"""
    ready_parent()
    complete(child)
    relation = TaskFlowRelation.objects.get(task_id=child.pk)
    relation.extra_info.pop("event_tracking")
    relation.save()
    reconcile_events()
    assert TaskNodeEvent.objects.get().status == TaskNodeEvent.REVIEW
    task_callback(child.id, task_success=False)
    task_callback.apply_async.assert_not_called()
    for _ in range(2):
        task_callback(child.id, task_success=True)
    assert TaskNodeEvent.objects.get().status == TaskNodeEvent.PENDING
    task_callback.apply_async.assert_called_once()


def test_delayed_legacy_retry_after_scan(child, mocker):
    """扫描等待旧重试时，校验序号并接续原消息。"""
    State.objects.create(node_id="c", root_id="child", version="v1", name=states.FAILED)
    AutoRetryNodeStrategy.objects.create(taskflow_id=child.id, root_pipeline_id="child", node_id="c")
    reconcile_events()
    assert TaskNodeEvent.objects.get().status == TaskNodeEvent.REVIEW
    mocker.patch("bkflow.task.celery.tasks._ensure_node_can_retry", return_value=True)
    retry = mocker.patch.object(TaskNodeOperation, "retry", return_value=EngineAPIResult(True, "ok"))
    for count in [1, 0, 0]:
        auto_retry_node(child.id, "child", "c", count)
    retry.assert_called_once()
    assert TaskNodeEvent.objects.get().status == TaskNodeEvent.RETRIED


def test_scan_finds_missing_parallel_failure(child):
    """已有抑制事件不能遮挡另一条分支的失败。"""
    first = State.objects.create(node_id="a", root_id="child", version="v1", name=states.FAILED)
    register_event(child, first, TaskNodeEvent.SUPPRESSED)
    State.objects.create(node_id="b", root_id="child", version="v1", name=states.FAILED)
    reconcile_events()
    assert TaskNodeEvent.objects.get(node_id="b").status == TaskNodeEvent.PENDING
    task_callback.apply_async.assert_called_once()


def test_callback_lock_errors_before_and_after_acceptance(child, mocker):
    """加锁前异常可重试，受理后释放异常保留受理结果。"""
    ready_parent()
    event, _ = register_event(child, complete(child), TaskNodeEvent.PENDING)
    callback = mocker.patch("bamboo_engine.api.callback", return_value=EngineAPIResult(True, "ok"))
    lock = mocker.patch("bkflow.task.domains.callback.redis_lock", side_effect=ConnectionError)
    assert not consume(event)
    assert event.status == event.PENDING
    callback.assert_not_called()

    @contextmanager
    def release_error(*args, **kwargs):
        yield True, None
        raise ConnectionError

    lock.side_effect = release_error
    assert consume(event)
    assert event.status == event.ACCEPTED
    callback.assert_called_once()


def test_legacy_failure_arrives_after_child_success(child):
    """旧引擎回调晚于子任务成功，父插件继续等待正确结果。"""
    from pipeline.core.data.base import DataObject

    from bkflow.pipeline_plugins.components.collections.subcanvas_plugin.v1_0_0 import (
        SubcanvasPluginService,
    )

    complete(child)
    service = SubcanvasPluginService()
    service.setup_runtime_attrs(id="p", version="pv")
    data = DataObject(inputs={}, outputs={"task_id": child.id})
    payload = {"task_id": child.id, "node_id": "p", "node_version": "pv", "task_success": False}
    assert service.plugin_schedule(data, DataObject(inputs={}), payload)
    assert not service.is_schedule_finished()
    assert data.get_one_of_outputs("ex_data") is None


def test_timeout_after_config_removal_or_task_end(child, mocker):
    """旧超时消息遇到已清理配置、失败节点或结束任务时均不再触发操作。"""
    from bkflow.task.celery.tasks import execute_node_timeout_strategy
    from bkflow.task.models import TimeoutNodeConfig

    handlers = mocker.patch("bkflow.task.celery.tasks.node_timeout_handler")
    assert not execute_node_timeout_strategy("c", "v1")["result"]
    TimeoutNodeConfig.objects.create(
        task_id=child.id, root_pipeline_id="child", node_id="c", action="forced_fail", timeout=60
    )
    Process.objects.filter(root_pipeline_id="child").update(current_node_id="c")
    State.objects.create(node_id="c", root_id="child", version="v1", name=states.FAILED)
    assert not execute_node_timeout_strategy("c", "v1")["result"]
    State.objects.filter(node_id="c").update(name=states.RUNNING)
    TaskInstance.objects.filter(pk=child.pk).update(is_revoked=True)
    assert not execute_node_timeout_strategy("c", "v1")["result"]
    handlers.__getitem__.assert_not_called()


def test_finished_signal_only_notifies_once_after_commit(child, mocker):
    """根完成信号重复、回滚或携带旧版本时，不能提前通知或重复通知。"""
    from django.db import transaction

    notify = mocker.patch("bkflow.task.signals.handlers.send_task_message.apply_async")
    complete(child)

    def signal(version):
        bamboo_engine_eri_post_set_state_handler(
            sender=None,
            node_id="child",
            to_state=states.FINISHED,
            version=version,
            root_id="child",
            parent_id="child",
            loop=1,
        )

    signal("old")
    with transaction.atomic():
        signal("cv")
        transaction.set_rollback(True)
    notify.assert_not_called()
    task_callback.apply_async.assert_not_called()
    with transaction.atomic():
        signal("cv")
        signal("cv")
        notify.assert_not_called()
    notify.assert_called_once()
    task_callback.apply_async.assert_called_once()


def test_child_result_outlives_operation_worker(child, mocker):
    """子操作进程退出后，已完成的子任务在操作保护期结束后仍可交接一次。"""
    ready_parent()
    event, _ = register_event(child, complete(child), TaskNodeEvent.PENDING)
    operation = TaskNodeEvent.objects.create(
        task_id=child.id,
        node_id="c",
        version="v1",
        state="retry",
        archived="request",
        module=event.module,
        status=TaskNodeEvent.OPERATING,
        next_check=timezone.now() + timedelta(minutes=5),
    )
    callback = mocker.patch("bamboo_engine.api.callback", return_value=EngineAPIResult(True, "ok"))
    for _ in range(settings.REQUEST_RETRY_NUMBER + 1):
        assert not consume(event)
    assert event.status == event.PENDING and event.attempts == 0
    callback.assert_not_called()
    TaskNodeEvent.objects.filter(pk=operation.pk).update(next_check=timezone.now())
    reconcile_events()
    operation.refresh_from_db()
    assert operation.status == operation.REVIEW
    assert consume(event)
    assert not task_callback(event_id=event.pk)
    callback.assert_called_once()
