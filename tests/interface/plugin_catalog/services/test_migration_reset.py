"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from unittest.mock import patch

import pytest
from django.test import override_settings

from bkflow.bk_plugin.models import BKPlugin, BKPluginAuthorization
from bkflow.plugin.services.plugin_schema_service import PluginSchemaService
from bkflow.plugin_catalog.models import (
    CatalogChangeSource,
    CatalogChangeType,
    PluginCatalogStatus,
    PluginChangeRecord,
    PluginDirectory,
    PluginType,
    SourceSyncState,
    SpacePluginCatalogEntry,
    TemplatePluginReference,
    TemplatePluginReferenceRole,
)
from bkflow.plugin.models import OpenPluginCatalogIndex, SpaceOpenPluginAvailability
from bkflow.plugin_catalog.services.migration_service import PluginMigrationService
from bkflow.space.configs import (
    PluginAdmissionStrategyConfig,
    PluginCatalogMigrationConfig,
    PluginCatalogRevisionConfig,
    SpacePluginConfig,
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


@pytest.mark.django_db
class TestBulkCreateEntriesFixesResidual:
    """初始化遇到同步任务提前写入的残留条目时，按 seed 修正状态而非跳过。"""

    def test_residual_pending_review_entry_is_corrected(self):
        # 未迁移空间被同步提前写入的待审核残留条目
        residual = SpacePluginCatalogEntry.objects.create(
            space_id=SPACE_ID,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugin_code="p1",
            plugin_name="插件1",
            status=PluginCatalogStatus.PENDING_REVIEW,
            ever_enabled=False,
        )
        seeds = [
            {
                "plugin_type": PluginType.BUILTIN,
                "source_key": "",
                "plugin_code": "p1",
                "plugin_name": "插件1",
                "plugin_desc": "",
                "status": PluginCatalogStatus.ENABLE,
            },
            {
                "plugin_type": PluginType.BUILTIN,
                "source_key": "",
                "plugin_code": "p2",
                "plugin_name": "插件2",
                "plugin_desc": "",
                "status": PluginCatalogStatus.DISABLED,
            },
        ]

        PluginMigrationService._bulk_create_entries(SPACE_ID, seeds)

        residual.refresh_from_db()
        assert residual.status == PluginCatalogStatus.ENABLE
        assert residual.ever_enabled is True
        created = SpacePluginCatalogEntry.objects.get(space_id=SPACE_ID, plugin_code="p2")
        assert created.status == PluginCatalogStatus.DISABLED
        assert created.ever_enabled is False

    def test_aligned_residual_entry_is_not_rewritten(self):
        """状态已与 seed 一致的残留条目不做无谓更新。"""
        entry = SpacePluginCatalogEntry.objects.create(
            space_id=SPACE_ID,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugin_code="p1",
            status=PluginCatalogStatus.ENABLE,
            ever_enabled=True,
            updated_by="admin",
        )
        original_updated_by = entry.updated_by
        seeds = [
            {
                "plugin_type": PluginType.BUILTIN,
                "source_key": "",
                "plugin_code": "p1",
                "status": PluginCatalogStatus.ENABLE,
            }
        ]

        PluginMigrationService._bulk_create_entries(SPACE_ID, seeds)

        entry.refresh_from_db()
        assert entry.updated_by == original_updated_by


class TestSyncTasksRequireMigrationReady:
    """未迁移空间的同步任务入口应直接跳过，不提前写 pending_review 条目。"""

    def test_bk_plugin_task_skips_when_not_ready(self):
        from bkflow.plugin_catalog.tasks import sync_bk_plugin_catalog_task

        with patch(
            "bkflow.plugin_catalog.tasks.PluginMigrationService.is_ready", return_value=False
        ), patch("bkflow.plugin_catalog.tasks.PluginSyncService.sync_bk_plugin") as mock_sync:
            sync_bk_plugin_catalog_task(SPACE_ID)

        mock_sync.assert_not_called()

    def test_space_plugin_task_skips_when_not_ready(self):
        from bkflow.plugin_catalog.tasks import sync_space_plugin_catalog_task

        with patch(
            "bkflow.plugin_catalog.tasks.PluginMigrationService.is_ready", return_value=False
        ), patch("bkflow.plugin_catalog.tasks.PluginSyncService.reset_for_new_round") as mock_reset, patch(
            "bkflow.plugin_catalog.tasks.PluginSyncService.sync_space_catalog"
        ) as mock_sync:
            sync_space_plugin_catalog_task(SPACE_ID, trigger="config_change")

        mock_reset.assert_not_called()
        mock_sync.assert_not_called()

    def test_space_plugin_task_runs_when_ready(self):
        from bkflow.plugin_catalog.tasks import sync_space_plugin_catalog_task

        with patch(
            "bkflow.plugin_catalog.tasks.PluginMigrationService.is_ready", return_value=True
        ), patch("bkflow.plugin_catalog.tasks.PluginSyncService.reset_for_new_round") as mock_reset, patch(
            "bkflow.plugin_catalog.tasks.PluginSyncService.sync_space_catalog", return_value={"sources": {}}
        ) as mock_sync, patch("bkflow.plugin_catalog.tasks._dispatch_fast_retry"):
            sync_space_plugin_catalog_task(SPACE_ID, trigger="config_change")

        mock_reset.assert_called_once_with(SPACE_ID, source_keys=None)
        mock_sync.assert_called_once_with(space_id=SPACE_ID, source_keys=None)


@pytest.mark.django_db
class TestInitializeApiSeed:
    """`_seed_api` 读取老开关表；初始化已不再调用它，API 插件统一交给定时同步发现。"""

    def test_seed_api_translates_availability_switches(self):
        SpaceOpenPluginAvailability.objects.create(
            space_id=SPACE_ID, source_key="sops", plugin_id="enabled_api", enabled=True
        )
        SpaceOpenPluginAvailability.objects.create(
            space_id=SPACE_ID, source_key="sops", plugin_id="disabled_api", enabled=False
        )
        OpenPluginCatalogIndex.objects.create(
            space_id=SPACE_ID,
            source_key="sops",
            plugin_id="enabled_api",
            plugin_code="enabled_api",
            plugin_name="已启用 API",
            description="描述",
            plugin_source="api",
        )

        seeds = PluginMigrationService._seed_api(SPACE_ID)

        assert {(item["plugin_code"], item["status"]) for item in seeds} == {
            ("enabled_api", PluginCatalogStatus.ENABLE),
            ("disabled_api", PluginCatalogStatus.DISABLED),
        }
        enabled = next(item for item in seeds if item["plugin_code"] == "enabled_api")
        assert enabled["plugin_name"] == "已启用 API"
        assert enabled["plugin_desc"] == "描述"
        assert enabled["source_key"] == "sops"

    def test_initialize_space_does_not_seed_api_plugins(self):
        """API 插件不再纳入初始化播种，统一由定时同步按 api_key 发现。"""
        SpaceOpenPluginAvailability.objects.create(
            space_id=SPACE_ID, source_key="sops", plugin_id="api1", enabled=True
        )
        with patch.object(PluginMigrationService, "_seed_builtin", return_value=[]), patch.object(
            PluginMigrationService, "_seed_bk_plugin", return_value=[]
        ):
            result = PluginMigrationService.initialize_space(SPACE_ID, dry_run=True)

        assert result["dry_run"] is True
        assert result["preview"]["by_type"][PluginType.API] == 0
        assert result["preview"]["enable"] == 0


@pytest.mark.django_db
class TestInitializeScopeOverridesDiff:
    """旧配置按 scope 覆盖无法等价迁移时，dry-run 应提示差异。"""

    def test_dry_run_warns_when_scope_overrides_exist(self):
        SpaceConfig.objects.create(
            space_id=SPACE_ID,
            name=SpacePluginConfig.name,
            value_type="JSON",
            json_value={
                "default": {"mode": "allow_all", "plugin_codes": []},
                "biz_cc_2": {"mode": "allow_list", "plugin_codes": ["http"]},
                "TEMPLATE_3": {"mode": "deny_list", "plugin_codes": ["pause"]},
            },
        )
        with patch.object(PluginMigrationService, "_seed_builtin", return_value=[]), patch.object(
            PluginMigrationService, "_seed_bk_plugin", return_value=[]
        ):
            result = PluginMigrationService.initialize_space(SPACE_ID, dry_run=True)

        preview = result["preview"]
        assert preview["scope_overrides"] == [
            {"scope": "biz_cc_2", "mode": "allow_list", "plugin_codes": ["http"]},
            {"scope": "TEMPLATE_3", "mode": "deny_list", "plugin_codes": ["pause"]},
        ]
        assert len(preview["warnings"]) == 1
        assert "2 条" in preview["warnings"][0]

    def test_dry_run_no_warning_without_scope_overrides(self):
        SpaceConfig.objects.create(
            space_id=SPACE_ID,
            name=SpacePluginConfig.name,
            value_type="JSON",
            json_value={"default": {"mode": "allow_all", "plugin_codes": []}},
        )
        with patch.object(PluginMigrationService, "_seed_builtin", return_value=[]), patch.object(
            PluginMigrationService, "_seed_bk_plugin", return_value=[]
        ):
            result = PluginMigrationService.initialize_space(SPACE_ID, dry_run=True)

        assert result["preview"]["scope_overrides"] == []
        assert result["preview"]["warnings"] == []


@pytest.mark.django_db
class TestBkPluginAuthorizationSwitch:
    """二次授权开关关闭时，空间可见蓝鲸插件不应因空授权表而缺失。"""

    @staticmethod
    def _create_plugins():
        for code in ("plugin_a", "plugin_b"):
            BKPlugin.objects.create(code=code, name=code, tag=1, managers=["admin"])
        # 只授权 plugin_a，plugin_b 未授权
        BKPluginAuthorization.objects.create(code="plugin_a", status=1)

    @override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False)
    def test_seed_bk_plugin_uses_for_space_when_auth_disabled(self):
        """开关关闭：即使授权表只有一条，两个空间可见插件都进目录。"""
        self._create_plugins()

        seeds = PluginMigrationService._seed_bk_plugin(SPACE_ID)

        assert {item["plugin_code"] for item in seeds} == {"plugin_a", "plugin_b"}
        assert all(item["status"] == PluginCatalogStatus.ENABLE for item in seeds)

    @override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=True)
    def test_seed_bk_plugin_respects_authorization_when_enabled(self):
        """开关开启：仅授权表里的插件进目录。"""
        self._create_plugins()

        seeds = PluginMigrationService._seed_bk_plugin(SPACE_ID)

        assert {item["plugin_code"] for item in seeds} == {"plugin_a"}

    @override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False)
    def test_sync_bk_plugin_uses_for_space_when_auth_disabled(self):
        """开关关闭：同步把空间可见插件全部写入目录，且不误标失效。"""
        from bkflow.plugin_catalog.services.sync_service import PluginSyncService

        self._create_plugins()

        result = PluginSyncService.sync_bk_plugin(SPACE_ID)

        assert result == {"created": 2, "invalidated": 0}
        codes = set(
            SpacePluginCatalogEntry.objects.filter(
                space_id=SPACE_ID, plugin_type=PluginType.BK_PLUGIN
            ).values_list("plugin_code", flat=True)
        )
        assert codes == {"plugin_a", "plugin_b"}

    @override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=True)
    def test_sync_bk_plugin_marks_unauthorized_as_expired_when_enabled(self):
        """开关开启：未授权且已入目录的插件按来源失效处理。"""
        from bkflow.plugin_catalog.services.sync_service import PluginSyncService

        self._create_plugins()
        SpacePluginCatalogEntry.objects.create(
            space_id=SPACE_ID,
            plugin_type=PluginType.BK_PLUGIN,
            source_key="",
            plugin_code="plugin_b",
            status=PluginCatalogStatus.ENABLE,
        )

        result = PluginSyncService.sync_bk_plugin(SPACE_ID)

        assert result == {"created": 1, "invalidated": 1}
        expired = SpacePluginCatalogEntry.objects.get(
            space_id=SPACE_ID, plugin_type=PluginType.BK_PLUGIN, plugin_code="plugin_b"
        )
        assert expired.status == PluginCatalogStatus.EXPIRED

    @override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False)
    def test_list_remote_plugins_uses_for_space_when_auth_disabled(self):
        """开关关闭：画布老接口也返回空间可见的全部蓝鲸插件。"""
        self._create_plugins()

        codes = {item["code"] for item in PluginSchemaService(SPACE_ID)._list_remote_plugins()}

        assert codes == {"plugin_a", "plugin_b"}

    @override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=True)
    def test_list_remote_plugins_respects_authorization_when_enabled(self):
        """开关开启：画布老接口仅返回已授权插件。"""
        self._create_plugins()

        codes = {item["code"] for item in PluginSchemaService(SPACE_ID)._list_remote_plugins()}

        assert codes == {"plugin_a"}
