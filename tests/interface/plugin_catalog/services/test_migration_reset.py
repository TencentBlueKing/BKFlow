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
    CatalogChangeSource,
    CatalogChangeType,
    PluginChangeRecord,
    PluginDirectory,
    PluginType,
    SourceSyncState,
    SpacePluginCatalogEntry,
    TemplatePluginReference,
    TemplatePluginReferenceRole,
)
from bkflow.plugin_catalog.services.migration_service import PluginMigrationService
from bkflow.space.configs import (
    PluginAdmissionStrategyConfig,
    PluginCatalogMigrationConfig,
    PluginCatalogRevisionConfig,
)
from bkflow.space.models import SpaceConfig

SPACE_ID = 205
OTHER_SPACE_ID = 206


def seed_space_data(space_id):
    """给指定空间写入 5 张插件管理表 + 3 个配置项各一条数据。"""
    entry = SpacePluginCatalogEntry.objects.create(
        space_id=space_id,
        plugin_type=PluginType.BUILTIN,
        source_key="",
        plugin_code="p1",
        plugin_name="插件1",
    )
    PluginDirectory.objects.create(space_id=space_id, name="目录1")
    SourceSyncState.objects.create(space_id=space_id, source_key="sops")
    TemplatePluginReference.objects.create(
        space_id=space_id,
        template_id=100,
        role=TemplatePluginReferenceRole.PUBLISHED,
        plugin_type=PluginType.BUILTIN,
        plugin_code="p1",
        node_id="n1",
    )
    PluginChangeRecord.objects.create(
        space_id=space_id,
        operator="admin",
        instance_id=entry.id,
        operate_type=CatalogChangeType.INITIALIZE,
        operate_source=CatalogChangeSource.COMMAND,
    )
    for config in (
        PluginCatalogMigrationConfig,
        PluginCatalogRevisionConfig,
        PluginAdmissionStrategyConfig,
    ):
        SpaceConfig.objects.create(
            space_id=space_id, name=config.name, value_type="JSON", json_value={"ready": True}
        )


def assert_space_data_count(space_id, expected):
    models = (
        SpacePluginCatalogEntry,
        PluginDirectory,
        SourceSyncState,
        TemplatePluginReference,
        PluginChangeRecord,
    )
    assert [model.objects.filter(space_id=space_id).count() for model in models] == [expected] * len(models)
    assert (
        SpaceConfig.objects.filter(space_id=space_id, name__in=PluginMigrationService.RESET_CONFIG_NAMES).count()
        == expected * len(PluginMigrationService.RESET_CONFIG_NAMES)
    )


@pytest.mark.django_db
class TestResetSpace:
    """`--reset` 清空单空间插件管理数据，复原到未做过插件管理的初始状态。"""

    def test_reset_dry_run_does_not_delete(self):
        seed_space_data(SPACE_ID)

        result = PluginMigrationService.reset_space(SPACE_ID, dry_run=True)

        assert result["dry_run"] is True
        assert result["space_configs"] == 3
        assert set(result["tables"].values()) == {1}
        assert_space_data_count(SPACE_ID, 1)

    def test_reset_deletes_all_five_tables_and_three_configs(self):
        seed_space_data(SPACE_ID)
        seed_space_data(OTHER_SPACE_ID)

        result = PluginMigrationService.reset_space(SPACE_ID)

        assert result["dry_run"] is False
        assert set(result["deleted"].values()) == {1}
        assert result["deleted_space_configs"] == 3
        assert_space_data_count(SPACE_ID, 0)
        # 其它空间不受影响
        assert_space_data_count(OTHER_SPACE_ID, 1)

    def test_reset_is_idempotent(self):
        seed_space_data(SPACE_ID)

        PluginMigrationService.reset_space(SPACE_ID)
        result = PluginMigrationService.reset_space(SPACE_ID)

        assert all(count == 0 for count in result["deleted"].values())
        assert result["deleted_space_configs"] == 0
        assert_space_data_count(SPACE_ID, 0)
