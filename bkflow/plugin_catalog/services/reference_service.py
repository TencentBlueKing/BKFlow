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

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from bkflow.plugin_catalog.constants import UNRESOLVED_API_PLUGIN_REASON
from bkflow.plugin_catalog.models import TemplatePluginReference, TemplatePluginReferenceRole
from bkflow.plugin_catalog.services.plugin_guard_service import PluginGuardService
from bkflow.plugin_catalog.services.plugin_service import PluginService
from bkflow.utils.strings import pinyin_sort_key
from bkflow.template.models import Template, TemplateSnapshot

logger = logging.getLogger(__name__)


class PluginReferenceService:
    """
    插件详情（基本信息 + 当前引用）：聚合某插件被哪些流程引用、引用了多少节点。
    """

    DEFAULT_PAGE_SIZE = 10
    MAX_PAGE_SIZE = 200

    ORDERING_FIELDS = {
        "maintainer": lambda item: item["maintainer"] or "",
        "flow_name": lambda item: pinyin_sort_key(item["flow_name"]),
    }

    @classmethod
    def rebuild_template_references(cls, space_id, template_id, role, pipeline_tree):
        """
        全量重算某个流程某个版本角色（published/draft）下的插件引用记录（先删后插）。
        :param space_id: 空间 ID
        :param template_id: 流程模板 ID
        :param role: TemplatePluginReferenceRole.PUBLISHED / DRAFT
        :param pipeline_tree: 该角色对应的流程树
        :return: 本次写入的引用记录条数
        """
        identities = PluginGuardService.extract_node_plugin_identities(pipeline_tree)
        rows = []
        for node_id, identity in identities.items():
            resolved = identity.get("resolved", True)
            rows.append(
                TemplatePluginReference(
                    space_id=space_id,
                    template_id=template_id,
                    role=role,
                    plugin_type=identity["plugin_type"],
                    source_key=identity["source_key"],
                    plugin_code=identity["plugin_code"],
                    plugin_version=identity.get("plugin_version", ""),
                    node_id=node_id,
                    node_name=identity["node_name"],
                    resolved=resolved,
                    unresolved_reason="" if resolved else UNRESOLVED_API_PLUGIN_REASON,
                )
            )

        with transaction.atomic():
            TemplatePluginReference.objects.filter(
                space_id=space_id, template_id=template_id, role=role
            ).delete()
            if rows:
                TemplatePluginReference.objects.bulk_create(rows)
        return len(rows)

    @classmethod
    def clear_template_references(cls, space_id, template_ids):
        """流程被删除时清理其全部（published/draft）引用记录。"""
        template_ids = list(template_ids or [])
        if not template_ids:
            return 0
        deleted, _ = TemplatePluginReference.objects.filter(
            space_id=space_id, template_id__in=template_ids
        ).delete()
        return deleted

    @classmethod
    def get_plugin_detail(cls, space_id, entry_id):
        entry = PluginService._get_entry_or_404(space_id, entry_id)
        refs, items = cls._build_reference_items(space_id, entry)
        plugin = PluginService.serialize_entries(space_id, [entry])[0]
        for item in items:
            item.pop("_draft_only", None)
        return {
            "plugin": plugin,
            "refs": refs,
            "references": items[: cls.DEFAULT_PAGE_SIZE],
        }

    @classmethod
    def list_references(cls, space_id, entry_id, scope="all", keyword=None, ordering="", page=1, page_size=None):
        entry = PluginService._get_entry_or_404(space_id, entry_id)
        _, items = cls._build_reference_items(space_id, entry)

        if scope == "published":
            items = [item for item in items if item["published_node_count"]]
        elif scope == "draft":
            # 「仅草稿」= 只在草稿里引用（线上版没有引用该插件）的流程，
            items = [item for item in items if item["_draft_only"]]

        for item in items:
            item.pop("_draft_only", None)

        if keyword:
            kw = keyword.lower()
            items = [
                item
                for item in items
                if kw in (item["flow_name"] or "").lower() or kw in (item["maintainer"] or "").lower()
            ]

        # 排序：`-` 前缀表示降序。放在筛选之后、分页之前——
        # 分页前排才保证「第 2 页」也是排好序的第 2 页。
        # 不支持的字段静默回落到默认顺序。
        if ordering:
            order_field = ordering.lstrip("-")
            if order_field in cls.ORDERING_FIELDS:
                key_func = cls.ORDERING_FIELDS[order_field]
                items.sort(key=key_func, reverse=ordering.startswith("-"))
                # 空维护人（流程已删除）统一排到末尾，不随升降序翻转。
                # 第二次 sort 是稳定排序，不影响第一次排好的非空项相对顺序。
                items.sort(key=lambda item: key_func(item) == "")

        total = len(items)
        page = page if page and page > 0 else 1
        page_size = min(page_size, cls.MAX_PAGE_SIZE) if page_size else cls.DEFAULT_PAGE_SIZE
        start = (page - 1) * page_size
        return {
            "count": total,
            "page": page,
            "page_size": page_size,
            "results": items[start : start + page_size],
        }

    @classmethod
    def _build_reference_items(cls, space_id, entry):
        base_qs = TemplatePluginReference.objects.filter(
            space_id=space_id,
            plugin_type=entry.plugin_type,
            source_key=entry.source_key,
            plugin_code=entry.plugin_code,
            resolved=True,
        )

        counts_by_template = {}
        for row in base_qs.values("template_id", "role").annotate(cnt=Count("id")):
            counts_by_template.setdefault(row["template_id"], {})[row["role"]] = row["cnt"]

        draft_names_by_template = {}
        for template_id, node_name in base_qs.filter(role=TemplatePluginReferenceRole.DRAFT).values_list(
            "template_id", "node_name"
        ):
            draft_names_by_template.setdefault(template_id, []).append(node_name)

        published_names_by_template = {}
        for template_id, node_name in base_qs.filter(role=TemplatePluginReferenceRole.PUBLISHED).values_list(
            "template_id", "node_name"
        ):
            published_names_by_template.setdefault(template_id, []).append(node_name)

        template_ids = list(counts_by_template.keys())
        draft_snapshot_ids = set(
            TemplateSnapshot.objects.filter(template_id__in=template_ids, draft=True).values_list(
                "template_id", flat=True
            )
        )
        templates = {
            t.id: t
            for t in Template.objects.filter(id__in=template_ids, space_id=space_id, is_deleted=False)
        }

        items = []
        published_flow_count = 0
        draft_only_flow_count = 0
        for template_id, counts in counts_by_template.items():
            template = templates.get(template_id)
            has_published = TemplatePluginReferenceRole.PUBLISHED in counts
            has_draft = TemplatePluginReferenceRole.DRAFT in counts
            if has_published:
                published_flow_count += 1
            if has_draft and not has_published:
                draft_only_flow_count += 1

            published_node_count = counts.get(TemplatePluginReferenceRole.PUBLISHED, 0)
            published_node_names = published_names_by_template.get(template_id, [])
            if template_id in draft_snapshot_ids:
                draft_node_count = counts.get(TemplatePluginReferenceRole.DRAFT, 0)
                draft_node_names = draft_names_by_template.get(template_id, [])
            else:
                draft_node_count = None
                draft_node_names = None

            published_version = None
            if template is not None and published_node_count:
                try:
                    published_version = template.version
                except Exception:
                    logger.exception("查询流程发布版本号失败: template_id=%s", template_id)

            items.append(
                {
                    "template_id": template_id,
                    "flow_name": template.name if template else f"#{template_id}",
                    "maintainer": (template.updated_by or template.creator) if template else "",
                    "published_node_count": published_node_count,
                    "published_node_names": published_node_names,
                    "published_version": published_version,
                    "draft_node_count": draft_node_count,
                    "draft_node_names": draft_node_names,
                    "_draft_only": has_draft and not has_published,
                    "_sort_key": template.update_at if template else timezone.now(),
                }
            )

        items.sort(key=lambda item: item["_sort_key"], reverse=True)
        for item in items:
            item.pop("_sort_key", None)

        refs = {
            "flow_count": len(counts_by_template),
            "published_flow_count": published_flow_count,
            "draft_only_flow_count": draft_only_flow_count,
        }
        return refs, items
