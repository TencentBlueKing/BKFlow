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
from django.utils import timezone
from pipeline.eri.models import Process, State
from pipeline.eri.runtime import BambooDjangoRuntime

from bkflow.constants import TaskTriggerMethod, WebhookEventType
from bkflow.contrib.api.collections.interface import InterfaceModuleClient
from bkflow.exceptions import ValidationError
from bkflow.task.models import (
    AutoRetryNodeStrategy,
    OpenPluginRunCallbackRef,
    PeriodicTask,
    TaskInstance,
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
    redis_inst_check,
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


@current_app.task
@redis_inst_check
def auto_retry_node(taskflow_id, root_pipeline_id, node_id, retry_times):
    lock_name = "{}-{}-{}".format(root_pipeline_id, node_id, retry_times)
    if not settings.redis_inst.set(name=lock_name, value=1, nx=True, ex=5):
        logger.warning("[auto_retry_node] lock %s acquire failed, operation give up" % lock_name)
        return

    try:
        try:
            task_instance = TaskInstance.objects.get(id=taskflow_id)
        except TaskInstance.DoesNotExist:
            logger.exception("[auto_retry_node] celery get task for (task_id={}) fail.".format(taskflow_id))
            return

        if not _validate_auto_retry_context(task_instance, root_pipeline_id, node_id, retry_times):
            logger.warning(
                "[auto_retry_node] invalid or duplicate retry message, task_id=%s node_id=%s retry_times=%s",
                taskflow_id,
                node_id,
                retry_times,
            )
            return

        # wait process enter a valid state
        can_retry = _ensure_node_can_retry(node_id=node_id)
        if not can_retry:
            logger.warning(
                "[auto_retry_node] task({}) node({}) ensure_node_can_retry timeout".format(taskflow_id, node_id)
            )
            return

        claimed = AutoRetryNodeStrategy.objects.filter(
            root_pipeline_id=root_pipeline_id,
            node_id=node_id,
            taskflow_id=taskflow_id,
            retry_times=retry_times,
            max_retry_times__gt=retry_times,
        ).update(retry_times=retry_times + 1)
        if not claimed:
            logger.warning(
                "[auto_retry_node] retry round already consumed, task_id=%s node_id=%s retry_times=%s",
                taskflow_id,
                node_id,
                retry_times,
            )
            return

        operation = TaskNodeOperation(task_instance=task_instance, node_id=node_id)
        result = operation.retry(operator="system", inputs={})

        if not result.result:
            logger.error(
                "[auto_retry_node] task({}) node({}) auto retry failed: {}".format(taskflow_id, node_id, dict(result))
            )
    finally:
        settings.redis_inst.delete(lock_name)


def _validate_auto_retry_context(task_instance, root_pipeline_id, node_id, retry_times):
    """核对根流程、节点、重试轮次、策略上限和当前任务状态。"""
    if task_instance.instance_id != root_pipeline_id:
        return False
    if task_instance.is_deleted or task_instance.is_expired or task_instance.is_revoked or task_instance.is_finished:
        return False
    if not task_instance.has_node(node_id):
        return False
    strategy = AutoRetryNodeStrategy.objects.filter(
        root_pipeline_id=root_pipeline_id, node_id=node_id, taskflow_id=task_instance.id
    ).first()
    if strategy is None:
        return False
    if retry_times != strategy.retry_times or retry_times >= strategy.max_retry_times:
        return False
    return True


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
                "tenant_id": task_instance.tenant_id if settings.ENABLE_MULTI_TENANT_MODE else None,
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
    for node in nodes:
        node_id, version = node.split("_")
        execute_node_timeout_strategy.apply_async(
            kwargs={"node_id": node_id, "version": version},
            queue=f"timeout_node_execute_{settings.BKFLOW_MODULE.code}",
            routing_key=f"timeout_node_execute_{settings.BKFLOW_MODULE.code}",
        )


@current_app.task(ignore_result=True)
def execute_node_timeout_strategy(node_id, version):
    timeout_config = (
        TimeoutNodeConfig.objects.filter(node_id=node_id).only("task_id", "root_pipeline_id", "action").first()
    )
    task_id, action, root_pipeline_id = (
        timeout_config.task_id,
        timeout_config.action,
        timeout_config.root_pipeline_id,
    )
    task_inst = TaskInstance.objects.get(pk=task_id)

    # 判断当前节点是否符合策略执行要求
    is_process_current_node = Process.objects.filter(
        root_pipeline_id=root_pipeline_id, current_node_id=node_id
    ).exists()
    node_match = State.objects.filter(node_id=node_id, version=version).exists()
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


def _valid_periodic_tenant(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip() and len(value) <= 32


def _load_periodic_template(interface_client, periodic_task):
    """读取正式模板并核对空间、模板、正式版本、周期租户和创建人。"""
    config = periodic_task.config or {}
    space_id = config.get("space_id")
    if settings.ENABLE_MULTI_TENANT_MODE:
        if not space_id or not str(space_id).isdigit() or int(space_id) <= 0:
            raise ValidationError("周期任务缺少有效的空间 ID")
        query = {"space_id": int(space_id)}
        has_config_tenant = "tenant_id" in config and config.get("tenant_id") is not None
        config_tenant = config.get("tenant_id")
        if has_config_tenant:
            if not _valid_periodic_tenant(config_tenant):
                raise ValidationError("周期任务租户配置无效")
            query["tenant_id"] = config_tenant
        template_result = interface_client.get_template_data(
            template_id=periodic_task.template_id, data=query
        )
    else:
        has_config_tenant = False
        config_tenant = config.get("tenant_id")
        template_result = interface_client.get_template_data(
            template_id=periodic_task.template_id, data={"space_id": space_id}
        )
    if not isinstance(template_result, dict) or template_result.get("result") is False:
        message = template_result.get("message") if isinstance(template_result, dict) else "invalid response"
        raise ValidationError(f"周期任务模板读取失败: {message}")
    template_data = template_result.get("data") or {}
    if not template_data or not template_data.get("pipeline_tree"):
        return None, None
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return template_data, config_tenant or "default"

    template_tenant = template_data.get("tenant_id")
    space_tenant_mode = template_data.get("space_tenant_mode")
    space_tenant_id = template_data.get("space_tenant_id")
    if not _valid_periodic_tenant(template_tenant):
        if space_tenant_mode == "single" and _valid_periodic_tenant(space_tenant_id):
            template_tenant = space_tenant_id
        else:
            raise ValidationError("周期任务模板缺少可信租户归属")
    if has_config_tenant:
        if config_tenant != template_tenant:
            raise ValidationError("周期任务租户与模板归属不一致")
    elif not (space_tenant_mode == "single" and space_tenant_id == template_tenant):
        raise ValidationError("周期任务缺少租户归属，且不是已核实的单租户兼容配置")
    template_creator = template_data.get("creator")
    if not isinstance(template_creator, str) or not template_creator.strip():
        raise ValidationError("周期任务模板缺少创建人")
    if periodic_task.creator != template_creator:
        raise ValidationError("周期任务创建人与模板创建人不一致")
    return template_data, template_tenant


@current_app.task(ignore_result=True)
def bkflow_periodic_task_start(*args, **kwargs):
    try:
        periodic_task = PeriodicTask.objects.get(id=kwargs["periodic_task_id"])
    except PeriodicTask.DoesNotExist:
        logger.error(f"PeriodicTask not found: {kwargs['period_task_id']}")
        return

    try:
        interface_client = InterfaceModuleClient()
        template_data, task_tenant_id = _load_periodic_template(interface_client, periodic_task)
        # 模板仅存在草稿版本、没有正式版本时，接口返回空，此时不执行任务
        if not template_data:
            logger.warning(
                "[bkflow_periodic_task_start] template(%s) has no published version (draft only), skip",
                periodic_task.template_id,
            )
            return
        periodic_task.config["pipeline_tree"] = template_data["pipeline_tree"]

        task_data = {
            "template_id": periodic_task.template_id,
            "name": periodic_task.name + "_" + timezone.localtime(timezone.now()).strftime("%Y%m%d%H%M%S"),
            "creator": periodic_task.creator,
            "extra_info": periodic_task.extra_info,
            "trigger_method": TaskTriggerMethod.timing.name,
            **periodic_task.config,
        }
        if settings.ENABLE_MULTI_TENANT_MODE:
            task_data["tenant_id"] = task_tenant_id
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
                "tenant_id": task_instance.tenant_id if settings.ENABLE_MULTI_TENANT_MODE else None,
                "template_id": task_instance.template_id,
                "task_id": task_instance.id,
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


@current_app.task(ignore_result=True)
def run_ai_decision(attempt_id):
    """Only pass the attempt primary key through Celery."""
    from bkflow.task.decision import execute_attempt

    execute_attempt(attempt_id)
