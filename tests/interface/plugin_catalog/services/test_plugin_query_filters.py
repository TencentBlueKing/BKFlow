"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import pytest

from bkflow.plugin_catalog.models import (
    PluginCatalogStatus,
    PluginDirectory,
    PluginType,
    SpacePluginCatalogEntry,
)
from bkflow.plugin_catalog.services.plugin_service import PluginService

SPACE_ID = 1


def make_directory(name, parent=None, order=1):
    return PluginDirectory.objects.create(space_id=SPACE_ID, parent=parent, name=name, order=order)


def make_entry(
    plugin_code,
    *,
    directory=None,
    recommended=False,
    status=PluginCatalogStatus.ENABLE,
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


def plugin_codes(result):
    return sorted(item["plugin_code"] for item in result["results"])


@pytest.mark.django_db
class TestRecommendedFilter:
    """recommended 语义：只有显式传 true 才过滤。

    「推荐」是加分标记而不是排他状态，所以不传 / 传 false 都必须返回全部，
    否则普通列表与各目录列表会把已推荐的插件整体藏掉。
    """

    def test_not_pass_recommended_returns_all(self):
        make_entry("p_plain")
        make_entry("p_recommended", recommended=True)

        result = PluginService.list_entries(space_id=SPACE_ID)

        assert plugin_codes(result) == ["p_plain", "p_recommended"]

    def test_recommended_false_returns_all(self):
        """前端表单可能带上 recommended=false，不能按「只看不推荐」过滤。"""
        make_entry("p_plain")
        make_entry("p_recommended", recommended=True)

        result = PluginService.list_entries(space_id=SPACE_ID, recommended=False)

        assert plugin_codes(result) == ["p_plain", "p_recommended"]

    def test_recommended_true_returns_only_recommended(self):
        make_entry("p_plain")
        make_entry("p_recommended", recommended=True)

        result = PluginService.list_entries(space_id=SPACE_ID, recommended=True)

        assert plugin_codes(result) == ["p_recommended"]

    def test_recommended_true_can_stack_with_directory(self):
        """recommended 与 directory_id 是两个独立维度，可以叠加。"""
        directory = make_directory("通用能力")
        make_entry("p_other")
        make_entry("p_in_dir_recommended", directory=directory, recommended=True)
        make_entry("p_in_dir_plain", directory=directory)

        result = PluginService.list_entries(
            space_id=SPACE_ID, recommended=True, directory_id=[str(directory.id)]
        )

        assert plugin_codes(result) == ["p_in_dir_recommended"]

    def test_status_counts_follow_recommended_filter(self):
        """Tab 计数与列表结果必须是同一口径。"""
        make_entry("p_plain")
        make_entry("p_recommended", recommended=True)
        make_entry("p_recommended_disabled", recommended=True, status=PluginCatalogStatus.DISABLED)

        counts = PluginService.get_status_counts(space_id=SPACE_ID, recommended=True)

        assert counts["enable"] == 1
        assert counts["disabled"] == 1
        assert counts["all"] == 2
        assert counts["not_enable"] == 1

    def test_status_counts_include_recommended_when_not_filtered(self):
        """不传 recommended 时，计数也要把已推荐的插件算进去。"""
        make_entry("p_plain")
        make_entry("p_recommended", recommended=True)

        counts = PluginService.get_status_counts(space_id=SPACE_ID)

        assert counts["enable"] == 2


@pytest.mark.django_db
class TestDirectoryFilter:
    """directory_id 支持多值（逗号分隔），多值之间是 OR。"""

    def test_multi_directory_ids_are_or(self):
        dir_a = make_directory("A")
        dir_b = make_directory("B")
        make_entry("p_in_a", directory=dir_a)
        make_entry("p_in_b", directory=dir_b)
        make_entry("p_in_c", directory=make_directory("C"))

        result = PluginService.list_entries(
            space_id=SPACE_ID, directory_id=[str(dir_a.id), str(dir_b.id)]
        )

        assert plugin_codes(result) == ["p_in_a", "p_in_b"]

    def test_single_directory_id_still_works(self):
        dir_a = make_directory("A")
        make_entry("p_in_a", directory=dir_a)
        make_entry("p_in_b", directory=make_directory("B"))

        result = PluginService.list_entries(space_id=SPACE_ID, directory_id=[str(dir_a.id)])

        assert plugin_codes(result) == ["p_in_a"]

    def test_directory_includes_second_level_children(self):
        """选一级目录时，其二级子目录里的插件也要算进来。"""
        top = make_directory("通用能力")
        child = make_directory("作业执行", parent=top)
        make_entry("p_in_top", directory=top)
        make_entry("p_in_child", directory=child)
        make_entry("p_uncategorized")

        result = PluginService.list_entries(space_id=SPACE_ID, directory_id=[str(top.id)])

        assert plugin_codes(result) == ["p_in_child", "p_in_top"]

    def test_all_directory_returns_all(self):
        make_entry("p_1", directory=make_directory("A"))
        make_entry("p_2")

        result = PluginService.list_entries(space_id=SPACE_ID, directory_id=["all"])

        assert plugin_codes(result) == ["p_1", "p_2"]

    def test_empty_directory_returns_all(self):
        """不传目录筛选 = 不过滤。"""
        make_entry("p_1", directory=make_directory("A"))
        make_entry("p_2")

        result = PluginService.list_entries(space_id=SPACE_ID, directory_id=[])

        assert plugin_codes(result) == ["p_1", "p_2"]

    def test_uncategorized_directory(self):
        make_entry("p_categorized", directory=make_directory("A"))
        make_entry("p_uncategorized")

        result = PluginService.list_entries(space_id=SPACE_ID, directory_id=["uncategorized"])

        assert plugin_codes(result) == ["p_uncategorized"]

    def test_recommend_virtual_directory(self):
        make_entry("p_recommended", recommended=True)
        make_entry("p_plain")

        result = PluginService.list_entries(space_id=SPACE_ID, directory_id=["recommend"])

        assert plugin_codes(result) == ["p_recommended"]

    def test_invalid_directory_id_returns_empty(self):
        """所有取值都非法时返回空结果（与旧行为一致），不能抛异常。"""
        make_entry("p_1")

        result = PluginService.list_entries(space_id=SPACE_ID, directory_id=["not-a-number"])

        assert plugin_codes(result) == []
        assert result["count"] == 0

    def test_mixed_valid_and_invalid_directory_ids(self):
        """部分非法时按合法的过滤，不整体丢弃。"""
        dir_a = make_directory("A")
        make_entry("p_in_a", directory=dir_a)

        result = PluginService.list_entries(
            space_id=SPACE_ID, directory_id=[str(dir_a.id), "not-a-number"]
        )

        assert plugin_codes(result) == ["p_in_a"]
