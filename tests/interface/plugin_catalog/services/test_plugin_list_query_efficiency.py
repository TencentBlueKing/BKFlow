"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import re
from unittest.mock import patch

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from bkflow.plugin_catalog.cache import DIRECTORY_PATHS_CACHE
from bkflow.plugin_catalog.models import (
    PluginCatalogStatus,
    PluginDirectory,
    PluginType,
    SpacePluginCatalogEntry,
)
from bkflow.plugin_catalog.services.plugin_service import PluginService

SPACE_ID = 1
ENTRY_TABLE = "plugin_catalog_spaceplugincatalogentry"
DIRECTORY_TABLE = "plugin_catalog_plugindirectory"


def make_directory(name, parent=None, order=1):
    return PluginDirectory.objects.create(space_id=SPACE_ID, parent=parent, name=name, order=order)


def make_entry(
    plugin_code,
    *,
    directory=None,
    status=PluginCatalogStatus.ENABLE,
    recommended=False,
    plugin_type=PluginType.BUILTIN,
    source_key="",
):
    return SpacePluginCatalogEntry.objects.create(
        space_id=SPACE_ID,
        plugin_type=plugin_type,
        source_key=source_key,
        plugin_code=plugin_code,
        plugin_name=plugin_code,
        plugin_desc="",
        directory=directory,
        recommended=recommended,
        status=status,
        ever_enabled=True,
        updated_by="tester",
    )


def scope_expansion_queries(ctx):
    """挑出「按 parent_id 查子目录」的查询。

    用正则认 `parent_id = ` 这个筛选条件，避免把目录树查询
    （SELECT 里带 parent_id 字段、ORDER BY parent_id）也算进来。
    """
    return [
        q
        for q in ctx.captured_queries
        if DIRECTORY_TABLE in q["sql"] and re.search(r"parent_id`?\s*=", q["sql"])
    ]


@pytest.mark.django_db
class TestListEntriesPagination:
    """默认排序字段可以把分页下推到数据库，避免全量拉取 + 全量序列化。"""

    def test_default_ordering_only_serializes_current_page(self):
        """默认排序时只处理当页数据，而不是把整个空间的插件都拉出来序列化。"""
        for index in range(30):
            make_entry(f"p_{index:02d}")

        with patch.object(PluginService, "serialize_entries", wraps=PluginService.serialize_entries) as spy:
            result = PluginService.list_entries(space_id=SPACE_ID, page=1, page_size=10)

        assert result["count"] == 30
        assert len(result["results"]) == 10
        # 只把当页的 10 条交给序列化（改造前是全部 30 条）
        assert len(spy.call_args[0][1]) == 10

    def test_default_ordering_query_has_limit(self):
        """默认排序时数据库查询带 LIMIT，而不是把整表读出来。"""
        for index in range(30):
            make_entry(f"p_{index:02d}")

        with CaptureQueriesContext(connection) as ctx:
            PluginService.list_entries(space_id=SPACE_ID, page=1, page_size=10)

        entry_queries = [q["sql"] for q in ctx.captured_queries if ENTRY_TABLE in q["sql"]]
        assert any("LIMIT" in sql for sql in entry_queries)

    def test_second_page_returns_different_entries(self):
        """分页下推后，翻页结果不能重复。"""
        for index in range(30):
            make_entry(f"p_{index:02d}")

        first = PluginService.list_entries(space_id=SPACE_ID, page=1, page_size=10)
        second = PluginService.list_entries(space_id=SPACE_ID, page=2, page_size=10)

        first_codes = {item["plugin_code"] for item in first["results"]}
        second_codes = {item["plugin_code"] for item in second["results"]}
        assert first["count"] == second["count"] == 30
        assert len(first_codes) == len(second_codes) == 10
        assert not (first_codes & second_codes)

    def test_count_respects_status_filter(self):
        """count 仍是「带 status 过滤」的总数，与改造前口径一致。"""
        make_entry("p_enabled")
        make_entry("p_disabled", status=PluginCatalogStatus.DISABLED)

        result = PluginService.list_entries(space_id=SPACE_ID, status=["enable"])

        assert result["count"] == 1
        assert [item["plugin_code"] for item in result["results"]] == ["p_enabled"]

    def test_memory_ordering_keeps_full_result(self):
        """拼音排序等依赖全量数据的排序方式仍返回完整数据（内存分页）。"""
        for index in range(30):
            make_entry(f"p_{index:02d}")

        result = PluginService.list_entries(space_id=SPACE_ID, ordering="plugin_name", page=1, page_size=10)

        assert result["count"] == 30
        assert len(result["results"]) == 10


@pytest.mark.django_db
class TestDirectoryScopeReuse:
    """目录 -> 子目录的展开在一次请求内只查一次，三个查询共用同一份结果。"""

    def test_resolved_scope_matches_non_precomputed(self):
        """预解析目录范围与每次现查的结果必须一致。"""
        top = make_directory("top")
        child = make_directory("child", parent=top)
        make_entry("p_in_child", directory=child)
        make_entry("p_other")

        scope = PluginService.resolve_directory_scope(SPACE_ID, [str(top.id)])
        with_scope = PluginService.list_entries(
            space_id=SPACE_ID, directory_id=[str(top.id)], directory_scope=scope
        )
        without_scope = PluginService.list_entries(space_id=SPACE_ID, directory_id=[str(top.id)])

        assert [item["plugin_code"] for item in with_scope["results"]] == ["p_in_child"]
        assert [item["plugin_code"] for item in without_scope["results"]] == ["p_in_child"]

    def test_directory_table_is_queried_once_for_all_three_queries(self):
        """列表 + 状态计数 + 筛选项三个查询共用一次目录范围解析。"""
        top = make_directory("top")
        make_directory("child", parent=top)
        make_entry("p_in_child", directory=top)

        directory_id = [str(top.id)]

        # 不预解析：三个查询各自去查一次「目录 -> 子目录」（列表 1 次 + 计数 1 次 + 筛选项 3 次）
        with CaptureQueriesContext(connection) as ctx:
            PluginService.list_entries(space_id=SPACE_ID, directory_id=directory_id)
            PluginService.get_status_counts(space_id=SPACE_ID, directory_id=directory_id)
            PluginService.get_filter_options(space_id=SPACE_ID, directory_id=directory_id)
        assert len(scope_expansion_queries(ctx)) == 5

        # 预解析后共用：整条链路只查一次
        with CaptureQueriesContext(connection) as ctx:
            scope = PluginService.resolve_directory_scope(SPACE_ID, directory_id)
            PluginService.list_entries(space_id=SPACE_ID, directory_id=directory_id, directory_scope=scope)
            PluginService.get_status_counts(
                space_id=SPACE_ID, directory_id=directory_id, directory_scope=scope
            )
            PluginService.get_filter_options(
                space_id=SPACE_ID, directory_id=directory_id, directory_scope=scope
            )
        assert len(scope_expansion_queries(ctx)) == 1


@pytest.mark.django_db
class TestCatalogCache:
    """目录路径、来源名、筛选项都是低频变化的数据，走短时缓存。"""

    def test_directory_paths_is_cached(self):
        """目录路径第二次取不再查目录表。"""
        make_directory("top")

        with CaptureQueriesContext(connection) as ctx:
            PluginService.directory_paths(SPACE_ID)
        first_queries = len([q for q in ctx.captured_queries if DIRECTORY_TABLE in q["sql"]])

        with CaptureQueriesContext(connection) as ctx:
            PluginService.directory_paths(SPACE_ID)
        second_queries = len([q for q in ctx.captured_queries if DIRECTORY_TABLE in q["sql"]])

        assert first_queries >= 1
        assert second_queries == 0

    def test_filter_options_is_cached(self):
        """筛选项第二次取不再查库。"""
        make_entry("p_plain")

        with CaptureQueriesContext(connection) as ctx:
            PluginService.get_filter_options(space_id=SPACE_ID)
        first_queries = len(ctx.captured_queries)

        with CaptureQueriesContext(connection) as ctx:
            PluginService.get_filter_options(space_id=SPACE_ID)
        second_queries = len(ctx.captured_queries)

        assert first_queries > 0
        assert second_queries == 0

    def test_filter_options_cache_is_keyed_by_filters(self):
        """不同过滤条件不能共用同一份筛选项。"""
        make_entry("p_builtin")
        make_entry("p_api", plugin_type=PluginType.API, source_key="s1")

        builtin_options = PluginService.get_filter_options(space_id=SPACE_ID, plugin_type=[PluginType.BUILTIN])
        api_options = PluginService.get_filter_options(space_id=SPACE_ID, plugin_type=[PluginType.API])

        # source_key 筛选项返回 {来源 id: 中文名} 字典
        assert builtin_options["source_key"] == {PluginType.BUILTIN: "BKFlow"}
        assert api_options["source_key"] == {"s1": "s1"}

    def test_directory_cache_is_cleared_after_directory_change(self):
        """目录结构变更后清缓存，列表页不会继续显示旧路径。"""
        top = make_directory("top")
        PluginService.directory_paths(SPACE_ID)

        top.name = "renamed"
        top.save(update_fields=["name"])
        DIRECTORY_PATHS_CACHE.invalidate()

        paths = PluginService.directory_paths(SPACE_ID)
        assert paths[top.id] == ["renamed"]
