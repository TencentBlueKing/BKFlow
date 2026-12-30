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
import zlib

from django.conf import settings
from django.db import transaction
from django.db.models import BinaryField, Exists, ExpressionWrapper, F, OuterRef, Q
from pipeline.eri.models import (
    CallbackData,
    ContextOutputs,
    ContextValue,
    Data,
    ExecutionData,
    ExecutionHistory,
    LogEntry,
    Node,
    Process,
    Schedule,
    State,
)

from bkflow.task.models import (
    AutoRetryNodeStrategy,
    TaskExecutionSnapshot,
    TaskInstance,
    TaskMockData,
    TaskOperationRecord,
    TaskSnapshot,
    TaskTreeInfo,
    TimeoutNodeConfig,
)

logger = logging.getLogger("celery")


def chunk_data(data, chunk_size, func, *args, **kwargs):
    return [(func)(data[i : i + chunk_size], *args, **kwargs) for i in range(0, len(data), chunk_size)]


def _iter_tree_data(queryset):
    """逐条解码压缩字段，防止单条坏数据在 ORM 构造整批对象时中断查询。"""
    field = queryset.model._meta.get_field("data")
    raw_data = ExpressionWrapper(F("data"), output_field=BinaryField())
    for pk, raw in queryset.values_list("pk", raw_data).iterator(chunk_size=20):
        try:
            data = field.to_python(raw)
        except (zlib.error, ValueError, TypeError, RecursionError):
            logger.warning("Cannot decode %s id=%s, skipping tree data", queryset.model.__name__, pk)
            continue
        if not isinstance(data, dict):
            logger.warning("Invalid tree data in %s id=%s", queryset.model.__name__, pk)
            continue
        yield pk, data


def _valid_node_ids(ids):
    """只接受非空字符串节点 ID，避免异常缓存被当成字符序列。"""
    return isinstance(ids, (list, set)) and bool(ids) and all(isinstance(node, str) and node for node in ids)


def _exclude_foreign_nodes(node_ids, root_ids):
    """排除明确归属其他任务的节点，保留无运行记录的本批未执行节点。"""
    size = settings.CLEAN_TASK_NODE_BATCH_NUM
    candidates = list(node_ids)
    foreign = set()
    for offset in range(0, len(candidates), size):
        batch = candidates[offset : offset + size]
        states = State.objects.filter(node_id__in=batch).exclude(root_id__in=[*root_ids, ""])
        foreign.update(states.values_list("node_id", flat=True))
        # 根节点的 root_id 可能为空，尚未写入状态的当前节点可从进程确认归属。
        roots = TaskInstance.objects.filter(instance_id__in=batch).exclude(instance_id__in=root_ids)
        foreign.update(roots.order_by().values_list("instance_id", flat=True))
        processes = Process.objects.filter(current_node_id__in=batch).exclude(root_pipeline_id__in=[*root_ids, ""])
        foreign.update(processes.values_list("current_node_id", flat=True))
        for model in (AutoRetryNodeStrategy, TimeoutNodeConfig):
            configs = model.objects.filter(node_id__in=batch).exclude(root_pipeline_id__in=root_ids)
            foreign.update(configs.values_list("node_id", flat=True))
    if foreign:
        logger.warning("Skipping %s nodes owned by other tasks, sample=%s", len(foreign), sorted(foreign)[:5])
    return list(node_ids - foreign)


def _collect_node_ids(tasks, tree_infos, execution_snapshots, shared_ids):
    """用流程归属和执行快照核对缓存，不依赖缓存单独判定节点归属。"""
    root_ids = [task.instance_id for task in tasks]
    node_ids = set(root_ids)
    node_ids.update(State.objects.filter(root_id__in=root_ids).values_list("node_id", flat=True))
    node_ids.update(Process.objects.filter(root_pipeline_id__in=root_ids).values_list("current_node_id", flat=True))
    node_ids.discard("")
    for model in (AutoRetryNodeStrategy, TimeoutNodeConfig):
        node_ids.update(model.objects.filter(root_pipeline_id__in=root_ids).values_list("node_id", flat=True))

    cached = {}
    for pk, data in _iter_tree_data(tree_infos):
        if _valid_node_ids(data.get("node_id_set")):
            cached[pk] = set(data["node_id_set"])
        else:
            logger.warning("Invalid node cache in TaskTreeInfo id=%s, using execution snapshot", pk)
    cached_nodes = set()
    missing = {}
    for task in tasks:
        # 旧克隆可能从其他实例的执行快照生成了缓存，不能据此删除节点。
        if task.execution_snapshot_id in shared_ids:
            continue
        cached_ids = cached.get(task.tree_info_id)
        if cached_ids:
            cached_nodes.update(cached_ids)
            if cached_ids.issubset(node_ids):
                continue
        if task.execution_snapshot_id:
            missing[task.execution_snapshot_id] = task

    for pk, data in _iter_tree_data(execution_snapshots.filter(pk__in=missing)):
        task = missing[pk]
        if data.get("id") != task.instance_id:
            logger.warning("Execution snapshot id=%s does not match task id=%s", pk, task.pk)
            continue
        # 先在独立集合中解析，失败时不能使用半棵树中的节点 ID。
        parsed = set()
        try:
            task._get_node_id_set(parsed, data)
        except (KeyError, TypeError, AttributeError, IndexError, RecursionError):
            logger.warning("Malformed execution tree for task id=%s, using runtime nodes", task.pk)
            continue
        if _valid_node_ids(parsed):
            node_ids.update(parsed)
        else:
            logger.warning("Invalid node IDs for task id=%s, using runtime nodes", task.pk)

    unverified = cached_nodes - node_ids
    if unverified:
        logger.warning("Skipping %s unverified cached nodes", len(unverified))
    return _exclude_foreign_nodes(node_ids, root_ids)


def get_expired_data(expired_time):
    """按创建时间筛选过期任务，先应用状态保护再限制批量大小。"""
    candidates = TaskInstance.objects.filter(create_time__lt=expired_time)
    if settings.CLEAN_TASK_SKIP_UNFINISHED:
        candidates = candidates.filter(Q(is_finished=True) | Q(is_revoked=True))
    tasks = list(candidates.order_by("-id")[: settings.CLEAN_TASK_BATCH_NUM])
    if not tasks:
        logger.info("no cleaning task, exit...")
        return {}, {}
    task_instance_ids = [instance.instance_id for instance in tasks]
    logger.info(f"batch cleaning task_instances {task_instance_ids}")
    task_ids = [instance.id for instance in tasks]
    tree_info_ids = [task.tree_info_id for task in tasks if task.tree_info_id]
    execution_snapshot_ids = [task.execution_snapshot_id for task in tasks if task.execution_snapshot_id]

    # task_ids -> 其他任务关联资源 一对一
    context_value = ContextValue.objects.filter(pipeline_id__in=task_instance_ids)
    context_outputs = ContextOutputs.objects.filter(pipeline_id__in=task_instance_ids)

    task_operation_record = TaskOperationRecord.objects.filter(instance_id__in=task_ids)
    task_mock_data = TaskMockData.objects.filter(taskflow_id__in=task_ids)

    # 旧克隆可能指向尚未分配的 ID。立即固定已存在的候选，避免延迟查询选中新建快照。
    execution_snapshot_ids = list(
        TaskExecutionSnapshot.objects.filter(pk__in=execution_snapshot_ids).order_by().values_list("pk", flat=True)
    )
    # 避免旧克隆误引用其他任务的执行快照。
    shared_ids = set(
        TaskInstance.objects.filter(execution_snapshot_id__in=execution_snapshot_ids)
        .exclude(pk__in=task_ids)
        .order_by()
        .values_list("execution_snapshot_id", flat=True)
    )
    execution_snapshots = TaskExecutionSnapshot.objects.filter(pk__in=execution_snapshot_ids).exclude(pk__in=shared_ids)
    # 批次外仍在使用的缓存不参与节点解析。固定候选，避免清理后创建的同 ID 记录。
    tree_references = TaskInstance.objects.filter(tree_info_id=OuterRef("pk"))
    tree_info_ids = list(
        TaskTreeInfo.objects.filter(pk__in=tree_info_ids)
        .filter(~Exists(tree_references.exclude(pk__in=task_ids)))
        .values_list("pk", flat=True)
    )
    tree_infos = TaskTreeInfo.objects.filter(pk__in=tree_info_ids)
    node_ids = _collect_node_ids(tasks, tree_infos, execution_snapshots, shared_ids)
    logger.info("batch cleaning %s nodes", len(node_ids))

    # 删除任务后由 DELETE 语句再次检查两类快照的引用，包含软删除任务的引用。
    snapshot_ids = {task.snapshot_id for task in tasks if task.snapshot_id}
    references = TaskInstance.objects.filter(snapshot_id=OuterRef("pk"))
    execution_references = TaskInstance.objects.filter(execution_snapshot_id=OuterRef("pk"))
    expired_data = {
        "callbackdata": CallbackData.objects.filter(node_id__in=node_ids),
        "context_value": context_value,
        "context_outputs": context_outputs,
        "task_operation_record": task_operation_record,
        "task_mock_data": task_mock_data,
        "process": Process.objects.filter(root_pipeline_id__in=task_instance_ids),
        "task_instance": TaskInstance.objects.filter(pk__in=task_ids),
        "tree_info": tree_infos.filter(~Exists(tree_references)),
        "task_execution_snapshot": execution_snapshots.filter(~Exists(execution_references)),
        "task_snapshot": TaskSnapshot.objects.filter(~Exists(references), pk__in=snapshot_ids),
    }

    chunk_size = settings.CLEAN_TASK_NODE_BATCH_NUM
    # node_ids -> 其他节点关联资源 一对多
    nodes_list = chunk_data(node_ids, chunk_size, lambda x: Node.objects.filter(node_id__in=x))
    data_list = chunk_data(node_ids, chunk_size, lambda x: Data.objects.filter(node_id__in=x))
    states_list = chunk_data(node_ids, chunk_size, lambda x: State.objects.filter(node_id__in=x))
    execution_history_list = chunk_data(node_ids, chunk_size, lambda x: ExecutionHistory.objects.filter(node_id__in=x))
    execution_data_list = chunk_data(node_ids, chunk_size, lambda x: ExecutionData.objects.filter(node_id__in=x))
    schedules_list = chunk_data(node_ids, chunk_size, lambda x: Schedule.objects.filter(node_id__in=x))

    # 策略在任务创建时就已写入。保留分块，同时在删除时限定所属流程。
    retries = AutoRetryNodeStrategy.objects.filter(root_pipeline_id__in=task_instance_ids)
    timeouts = TimeoutNodeConfig.objects.filter(root_pipeline_id__in=task_instance_ids)
    expired_batch_data = {
        "log_entry_list": chunk_data(node_ids, chunk_size, lambda x: LogEntry.objects.filter(node_id__in=x)),
        "nodes_list": nodes_list,
        "data_list": data_list,
        "states_list": states_list,
        "execution_history_list": execution_history_list,
        "execution_data_list": execution_data_list,
        "schedules_list": schedules_list,
        "retry_node_list": chunk_data(node_ids, chunk_size, lambda x: retries.filter(node_id__in=x)),
        "timeout_node_list": chunk_data(node_ids, chunk_size, lambda x: timeouts.filter(node_id__in=x)),
    }
    return expired_data, expired_batch_data


def delete_expired_data(expired_time):

    expired_data, expired_batch_data = get_expired_data(expired_time)
    with transaction.atomic():
        # 清理无分块内容
        for field, qs in expired_data.items():
            logger.info(f"clean no batch {field} querySet ids : {qs.values_list('pk', flat=True)[:10]}...")
            qs.delete()
        # 清理分块内容
        for field, qs in expired_batch_data.items():
            logger.info(
                f"clean {field} {len(qs)} batch data, "
                f"e.x.: {qs[0].values_list('pk', flat=True)[:10] if len(qs) > 0 else None}..."
            )
            [q.delete() for q in qs]
        logger.info("clean task done...")
