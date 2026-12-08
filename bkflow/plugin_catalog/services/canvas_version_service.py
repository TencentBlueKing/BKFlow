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

from pipeline.component_framework.models import ComponentModel

from bkflow.exceptions import ValidationError
from bkflow.plugin.models import OpenPluginCatalogIndex
from bkflow.plugin.services.plugin_schema_service import PluginSchemaService
from bkflow.plugin_catalog.models import PluginCatalogStatus, PluginType, SpacePluginCatalogEntry
from bkflow.plugin_catalog.services.guard_service import PluginCatalogGuardService
from bkflow.plugin_catalog.services.source_group_service import SourceGroupService

logger = logging.getLogger(__name__)


class PluginCanvasVersionService:
    """
    版本切换 / 换插件 的参数差异计算。

    纯计算工具：只读 schema、不读写 `TemplatePluginReference`/`SpacePluginCatalogEntry`，
    不产生任何管理侧副作用。

    关键简化点：**只管输入参数**，不管输出。
    判定「没变」的标准：**key 和中文名都相同**才算保留（`kept`），其余一律算新增（`added`）——
    不做隐式的改名映射，改了 key 的参数让用户按「旧版本参数」抽屉手填。
    """

    # 插件目录的 plugin_type -> PluginSchemaService 内部的 plugin_type
    SCHEMA_TYPE_MAP = {
        PluginType.BUILTIN: "component",
        PluginType.BK_PLUGIN: "remote_plugin",
        PluginType.API: "uniform_api",
    }

    @classmethod
    def diff(cls, space_id, from_identity, to_identity, current_inputs=None):
        """
        :param from_identity: {"plugin_type","source_key","plugin_code","plugin_version"}
        :param to_identity: 同上
        :param current_inputs: 当前节点上已有的输入参数值 {key: value}
        :return: {"kept","added","inputs"}
        """
        # 插件「不启用」（已停用 / 已失效）时直接报错，不做降级：
        # 口径与流程保存拦截一致（PluginCatalogStatus.NOT_ENABLE_GROUP），
        # 错误走标准异常响应（result=false + message），前端全局拦截器直接展示，无需额外适配。
        cls._assert_switchable("切换前", space_id, from_identity)
        cls._assert_switchable("目标", space_id, to_identity)

        from_schema, _ = cls._get_schema(space_id, from_identity)
        to_schema, _ = cls._get_schema(space_id, to_identity)

        # 判定「没变」的标准很严：**key 和中文名都相同**才算保留。
        # 只要 key 变了（哪怕中文名一样）就当新增——前端按"新增参数"提示用户手填，
        # 不做隐式的改名映射。
        kept = []
        for from_key, field in from_schema.items():
            to_field = to_schema.get(from_key)
            if to_field is not None and to_field.get("name") == field.get("name"):
                kept.append(from_key)
        added = [key for key in to_schema if key not in kept]

        # 旧版本输入参数 + 当前现值合成一份，供右侧「旧版本参数」抽屉渲染。
        # to_key 只是"这个旧参数在新版本里有个对得上的 key"的提示（key 或中文名对得上就给），
        # **不参与 kept / added 的判定**，前端用不用都行。
        to_key_by_name = {
            field.get("name"): key for key, field in to_schema.items() if field.get("name")
        }
        current_inputs = current_inputs or {}
        inputs = {}
        for from_key, field in from_schema.items():
            item = dict(field)
            if from_key in current_inputs:
                item["value"] = current_inputs[from_key]
            target_key = from_key if from_key in to_schema else to_key_by_name.get(field.get("name"))
            if target_key and target_key != from_key:
                item["to_key"] = target_key
            inputs[from_key] = item

        return {
            "kept": kept,
            "added": added,
            "inputs": inputs,
        }

    @classmethod
    def list_versions(cls, space_id, plugin_type, source_key, plugin_code):
        """
        返回该插件的可选版本列表。

        - `api`：优先读统一插件目录 `SpacePluginCatalogEntry`（覆盖 V2/V3/V4 全部协议版本，
          V2/V3 归一成「仅当前版本」），目录里没有版本信息时回落 `OpenPluginCatalogIndex`
          （只收 V4 的来源缓存）；
        - `builtin`：读统一插件目录里的组件全部版本，目录条目还没有版本信息（尚未同步）时
          实时回落 `ComponentModel`；
        - `bk_plugin`：蓝鲸标准插件没有版本模型，返回空。

        目录里有条目时**以目录为准**：只有「已启用」的插件才有版本可切，
        已停用 / 已失效 / 待审核的插件一律返回空版本列表，并把状态与原因透给前端——
        与流程保存拦截（`PluginCatalogGuardService`）用同一套状态口径，
        免得前端摆出版本切换入口，用户点进去却拿不到 schema。
        """
        source_key = source_key or ""
        entry = cls._get_catalog_entry(space_id, plugin_type, source_key, plugin_code)
        status = entry.status if entry is not None else ""
        disable_reason = PluginCatalogGuardService.display_reason(entry) if entry is not None else ""

        # 目录条目存在但不可用（已停用 / 已失效 / 待审核 / 已软删除）：不给版本
        if entry is not None and not cls._is_switchable(entry):
            return cls._versions_result(versions=[], status=status, disable_reason=disable_reason)

        if plugin_type == PluginType.API:
            if entry is not None and list(entry.versions or []):
                return cls._versions_result(
                    versions=list(entry.versions),
                    default_version=entry.default_version or "",
                    latest_version=entry.latest_version or "",
                    status=status,
                    disable_reason=disable_reason,
                )

            # 兜底：来源侧缓存（只收录 V4 协议插件），且只取来源里仍然存在的
            catalog = (
                OpenPluginCatalogIndex.objects.filter(
                    space_id=space_id,
                    source_key=source_key,
                    plugin_id=plugin_code,
                    status=OpenPluginCatalogIndex.Status.AVAILABLE,
                )
                .order_by("-update_time", "-id")
                .first()
            )
            if catalog is None:
                return cls._versions_result(versions=[], status=status, disable_reason=disable_reason)
            return cls._versions_result(
                versions=list(catalog.versions or []),
                default_version=catalog.default_version or "",
                latest_version=catalog.latest_version or "",
                status=status,
                disable_reason=disable_reason,
            )

        if plugin_type == PluginType.BUILTIN:
            if entry is not None and list(entry.versions or []):
                return cls._versions_result(
                    versions=list(entry.versions),
                    default_version=entry.default_version or "",
                    latest_version=entry.latest_version or "",
                    status=status,
                    disable_reason=disable_reason,
                )

            # 兜底：目录条目还没有版本信息（尚未同步）时实时查组件表
            versions = list(
                ComponentModel.objects.filter(code=plugin_code, status=True).values_list("version", flat=True)
            )
            return cls._versions_result(
                versions=versions,
                default_version=versions[-1] if versions else "",
                latest_version=versions[-1] if versions else "",
                status=status,
                disable_reason=disable_reason,
            )

        # bk_plugin：蓝鲸标准插件没有本地版本模型，只回状态
        return cls._versions_result(versions=[], status=status, disable_reason=disable_reason)

    # ------------------------------------------------------------------ 内部方法 ----

    @staticmethod
    def _get_catalog_entry(space_id, plugin_type, source_key, plugin_code):
        """查统一插件目录里的条目；不在目录里（老空间未迁移）返回 None。

        不过滤软删除：条目被软删除时也要能查到，才能把「不可用」如实告诉前端。
        """
        return (
            SpacePluginCatalogEntry.objects.filter(
                space_id=space_id,
                plugin_type=plugin_type,
                source_key=SourceGroupService.normalize_source_key(plugin_type, source_key),
                plugin_code=plugin_code,
            )
            .order_by("-update_at", "-id")
            .first()
        )

    @staticmethod
    def _is_switchable(entry):
        """目录条目是否允许做版本切换：必须已启用且未被软删除。

        待审核（pending_review）同样不可用——插件还没通过审核，画布上根本选不到它。
        """
        return entry.status == PluginCatalogStatus.ENABLE and not entry.is_deleted

    @staticmethod
    def _versions_result(versions=None, default_version="", latest_version="", status="", disable_reason=""):
        """版本列表的统一返回结构。

        `status` 是插件目录状态（enable / disabled / expired / pending_review），
        空串表示该插件不在插件目录里（老空间未迁移目录），不代表不可用；
        `disable_reason` 是「不启用」的原因文案，与画布节点提示条、管理侧列表口径一致。
        """
        return {
            "versions": list(versions or []),
            "default_version": default_version or "",
            "latest_version": latest_version or "",
            "status": status or "",
            "disable_reason": disable_reason or "",
        }

    @classmethod
    def _resolve_plugin_status(cls, space_id, identity):
        """插件身份在当前空间的目录状态与「不启用」原因文案，不在目录里返回 ("", "")。"""
        entry = cls._get_catalog_entry(
            space_id,
            identity.get("plugin_type"),
            identity.get("source_key") or "",
            identity.get("plugin_code"),
        )
        if entry is None:
            return "", ""
        return entry.status, PluginCatalogGuardService.display_reason(entry)

    @classmethod
    def _assert_switchable(cls, label, space_id, identity):
        """插件处于「不启用」状态（已停用 / 已失效）时直接报错，不降级。

        口径与流程保存拦截完全一致：`PluginCatalogStatus.NOT_ENABLE_GROUP`
        （已停用 + 已失效）；待审核不算不启用，仍可正常算差异。
        插件不在目录里（老空间未迁移目录，status 为空串）不做限制。

        :param label: 报错文案里的身份称呼，如「切换前」「目标」
        """
        status, disable_reason = cls._resolve_plugin_status(space_id, identity)
        if status in PluginCatalogStatus.NOT_ENABLE_GROUP:
            raise ValidationError(
                "{}插件当前不可用（{}），无法计算版本差异".format(label, disable_reason or status)
            )

    @classmethod
    def _get_schema(cls, space_id, identity):
        """取指定插件版本的 inputs/outputs schema，返回 ({key: schema}, {output_key})。"""
        plugin_type = identity.get("plugin_type")
        schema_type = cls.SCHEMA_TYPE_MAP.get(plugin_type)
        if not schema_type:
            raise ValidationError(f"不支持的插件类型: {plugin_type}")

        service = PluginSchemaService(space_id=space_id)
        try:
            plugin_info = service.get_plugin_schema(
                code=identity.get("plugin_code"),
                version=identity.get("plugin_version") or None,
                plugin_type=schema_type,
                source_key=identity.get("source_key") or None,
            )
        except ValueError as exc:
            raise ValidationError(str(exc))

        inputs = {}
        for item in plugin_info.get("inputs") or []:
            key = item.get("key")
            if key:
                inputs[key] = item
        outputs = {
            item.get("key")
            for item in (plugin_info.get("outputs") or [])
            if item.get("key")
        }
        return inputs, outputs
