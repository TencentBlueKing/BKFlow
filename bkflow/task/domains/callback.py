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

import logging
from datetime import timedelta

from bamboo_engine import api as bamboo_engine_api
from bamboo_engine import states
from django.conf import settings
from django.db import InterfaceError, OperationalError, transaction
from django.utils import timezone
from pipeline.eri.models import ExecutionData, Process, Schedule, State
from pipeline.eri.runtime import BambooDjangoRuntime

from bkflow.constants import TaskTriggerMethod
from bkflow.task.models import (
    ChildReviewCursor,
    TaskFlowRelation,
    TaskInstance,
    TaskNodeEvent,
)
from bkflow.utils.redis_lock import redis_lock

logger = logging.getLogger("root")
CHILD_TYPES = (TaskTriggerMethod.subprocess.name, TaskTriggerMethod.sub_canvas.name)


def event_module():
    """沿用 BKFlow 消息队列的字符串后缀，未设置模块时旧队列后缀为 None。"""
    return str(settings.BKFLOW_MODULE.code)


def parent_snapshot(task_id):
    """保存父版本，关系冲突时不能任选一条。"""
    try:
        relation = TaskFlowRelation.objects.get(task_id=task_id)
    except (TaskFlowRelation.DoesNotExist, TaskFlowRelation.MultipleObjectsReturned):
        return {}
    info = relation.extra_info or {}
    if not info.get("node_id") or not info.get("node_version"):
        return {}
    return {
        "parent_task_id": relation.parent_task_id,
        "node_id": info["node_id"],
        "node_version": info["node_version"],
        "trigger_method": info.get("trigger_method"),
    }


def legacy_callback_is_current(data, task_id, node_id, version):
    """旧 worker 已写入的回调没有事件 ID，消费前复核绑定和当前结果。"""
    if data["task_id"] != task_id or data.get("node_id") != node_id or data.get("node_version") != version:
        return False
    task = TaskInstance.objects.filter(pk=task_id, is_deleted=False, is_expired=False).first()
    if not task:
        return False
    root = State.objects.filter(node_id=task.instance_id).first()
    if not root:
        return False
    if root.name in (states.FINISHED, states.REVOKED):
        return data.get("task_success") == (root.name == states.FINISHED)
    return (
        data.get("task_success") is False
        and State.objects.filter(root_id=task.instance_id, name=states.FAILED).exists()
    )


def register_event(task, source, status, delay=0, reason=""):
    """先持久化，再交给本模块队列。相同来源只有一个决定。"""
    parent = parent_snapshot(task.id) if task.trigger_method in CHILD_TYPES else {}
    if status == TaskNodeEvent.PENDING and not parent:
        status = TaskNodeEvent.REVIEW
        reason = "子任务关系缺失或冲突"
    due = status in (TaskNodeEvent.PENDING, TaskNodeEvent.AUTO)
    return TaskNodeEvent.objects.get_or_create(
        task_id=task.id,
        node_id=source.node_id,
        version=source.version,
        state=source.name,
        archived=str(source.archived_time),
        defaults={
            "module": event_module(),
            "status": status,
            "parent": parent,
            "reason": reason,
            "next_check": timezone.now() + timedelta(seconds=delay) if due else None,
        },
    )


def enqueue_event(event, delay=0):
    """发布失败时保留到期时间，周期任务重新检查。"""
    from bkflow.task.signals.handlers import task_callback

    if event.status == TaskNodeEvent.AUTO:
        prefix = "node_auto_retry"
    elif event.status == TaskNodeEvent.PENDING:
        prefix = "task_callback"
    else:
        return
    queue = f"{prefix}_{event.module}"
    try:
        # 旧 task_callback 接受额外参数，task_id 为空时找不到关系并安全退出。
        # 两类事件均保留到期时间，旧 worker 消费后由扫描重新派发给新 worker。
        task_callback.apply_async(
            kwargs={"task_id": None, "event_id": event.pk, "event_status": event.status},
            queue=queue,
            routing_key=queue,
            countdown=delay,
        )
    except Exception:
        logger.exception("任务事件派发失败 event=%s", event.pk)


def finish_event(event, status, reason=""):
    """保存最终结果，未知结果不再派发。"""
    event.status, event.reason, event.next_check = status, reason[:255], None
    event.save(update_fields=["status", "reason", "next_check"])
    if status == TaskNodeEvent.REVIEW:
        logger.error("任务事件待查 event=%s task=%s reason=%s", event.pk, event.task_id, reason)


def postpone(event, status, reason, waiting_for_previous=False):
    """等待子操作或已受理的并行失败回调时，保留当前事件的重试次数。"""
    if waiting_for_previous:
        delay = 5
    else:
        if event.attempts >= settings.REQUEST_RETRY_NUMBER:
            return False
        delay = min(2**event.attempts, 30)
        event.attempts += 1
    event.status, event.reason = status, reason
    event.next_check = timezone.now() + timedelta(seconds=delay)
    event.save(update_fields=["status", "reason", "attempts", "next_check"])
    transaction.on_commit(lambda: enqueue_event(event, delay))
    return True


def claim_event(event_id, expected, active):
    """条件认领防止周期任务与队列重复消费，执行中退出只转待查。"""
    now = timezone.now()
    due = TaskNodeEvent.objects.filter(pk=event_id, module=event_module(), status=expected, next_check__lte=now)
    with transaction.atomic():
        if active == TaskNodeEvent.SENDING:
            # 回调可能慢于 Redis 锁的租期。按子任务串行认领，事务在调用引擎前结束。
            # 已有回调在途时保留原到期时间，由周期任务接续其余分支。
            task_id = due.values_list("task_id", flat=True).first()
            if task_id is None:
                return
            TaskInstance.objects.select_for_update().filter(pk=task_id).exists()
            if TaskNodeEvent.objects.select_for_update().filter(task_id=task_id, status=active).exists():
                return
        if due.update(status=active, next_check=now + timedelta(minutes=5)):
            return TaskNodeEvent.objects.get(pk=event_id)


class ChildCallbackRuntime(BambooDjangoRuntime):
    """跟踪本次调用实际插入的回调行，避免按无索引的节点字段查整张表。"""

    receipt_id = None
    write_started = False

    def set_callback_data(self, node_id, version, data):
        """保留原引擎的钩子和派发顺序。"""
        self.write_started = True
        self.receipt_id = super().set_callback_data(node_id, version, data)
        return self.receipt_id


class TaskCallBacker:
    """只交接独立子任务的当前结果。"""

    def __init__(self, task_id, event=None, **kwargs):
        self.task_id = task_id
        self.event = event
        self.parent = parent_snapshot(task_id)
        self.extra_info = {"task_id": task_id, **self.parent, **kwargs}
        self.extra_info.pop("parent_task_id", None)
        self.reason = ""
        self.retryable = False
        self.waiting_for_previous = False
        self.runtime = ChildCallbackRuntime()
        self.dispatch_started = False

    def check_record_existence(self):
        """关系与首次登记的父版本必须一致。"""
        return bool(self.parent) and (not self.event or self.parent == self.event.parent)

    def _wait(self, reason):
        self.reason, self.retryable = reason, True
        return False

    def subprocess_callback(self):
        """锁失败和两种未就绪允许重试。引擎结果不明时禁止重复调用。"""
        if not self.check_record_existence():
            self.reason = "子任务关系缺失、冲突或已变更"
            return False
        node_id, version = self.parent["node_id"], self.parent["node_version"]
        accepted = False
        acquired = False
        try:
            with redis_lock(settings.redis_inst, key=f"sc_{node_id}_{version}") as (acquired, _):
                if not acquired:
                    return self._wait("父节点回调锁忙")
                accepted = self._deliver(self.runtime, node_id, version)
                if accepted and self.event:
                    # 下一条并行失败取得同一把锁时必须能读到本次受理结果。
                    finish_event(self.event, TaskNodeEvent.ACCEPTED)
                return accepted
        except Exception as exc:
            logger.exception("子任务回调异常 task=%s", self.task_id)
            if not acquired:
                return self._wait("父节点回调锁不可用")
            if not self.dispatch_started and isinstance(exc, (OperationalError, InterfaceError)):
                return self._wait("父节点回调前查询失败")
            if (
                accepted
                and self.event
                and TaskNodeEvent.objects.filter(pk=self.event.pk, status=TaskNodeEvent.ACCEPTED).exists()
            ):
                return True
            self.reason = f"交接结果未知 {type(exc).__name__}"
            return False

    def _deliver(self, runtime, node_id, version):
        task = TaskInstance.objects.get(pk=self.task_id)
        parent = TaskInstance.objects.get(pk=self.parent["parent_task_id"])
        if parent.is_revoked or parent.is_finished or parent.is_deleted or parent.is_expired:
            self.reason = "父任务已结束"
            return False
        node = runtime.get_state(node_id)
        if (
            node.version != version
            or node.root_id != parent.instance_id
            or node.name not in (states.RUNNING, states.FAILED, states.SUSPENDED)
        ):
            self.reason = "父节点已离开当前版本"
            return False
        if self.event and not self.event.is_current():
            self.reason = "来源已失效"
            return False
        if node.name == states.SUSPENDED:
            if node.started_time is None:
                self.reason = "父节点尚未启动"
                return False
            self.waiting_for_previous = True
            return self._wait("等待已启动的父节点恢复")
        if TaskNodeEvent.objects.filter(
            task_id=self.task_id, status=TaskNodeEvent.OPERATING, next_check__gt=timezone.now()
        ).exists():
            self.waiting_for_previous = True
            return self._wait("等待子操作结果")
        if self.event and self.event.state == states.FAILED and node.name == states.RUNNING:
            # 两条并行分支可在插件消费之前先后拿到业务锁。只交接仍有效的第一条失败。
            failures = State.objects.filter(root_id=task.instance_id, name=states.FAILED).exclude(
                node_id=self.event.node_id
            )
            active = {(row.node_id, row.version, str(row.archived_time)) for row in failures}
            accepted = TaskNodeEvent.objects.filter(
                task_id=self.task_id, state=states.FAILED, status=TaskNodeEvent.ACCEPTED
            ).values_list("node_id", "version", "archived")
            if active and not active.isdisjoint(accepted):
                # 先到的失败可能在插件消费前被用户跳过，届时当前分支仍需通知父任务。
                self.waiting_for_previous = True
                return self._wait("等待并行分支的失败回调生效")
        if self.extra_info["task_success"]:
            if not ExecutionData.objects.filter(node_id=task.instance_id).exists():
                return self._wait("子任务输出未就绪")
            runtime.get_execution_data_outputs(task.instance_id)
        if node.name == states.FAILED:
            if not self.extra_info["task_success"]:
                self.reason = "父节点已有失败，保留原错误"
                return False
            task.change_parent_task_node_state_to_running()
            if runtime.get_state(node_id).name != states.RUNNING:
                return self._wait("父节点尚未恢复")
        schedule = Schedule.objects.filter(node_id=node_id, version=version).first()
        process = runtime.get_sleep_process_info_with_current_node_id(node_id)
        if not process or not schedule:
            # 空子流程可能先于父插件返回。仍有原进程在执行时，调度尚未登记不应耗尽交付次数。
            if not schedule and self.event and self.event.attempts >= settings.REQUEST_RETRY_NUMBER:
                self.waiting_for_previous = Process.objects.filter(
                    root_pipeline_id=parent.instance_id, current_node_id=node_id, dead=False, frozen=False
                ).exists()
            return self._wait("父节点进程未休眠" if not process else "父节点调度未创建")
        if process.root_pipeline_id != parent.instance_id or process.process_id != schedule.process_id:
            self.reason = "父节点进程与调度不匹配"
            return False
        owner = runtime.get_execution_data_outputs(node_id).get("task_id")
        if owner is not None and owner != self.task_id:
            self.reason = "父节点已绑定其他子任务"
            return False
        if schedule.scheduling:
            return self._wait("父节点调度锁忙")
        if schedule.finished or schedule.expired:
            self.reason = "父节点调度已结束"
            return False
        if self.event:
            self.extra_info["task_event_id"] = self.event.pk
        self.dispatch_started = True
        result = bamboo_engine_api.callback(runtime=runtime, node_id=node_id, version=version, data=self.extra_info)
        if result.result:
            return True
        if not runtime.write_started and (
            isinstance(result.exc, (Schedule.DoesNotExist, OperationalError, InterfaceError))
            or str(result.exc) == (f"can not find sleep process with current node id: {node_id}")
        ):
            return self._wait("父节点进程或调度未就绪")
        self.reason = f"引擎回调未确认 {result.message}"
        return False


def deliver_event(event):
    """保留受理、过期、耗尽和结果不明的区别。"""
    try:
        current = event.is_current()
        callback = TaskCallBacker(event.task_id, event=event, task_success=event.state == states.FINISHED)
    except (OperationalError, InterfaceError):
        # 领取后首次查询失败也要退回待投递，避免长期占用该子任务的发送资格。
        if not postpone(event, TaskNodeEvent.PENDING, "子任务回调前查询失败"):
            finish_event(event, TaskNodeEvent.REVIEW, "子任务回调前查询重试耗尽")
        return False
    if not current:
        finish_event(event, TaskNodeEvent.STALE, "来源已失效")
        return False
    if callback.subprocess_callback():
        return True
    if callback.retryable and postpone(
        event, TaskNodeEvent.PENDING, callback.reason, waiting_for_previous=callback.waiting_for_previous
    ):
        return False
    reason = callback.reason
    if callback.retryable:
        reason = f"重试耗尽 {reason}"
    elif callback.runtime.receipt_id:
        reason = f"回调记录 {callback.runtime.receipt_id}，{reason}"
    finish_event(event, TaskNodeEvent.REVIEW, reason)
    return False


LEGACY_REVIEW = "存量事件等待原队列消息"


def resume_legacy_event(event, status):
    """只有扫描时缺少原消息的记录可接续，已提交或结果未知的事件不得重放。"""
    changed = TaskNodeEvent.objects.filter(
        pk=event.pk, module=event_module(), status=TaskNodeEvent.REVIEW, reason=LEGACY_REVIEW
    ).update(status=status, reason="", next_check=timezone.now())
    if changed:
        event.refresh_from_db()
    return changed


def reconcile_child(task_id, success=None):
    """兼容旧消息并补查首次通知前退出的子任务，不为审批等待生成回调。"""
    task = TaskInstance.objects.filter(
        pk=task_id, trigger_method__in=CHILD_TYPES, is_expired=False, is_deleted=False
    ).first()
    if (
        not task
        or not Process.objects.filter(
            root_pipeline_id=task.instance_id, parent_id=-1, queue=settings.BKFLOW_MODULE.code or ""
        ).exists()
    ):
        return
    root = State.objects.filter(node_id=task.instance_id).first()
    if not root:
        return
    if root.name in (states.FINISHED, states.REVOKED):
        if success is None or success == (root.name == states.FINISHED):
            _reconcile_source(task, root, success)
    elif success is not True:
        failures = State.objects.filter(root_id=task.instance_id, name=states.FAILED).order_by("id")
        for source in failures:
            _reconcile_source(task, source, success)
            if success is not None:
                # 旧消息没有分支 ID，不能据此给多个失败分支派发。
                break


def _reconcile_source(task, source, success):
    """逐个检查并行失败，避免已有事件的分支挡住其他丢失的信号。"""
    from bkflow.task.models import AutoRetryNodeStrategy

    task_id = task.id
    if success is None and source.archived_time and source.archived_time > timezone.now() - timedelta(seconds=30):
        return
    if (
        success is None
        and TaskNodeEvent.objects.filter(
            task_id=task.id,
            node_id=source.node_id,
            version=source.version,
            state=source.name,
            archived=str(source.archived_time),
        ).exists()
    ):
        return
    parent = parent_snapshot(task.id)
    if (
        parent
        and not State.objects.filter(
            node_id=parent["node_id"],
            version=parent["node_version"],
            name__in=[states.RUNNING, states.FAILED, states.SUSPENDED],
        ).exists()
    ):
        return
    status = TaskNodeEvent.PENDING
    reason = ""
    # 缺少来源记录的调试失败可能被显式抑制，旧自动重试也可能正在排队。
    if source.name == states.FAILED:
        strategy = AutoRetryNodeStrategy.objects.filter(node_id=source.node_id).first()
        if task.create_method == "DEBUG" and success is None:
            status = TaskNodeEvent.REVIEW
        elif strategy and strategy.retry_times < strategy.max_retry_times:
            # 给升级前的延时队列留足原策略间隔，复核任务不能抢先终结旧决定。
            if (
                source.archived_time
                and source.archived_time + timedelta(seconds=strategy.interval + 60) > timezone.now()
            ):
                return
            status = TaskNodeEvent.REVIEW
    if parent and not TaskFlowRelation.objects.filter(task_id=task_id, extra_info__event_tracking=True).exists():
        # 存量任务没有来源台账。只接续原队列请求或明确未建调度的事件；
        # 已执行过或可能已投递的历史回调转人工，避免重复调用。
        schedule = Schedule.objects.filter(node_id=parent["node_id"], version=parent["node_version"]).first()
        if schedule and (success is None or schedule.scheduling or schedule.schedule_times):
            status = TaskNodeEvent.REVIEW
            if schedule.scheduling or schedule.schedule_times:
                reason = "存量父调度已执行或正在执行"
    if status == TaskNodeEvent.REVIEW and not reason:
        reason = LEGACY_REVIEW
    event, created = register_event(task, source, status, reason=reason)
    if created or (
        success is not None
        and parent
        and event.parent == parent
        and status == TaskNodeEvent.PENDING
        and resume_legacy_event(event, status)
    ):
        enqueue_event(event)


def reconcile_events(batch=100):
    """按时间重投未认领事件，固定本轮关系上界避免新增任务挤占旧任务。"""
    module = event_module()
    now = timezone.now()
    due = TaskNodeEvent.objects.filter(module=module, next_check__lte=now).order_by("next_check", "pk")[:batch]
    for event in due:
        current = TaskNodeEvent.objects.filter(pk=event.pk, status=event.status, next_check=event.next_check)
        if event.status in (TaskNodeEvent.SENDING, TaskNodeEvent.RETRYING, TaskNodeEvent.OPERATING):
            current.update(status=TaskNodeEvent.REVIEW, reason="执行结果未知，禁止重复提交", next_check=None)
        elif current.update(next_check=now):
            # 将本批移到其余已到期记录之后，避免队列持续不可用时饿死后续事件。
            enqueue_event(event)

    for task_id in _next_child_batch(module, batch):
        try:
            reconcile_child(task_id)
        except Exception:
            logger.exception("子任务复核失败 task=%s", task_id)


@transaction.atomic
def _next_child_batch(module, batch):
    # 只在划分批次时持锁。进程中途退出的记录会在下一轮重新扫描。
    cursor, _ = ChildReviewCursor.objects.select_for_update().get_or_create(module=module)
    upper = cursor.upper_id or TaskFlowRelation.objects.order_by("-id").values_list("id", flat=True).first()
    if not upper:
        return []
    rows = list(
        TaskFlowRelation.objects.filter(pk__gt=cursor.last_id, pk__lte=upper)
        .order_by("id")
        .values_list("id", "task_id")[:batch]
    )
    if rows and rows[-1][0] < upper:
        cursor.last_id, cursor.upper_id = rows[-1][0], upper
    else:
        cursor.last_id, cursor.upper_id = 0, 0
    cursor.save(update_fields=["last_id", "upper_id"])
    return [task_id for _, task_id in rows]
