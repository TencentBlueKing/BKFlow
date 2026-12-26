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

import datetime
import logging

from bamboo_engine import states as bamboo_engine_states
from celery import current_app
from django.conf import settings
from django.db import transaction
from django.dispatch import receiver
from pipeline.eri.models import State
from pipeline.eri.signals import post_set_state

from bkflow.task.celery.tasks import auto_retry_node, send_task_message
from bkflow.task.domains.callback import (
    CHILD_TYPES,
    claim_event,
    deliver_event,
    enqueue_event,
    register_event,
)
from bkflow.task.models import (
    AutoRetryNodeStrategy,
    TaskInstance,
    TaskNodeEvent,
    TimeoutNodeConfig,
)
from bkflow.task.signals.context import (
    is_node_failure_side_effects_suppressed,
    timeout_skip,
)
from bkflow.task.utils import ATOM_FAILED, TASK_FINISHED, redis_inst_check

logger = logging.getLogger("root")


@redis_inst_check
def _node_timeout_info_update(redis_inst, to_state, node_id, version):
    key = f"{node_id}_{version}"
    if to_state == bamboo_engine_states.RUNNING:
        now = datetime.datetime.now()
        timeout_qs = TimeoutNodeConfig.objects.filter(node_id=node_id).only("timeout")
        if not timeout_qs:
            return
        timeout_time = (now + datetime.timedelta(seconds=timeout_qs[0].timeout)).timestamp()
        redis_inst.zadd(settings.EXECUTING_NODE_POOL, mapping={key: timeout_time}, nx=True)
    elif to_state in [bamboo_engine_states.FAILED, bamboo_engine_states.FINISHED, bamboo_engine_states.SUSPENDED]:
        redis_inst.zrem(settings.EXECUTING_NODE_POOL, key)


def notify_failure(event, task):
    """普通失败和自动重试放弃共用最终通知。"""
    if task.trigger_method in CHILD_TYPES:
        enqueue_event(event)
    queue = f"task_common_{event.module}"
    try:
        send_task_message.apply_async(
            kwargs={"task_id": task.instance_id, "node_id": event.node_id, "msg_type": ATOM_FAILED},
            queue=queue,
            routing_key=queue,
        )
    except Exception:
        logger.exception("失败通知派发异常 event=%s", event.pk)


def _notify_finished(root_id, queue):
    """事务提交后才派发成功通知，队列异常不影响已提交的状态。"""
    try:
        send_task_message.apply_async(
            kwargs={"task_id": root_id, "node_id": root_id, "msg_type": TASK_FINISHED},
            queue=queue,
            routing_key=queue,
        )
    except Exception:
        logger.exception("任务完成通知派发异常 root=%s", root_id)


def _handle_failure(root_id, node_id, version):
    """在发消息前登记本次决定，调试抑制也须对关系复核可见。"""
    task = TaskInstance.objects.get(instance_id=root_id)
    source = State.objects.get(node_id=node_id, root_id=root_id, name=bamboo_engine_states.FAILED, version=version)
    child = task.trigger_method in CHILD_TYPES
    if is_node_failure_side_effects_suppressed(root_id, node_id):
        if child:
            register_event(task, source, TaskNodeEvent.SUPPRESSED)
        return
    strategy = AutoRetryNodeStrategy.objects.filter(root_pipeline_id=root_id, node_id=node_id).first()
    if strategy and strategy.retry_times < strategy.max_retry_times:
        event, created = register_event(task, source, TaskNodeEvent.AUTO, strategy.interval)
        if created:
            transaction.on_commit(lambda: enqueue_event(event, strategy.interval))
        return
    status = TaskNodeEvent.PENDING if child else TaskNodeEvent.ACCEPTED
    event, created = register_event(task, source, status)
    if created:
        transaction.on_commit(lambda: notify_failure(event, task))


@receiver(post_set_state)
def bamboo_engine_eri_post_set_state_handler(sender, node_id, to_state, version, root_id, parent_id, loop, **kwargs):
    """超时清理与失败决策相互独立。"""
    try:
        _node_timeout_info_update(settings.redis_inst, to_state, node_id, version)
    except Exception:
        logger.exception("node_timeout_info_update error node=%s", node_id)

    try:
        if to_state == bamboo_engine_states.FAILED:
            pending = timeout_skip.get()
            if pending and pending["node_id"] == node_id and pending["root_id"] == root_id:
                pending["version"] = version
            else:
                _handle_failure(root_id, node_id, version)
        elif node_id == root_id and to_state in (bamboo_engine_states.REVOKED, bamboo_engine_states.FINISHED):
            source = State.objects.filter(node_id=root_id, name=to_state, version=version).first()
            if not source:
                return
            notify_finished = False
            if to_state == bamboo_engine_states.FINISHED:
                notify_finished = TaskInstance.objects.set_finished(root_id)
            else:
                TaskInstance.objects.set_revoked(root_id)
            task = TaskInstance.objects.get(instance_id=root_id)
            if task.trigger_method in CHILD_TYPES:
                event, created = register_event(task, source, TaskNodeEvent.PENDING)
                if created:
                    transaction.on_commit(lambda: enqueue_event(event))
            if notify_finished:
                queue = f"task_common_{settings.BKFLOW_MODULE.code}"
                transaction.on_commit(lambda: _notify_finished(root_id, queue))
    except Exception:
        logger.exception("任务状态通知失败 root=%s node=%s version=%s", root_id, node_id, version)


@current_app.task
def task_callback(task_id=None, retry_times=0, *args, event_id=None, event_status=TaskNodeEvent.PENDING, **kwargs):
    """旧消息只按当前来源核对，禁止把旧失败解释成成功。"""
    if event_id is None:
        from bkflow.task.domains.callback import reconcile_child

        if task_id and isinstance(kwargs.get("task_success"), bool):
            return reconcile_child(task_id, kwargs["task_success"])
        return False
    if event_status == TaskNodeEvent.AUTO:
        return auto_retry_node(event_id=event_id)
    if event_status != TaskNodeEvent.PENDING:
        return False
    event = claim_event(event_id, TaskNodeEvent.PENDING, TaskNodeEvent.SENDING)
    if event:
        return deliver_event(event)
    return False
