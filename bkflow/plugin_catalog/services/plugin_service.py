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

import hashlib
import json
import logging

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.timezone import is_naive, localtime

from bkflow.exceptions import NotFoundError, ValidationError
from bkflow.plugin_catalog.cache import (
    DIRECTORY_PATHS_CACHE,
    FILTER_OPTIONS_CACHE,
    catalog_cached,
)
from bkflow.plugin_catalog.constants import (
    DEFAULT_ORDERING_FIELD,
    REJECTED_REASON, MAX_RECOMMEND,
)
from bkflow.plugin_catalog.models import (
    CatalogChangeSource,
    CatalogChangeType,
    PluginCatalogStatus,
    PluginDirectory,
    PluginType,
    SpacePluginCatalogEntry,
    TemplatePluginReference,
)
from bkflow.plugin_catalog.services.change_record_service import ChangeRecordService
from bkflow.plugin_catalog.services.migration_service import PluginMigrationService
from bkflow.plugin_catalog.services.source_group_service import SourceGroupService
from bkflow.plugin_catalog.services.strategy_service import AdmissionStrategyService
from bkflow.utils.strings import pinyin_sort_key

logger = logging.getLogger(__name__)

# 未提供该参数（区别于显式传 None="未分类"）的哨兵值
UNSET = object()

def _filter_options_key(
    space_id,
    directory_id=None,
    status=None,
    plugin_type=None,
    source_key=None,
    recommended=None,
    keyword=None,
):
    """筛选项缓存 key 的后缀：带上全部过滤条件，避免不同条件之间串味。
    """
    payload = json.dumps(
        {
            "directory_id": directory_id,
            "status": status,
            "plugin_type": plugin_type,
            "source_key": source_key,
            "recommended": recommended,
            "keyword": keyword,
        },
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return f"{space_id}:{hashlib.md5(payload.encode('utf-8')).hexdigest()}"


# 状态机允许的流转方向（三态 + 一个失效终态）：
#   待审核 → 启用（审核通过）/ 未启用（审核不通过）
#   启用   → 未启用（管理员停用）
#   未启用 → 启用（重新启用）
#   已失效 → 终态，不开放人工流转；来源重新出现时由同步任务按 pre_invalid_status 唤醒
ALLOWED_TRANSITIONS = {
    PluginCatalogStatus.PENDING_REVIEW: {PluginCatalogStatus.ENABLE, PluginCatalogStatus.DISABLED},
    PluginCatalogStatus.ENABLE: {PluginCatalogStatus.DISABLED},
    PluginCatalogStatus.DISABLED: {PluginCatalogStatus.ENABLE},
    PluginCatalogStatus.EXPIRED: set(),
}

class PluginService:
    """
    插件列表页的公共查询/聚合逻辑：筛选、排序、分页、状态计数与引用统计。
    """

    DEFAULT_PAGE_SIZE = 20
    MAX_PAGE_SIZE = 200

    @classmethod
    def bulk_get_ref_counts(cls, space_id, identities=None):
        """
        批量统计插件身份被流程引用的次数，
        :param identities: 可选，指定要统计的 {(plugin_type, source_key, plugin_code)} 集合；
                           为 None 时统计该空间下全部插件身份。
        :return: {(plugin_type, source_key, plugin_code): {"ref_count": N, "node_count": N}}
                 ref_count 按 template_id 去重（引用流程数），node_count 按行数（引用节点数）。
                 resolved=False 的"无法识别 API 节点"不计入引用计数。
        """
        queryset = TemplatePluginReference.objects.filter(space_id=space_id, resolved=True)
        if identities is not None:
            identities = set(identities)
            if not identities:
                return {}
            # 先用三个 IN 条件粗筛（走索引），再用完整三元组在 Python 侧精确匹配，
            # 避免用 Q 拼三维 OR 导致无法走索引。
            queryset = queryset.filter(
                plugin_type__in={item[0] for item in identities},
                source_key__in={item[1] for item in identities},
                plugin_code__in={item[2] for item in identities},
            )

        stats = {}
        template_sets = {}
        rows = queryset.values("plugin_type", "source_key", "plugin_code", "template_id")
        for row in rows:
            key = (row["plugin_type"], row["source_key"], row["plugin_code"])
            if identities is not None and key not in identities:
                continue
            stats.setdefault(key, {"ref_count": 0, "node_count": 0})
            stats[key]["node_count"] += 1
            template_sets.setdefault(key, set()).add(row["template_id"])
        for key, templates in template_sets.items():
            stats[key]["ref_count"] = len(templates)
        return stats

    @classmethod
    def _reference_stats(cls, space_id, identities=None):
        return cls.bulk_get_ref_counts(space_id, identities)

    @classmethod
    def serialize_entries(cls, space_id, entries, identities=None):
        """序列化插件条目。

        `identities` 给定时只统计这些插件身份的引用数（列表分页下推到数据库后
        只需要当页的引用数），为 None 时统计该空间下全部插件身份。
        """
        ref_stats = cls._reference_stats(space_id, identities)
        # 列表页的「类型 / 来源 / 目录」三列直接展示名称，这里一并下发，
        type_names = dict(PluginType.CHOICES)
        source_names = SourceGroupService.source_display_names(space_id)
        directory_paths = cls.directory_paths(space_id)
        result = []
        for entry in entries:
            key = (entry.plugin_type, entry.source_key, entry.plugin_code)
            stat = ref_stats.get(key, {"ref_count": 0, "node_count": 0})
            source_id = cls._display_source_key(entry)
            result.append(
                {
                    "id": entry.id,
                    "plugin_type": entry.plugin_type,
                    "plugin_type_name": type_names.get(entry.plugin_type, entry.plugin_type),
                    "source_key": cls._display_source_key(entry),
                    "source_name": source_names.get(source_id, ""),
                    "plugin_code": entry.plugin_code,
                    "plugin_name": entry.plugin_name or entry.plugin_code,
                    "plugin_desc": entry.plugin_desc or "",
                    "directory_id": entry.directory_id,
                    "directory_name": " / ".join(directory_paths.get(entry.directory_id, [])),
                    "status": entry.status,
                    "recommended": entry.recommended,
                    "ever_enabled": entry.ever_enabled,
                    # 建议替换插件：只给 id，前端按需回查或直接跳转到该插件
                    "replace_plugin_id": entry.replace_plugin_id,
                    "ref_count": stat["ref_count"],
                    "node_count": stat["node_count"],
                    "found_time": cls._format_time(entry.found_time),
                    "disable_reason": entry.disable_reason,
                    "updated_by": entry.updated_by,
                    "update_at": cls._format_time(entry.update_at),
                }
            )
        return result

    @staticmethod
    @catalog_cached(group=DIRECTORY_PATHS_CACHE, key_func=lambda space_id: str(space_id))
    def directory_paths(space_id):
        """目录 id -> 目录路径数组（最多两级，如 `["主机与作业", "作业执行"]`）。

        目录结构是低频变化的数据，这里走短时缓存，避免列表页每次都查整棵目录树。
        """
        directories = list(PluginDirectory.objects.filter(space_id=space_id).only("id", "parent_id", "name"))
        name_map = {directory.id: directory.name for directory in directories}
        paths = {}
        for directory in directories:
            if directory.parent_id and directory.parent_id in name_map:
                paths[directory.id] = [name_map[directory.parent_id], directory.name]
            else:
                paths[directory.id] = [directory.name]
        return paths

    @staticmethod
    def _format_time(dt):
        """
        时间统一格式化为本地时区的 ``YYYY-MM-DD HH:MM:SS`` 字符串。
        """
        if not dt:
            return ""
        if is_naive(dt):
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        return localtime(dt).strftime("%Y-%m-%d %H:%M:%S")

    # ------------------------------------------------------------------- 筛选 ----

    @classmethod
    def _directory_scope_ids(cls, space_id, directory_id):
        """具体目录 id -> [自身 id] + 其二级子目录 id 列表；传入二级目录则只返回自身。"""
        try:
            pk = int(directory_id)
        except (TypeError, ValueError):
            return None
        child_ids = list(PluginDirectory.objects.filter(space_id=space_id, parent_id=pk).values_list("id", flat=True))
        return [pk] + child_ids

    @classmethod
    def resolve_directory_scope(cls, space_id, directory_id):
        """预解析目录筛选要展开的目录范围，返回 {目录 id: [自身 id + 其二级子目录 id]}。

        虚拟节点（all / recommend / uncategorized）不需要查库，不在结果里。
        """
        values = directory_id if isinstance(directory_id, (list, tuple)) else [directory_id]
        scope = {}
        for value in values:
            value = str(value or "").strip()
            if not value or value in ("all", "recommend", "uncategorized"):
                continue
            scope_ids = cls._directory_scope_ids(space_id, value)
            if scope_ids:
                scope[value] = scope_ids
        return scope

    @classmethod
    def _apply_directory_filter(cls, queryset, space_id, directory_id, directory_scope=None):
        """目录筛选：支持多值（逗号分隔），多值之间是 OR。

        取值分两类，可混传：
        - 虚拟节点：all（不过滤）/ recommend（只推荐）/ uncategorized（未分类）
        - 具体目录 id：展开成「自身 + 其二级子目录」

        `directory_id` 传单个字符串时按单值处理，。取值非法（如传了非数字目录 id）时
        返回空结果——按前端传的来，查不到就是查不到。

        `directory_scope` 是预解析好的「目录 id -> 展开范围」映射，包括对应的子目录
        """
        values = directory_id if isinstance(directory_id, (list, tuple)) else [directory_id]
        values = [str(value).strip() for value in values if str(value or "").strip()]
        if not values or "all" in values:
            return queryset

        condition = Q()
        has_condition = False
        for value in values:
            if value == "recommend":
                condition |= Q(recommended=True)
                has_condition = True
            elif value == "uncategorized":
                condition |= Q(directory__isnull=True)
                has_condition = True
            else:
                if directory_scope is not None:
                    scope_ids = directory_scope.get(value)
                else:
                    scope_ids = cls._directory_scope_ids(space_id, value)
                if scope_ids:
                    condition |= Q(directory_id__in=scope_ids)
                    has_condition = True
        if not has_condition:
            # 所有取值都非法（比如传了非数字目录 id）
            return queryset.none()
        return queryset.filter(condition)

    @staticmethod
    def _display_source_key(entry):
        """对外的「来源」标识，口径见 `SourceGroupService.display_source_key`。"""
        return SourceGroupService.display_source_key(entry.plugin_type, entry.source_key)

    @staticmethod
    def _apply_keyword_filter(queryset, keyword):
        """按关键词过滤，
        """
        if not keyword:
            return queryset
        keywords = keyword if isinstance(keyword, (list, tuple)) else [keyword]
        condition = Q()
        for kw in keywords:
            if not kw:
                continue
            condition |= (
                Q(plugin_name__icontains=kw)
                | Q(plugin_desc__icontains=kw)
                | Q(updated_by__icontains=kw)
            )
        return queryset.filter(condition) if condition else queryset

    @classmethod
    def _apply_source_filter(cls, queryset, source_key):
        """按对外的「来源 id」筛选（与 `_display_source_key` 同一口径）。
        对外 id 是「来源匹配键」，而库里的 `source_key` 对 builtin / bk_plugin 恒为空串，
        所以要把 `builtin` / `bk_plugin` 翻译成「plugin_type 匹配 + source_key 为空」，
        其余（api 的具体来源）才按 `source_key` 精确匹配。
        """
        if not source_key:
            return queryset

        keys = list(source_key) if isinstance(source_key, (list, tuple)) else [source_key]
        type_keys = [key for key in keys if key in (PluginType.BUILTIN, PluginType.BK_PLUGIN)]
        exact_keys = [key for key in keys if key not in (PluginType.BUILTIN, PluginType.BK_PLUGIN)]

        condition = Q()
        if type_keys:
            condition |= Q(plugin_type__in=type_keys, source_key="")
        if exact_keys:
            condition |= Q(source_key__in=exact_keys)
        if not condition:
            return queryset
        return queryset.filter(condition)

    @classmethod
    def _base_queryset(
        cls,
        space_id,
        directory_id=None,
        status=None,
        plugin_type=None,
        source_key=None,
        recommended=None,
        directory_scope=None,
    ):
        queryset = SpacePluginCatalogEntry.objects.filter(space_id=space_id, is_deleted=False)
        queryset = cls._apply_directory_filter(queryset, space_id, directory_id, directory_scope=directory_scope)

        # status 由序列化器定死为 list：重复传参得到多值列表；不传（空列表）或传 all 表示全部
        status_list = list(status or [])
        if status_list and "all" not in status_list:
            queryset = queryset.filter(status__in=status_list)

        if plugin_type:
            queryset = queryset.filter(plugin_type__in=plugin_type)
        queryset = cls._apply_source_filter(queryset, source_key)
        # recommended 是独立维度：**只有显式传 true 才过滤**，
        # 不传 / 传 false 都表示不限——
        if recommended:
            queryset = queryset.filter(recommended=True)
        return queryset

    @classmethod
    def list_entries(
        cls,
        space_id,
        directory_id=None,
        status=None,
        plugin_type=None,
        source_key=None,
        recommended=None,
        keyword=None,
        ordering=None,
        page=1,
        page_size=None,
        directory_scope=None,
    ):
        queryset = cls._base_queryset(
            space_id,
            directory_id=directory_id,
            status=status,
            plugin_type=plugin_type,
            source_key=source_key,
            recommended=recommended,
            directory_scope=directory_scope,
        )
        queryset = cls._apply_keyword_filter(queryset, keyword)

        page = page if page and page > 0 else 1
        page_size = min(page_size, cls.MAX_PAGE_SIZE) if page_size else cls.DEFAULT_PAGE_SIZE
        start = (page - 1) * page_size

        reverse = ordering.startswith("-") if ordering else False
        # 默认排序 = 推荐置前（与序列化器的 default 保持一致）
        order_field = (ordering or "recommend").lstrip("-")

        if order_field in (DEFAULT_ORDERING_FIELD, "recommend"):
            # 默认排序（推荐置前）与更新时间排序都可以交给数据库排 → 分页下推，只取当页数据，
            # 避免把整个空间的插件全量拉出来再在内存里排序切片。
            total = queryset.count()
            page_rows = queryset.order_by(*cls._db_ordering(ordering))[start : start + page_size]
            # 引用数只需要当页条目的
            identities = {(row.plugin_type, row.source_key, row.plugin_code) for row in page_rows}
            serialized = cls.serialize_entries(space_id, list(page_rows), identities=identities)
            return {
                "count": total,
                "page": page,
                "page_size": page_size,
                "results": serialized,
            }

        # 拼音排序 / 引用数排序依赖全量数据，只能在内存里排（保持原有行为）
        serialized = cls.serialize_entries(space_id, list(queryset))
        if order_field == "plugin_name":
            # 中文按拼音排，不是 Unicode 码位序
            serialized.sort(key=lambda item: pinyin_sort_key(item["plugin_name"]), reverse=reverse)
        elif order_field == "ref_count":
            serialized.sort(key=lambda item: item["ref_count"], reverse=reverse)
        else:
            serialized.sort(key=lambda item: item[DEFAULT_ORDERING_FIELD], reverse=reverse)

        return {
            "count": len(serialized),
            "page": page,
            "page_size": page_size,
            "results": serialized[start : start + page_size],
        }

    @staticmethod
    def _db_ordering(ordering):
        """数据库排序表达式列表：排序字段 + id 兜底，保证同值时分页稳定。

        `recommend`（默认排序）是**组合排序**：推荐项整体在前，组内按最近更新时间倒序。
        只要插件被设为「空间推荐」，默认进列表页时它就排在最前面；
        """
        field = (ordering or "recommend").lstrip("-")
        prefix = "-" if (ordering or "recommend").startswith("-") else ""
        if field == "recommend":
            return ["-recommended", f"-{DEFAULT_ORDERING_FIELD}", "-id"]
        return [f"{prefix}{field}", f"{prefix}id"]

    @classmethod
    def get_status_counts(
        cls,
        space_id,
        directory_id=None,
        plugin_type=None,
        source_key=None,
        recommended=None,
        keyword=None,
        directory_scope=None,
    ):
        """
        除 status 外其余条件过滤后，按四态分别计数（pending_review / enable / disabled / expired）。

        额外返回两个聚合值：
        - `all`：四态求和
        - `not_enable`：`disabled + expired`，对应前端的「不启用」Tab
        """
        queryset = cls._base_queryset(
            space_id,
            directory_id=directory_id,
            plugin_type=plugin_type,
            source_key=source_key,
            recommended=recommended,
            directory_scope=directory_scope,
        )
        # 与 list_entries 用同一个关键词过滤器 → Tab 计数与列表结果口径一致
        queryset = cls._apply_keyword_filter(queryset, keyword)

        counts = {status: 0 for status, _ in PluginCatalogStatus.CHOICES}
        for row in queryset.values("status").annotate(total=Count("id")):
            counts[row["status"]] = row["total"]
        counts["all"] = sum(counts[status] for status, _ in PluginCatalogStatus.CHOICES)
        # 「不启用」聚合分组：对外是一个 Tab（已停用 + 已失效）
        counts["not_enable"] = sum(counts[status] for status in PluginCatalogStatus.NOT_ENABLE_GROUP)
        return counts

    @classmethod
    @catalog_cached(group=FILTER_OPTIONS_CACHE, key_func=_filter_options_key)
    def get_filter_options(
        cls,
        space_id,
        directory_id=None,
        status=None,
        plugin_type=None,
        source_key=None,
        recommended=None,
        keyword=None,
        directory_scope=None,
    ):
        """列表页列筛选项：在分页前从当前过滤结果中聚合可选值。

        每个字段计算选项时排除自身条件，避免选中某个值后其他候选值消失；
        `updated_by` 的候选项不受 keyword 影响，便于切换维护人。

        筛选项依赖当前过滤条件，缓存 key 带上全部条件；短 TTL 内重复筛选不再重算。
        """
        def build_queryset(skip=()):
            queryset = SpacePluginCatalogEntry.objects.filter(space_id=space_id, is_deleted=False)
            queryset = cls._apply_directory_filter(queryset, space_id, directory_id, directory_scope=directory_scope)

            status_list = list(status or [])
            if status_list and "all" not in status_list:
                queryset = queryset.filter(status__in=status_list)

            if "plugin_type" not in skip and plugin_type:
                queryset = queryset.filter(plugin_type__in=plugin_type)
            if "source_key" not in skip:
                queryset = cls._apply_source_filter(queryset, source_key)
            if "keyword" not in skip:
                queryset = cls._apply_keyword_filter(queryset, keyword)
            # recommended 是固定条件（不参与候选值互斥计算）；只有显式传 true 才过滤
            if recommended:
                queryset = queryset.filter(recommended=True)
            return queryset

        type_values = sorted(
            build_queryset(skip={"plugin_type"}).values_list("plugin_type", flat=True).distinct()
        )
        source_pairs = build_queryset(skip={"source_key"}).values_list("plugin_type", "source_key").distinct()
        source_values = sorted(
            {SourceGroupService.display_source_key(entry_type, key) for entry_type, key in source_pairs}
        )
        # 来源筛选项返回 {来源 id: 中文名} 字典，前端可直接拿到展示名，无需自己映射
        source_names = SourceGroupService.source_display_names(space_id)
        source_options = {key: source_names.get(key, key) for key in source_values}
        updated_by_values = sorted(
            build_queryset(skip={"keyword"})
            .exclude(updated_by__isnull=True)
            .exclude(updated_by="")
            .values_list("updated_by", flat=True)
            .distinct()
        )
        options = {
            "plugin_type": type_values,
            "source_key": source_options,
            "updated_by": updated_by_values,
        }
        return options

    @classmethod
    def get_summary(cls, space_id):
        """
        插件目录侧边栏汇总：目录树（每个节点带插件数量）+ 三个虚拟节点的计数。
        """
        tree = cls.get_directory_tree(space_id)

        strategy = AdmissionStrategyService.get_strategy(space_id) or {}

        return {
            "directory_tree": tree["tree"],
            # 虚拟节点计数：「全部插件」/「未分类插件」；「空间推荐」用 recommend_count
            "total_count": tree["total_count"],
            "uncategorized_count": tree["uncategorized_count"],
            "recommend_count": tree["recommend_count"],
            "recommend_max": MAX_RECOMMEND,
            "strategy_summary": {"mode": strategy.get("mode", "review")},
            "ready": PluginMigrationService.is_ready(space_id),
        }

    @classmethod
    def get_directory_tree(cls, space_id, status=None):
        """目录树 + 各目录插件数 + 三个虚拟节点计数。
        一级目录的 count = 自身 + 其二级子目录；二级目录 = 直接归属该目录的条目数。
        """
        base = SpacePluginCatalogEntry.objects.filter(space_id=space_id, is_deleted=False)
        if status:
            base = base.filter(status=status)

        directories = PluginDirectory.objects.filter(space_id=space_id).order_by("parent_id", "order", "id")
        nodes, top_level = {}, []
        for directory in directories:
            node = {"id": directory.id, "name": directory.name, "order": directory.order, "children": []}
            nodes[directory.id] = node
            if directory.parent_id is None:
                top_level.append(node)
        for directory in directories:
            if directory.parent_id is not None and directory.parent_id in nodes:
                nodes[directory.parent_id]["children"].append(nodes[directory.id])

        directory_counts = cls._get_directory_plugin_counts(space_id, status=status)
        for directory_id, node in nodes.items():
            node["count"] = directory_counts.get(directory_id, 0)

        return {
            "tree": top_level,
            "total_count": base.count(),
            "uncategorized_count": base.filter(directory__isnull=True).count(),
            "recommend_count": base.filter(recommended=True).count(),
        }

    @classmethod
    def _get_directory_plugin_counts(cls, space_id, status=None):
        """各目录的插件数量。

        二级目录 = 直接归属该目录的条目数；一级目录 = 自身 + 其二级子目录的条目数。
        `status` 给定时只统计该状态的条目（画布选择面板用 enable 口径）。
        """
        queryset = SpacePluginCatalogEntry.objects.filter(space_id=space_id, is_deleted=False)
        if status:
            queryset = queryset.filter(status=status)
        rows = queryset.exclude(directory__isnull=True).values("directory_id").annotate(total=Count("id"))
        counts = {row["directory_id"]: row["total"] for row in rows}

        # 目录最多两级：一级目录的 count 需叠加其二级子目录
        child_ids = {}
        for parent_id, child_id in PluginDirectory.objects.filter(space_id=space_id).values_list("parent_id", "id"):
            if parent_id is not None:
                child_ids.setdefault(parent_id, []).append(child_id)
        for parent_id, children in child_ids.items():
            counts[parent_id] = counts.get(parent_id, 0) + sum(counts.get(cid, 0) for cid in children)
        return counts


    # --------------------------------------------------------------- 基础工具 ----

    @staticmethod
    def _get_entry_or_404(space_id, entry_id, for_update=False):
        queryset = SpacePluginCatalogEntry.objects.filter(space_id=space_id, pk=entry_id)
        if for_update:
            queryset = queryset.select_for_update()
        entry = queryset.first()
        if entry is None:
            raise NotFoundError(f"插件记录 {entry_id} 不存在")
        return entry

    @staticmethod
    def _resolve_directory(space_id, directory_id):
        if directory_id in (None, "", "null", "uncategorized"):
            return None
        directory = PluginDirectory.objects.filter(space_id=space_id, pk=directory_id).first()
        if directory is None:
            raise ValidationError(f"目录 {directory_id} 不存在")
        return directory

    @staticmethod
    def _resolve_replace_plugin(space_id, entry_id, replace_plugin_id):
        """解析建议替换插件：必须是本空间内、可见、且不是自身的另一个插件。
        """
        replace_entry = SpacePluginCatalogEntry.objects.filter(
            space_id=space_id, pk=replace_plugin_id
        ).first()
        if replace_entry is None:
            raise ValidationError(f"建议替换插件 {replace_plugin_id} 不存在")
        if replace_entry.id == entry_id:
            raise ValidationError("建议替换插件不能是插件自身")
        if replace_entry.status != PluginCatalogStatus.ENABLE:
            # 用插件名称而不是 id，前端可直接展示给用户
            plugin_name = replace_entry.plugin_name
            raise ValidationError(f"建议替换插件「{plugin_name}」当前不是可用状态，不能作为替换建议")
        return replace_entry

    # ----------------------------------------------------------- 编辑单条(01) ----

    @classmethod
    def update_entry(
        cls,
        space_id,
        entry_id,
        directory_id=UNSET,
        recommended=UNSET,
        operator="admin",
        operate_source=CatalogChangeSource.WEB,
        request_id="",
    ):
        if directory_id is not UNSET:
            entry = cls._get_entry_or_404(space_id, entry_id)
            before_value = ChangeRecordService.entry_snapshot(entry)
            entry.directory = cls._resolve_directory(space_id, directory_id)
            entry.updated_by = operator
            entry.save(update_fields=["directory", "updated_by", "update_at"])
            ChangeRecordService.record_entry_change(
                space_id=space_id,
                entry=entry,
                before_value=before_value,
                operate_type=CatalogChangeType.UPDATE_ENTRY,
                operator=operator,
                method="plugins/update_plugin",
                operate_source=operate_source,
                request_id=request_id,
            )
        if recommended is not UNSET:
            cls.set_recommended(
                space_id,
                entry_id,
                recommended,
                operator,
                operate_source=operate_source,
                request_id=request_id,
            )
        return cls._get_entry_or_404(space_id, entry_id)

    # --------------------------------------------------------- 状态流转(01/02/03) ----

    @classmethod
    def transition_status(
        cls,
        space_id,
        entry_id,
        target_status,
        operator="admin",
        target_directory_id=UNSET,
        disable_reason="",
        replace_plugin_id=None,
        operate_source=CatalogChangeSource.WEB,
        request_id="",
        change_type=CatalogChangeType.TRANSITION_STATUS,
        method="plugins/status",
    ):
        with transaction.atomic():
            entry = cls._get_entry_or_404(space_id, entry_id, for_update=True)
            allowed = ALLOWED_TRANSITIONS.get(entry.status, set())
            if target_status not in allowed:
                raise ValidationError(f"插件当前状态「{entry.status}」不允许流转到「{target_status}」")

            before_value = ChangeRecordService.entry_snapshot(entry)
            now = timezone.now()
            update_fields = ["status", "updated_by", "update_at"]

            if target_status == PluginCatalogStatus.ENABLE:
                if target_directory_id is UNSET:
                    raise ValidationError("启用插件需要指定 target_directory_id（可为空表示未分类）")
                entry.directory = cls._resolve_directory(space_id, target_directory_id)
                entry.ever_enabled = True
                update_fields += ["directory", "ever_enabled"]
            elif target_status == PluginCatalogStatus.DISABLED:
                # 未启用原因是选填：
                #   - 管理员停用：用户填写的原因
                #   - 审核不通过：写固定文案「审核不通过」
                # 不填时前端统一显示「该插件已被空间管理停用」
                if entry.status == PluginCatalogStatus.PENDING_REVIEW:
                    entry.disable_reason = disable_reason or REJECTED_REASON
                else:
                    entry.disable_reason = disable_reason or ""
                update_fields.append("disable_reason")

                # 未启用插件不占用空间推荐名额；重新启用后如需推荐，由管理员再次设置。
                if entry.recommended:
                    entry.recommended = False
                    update_fields.append("recommended")

            # 建议替换插件在「未启用」场景可填
            if replace_plugin_id:
                entry.replace_plugin = cls._resolve_replace_plugin(space_id, entry.id, replace_plugin_id)
                update_fields.append("replace_plugin")

            entry.status = target_status
            entry.updated_by = operator
            entry.update_at = now
            entry.save(update_fields=update_fields)

            ChangeRecordService.record_entry_change(
                space_id=space_id,
                entry=entry,
                before_value=before_value,
                operate_type=change_type,
                operator=operator,
                method=method,
                reason=entry.disable_reason,
                operate_source=operate_source,
                request_id=request_id,
            )
        return entry

    @classmethod
    def update_reason(
        cls,
        space_id,
        entry_id,
        disable_reason="",
        replace_plugin_id=None,
        operator="admin",
        operate_source=CatalogChangeSource.WEB,
        request_id="",
    ):
        """
        编辑未启用配置（未启用原因 + 建议替换插件），仅「未启用」态下允许。
        """
        entry = cls._get_entry_or_404(space_id, entry_id)
        if entry.status != PluginCatalogStatus.DISABLED:
            raise ValidationError(f"当前状态「{entry.status}」不支持编辑未启用配置")

        disable_reason = disable_reason or ""
        if len(disable_reason) > 200:
            raise ValidationError("原因不能超过 200 字")

        before_value = ChangeRecordService.entry_snapshot(entry)
        entry.disable_reason = disable_reason
        update_fields = ["disable_reason"]
        if replace_plugin_id:
            entry.replace_plugin = cls._resolve_replace_plugin(space_id, entry.id, replace_plugin_id)
            update_fields.append("replace_plugin")
        entry.updated_by = operator
        entry.save(update_fields=update_fields + ["updated_by", "update_at"])
        ChangeRecordService.record_entry_change(
            space_id=space_id,
            entry=entry,
            before_value=before_value,
            operate_type=CatalogChangeType.UPDATE_REASON,
            operator=operator,
            method="plugins/reason",
            reason=disable_reason,
            operate_source=operate_source,
            request_id=request_id,
        )
        return entry

    @classmethod
    def batch_category(
        cls,
        space_id,
        ids,
        directory_id,
        operator="admin",
        operate_source=CatalogChangeSource.WEB,
        request_id="",
    ):
        directory = cls._resolve_directory(space_id, directory_id)
        entries = list(SpacePluginCatalogEntry.objects.filter(space_id=space_id, id__in=ids, is_deleted=False))
        before_map = {entry.id: ChangeRecordService.entry_snapshot(entry) for entry in entries}
        with transaction.atomic():
            updated = SpacePluginCatalogEntry.objects.filter(space_id=space_id, id__in=ids, is_deleted=False).update(
                directory=directory, updated_by=operator, update_at=timezone.now()
            )
            # 批量归类按条目逐条留痕：查单个插件的历史时才能查到这次批量操作
            for entry in entries:
                entry.directory = directory
                ChangeRecordService.record_entry_change(
                    space_id=space_id,
                    entry=entry,
                    before_value=before_map[entry.id],
                    operate_type=CatalogChangeType.UPDATE_ENTRY,   # 批量归类归入"编辑插件条目"
                    operator=operator,
                    method="plugins/batch_category",
                    operate_source=operate_source,
                    request_id=request_id,
                )
        return {"ids": ids, "updated": updated}

    @classmethod
    def batch_status(
        cls,
        space_id,
        ids,
        status,
        operator="admin",
        operate_source=CatalogChangeSource.WEB,
        request_id="",
    ):
        """
        批量启用/未启用复用同一个入口，只改状态、不改目录。

        启用时各条目沿用自身现有目录（保持原目录不变）；需要调整目录走批量归类入口。
        """
        entries = {
            entry.id: entry
            for entry in SpacePluginCatalogEntry.objects.filter(space_id=space_id, id__in=ids, is_deleted=False)
        }
        missing = set(ids) - set(entries.keys())
        if missing:
            raise ValidationError(f"插件记录 {sorted(missing)} 不存在")

        illegal = [eid for eid, entry in entries.items() if status not in ALLOWED_TRANSITIONS.get(entry.status, set())]
        if illegal:
            raise ValidationError(f"插件 {sorted(illegal)} 当前状态不允许流转到「{status}」，批量操作整体拒绝")

        with transaction.atomic():
            for eid, entry in entries.items():
                extra = {}
                if status == PluginCatalogStatus.ENABLE:
                    # 沿用条目当前 directory_id（各自保留原目录）
                    extra["target_directory_id"] = entry.directory_id
                cls.transition_status(
                    space_id=space_id,
                    entry_id=eid,
                    target_status=status,
                    operator=operator,
                    operate_source=operate_source,
                    request_id=request_id,
                    change_type=CatalogChangeType.TRANSITION_STATUS,   # 批量状态流转归入"插件状态流转"
                    method="plugins/batch_status",
                    **extra,
                )

        return {"ids": list(entries.keys())}

    @classmethod
    def set_recommended(
        cls,
        space_id,
        entry_id,
        recommended,
        operator="admin",
        operate_source=CatalogChangeSource.WEB,
        request_id="",
    ):
        """设置/取消空间推荐；状态未发生实际变化时不更新字段、不写变更记录。"""
        with transaction.atomic():
            entry = cls._get_entry_or_404(space_id, entry_id, for_update=True)
            if recommended == entry.recommended:
                return entry

            before_value = ChangeRecordService.entry_snapshot(entry)
            if recommended:
                current_count = (
                    SpacePluginCatalogEntry.objects.select_for_update()
                    .filter(space_id=space_id, recommended=True, is_deleted=False)
                    .count()
                )
                if current_count >= MAX_RECOMMEND:
                    raise ValidationError(f"空间推荐已达上限 {MAX_RECOMMEND}，请先移除不需要的推荐")
                entry.recommended = True
            else:
                entry.recommended = False
            entry.updated_by = operator
            entry.save(update_fields=["recommended", "updated_by", "update_at"])

            ChangeRecordService.record_entry_change(
                space_id=space_id,
                entry=entry,
                before_value=before_value,
                operate_type=(
                    CatalogChangeType.RECOMMEND if recommended else CatalogChangeType.CANCEL_RECOMMEND
                ),
                operator=operator,
                method="plugins/recommend" if recommended else "plugins/recommend_cancel",
                operate_source=operate_source,
                request_id=request_id,
            )
        return entry

    @classmethod
    def cancel_recommend(
        cls, space_id, entry_id, operator="admin", operate_source=CatalogChangeSource.WEB, request_id=""
    ):
        return cls.set_recommended(
            space_id,
            entry_id,
            recommended=False,
            operator=operator,
            operate_source=operate_source,
            request_id=request_id,
        )
