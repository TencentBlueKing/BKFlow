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
import logging
import time
import traceback

from celery import current_app
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from pipeline.eri.models import Process, Schedule, State
from pipeline.eri.runtime import BambooDjangoRuntime

from bkflow.constants import TaskTriggerMethod, WebhookEventType
from bkflow.contrib.api.collections.interface import InterfaceModuleClient
from bkflow.exceptions import ValidationError
from bkflow.task.domains.callback import (
    CHILD_TYPES,
    claim_event,
    finish_event,
    postpone,
    register_event,
    resume_legacy_event,
)
from bkflow.task.models import (
    AutoRetryNodeStrategy,
    OpenPluginRunCallbackRef,
    PeriodicTask,
    TaskInstance,
    TaskNodeEvent,
    TimeoutNodeConfig,
    TimeoutNodesRecord,
)
from bkflow.task.node_timeout import node_timeout_handler
from bkflow.task.open_plugin_snapshots import prepare_engine_task_extra_info
from bkflow.task.operations import (
    TaskNodeOperation,
    TaskOperation,
    _cancel_open_plugin_run,
    _get_open_plugin_space_configs,
)
from bkflow.task.serializers import CreateTaskInstanceSerializer
from bkflow.task.utils import (
    ATOM_FAILED,
    add_node_name_to_status_tree,
    send_task_instance_message,
)
from bkflow.utils.json import safe_for_json

logger = logging.getLogger("celery")


@current_app.task(ignore_result=True)
def clean_expired_open_plugin_callback_refs():
    """清理已过期的开放插件回调映射，避免长期堆积。"""
    deleted, _ = OpenPluginRunCallbackRef.objects.filter(callback_expire_at__lte=timezone.now()).delete()
    logger.info("[open_plugin callback] cleaned expired refs: %s", deleted)
    return deleted


@current_app.task(ignore_result=True)
def cancel_open_plugin_runs(task_id, operator, node_id=None):
    try:
        task_instance = TaskInstance.objects.get(id=task_id)
    except TaskInstance.DoesNotExist:
        logger.warning("[open_plugin cancel] task(%s) does not exist", task_id)
        return

    callback_refs = OpenPluginRunCallbackRef.objects.filter(task_id=task_id, consumed_at__isnull=True)
    if node_id:
        callback_refs = callback_refs.filter(node_id=node_id)
    callback_refs = list(callback_refs.iterator())
    if not callback_refs:
        return

    space_configs = _get_open_plugin_space_configs(task_instance)
    if not space_configs:
        return

    for callback_ref in callback_refs:
        try:
            _cancel_open_plugin_run(
                task_instance=task_instance,
                callback_ref=callback_ref,
                operator=operator,
                space_configs=space_configs,
            )
        except Exception:
            logger.exception(
                "[open_plugin cancel] unexpected error for task(%s) node(%s) run(%s)",
                task_id,
                callback_ref.node_id,
                callback_ref.open_plugin_run_id,
            )


def _ensure_node_can_retry(node_id):
    count = 0
    while count < 3:
        if BambooDjangoRuntime().get_sleep_process_info_with_current_node_id(node_id):
            return True
        time.sleep(0.1)
        count += 1

    return False


def _final_failure(event, task, reason):
    """重试未受理且本轮仍失败，恢复原有通知。"""
    from bkflow.task.signals.handlers import notify_failure

    if not event.is_current():
        finish_event(event, TaskNodeEvent.STALE, reason)
        return
    if task.trigger_method in CHILD_TYPES:
        event.status = TaskNodeEvent.PENDING if event.parent else TaskNodeEvent.REVIEW
        event.next_check = timezone.now() if event.parent else None
    else:
        event.status, event.next_check = TaskNodeEvent.ACCEPTED, None
    event.attempts, event.reason = 0, reason
    event.save(update_fields=["status", "next_check", "attempts", "reason"])
    transaction.on_commit(lambda: notify_failure(event, task))


@current_app.task
def auto_retry_node(taskflow_id=None, root_pipeline_id=None, node_id=None, retry_times=None, event_id=None):
    """旧队列按策略序号接入。新任务按来源认领，快速再失败等待上一轮计数。"""
    if event_id is None:
        strategy = AutoRetryNodeStrategy.objects.filter(
            taskflow_id=taskflow_id, root_pipeline_id=root_pipeline_id, node_id=node_id, retry_times=retry_times
        ).first()
        source = State.objects.filter(root_id=root_pipeline_id, node_id=node_id, name="FAILED").first()
        if not strategy or not source:
            return
        task = TaskInstance.objects.filter(pk=taskflow_id, instance_id=root_pipeline_id).first()
        if not task:
            return
        event, created = register_event(task, source, TaskNodeEvent.AUTO)
        if not created and event.status == TaskNodeEvent.REVIEW:
            resume_legacy_event(event, TaskNodeEvent.AUTO)
        event_id = event.pk

    event = claim_event(event_id, TaskNodeEvent.AUTO, TaskNodeEvent.RETRYING)
    if not event:
        return
    if not event.is_current():
        finish_event(event, TaskNodeEvent.STALE, "失败版本已变化")
        return
    task = TaskInstance.objects.get(pk=event.task_id)
    node_id = event.node_id
    previous = TaskNodeEvent.objects.filter(
        task_id=task.id, node_id=node_id, status=TaskNodeEvent.RETRYING, pk__lt=event.pk
    ).exists()
    busy = Schedule.objects.filter(node_id=node_id, version=event.version, scheduling=True).exists()
    try:
        ready = not previous and not busy and _ensure_node_can_retry(node_id)
    except Exception:
        logger.exception("重试条件检查失败 event=%s", event.pk)
        ready = False
    if not ready:
        if not postpone(event, TaskNodeEvent.AUTO, "等待上一轮重试或节点休眠"):
            _final_failure(event, task, "等待重试条件超时")
        return
    strategy = AutoRetryNodeStrategy.objects.filter(
        taskflow_id=task.id, root_pipeline_id=task.instance_id, node_id=node_id
    ).first()
    if not strategy or strategy.retry_times >= strategy.max_retry_times:
        return _final_failure(event, task, "重试策略已取消或次数耗尽")

    if not event.is_current():
        finish_event(event, TaskNodeEvent.STALE, "人工操作已处理")
        return
    try:
        result = TaskNodeOperation(task_instance=task, node_id=node_id).retry(operator="system", inputs={})
    except Exception:
        logger.exception("重试结果未知 event=%s", event.pk)
        return _final_failure(event, task, "重试结果未知")
    if not result.result:
        return _final_failure(event, task, "引擎未确认重试")
    with transaction.atomic():
        updated = AutoRetryNodeStrategy.objects.filter(pk=strategy.pk, retry_times=strategy.retry_times).update(
            retry_times=strategy.retry_times + 1
        )
        if updated:
            finish_event(event, TaskNodeEvent.RETRIED, "自动重试已受理")
        else:
            finish_event(event, TaskNodeEvent.REVIEW, "重试已受理，计数冲突")


@current_app.task(ignore_result=True)
def reconcile_task_events():
    """按模块限量复核到期事件和父子关系。"""
    from bkflow.task.domains.callback import reconcile_events

    reconcile_events()


@current_app.task
def send_task_message(task_id, msg_type, node_id=None):
    """发送任务通知和 Webhook，兼容升级前未携带节点 ID 的队列消息。"""
    try:
        task_instance = TaskInstance.objects.get(instance_id=task_id)
        send_task_instance_message(task_instance, msg_type)

        resp_data = TaskOperation(task_instance=task_instance).render_current_constants()

        # 从 pipeline_tree outputs 获取输出变量的 key 列表
        output_keys = set(task_instance.pipeline_tree.get("outputs", []))

        if resp_data.result:
            for var in resp_data.data:
                if safe_for_json(var["value"]):
                    continue
                var["value"] = str(var["value"].__dict__) if hasattr(var["value"], "__dict__") else str(var["value"])

        all_vars = resp_data.data if resp_data.result else []
        # input_data 排除输出变量
        input_data = [var for var in all_vars if var["key"] not in output_keys]

        def _format_time(dt):
            return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else ""

        extra_info = {
            "task_id": task_instance.id,
            "task_name": task_instance.name,
            "input_data": input_data,
            "executor": task_instance.executor,
            "start_time": _format_time(task_instance.start_time),
            "finish_time": _format_time(task_instance.finish_time),
        }

        if msg_type == ATOM_FAILED:
            dispatcher = TaskOperation(task_instance=task_instance)
            status_result = dispatcher.get_task_states(with_ex_data=True)
            status_data = status_result.data or {}
            children = status_data.get("children", {})
            add_node_name_to_status_tree(task_instance.execution_data, children)

            extra_info.update(
                {
                    "extra_data": {
                        "failed_node": node_id,
                        "failed_node_name": children.get(node_id, {}).get("name") if node_id else None,
                        "failed_message": str(status_data.get("ex_data", {}).get(node_id, "")) if node_id else "",
                    }
                }
            )
        else:
            # 从渲染后的全量变量中取输出变量的值
            rendered_vars = {item["key"]: item["value"] for item in all_vars}
            outputs_data = {key: rendered_vars[key] for key in output_keys if key in rendered_vars}
            extra_info.update(
                {
                    "outputs": outputs_data,
                }
            )

        # broadcast events through webhooks
        event = WebhookEventType.TASK_FAILED.value if msg_type == ATOM_FAILED else WebhookEventType.TASK_FINISHED.value
        interface_client = InterfaceModuleClient()
        interface_client.broadcast_task_events(
            data={
                "space_id": task_instance.space_id,
                "template_id": task_instance.template_id,
                "task_id": task_instance.id,
                "event": event,
                "extra_info": extra_info,
            }
        )
    except Exception as e:
        logger.exception(f"[send_task_message] task({task_id}) send message({msg_type}) error: {e}")
    else:
        logger.info(f"[send_task_message] task({task_id}) send message({msg_type}) success")


@current_app.task(acks_late=True)
def dispatch_timeout_nodes(record_id: int):
    record = TimeoutNodesRecord.objects.get(id=record_id)
    nodes = json.loads(record.timeout_nodes)
    error = None
    for node in nodes:
        node_id, _, version = node.rpartition("_") if isinstance(node, str) else ("", "", "")
        if not node_id or not version:
            logger.error("invalid timeout node in record=%s", record_id)
            continue
        try:
            execute_node_timeout_strategy.apply_async(
                kwargs={"node_id": node_id, "version": version},
                queue=f"timeout_node_execute_{settings.BKFLOW_MODULE.code}",
                routing_key=f"timeout_node_execute_{settings.BKFLOW_MODULE.code}",
            )
        except Exception as exc:
            logger.exception("timeout dispatch failed record=%s node=%s version=%s", record_id, node_id, version)
            error = exc
    if error is not None:
        raise error


@current_app.task(ignore_result=True)
def execute_node_timeout_strategy(node_id, version):
    timeout_config = (
        TimeoutNodeConfig.objects.filter(node_id=node_id).only("task_id", "root_pipeline_id", "action").first()
    )
    if not timeout_config:
        return {"result": False, "message": "超时配置已删除", "data": None}
    task_id, action, root_pipeline_id = (
        timeout_config.task_id,
        timeout_config.action,
        timeout_config.root_pipeline_id,
    )
    task_inst = TaskInstance.objects.filter(
        pk=task_id,
        instance_id=root_pipeline_id,
        is_finished=False,
        is_revoked=False,
        is_deleted=False,
        is_expired=False,
    ).first()
    if not task_inst:
        return {"result": False, "message": "任务已结束或不存在", "data": None}

    # 判断当前节点是否符合策略执行要求
    is_process_current_node = Process.objects.filter(
        root_pipeline_id=root_pipeline_id, current_node_id=node_id
    ).exists()
    node_match = State.objects.filter(
        root_id=root_pipeline_id, node_id=node_id, version=version, name="RUNNING"
    ).exists()
    if not (node_match and is_process_current_node):
        message = f"超时策略激活失败: 节点[ID: {node_id}], 版本[{version}], 任务[ID: {task_id}] 现已通过"
        logger.error(message)
        return {"result": False, "message": message, "data": None}

    handler = node_timeout_handler[action]
    action_result = handler.deal_with_timeout_node(task_inst, node_id)
    logger.info(
        f"[execute_node_timeout_strategy] node {node_id} with version {version} in task {task_id} "
        f"action result is: {action_result}."
    )

    return action_result


@current_app.task(ignore_result=True)
def bkflow_periodic_task_start(*args, **kwargs):
    try:
        periodic_task = PeriodicTask.objects.get(id=kwargs["periodic_task_id"])
    except PeriodicTask.DoesNotExist:
        logger.error(f"PeriodicTask not found: {kwargs['period_task_id']}")
        return

    try:
        interface_client = InterfaceModuleClient()
        template = interface_client.get_template_data(
            template_id=periodic_task.template_id, data={"space_id": periodic_task.config["space_id"]}
        )
        # 模板仅存在草稿版本、没有正式版本时，接口返回空，此时不执行任务
        if not template or not template.get("data"):
            logger.warning(
                "[bkflow_periodic_task_start] template(%s) has no published version (draft only), skip",
                periodic_task.template_id,
            )
            return
        periodic_task.config["pipeline_tree"] = template["data"]["pipeline_tree"]

        task_data = {
            "template_id": periodic_task.template_id,
            "name": periodic_task.name + "_" + timezone.localtime(timezone.now()).strftime("%Y%m%d%H%M%S"),
            "creator": periodic_task.creator,
            "extra_info": periodic_task.extra_info,
            "trigger_method": TaskTriggerMethod.timing.name,
            **periodic_task.config,
        }
        if settings.ENABLE_MULTI_TENANT_MODE and not task_data.get("tenant_id"):
            space_info = interface_client.get_space_infos(
                data={"space_id": task_data["space_id"], "include_tenant": "1"}
            )
            if not space_info.get("result") or not space_info.get("data", {}).get("tenant_id"):
                raise ValidationError("历史周期任务缺少租户，请先完成空间和周期任务租户回填")
            task_data["tenant_id"] = space_info["data"]["tenant_id"]
        serializer = CreateTaskInstanceSerializer(data=task_data)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data
        validated_data["extra_info"] = prepare_engine_task_extra_info(
            space_id=validated_data["space_id"],
            pipeline_tree=validated_data["pipeline_tree"],
            extra_info=validated_data.get("extra_info"),
            username=validated_data.get("creator") or periodic_task.creator,
            scope_type=validated_data.get("scope_type"),
            scope_id=validated_data.get("scope_value"),
        )
        task_instance = TaskInstance.objects.create_instance(**validated_data)
        logger.info(f"[bkflow_periodic_task_start] task {task_instance.id} created")

        constants = task_instance.pipeline_tree["constants"]
        parameters = {key: value["value"] for key, value in constants.items()}

        interface_client = InterfaceModuleClient()
        interface_client.broadcast_task_events(
            data={
                "space_id": task_instance.space_id,
                "event": WebhookEventType.TASK_CREATE.value,
                "extra_info": {
                    "task_id": task_instance.id,
                    "task_name": task_instance.name,
                    "template_id": task_instance.template_id,
                    "parameters": parameters,
                    "trigger_source": TaskTriggerMethod.timing.name,
                },
            }
        )

        task_operation = TaskOperation(task_instance=task_instance, queue=settings.BKFLOW_MODULE.code)
        operation_method = getattr(task_operation, "start")
        if operation_method is None:
            raise ValidationError("task operation not found")
        result = operation_method(operator=periodic_task.creator)
        if result.result:
            logger.info(f"[bkflow_periodic_task_start] task {task_instance.id} started")
            periodic_task.total_run_count += 1
            periodic_task.last_run_at = timezone.localtime(timezone.now())
            periodic_task.save()
        else:
            logger.error(f"[bkflow_periodic_task_start] task {task_instance.id} start failed: {result.message}")
    except Exception as e:
        logger.exception(f"[bkflow_periodic_task_start] periodic task start failed: {e} ")
        et = traceback.format_exc()
        logger.error(et)
