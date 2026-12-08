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

from rest_framework import serializers

from bkflow.plugin.constants import WRAPPER_CODES
from bkflow.plugin_catalog.constants import EXPIRED_REASON
from bkflow.plugin_catalog.models import PluginCatalogStatus, PluginType, SpacePluginCatalogEntry
from bkflow.plugin_catalog.services.migration_service import PluginCatalogMigrationService
from bkflow.plugin_catalog.services.source_group_service import SourceGroupService

logger = logging.getLogger(__name__)


class PluginCatalogGuardService:
    """
    流程保存拦截：校验本次保存是否新增了「已停用」插件的节点。

    判定规则：
    - 相对基线（原草稿 / 当前已发布版本）新增的节点才拦截，已存在的已停用节点放行；
    - 按 (插件身份, node_id) 二元组做差集，插件被替换或节点被复制都能识别到。
    """

    @classmethod
    def extract_node_plugin_identities(cls, pipeline_tree):
        """
        从 pipeline_tree 中提取每个 ServiceActivity 节点引用的插件身份。

        覆盖 builtin/bk_plugin/api 三类（不是只覆盖开放插件），因此独立实现，
        不去改 `OpenPluginSnapshotService.collect_plugin_references` 的职责边界
        （那个只处理 uniform_api 开放插件）。

        :return: {node_id: {"plugin_type", "source_key", "plugin_code", "plugin_version",
                            "node_name", "resolved"}}
                 resolved=False 表示"无法解析身份的 API 节点"（连 plugin_id 都取不到），
                 供管理侧做存量治理；这类节点不计入插件引用计数。
        """
        activities = (pipeline_tree or {}).get("activities") or {}
        result = {}
        for node_id, node in activities.items():
            if not isinstance(node, dict) or node.get("type") != "ServiceActivity":
                continue
            component = node.get("component") or {}
            code = component.get("code") or ""
            if not code:
                continue

            data = component.get("data") or component.get("inputs") or {}
            if code == "remote_plugin":
                plugin_type, source_key = PluginType.BK_PLUGIN, ""
                plugin_code = cls._extract_value(data, "plugin_code")
                plugin_version = cls._extract_value(data, "plugin_version") or ""
            elif code == "uniform_api":
                api_meta = component.get("api_meta") or {}
                plugin_type = PluginType.API
                plugin_code = cls._extract_value(data, "uniform_api_plugin_id") or api_meta.get("id")
                source_key = (
                    cls._extract_value(data, "uniform_api_plugin_source_key") or api_meta.get("source_key") or ""
                )
                plugin_version = (
                    cls._extract_value(data, "uniform_api_plugin_version")
                    or api_meta.get("plugin_version")
                    or ""
                )
            else:
                if code in WRAPPER_CODES:
                    # 包装器（子流程/开放插件代理等）不是独立插件，不参与目录判定
                    continue
                plugin_type, source_key = PluginType.BUILTIN, ""
                plugin_code = code
                plugin_version = component.get("version") or ""

            result[node_id] = {
                "plugin_type": plugin_type,
                "source_key": source_key or "",
                "plugin_code": plugin_code or "",
                "plugin_version": plugin_version or "",
                "node_name": node.get("name") or "",
                "resolved": bool(plugin_code),
            }
        return result

    @classmethod
    def check_newly_added_offline_plugins(cls, space_id, pipeline_tree, baseline_pipeline_tree=None):
        """
        校验本次保存是否新增了"已停用"插件的节点，命中则抛结构化错误。

        :param space_id: 空间 ID
        :param pipeline_tree: 本次保存的流程树
        :param baseline_pipeline_tree: 基线流程树（原草稿 / 当前已发布版本）；
                                      为 None 表示无基线（新建流程），所有节点都算新增。
        :raises serializers.ValidationError: 命中拦截时抛出，错误体含 detail + blocked_nodes
        """
        if not space_id or not pipeline_tree:
            return

        # 未完成插件目录迁移的空间没有目录数据，本校验自然不生效（保持原有保存行为不变）
        if not PluginCatalogMigrationService.is_ready(space_id):
            return

        current = cls.extract_node_plugin_identities(pipeline_tree)
        baseline = cls.extract_node_plugin_identities(baseline_pipeline_tree)

        baseline_node_ids = {}
        for node_id, identity in baseline.items():
            key = cls._identity_key(identity)
            baseline_node_ids.setdefault(key, set()).add(node_id)

        newly_added = []
        for node_id, identity in current.items():
            if not identity.get("resolved", True):
                # 身份解析失败的 API 节点无法对应任何插件条目，不参与下架判定
                continue
            key = cls._identity_key(identity)
            if node_id not in baseline_node_ids.get(key, set()):
                newly_added.append((node_id, identity))
        if not newly_added:
            return

        offline_entries = cls._get_offline_entries(space_id, newly_added)
        if not offline_entries:
            return

        blocked_nodes = []
        for node_id, identity in newly_added:
            entry = offline_entries.get(cls._identity_key(identity))
            if entry is None:
                continue
            blocked_nodes.append(cls._build_blocked_node(node_id, identity, entry))
        if not blocked_nodes:
            return

        raise serializers.ValidationError(
            {
                "detail": "流程中新增了已停用的插件，请移除或替换后再保存",
                "blocked_nodes": blocked_nodes,
            }
        )

    @classmethod
    def batch_get_status(cls, space_id, identities):
        """
        批量查询插件当前状态。

        查不到的身份（目录里没有这条记录，例如迁移前的老空间或边缘情况）按 `enable` 兜底——
        保守方向是"宁可不提示，也不要误报停用"，不阻塞节点正常展示。

        :param identities: [{"plugin_type","source_key","plugin_code"}, ...]
        :return: [{"plugin_type","source_key","plugin_code","status","disable_reason","replace_plugin"}, ...]
        """
        identities = list(identities or [])
        if not identities:
            return []

        keys = {cls._identity_key(item) for item in identities}
        entries = {}
        if keys:
            queryset = SpacePluginCatalogEntry.objects.filter(
                space_id=space_id, plugin_type__in={key[0] for key in keys}
            ).select_related("replace_plugin")
            for entry in queryset:
                key = (entry.plugin_type, entry.source_key, entry.plugin_code)
                if key in keys:
                    entries[key] = entry

        results = []
        for item in identities:
            key = cls._identity_key(item)
            entry = entries.get(key)
            if entry is None:
                results.append(
                    {
                        "plugin_type": key[0],
                        "source_key": SourceGroupService.display_source_id(key[0], key[1]),
                        "plugin_code": key[2],
                        "status": PluginCatalogStatus.ENABLE,
                        "disable_reason": "",
                        "replace_plugin": None,
                    }
                )
                continue

            replace_plugin = None
            if entry.replace_plugin_id:
                replace_entry = entry.replace_plugin
                if replace_entry is not None:
                    replace_plugin = {
                        "plugin_type": replace_entry.plugin_type,
                        "source_key": SourceGroupService.display_source_id(
                            replace_entry.plugin_type, replace_entry.source_key
                        ),
                        "plugin_code": replace_entry.plugin_code,
                        "plugin_name": replace_entry.plugin_name or replace_entry.plugin_code,
                        "status": replace_entry.status,
                    }
            results.append(
                {
                    "plugin_type": key[0],
                    "source_key": SourceGroupService.display_source_id(key[0], key[1]),
                    "plugin_code": key[2],
                    "status": entry.status,
                    # 「不启用」提示条只需要一行文案，前端不用按状态分支取字段：
                    #   disabled → 管理员填的原因（或审核不通过的固定文案）
                    #   expired  → 失效是来源事实，文案固定，不占用人工填写的原因字段
                    "disable_reason": cls.display_reason(entry),
                    "replace_plugin": replace_plugin,
                }
            )
        return results

    @staticmethod
    def display_reason(entry):
        """未启用提示条要展示的原因文案。

        - 已停用：管理员填写的原因（可能是审核不通过的固定文案）
        - 已失效：来源里已不存在该插件，文案固定；人工填写的原因不覆盖

        对外公开：画布侧的版本列表 / 版本差异接口复用同一套文案口径。
        """
        if entry.status == PluginCatalogStatus.EXPIRED:
            return EXPIRED_REASON
        return entry.disable_reason or ""

    @classmethod
    def get_baseline_pipeline_tree(cls, template):
        """
        取某个流程当前的基线树：优先当前草稿快照（更新草稿场景），
        其次当前已发布版本（从已发布版本再次编辑场景），都没有则返回 None。

        实现放在 `Template.get_baseline_pipeline_tree()`（模板侧的领域逻辑），
        这里只做转发，避免 plugin_catalog 反向依赖 template.models 形成循环导入。
        """
        if template is None:
            return None
        return template.get_baseline_pipeline_tree()

    # ------------------------------------------------------------------ 内部方法 ----

    @staticmethod
    def _identity_key(identity):
        """插件身份三元组（库内口径）。

        `source_key` 先归一化：对外口径里 builtin / bk_plugin 的来源 id 是类型名，
        库里恒为空串，直接比对会匹配不上（节点里可能存了任一口径）。
        """
        plugin_type = identity.get("plugin_type")
        return (
            plugin_type,
            SourceGroupService.normalize_source_key(plugin_type, identity.get("source_key") or ""),
            identity.get("plugin_code"),
        )

    @staticmethod
    def _extract_value(data, key):
        raw = data.get(key)
        if isinstance(raw, dict):
            return raw.get("value")
        return raw

    @staticmethod
    def _get_offline_entries(space_id, newly_added):
        """批量查出新增节点里命中的「未启用」插件条目，按身份三元组做 key。

        「未启用」包含已停用（管理员停用/审核不通过）与已失效两种情形，
        都不允许在流程里新增使用；存量节点不受影响，仍可编辑运行。
        """
        identities = {PluginCatalogGuardService._identity_key(identity) for _, identity in newly_added}
        if not identities:
            return {}
        entries = SpacePluginCatalogEntry.objects.filter(
            space_id=space_id,
            status__in=PluginCatalogStatus.NOT_ENABLE_GROUP,
            plugin_type__in={item[0] for item in identities},
        )
        return {
            (entry.plugin_type, entry.source_key, entry.plugin_code): entry
            for entry in entries
            if (entry.plugin_type, entry.source_key, entry.plugin_code) in identities
        }

    @classmethod
    def _build_blocked_node(cls, node_id, identity, entry):
        replace_plugin = None
        if entry.replace_plugin_id:
            replace_entry = SpacePluginCatalogEntry.objects.filter(pk=entry.replace_plugin_id).first()
            if replace_entry is not None:
                replace_plugin = {
                    "plugin_type": replace_entry.plugin_type,
                    "source_key": SourceGroupService.display_source_id(
                        replace_entry.plugin_type, replace_entry.source_key
                    ),
                    "plugin_code": replace_entry.plugin_code,
                    "plugin_name": replace_entry.plugin_name or replace_entry.plugin_code,
                }
        return {
            "plugin_type": identity["plugin_type"],
            # 对外统一给「来源 id」口径（builtin/bk_plugin → 自身类型名），与插件状态接口一致
            "source_key": SourceGroupService.display_source_id(
                identity["plugin_type"], identity.get("source_key") or ""
            ),
            "plugin_code": identity["plugin_code"],
            # 插件名取自目录条目表（来源同步写入的副本）
            "plugin_name": entry.plugin_name or entry.plugin_code,
            "node_id": node_id,
            "node_name": identity["node_name"],
            "disable_reason": cls.display_reason(entry),
            "replace_plugin": replace_plugin,
        }
