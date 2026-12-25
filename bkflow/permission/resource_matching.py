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

from django.conf import settings

from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.space.models import Space
from bkflow.template.models import Template
from bkflow.template.tenant import is_template_readable

logger = logging.getLogger("root")


def _task_detail(space_id, task_id, tenant_id=None):
    """引擎资源不可读取时拒绝匹配，不将边界异常变成放行。"""
    try:
        result = TaskComponentClient(space_id=space_id, tenant_id=tenant_id).get_task_detail(task_id)
    except Exception:
        logger.warning("[resource_matching] Failed to get task detail, space_id=%s, task_id=%s", space_id, task_id)
        return None
    if not isinstance(result, dict) or not result.get("result") or not isinstance(result.get("data"), dict):
        return None
    return result["data"]


def _task_matches_tenant(task, space_id, tenant_id):
    """多租户下任务详情必须属于当前租户及当前空间。"""
    if task is None:
        return False
    task_space_id = task.get("space_id")
    if task_space_id is not None and str(task_space_id) != str(space_id):
        return False
    if not tenant_id or not settings.ENABLE_MULTI_TENANT_MODE:
        return True
    return task.get("tenant_id") == tenant_id


def _matches_task_ancestor(grant, space_id, task_id, tenant_id=None):
    """沿目标任务的父链向上匹配，重复节点或失败时有限终止。"""
    visited = set()
    current = str(task_id)
    while current not in visited:
        visited.add(current)
        task = _task_detail(space_id, current, tenant_id)
        if task is None or not _task_matches_tenant(task, space_id, tenant_id):
            return False
        parent = task.get("parent_task_info")
        if not isinstance(parent, dict) or parent.get("task_id") is None:
            return False
        current = str(parent["task_id"])
        if current == grant.resource_id:
            return True
    return False


def _matches_scope(
    grant, space_id, resource_id, target_resource_type, is_composite, tenant_id=None, *, for_task_operation=False
):
    """按明确目标类型匹配 scope；旧内部调用保留模板优先回退。"""
    if target_resource_type is None:
        if is_composite:
            return False
        if grant.resource_id == str(resource_id):
            return _matches_direct_resource(grant, space_id, resource_id, tenant_id)
    elif target_resource_type not in {"TASK", "TEMPLATE"}:
        return False
    parts = grant.resource_id.split("_", 1)
    if len(parts) != 2:
        return False
    scope_type, scope_value = parts
    if target_resource_type in {None, "TEMPLATE"}:
        try:
            template = Template.objects.get(id=resource_id, space_id=space_id, is_deleted=False)
        except (Template.DoesNotExist, ValueError, TypeError):
            if target_resource_type == "TEMPLATE":
                return False
        else:
            if tenant_id and settings.ENABLE_MULTI_TENANT_MODE:
                if not is_template_readable(template, tenant_id):
                    return False
            return template.scope_type == scope_type and template.scope_value == scope_value
    task = _task_detail(space_id, resource_id, tenant_id)
    if task is None or not _task_matches_tenant(task, space_id, tenant_id):
        return False
    if task.get("scope_type") != scope_type or task.get("scope_value") != scope_value:
        return False
    # 复用本次匹配的任务详情，只有已核实的 single 空间兼容 MOCK 操作普通任务。
    if (
        settings.ENABLE_MULTI_TENANT_MODE
        and for_task_operation
        and grant.permission_type == "MOCK"
        and task.get("create_method") != "MOCK"
    ):
        return Space.objects.filter(pk=space_id, is_deleted=False, tenant_mode="single", tenant_id=tenant_id).exists()
    return True


def _matches_direct_resource(grant, space_id, resource_id, tenant_id=None):
    """直接资源 ID 匹配前校验实际资源归属，避免同 ID 跨租户碰撞。"""
    if not tenant_id or not settings.ENABLE_MULTI_TENANT_MODE:
        return grant.resource_id == str(resource_id)
    if grant.resource_type == "TEMPLATE":
        try:
            template = Template.objects.get(id=resource_id, space_id=space_id, is_deleted=False)
        except (Template.DoesNotExist, ValueError, TypeError):
            return False
        return is_template_readable(template, tenant_id)
    if grant.resource_type == "TASK":
        task = _task_detail(space_id, resource_id, tenant_id)
        return _task_matches_tenant(task, space_id, tenant_id)
    return grant.resource_id == str(resource_id)


def matches_resource(
    grant,
    space_id,
    resource_id,
    target_resource_type=None,
    is_composite=False,
    tenant_id=None,
    *,
    for_task_operation=False,
) -> bool:
    """匹配一项完整授权的资源范围，不合并不同明细的资源与动作。"""
    if grant.resource_type == "SCOPE":
        return _matches_scope(
            grant,
            space_id,
            resource_id,
            target_resource_type,
            is_composite,
            tenant_id=tenant_id,
            for_task_operation=for_task_operation,
        )
    if grant.resource_id == str(resource_id):
        if target_resource_type == "TASK" and grant.resource_type == "TASK":
            return _matches_direct_resource(grant, space_id, resource_id, tenant_id)
        if target_resource_type == "TEMPLATE" and grant.resource_type == "TEMPLATE":
            return _matches_direct_resource(grant, space_id, resource_id, tenant_id)
        return True
    if grant.resource_type == "TASK":
        return _matches_task_ancestor(grant, space_id, resource_id, tenant_id=tenant_id)
    return False
