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

from django.db.models import Q
from pipeline.component_framework.models import ComponentModel

from bkflow.exceptions import ValidationError
from bkflow.plugin.models import OpenPluginCatalogIndex
from bkflow.plugin.services.plugin_schema_service import PluginSchemaService
from bkflow.plugin_catalog.constants import DEFAULT_ORDERING_FIELD
from bkflow.plugin_catalog.models import PluginCatalogStatus, PluginType, SpacePluginCatalogEntry
from bkflow.plugin_catalog.services.plugin_guard_service import PluginGuardService
from bkflow.plugin_catalog.services.plugin_service import PluginService
from bkflow.plugin_catalog.services.source_group_service import SourceGroupService
from bkflow.utils.strings import pinyin_sort_key

logger = logging.getLogger(__name__)

class PluginCanvasService:
    """
    画布统一选择列表：供流程画布「选择插件」面板使用，只返回可用(visible)的插件。
    """

    DEFAULT_PAGE_SIZE = 20
    MAX_PAGE_SIZE = 200

    # 排序参数取值。取值与列表项的字段名一一对应（`plugin_name` / `usage_count` /
    # `publish_time`），`-` 前缀表示降序；前端传什么就按什么字段排，不做隐式改名。
    ORDERING_CHOICES = (
        "recommend",
        "-publish_time",
        "publish_time",
        "plugin_name",
        "-plugin_name",
        "-usage_count",
        "usage_count",
    )

    @classmethod
    def list_pickable_plugins(
        cls,
        space_id,
        directory_id="all",
        plugin_type="all",
        keyword=None,
        ordering="recommend",
        page=1,
        page_size=None,
    ):
        queryset = cls._list_visible_entries(space_id, directory_id=directory_id, plugin_type=plugin_type)
        queryset = cls._filter_by_keyword(queryset, keyword)

        page = page if page and page > 0 else 1
        page_size = min(page_size, cls.MAX_PAGE_SIZE) if page_size else cls.DEFAULT_PAGE_SIZE
        start = (page - 1) * page_size

        directory_paths = cls._load_directory_paths(space_id)
        ref_stats = PluginService.bulk_get_ref_counts(space_id)

        order_field = ordering.lstrip("-")
        if order_field in ("recommend", "publish_time"):
            # DB 能排的排序（推荐优先 / 创建时间）→ 分页下推，只取当页数据
            total = queryset.count()
            page_rows = queryset.order_by(*cls._db_ordering(ordering))[start : start + page_size]
            results = cls._build_results(page_rows, directory_paths, ref_stats)
        else:
            # 拼音排序 / 引用数排序 DB 做不了（拼音要 pinyin 库、引用数是跨表统计）
            # → 全量取回后在内存排
            results = cls._build_results(queryset, directory_paths, ref_stats)
            cls._sort_results(results, ordering)
            total = len(results)
            results = results[start : start + page_size]

        return {
            "count": total,
            "page": page,
            "page_size": page_size,
            "results": results,
            # 左侧目录树 + 计数：口径与右侧列表一致（只算 enable），
            "directories": PluginService.get_directory_tree(
                space_id, status=PluginCatalogStatus.ENABLE
            ),
        }

    @staticmethod
    def _build_results(entries, directory_paths, ref_stats):
        """把目录条目拼成接口返回的插件卡片数据。"""
        results = []
        for entry in entries:
            name = entry.plugin_name or entry.plugin_code
            stat = ref_stats.get((entry.plugin_type, entry.source_key, entry.plugin_code), {})
            results.append(
                {
                    "plugin_type": entry.plugin_type,
                    "source_key": SourceGroupService.display_source_key(entry.plugin_type, entry.source_key),
                    "plugin_code": entry.plugin_code,
                    "plugin_name": name,
                    "plugin_desc": entry.plugin_desc or "",
                    "recommended": entry.recommended,
                    "directory_path": directory_paths.get(entry.directory_id, []),
                    "usage_count": stat.get("ref_count", 0),
                }
            )
        return results

    @staticmethod
    def _db_ordering(ordering):
        """数据库排序表达式列表（画布侧）。

        - `recommend`（默认）：推荐项整体在前，组内按条目创建时间倒序。
        - `publish_time` / `-publish_time`：条目创建时间正 / 倒序
          （目录条目没有独立的"发布时间"字段，用创建时间近似）。

        末尾统一带 `id` 兜底，保证同值时分页稳定。
        """
        order_field = (ordering or "recommend").lstrip("-")
        reverse = (ordering or "recommend").startswith("-")
        if order_field == "publish_time":
            return [f"{'-' if reverse else ''}create_at", "id"]
        # recommend：推荐置前（方向固定），组内按创建时间倒序
        return ["-recommended", "-create_at", "id"]

    @classmethod
    def _list_visible_entries(cls, space_id, directory_id="all", plugin_type="all"):
        queryset = SpacePluginCatalogEntry.objects.filter(
            space_id=space_id, status=PluginCatalogStatus.ENABLE, is_deleted=False
        )
        queryset = PluginService._apply_directory_filter(queryset, space_id, directory_id)
        if plugin_type and plugin_type != "all":
            queryset = queryset.filter(plugin_type=plugin_type)
        return queryset

    @staticmethod
    def _filter_by_keyword(queryset, keyword):
        """按关键词过滤目录条目：**插件名 / 插件编码**（不匹配描述）。

        用数据库 `icontains` 做（忽略大小写的包含匹配），与管理侧同属"能下推就下推"：
        避免把整个空间的插件全量拉进内存再逐条判断。

        DB 排不了的部分（拼音排序、引用数排序）仍留在内存，后续再单独处理。
        """
        if not keyword:
            return queryset
        kw = keyword.strip() if isinstance(keyword, str) else str(keyword).strip()
        if not kw:
            return queryset
        return queryset.filter(Q(plugin_name__icontains=kw) | Q(plugin_code__icontains=kw))

    @staticmethod
    def _load_directory_paths(space_id):
        """目录最多两级，直接拼父子 name；未分类返回空数组。
        """
        return PluginService.directory_paths(space_id)

    @staticmethod
    def _sort_results(results, ordering):
        """内存排序：只处理 DB 排不了的两种。

        - `plugin_name` / `-plugin_name`：中文按拼音排，不是 Unicode 码位序
        - `usage_count` / `-usage_count`：引用数是跨表统计，DB 排不了

        `recommend`、`publish_time` 由 `_db_ordering` 在数据库里排，不走这里。
        """
        reverse = (ordering or "").startswith("-")
        order_field = (ordering or "").lstrip("-")
        if order_field == "usage_count":
            results.sort(key=lambda item: item["usage_count"], reverse=reverse)
        else:
            results.sort(key=lambda item: pinyin_sort_key(item["plugin_name"]), reverse=reverse)


    # 插件目录的 plugin_type -> PluginSchemaService 内部的 plugin_type
    SCHEMA_TYPE_MAP = {
        PluginType.BUILTIN: "component",
        PluginType.BK_PLUGIN: "remote_plugin",
        PluginType.API: "uniform_api",
    }

    @classmethod
    def version_diff(cls, space_id, from_identity, to_identity, current_inputs=None):
        """
        :param from_identity: {"plugin_type","source_key","plugin_code","plugin_version"}
        :param to_identity: 同上
        :param current_inputs: 当前节点上已有的输入参数值 {key: value}
        :return: {"kept","added","inputs"}
        """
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
            if target_key:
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
        1.首先取插件目录管理表里面的插件
        2.没有保底：
            - `api`：优先读统一插件目录 `SpacePluginCatalogEntry`（覆盖 V2/V3/V4 全部协议版本，
              V2/V3 归一成「仅当前版本」），目录里没有版本信息时回落 `OpenPluginCatalogIndex`
              （只收 V4 的来源缓存）；
            - `builtin`：读统一插件目录里的组件全部版本，目录条目还没有版本信息（尚未同步）时
              实时回落 `ComponentModel`；
            - `bk_plugin`：蓝鲸标准插件没有版本模型，返回空。
        """
        source_key = source_key or ""
        entry = cls._get_catalog_entry(space_id, plugin_type, source_key, plugin_code)
        status = entry.status if entry is not None else ""
        disable_reason = PluginGuardService.display_reason(entry) if entry is not None else ""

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
        """
        return (
            SpacePluginCatalogEntry.objects.filter(
                space_id=space_id,
                plugin_type=plugin_type,
                source_key=SourceGroupService.normalize_source_key(plugin_type, source_key),
                plugin_code=plugin_code,
            )
            .order_by(f"-{DEFAULT_ORDERING_FIELD}", "-id")
            .first()
        )

    @staticmethod
    def _is_switchable(entry):
        """目录条目是否允许做版本切换：必须已启用且未被软删除。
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
        return entry.status, PluginGuardService.display_reason(entry)

    @classmethod
    def _assert_switchable(cls, label, space_id, identity):
        """插件处于「不启用」状态（已停用 / 已失效）时直接报错，不降级。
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

        source_key = identity.get("source_key") or None
        if plugin_type == PluginType.API and source_key:
            # 前端传来的是插件管理口径的 api_key，get_plugin_schema 只认老口径 source_key
            source_key = SourceGroupService.to_legacy_source_key(space_id, source_key)

        service = PluginSchemaService(space_id=space_id)
        try:
            plugin_info = service.get_plugin_schema(
                code=identity.get("plugin_code"),
                version=identity.get("plugin_version") or None,
                plugin_type=schema_type,
                source_key=source_key,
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
