"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import pytest

from bkflow.plugin.models import OpenPluginCatalogIndex
from bkflow.plugin_catalog.constants import EXPIRED_REASON
from bkflow.plugin_catalog.models import PluginCatalogStatus, PluginType, SpacePluginCatalogEntry
from bkflow.plugin_catalog.services.canvas_service import PluginCanvasService

SPACE_ID = 1


def make_entry(
    plugin_code,
    *,
    plugin_type=PluginType.BUILTIN,
    source_key="",
    status=PluginCatalogStatus.ENABLE,
    versions=None,
    disable_reason="",
):
    return SpacePluginCatalogEntry.objects.create(
        space_id=SPACE_ID,
        plugin_type=plugin_type,
        source_key=source_key,
        plugin_code=plugin_code,
        plugin_name=plugin_code,
        plugin_desc="",
        status=status,
        versions=versions if versions is not None else [],
        default_version=(versions or [""])[0],
        latest_version=(versions or [""])[-1],
        disable_reason=disable_reason,
        ever_enabled=True,
        updated_by="tester",
    )


def make_open_index(plugin_code, source_key, *, versions=None, status=OpenPluginCatalogIndex.Status.AVAILABLE):
    return OpenPluginCatalogIndex.objects.create(
        space_id=SPACE_ID,
        source_key=source_key,
        plugin_id=plugin_code,
        plugin_code=plugin_code,
        plugin_name=plugin_code,
        plugin_source="api_job",
        versions=versions if versions is not None else [],
        default_version=(versions or [""])[0],
        latest_version=(versions or [""])[-1],
        status=status,
    )


@pytest.mark.django_db
class TestListVersions:
    """版本列表接口：目录里已启用才给版本，不可用时把状态与原因透出去。"""

    def test_enabled_entry_returns_versions(self):
        """回归：目录条目存在时必须能正常返回（历史上排序字段用错会直接报错）。"""
        make_entry("p_builtin", versions=["1.0", "1.1"])

        result = PluginCanvasService.list_versions(
            space_id=SPACE_ID, plugin_type=PluginType.BUILTIN, source_key="", plugin_code="p_builtin"
        )

        assert result["versions"] == ["1.0", "1.1"]
        assert result["default_version"] == "1.0"
        assert result["latest_version"] == "1.1"
        assert result["status"] == PluginCatalogStatus.ENABLE
        assert result["disable_reason"] == ""

    def test_api_entry_returns_versions(self):
        make_entry(
            "p_api",
            plugin_type=PluginType.API,
            source_key="api_job",
            versions=["v1.0.0", "v1.1.0"],
        )

        result = PluginCanvasService.list_versions(
            space_id=SPACE_ID, plugin_type=PluginType.API, source_key="api_job", plugin_code="p_api"
        )

        assert result["versions"] == ["v1.0.0", "v1.1.0"]
        assert result["status"] == PluginCatalogStatus.ENABLE

    def test_disabled_entry_returns_empty_versions_with_reason(self):
        make_entry(
            "p_disabled",
            status=PluginCatalogStatus.DISABLED,
            versions=["1.0"],
            disable_reason="已统一迁移到新插件",
        )

        result = PluginCanvasService.list_versions(
            space_id=SPACE_ID, plugin_type=PluginType.BUILTIN, source_key="", plugin_code="p_disabled"
        )

        assert result["versions"] == []
        assert result["status"] == PluginCatalogStatus.DISABLED
        assert result["disable_reason"] == "已统一迁移到新插件"

    def test_expired_entry_returns_empty_versions_with_fixed_reason(self):
        """失效是来源事实，原因文案固定，且不占用人工填写的停用原因。"""
        make_entry("p_expired", status=PluginCatalogStatus.EXPIRED, versions=["1.0"])

        result = PluginCanvasService.list_versions(
            space_id=SPACE_ID, plugin_type=PluginType.BUILTIN, source_key="", plugin_code="p_expired"
        )

        assert result["versions"] == []
        assert result["status"] == PluginCatalogStatus.EXPIRED
        assert result["disable_reason"] == EXPIRED_REASON

    def test_pending_review_entry_returns_empty_versions(self):
        make_entry("p_pending", status=PluginCatalogStatus.PENDING_REVIEW, versions=["1.0"])

        result = PluginCanvasService.list_versions(
            space_id=SPACE_ID, plugin_type=PluginType.BUILTIN, source_key="", plugin_code="p_pending"
        )

        assert result["versions"] == []
        assert result["status"] == PluginCatalogStatus.PENDING_REVIEW

    def test_not_in_catalog_returns_empty_status(self):
        """不在插件目录里（老空间未迁移）：状态为空串，不代表不可用。"""
        result = PluginCanvasService.list_versions(
            space_id=SPACE_ID, plugin_type=PluginType.BUILTIN, source_key="", plugin_code="p_missing"
        )

        assert result["versions"] == []
        assert result["status"] == ""
        assert result["disable_reason"] == ""

    def test_api_falls_back_to_open_plugin_index(self):
        """目录条目还没同步出版本时，回落到来源侧缓存（只收 V4）。"""
        make_entry("p_api", plugin_type=PluginType.API, source_key="api_job")
        make_open_index("p_api", "api_job", versions=["v2.0.0"])

        result = PluginCanvasService.list_versions(
            space_id=SPACE_ID, plugin_type=PluginType.API, source_key="api_job", plugin_code="p_api"
        )

        assert result["versions"] == ["v2.0.0"]

    def test_api_fallback_skips_unavailable_index(self):
        """来源侧已失效的插件不能从兜底分支漏出版本。"""
        make_entry("p_api", plugin_type=PluginType.API, source_key="api_job")
        make_open_index(
            "p_api",
            "api_job",
            versions=["v2.0.0"],
            status=OpenPluginCatalogIndex.Status.UNAVAILABLE,
        )

        result = PluginCanvasService.list_versions(
            space_id=SPACE_ID, plugin_type=PluginType.API, source_key="api_job", plugin_code="p_api"
        )

        assert result["versions"] == []
