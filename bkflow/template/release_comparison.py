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

from bkflow.constants import DraftDiffResult
from bkflow.utils.md5 import compute_pipeline_md5

logger = logging.getLogger("root")

# 节点相关
SUBPROCESS_NODE_FIELDS = ("template_id", "version", "always_use_latest")
COMMON_NODE_FIELDS = ("name", "error_ignorable", "retryable", "skippable", "auto_retry", "timeout_config")

# 变量相关
CUSTOM_CONSTANT_FIELDS = ("key", "desc", "name", "show_type", "value", "validation")

# 网关相关
GATEWAY_TYPES = ("ExclusiveGateway", "ConditionalParallelGateway")
GATEWAY_FIELDS = ("conditions", "default_condition.flow_id")

# 连线相关
FLOW_FIELDS = ("source", "target")


def compare_draft_and_release(draft_data, release_data):
    """
    计算模板最新草稿版本相对当前指向正式版本的发布差异。
    :param draft_data: 草稿快照数据
    :param release_data: 正式版快照数据
    :return: 差异结果
    """

    # 整体 md5 一致，结构无变化
    if compute_pipeline_md5(draft_data) == compute_pipeline_md5(release_data):
        return {"change_type": DraftDiffResult.NO_CHANGE.value}

    diff_result = _diff_pipeline(release_data, draft_data)

    # md5 不同但四类差异均为空，说明只是画布布局等非结构数据变化（如移动节点位置），视为无变更
    if not any(_has_change(item) for item in diff_result.values()):
        return {"change_type": DraftDiffResult.NO_CHANGE.value}

    return {"change_type": DraftDiffResult.CHANGED.value, **diff_result}


def _diff_pipeline(old_data, new_data, scope_prefix=""):
    """计算流程树（父画布或子画布内部 pipeline）的四类差异：节点、变量、网关、连线"""
    return {
        "nodes": _diff_by_key(
            old_data.get("activities", {}), new_data.get("activities", {}), diff_node, f"{scope_prefix}nodes"
        ),
        "variables": _diff_by_key(
            old_data.get("constants", {}), new_data.get("constants", {}), diff_variable, f"{scope_prefix}variables"
        ),
        "gateways": _diff_by_key(
            old_data.get("gateways", {}), new_data.get("gateways", {}), diff_gateway, f"{scope_prefix}gateways"
        ),
        "flows": _diff_by_key(
            old_data.get("flows", {}),
            new_data.get("flows", {}),
            lambda old_flow, new_flow: _diff_fields(old_flow, new_flow, FLOW_FIELDS) or None,
            f"{scope_prefix}flows",
            added_deleted_value_builder=_flow_brief,
        ),
    }


def diff_node(old_node, new_node):
    """
    计算单个共有节点的差异，按节点类型分派处理。
    """
    # 插件发生变化即视为节点替换，不再比较后续字段
    old_component = old_node.get("component") or {}
    new_component = new_node.get("component") or {}
    if _is_plugin_changed(old_component, new_component):
        return {"change_type": "node_replaced"}

    node_type = new_node.get("type")
    if node_type == "SubCanvas":
        return _diff_subcanvas_node(old_node, new_node)
    if node_type == "SubProcess":
        return _diff_subprocess_node(old_node, new_node)

    diff = {}
    # 比较节点的通用配置字段
    field_diff = _diff_fields(old_node, new_node, COMMON_NODE_FIELDS)
    if field_diff:
        diff["fields"] = field_diff

    # 比较 component.data 中各参数的 value
    params_diff = _diff_plugin_params(old_component.get("data") or {}, new_component.get("data") or {})
    if params_diff:
        diff["plugin"] = params_diff
    return diff or None


def _diff_subcanvas_node(old_node, new_node):
    """计算子画布节点的差异：比较 loop_config 字段，内部 pipeline 复用四类差异逻辑"""
    diff = {}

    field_diff = _diff_fields(old_node, new_node, ("loop_config",))
    if field_diff:
        diff["fields"] = field_diff

    # 内部 pipeline 仅包含有变更的类别
    node_id = new_node.get("id") or old_node.get("id") or ""
    pipeline_diff = {
        name: item
        for name, item in _diff_pipeline(
            old_node.get("pipeline") or {}, new_node.get("pipeline") or {}, scope_prefix=f"subcanvas[{node_id}]."
        ).items()
        if _has_change(item)
    }
    if pipeline_diff:
        diff["pipeline"] = pipeline_diff
    return diff or None


def _diff_subprocess_node(old_node, new_node):
    """计算子流程节点的差异：通用配置与子流程字段逐字段比较，loop_config 兼容未启用循环的存量数据，constants 按变量规则比较"""
    diff = {}
    field_diff = _diff_fields(old_node, new_node, COMMON_NODE_FIELDS + SUBPROCESS_NODE_FIELDS)

    old_loop_config = old_node.get("loop_config") or {}
    new_loop_config = new_node.get("loop_config") or {}
    if (old_loop_config.get("enable") or new_loop_config.get("enable")) and old_loop_config != new_loop_config:
        field_diff["loop_config"] = {"old": old_node.get("loop_config"), "new": new_node.get("loop_config")}

    if field_diff:
        diff["fields"] = field_diff

    constants_diff = _diff_constants(old_node, new_node, "subprocess_constants")
    if constants_diff:
        diff["constants"] = constants_diff
    return diff or None


def _diff_constants(old_node, new_node, scope):
    """按变量规则比较节点 constants（子流程/子画布共用），无变更返回 None"""
    constants_diff = _diff_by_key(
        old_node.get("constants") or {}, new_node.get("constants") or {}, diff_variable, scope
    )
    return constants_diff if _has_change(constants_diff) else None


def _is_plugin_changed(old_component, new_component):
    """
    判断插件是否发生变化（替换）：
    内置插件比较 code、version；远程插件比较 data 中的 plugin_code、plugin_version；
    API 插件比较 code、api_meta.id。
    """
    old_code = (old_component or {}).get("code")
    new_code = (new_component or {}).get("code")
    if old_code != new_code:
        return True

    if old_code == "remote_plugin":
        fields = ("data.plugin_code.value", "data.plugin_version.value")
    elif old_code == "uniform_api":
        fields = ("api_meta.id",)
    else:
        fields = ("version",)
    return bool(_diff_fields(old_component or {}, new_component or {}, fields))


def _diff_plugin_params(old_data, new_data):
    """按参数名比较 component.data 中各参数的 value，仅返回发生变更的参数（新增/删除参数以 old/new 为 None 表示）"""
    diff = {}
    for param_name in sorted(set(old_data) | set(new_data)):
        old_value = (old_data.get(param_name) or {}).get("value")
        new_value = (new_data.get(param_name) or {}).get("value")
        if old_value != new_value:
            diff[param_name] = {"old": old_value, "new": new_value}
    return diff


def diff_variable(old_var, new_var):
    """计算单个共有变量的差异：custom_type 变化视为替换，否则比较变量字段"""
    if old_var.get("custom_type") != new_var.get("custom_type"):
        return {"change_type": "variable_replaced"}

    field_diff = _diff_fields(old_var, new_var, CUSTOM_CONSTANT_FIELDS)
    return field_diff if field_diff else None


def diff_gateway(old_gateway, new_gateway):
    """计算单个共有网关的差异：仅条件网关与条件平行网关参与比较"""
    gateway_type = new_gateway.get("type") or old_gateway.get("type")
    if gateway_type not in GATEWAY_TYPES:
        return None

    field_diff = _diff_fields(old_gateway, new_gateway, GATEWAY_FIELDS)
    return field_diff if field_diff else None


def _flow_brief(flow):
    """提取连线的起止点信息，新增/删除连线时保留 source/target 便于描述连线变化"""
    flow = flow or {}
    return {field: flow.get(field) for field in FLOW_FIELDS}


def _diff_by_key(old_items, new_items, item_diff_handler, scope, added_deleted_value_builder=None):
    """
    按 key 比较两组数据：统计新增/删除 key，对共有 key 调用 item_diff_handler 计算详细差异。

    传入 added_deleted_value_builder 时，新增/删除项输出为 {key: 详细值}，否则仅输出 key 列表。
    """
    old_keys = set(old_items)
    new_keys = set(new_items)
    modified = {}
    for key in sorted(old_keys & new_keys):
        try:
            diff = item_diff_handler(old_items[key], new_items[key])
        except Exception:
            logger.exception("[diff_by_key] 计算共有项差异失败, scope=%s, key=%s", scope, key)
            raise
        if diff:
            modified[key] = diff

    added_keys = sorted(new_keys - old_keys)
    deleted_keys = sorted(old_keys - new_keys)
    if added_deleted_value_builder is None:
        added = added_keys
        deleted = deleted_keys
    else:
        added = {key: added_deleted_value_builder(new_items[key]) for key in added_keys}
        deleted = {key: added_deleted_value_builder(old_items[key]) for key in deleted_keys}
    return {"added": added, "deleted": deleted, "modified": modified}


def _has_change(diff):
    """判断 _diff_by_key 返回的差异中是否包含任何变更"""
    return bool(diff["added"] or diff["deleted"] or diff["modified"])


def _diff_fields(old_obj, new_obj, fields):
    """
    逐个比较指定字段，返回发生变更的字段差异。

    :param fields: 字段名集合，支持点号分隔的嵌套路径，如 ``default_condition.flow_id``
    :return: {字段名: {"old": 旧值, "new": 新值}}
    """
    diff = {}
    for field in fields:
        old_value, new_value = old_obj, new_obj
        for key in field.split("."):
            old_value = old_value.get(key) if isinstance(old_value, dict) else None
            new_value = new_value.get(key) if isinstance(new_value, dict) else None
        if old_value != new_value:
            diff[field] = {"old": old_value, "new": new_value}
    return diff
