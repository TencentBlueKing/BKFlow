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
from django.utils import timezone

from bkflow.plugin.models import SpaceOpenPluginAvailability
from bkflow.plugin_catalog.models import (
    PluginCatalogStatus,
    PluginDirectory,
    PluginType,
    SourceSyncState,
    SpacePluginCatalogEntry,
)
from bkflow.plugin_catalog.services.sync_service import PluginSyncService


@pytest.mark.django_db
class TestSyncApi:
    """覆盖 API 插件同步的三个行为：V2/V3 不再被过滤、元信息直接取自现场响应、
    来源配置整体删除后能级联失效。"""

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_covers_all_protocol_versions_without_filtering(self, mock_service):
        """V2/V3（无 wrapper_version）与 V4 插件应被一视同仁地写入 SpacePluginCatalogEntry。"""
        mock_service.return_value = {
            "sources": {"sops": {"v2_plugin": ("V2 插件", "V2 描述"), "v4_plugin": ("V4 插件", "V4 描述")}},
            "failures": {},
            "generations": {},
        }

        stat = PluginSyncService.sync_api(space_id=1)

        assert stat == {"created": 2, "invalidated": 0, "skipped": False}
        codes = set(
            SpacePluginCatalogEntry.objects.filter(space_id=1, plugin_type=PluginType.API).values_list(
                "plugin_code", flat=True
            )
        )
        assert codes == {"v2_plugin", "v4_plugin"}

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_writes_metadata_for_v2_and_v3_plugins(self, mock_service):
        """元信息直接来自现场响应，V2/V3 协议插件的名称与描述不应为空。

        现场响应的 schema 里 `name` 是所有协议版本都有的必填字段；此前实现回查只收录
        V4 的展示缓存表，导致 V2/V3 插件的名称与描述永远写不进目录条目表。
        """
        mock_service.return_value = {
            "sources": {"sops": {"v2_plugin": ("V2 插件", "V2 描述"), "v4_plugin": ("V4 插件", "V4 描述")}},
            "failures": {},
            "generations": {},
        }

        PluginSyncService.sync_api(space_id=1)

        entries = {
            entry.plugin_code: (entry.plugin_name, entry.plugin_desc)
            for entry in SpacePluginCatalogEntry.objects.filter(space_id=1, plugin_type=PluginType.API)
        }
        assert entries["v2_plugin"] == ("V2 插件", "V2 描述")
        assert entries["v4_plugin"] == ("V4 插件", "V4 描述")

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_refreshes_metadata_when_source_renames_plugin(self, mock_service):
        """来源侧改了插件名/描述后，下一次同步应把新值刷新到已有条目上。"""
        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("旧名称", "旧描述")}},
            "failures": {},
            "generations": {},
        }
        PluginSyncService.sync_api(space_id=1)

        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("新名称", "新描述")}},
            "failures": {},
            "generations": {},
        }
        PluginSyncService.sync_api(space_id=1)

        entry = SpacePluginCatalogEntry.objects.get(space_id=1, plugin_type=PluginType.API, plugin_code="v4_plugin")
        assert (entry.plugin_name, entry.plugin_desc) == ("新名称", "新描述")

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_invalidates_entries_when_source_still_configured_but_plugin_disappears(self, mock_service):
        """同一来源仍配置着，但某个插件从返回清单里消失，应被标记失效。"""
        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("V4 插件", ""), "v2_plugin": ("V2 插件", "")}},
            "failures": {},
            "generations": {},
        }
        PluginSyncService.sync_api(space_id=1)

        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("V4 插件", "")}},
            "failures": {},
            "generations": {},
        }
        stat = PluginSyncService.sync_api(space_id=1)

        assert stat["invalidated"] == 1
        entry = SpacePluginCatalogEntry.objects.get(space_id=1, plugin_type=PluginType.API, plugin_code="v2_plugin")
        assert entry.status == PluginCatalogStatus.EXPIRED

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_cascades_invalid_when_source_config_removed(self, mock_service):
        """
        来源整体配置被删除（不再出现在同步结果里）后，该来源下此前已经生成的目录条目应被
        级联标记失效，不能因为旧的缓存表数据而被忽略。
        """
        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("V4 插件", "")}},
            "failures": {},
            "generations": {},
        }
        PluginSyncService.sync_api(space_id=1)
        entry = SpacePluginCatalogEntry.objects.get(space_id=1, plugin_type=PluginType.API, plugin_code="v4_plugin")
        assert entry.status != PluginCatalogStatus.EXPIRED

        # 模拟来源配置被整体删除：同步结果里不再有这个来源
        mock_service.return_value = {"sources": {}, "failures": {}, "generations": {}}
        stat = PluginSyncService.sync_api(space_id=1)

        assert stat["invalidated"] == 1
        entry.refresh_from_db()
        assert entry.status == PluginCatalogStatus.EXPIRED

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_revives_entry_when_plugin_reappears(self, mock_service):
        """失效后若插件又重新出现在来源清单里，应唤醒回失效前的状态。"""
        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("V4 插件", "")}},
            "failures": {},
            "generations": {},
        }
        PluginSyncService.sync_api(space_id=1)
        entry = SpacePluginCatalogEntry.objects.get(space_id=1, plugin_type=PluginType.API, plugin_code="v4_plugin")
        entry.status = PluginCatalogStatus.ENABLE
        entry.save(update_fields=["status"])

        mock_service.return_value = {"sources": {}, "failures": {}, "generations": {}}
        PluginSyncService.sync_api(space_id=1)
        entry.refresh_from_db()
        assert entry.status == PluginCatalogStatus.EXPIRED

        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("V4 插件", "")}},
            "failures": {},
            "generations": {},
        }
        PluginSyncService.sync_api(space_id=1)
        entry.refresh_from_db()
        assert entry.status == PluginCatalogStatus.ENABLE

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_skips_when_fetch_fails(self, mock_service):
        """现场拉取失败时直接跳过本次目录条目生成/失效判定，不误判删除。"""
        mock_service.side_effect = Exception("network error")

        stat = PluginSyncService.sync_api(space_id=1)

        assert stat == {"created": 0, "invalidated": 0, "skipped": True}
        assert not SpacePluginCatalogEntry.objects.filter(space_id=1).exists()

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_discards_stale_result_by_generation(self, mock_service):
        """采集期间配置变了 -> 旧结果过期，直接丢弃：既不提交也不判定失效。"""
        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("V4 插件", "")}},
            "failures": {},
            "generations": {"sops": 1},
        }
        # 让表里的采集代次比本次采集新（模拟期间又发起了新的采集）
        SourceSyncState.objects.create(space_id=1, source_key="sops", collect_generation=2)

        stat = PluginSyncService.sync_api(space_id=1)

        assert stat["created"] == 0
        assert stat["invalidated"] == 0
        assert not SpacePluginCatalogEntry.objects.filter(space_id=1).exists()

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_invalidates_source_on_retry_exhausted(self, mock_service):
        """任意错误（含鉴权）重试耗尽 -> 按覆盖范围失效，把该来源下的插件全部标记失效。"""
        SourceSyncState.objects.filter(space_id=1, source_key="sops").delete()
        SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.API,
            source_key="sops",
            plugin_code="v4_plugin",
            plugin_name="V4 插件",
            status=PluginCatalogStatus.ENABLE,
            ever_enabled=True,
            updated_by="tester",
        )
        mock_service.return_value = {
            "sources": {},
            "failures": {"sops": ("auth", "status_code: 401")},
            "generations": {},
        }
        # 未耗尽：不失效
        stat = PluginSyncService.sync_api(space_id=1)
        assert stat["invalidated"] == 0
        assert (
            SpacePluginCatalogEntry.objects.get(space_id=1, plugin_code="v4_plugin").status
            == PluginCatalogStatus.ENABLE
        )

        # 耗尽：3 次失败后失效（带 pre_invalid_status 供恢复）
        for i in range(3):
            PluginSyncService.mark_failure(1, "sops", "status_code: 401", "auth")
        stat = PluginSyncService.sync_api(space_id=1)
        assert stat["invalidated"] == 1
        entry = SpacePluginCatalogEntry.objects.get(space_id=1, plugin_code="v4_plugin")
        assert entry.status == PluginCatalogStatus.EXPIRED
        assert entry.pre_invalid_status == PluginCatalogStatus.ENABLE

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_keeps_entries_on_timeout_failure(self, mock_service):
        """超时失败但重试未耗尽 -> 不判定失效，保留现状（等重试）。"""
        SourceSyncState.objects.filter(space_id=1, source_key="sops").delete()
        entry = SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.API,
            source_key="sops",
            plugin_code="v4_plugin",
            plugin_name="V4 插件",
            status=PluginCatalogStatus.ENABLE,
            ever_enabled=True,
            updated_by="tester",
        )
        mock_service.return_value = {
            "sources": {},
            "failures": {"sops": ("timeout", "Read timed out")},
            "generations": {},
        }

        stat = PluginSyncService.sync_api(space_id=1)

        assert stat["invalidated"] == 0
        entry.refresh_from_db()
        assert entry.status == PluginCatalogStatus.ENABLE

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_sync_api_marks_removed_source_and_clears_last_synced_at(self, mock_service):
        """来源配置被删除后，保留 SourceSyncState 行但清空最近同步时间并写入标记。"""
        removed_time = timezone.now() - timezone.timedelta(hours=1)
        SourceSyncState.objects.create(
            space_id=1,
            source_key="removed_source",
            collect_generation=3,
            last_synced_at=removed_time,
        )
        SourceSyncState.objects.create(
            space_id=1,
            source_key="sops",
            collect_generation=3,
            last_synced_at=removed_time,
        )
        mock_service.return_value = {
            "sources": {"sops": {"v4_plugin": ("V4 插件", "")}},
            "failures": {},
            "generations": {},
        }

        PluginSyncService.sync_api(space_id=1)

        state = SourceSyncState.objects.get(space_id=1, source_key="removed_source")
        assert state.last_synced_at is None
        assert state.last_error == "来源配置已删除"
        assert state.exhausted is False
        active_state = SourceSyncState.objects.get(space_id=1, source_key="sops")
        assert active_state.last_synced_at is not None
        assert active_state.last_synced_at > removed_time

    @pytest.mark.django_db
    def test_collect_api_sources_uses_api_key_as_source_identity(self):
        """采集结果按 api_key 归集，而不是配置里的 source_key。"""
        api_entry = {"meta_apis": "https://bkapi.example.com/api/meta/", "source_key": "bkfara"}
        with (
            patch(
                "bkflow.plugin_catalog.services.api_source_collector.ApiSourceCollector.list_sources",
                return_value={"sops_builtin": api_entry},
            ),
            patch(
                "bkflow.plugin_catalog.services.api_source_collector.ApiSourceCollector.fetch_api_list",
                return_value=[{"id": "p1", "name": "插件1"}],
            ),
            patch.object(PluginSyncService, "begin_collect", return_value=1),
        ):
            result = PluginSyncService._collect_api_sources(space_id=1, username="admin")

        assert "sops_builtin" in result["sources"]
        assert "bkfara" not in result["sources"]
        assert "sops_builtin" in result["generations"]
        assert "p1" in result["sources"]["sops_builtin"]


@pytest.mark.django_db
class TestMergeUnclassifiedKeys:
    """free 范围只追加「已启用且未分类」存量，待审核插件仅保留本次命中策略的那批。"""

    def test_only_appends_enabled_unclassified_entries(self):
        """仅追加已启用未分类存量；待审核/停用/失效及已分类存量不追加，本次增量一定保留。"""
        directory = PluginDirectory.objects.create(space_id=1, name="已分类目录")
        # 已启用 + 未分类：应被追加
        SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugin_code="enabled_unclassified",
            status=PluginCatalogStatus.ENABLE,
        )
        # 其它来源待审核 + 未分类：不应被追加（避免绕过人工审核）
        SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.API,
            source_key="other_source",
            plugin_code="pending_review",
            status=PluginCatalogStatus.PENDING_REVIEW,
        )
        # 已停用 / 已失效 + 未分类：不应被追加
        SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugin_code="disabled",
            status=PluginCatalogStatus.DISABLED,
        )
        SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugin_code="expired",
            status=PluginCatalogStatus.EXPIRED,
        )
        # 已启用但已分类：不应被追加
        SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugin_code="enabled_classified",
            status=PluginCatalogStatus.ENABLE,
            directory=directory,
        )
        # 其它空间已启用未分类：不应被追加
        SpacePluginCatalogEntry.objects.create(
            space_id=2,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugin_code="other_space",
            status=PluginCatalogStatus.ENABLE,
        )

        incremental_key = "api:strategy_source:pending_from_policy"
        keys = PluginSyncService._merge_unclassified_keys(1, [incremental_key])

        assert keys == ["builtin::enabled_unclassified", incremental_key]

    def test_incremental_key_precedence_and_dedup(self):
        """本次增量排在前面且与存量重复时去重。"""
        SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugin_code="shared",
            status=PluginCatalogStatus.ENABLE,
        )

        keys = PluginSyncService._merge_unclassified_keys(1, ["builtin::shared", "api:s:pending"])

        assert keys == ["builtin::shared", "api:s:pending"]


@pytest.mark.django_db
class TestSyncApiLegacyEnabledInheritance:
    """首次按 api_key 同步时，存量已启用/停用插件应继承旧开关状态而非走待审核。"""

    @staticmethod
    def _collect_side_effect(sources):
        """模拟真实采集：为每个来源登记采集代次（建立 SourceSyncState 行）。"""
        def _fake(space_id, source_key=None, username=None):
            generations = {
                src: PluginSyncService.begin_collect(space_id, src) for src in sources
            }
            return {"sources": sources, "failures": {}, "generations": generations}
        return _fake

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_inherits_legacy_enabled_state_by_plugin_id(self, mock_service):
        """空间 115 场景：sops_builtin / sops_third_party 共用老 source_key=sops。"""
        SpaceOpenPluginAvailability.objects.create(
            space_id=115, source_key="sops", plugin_id="plugin_a", enabled=True
        )
        SpaceOpenPluginAvailability.objects.create(
            space_id=115, source_key="sops", plugin_id="plugin_b", enabled=False
        )
        # 老开关表里没有的插件走准入策略（默认待审核）
        mock_service.side_effect = self._collect_side_effect(
            {
                "sops_builtin": {"plugin_a": ("A", ""), "brand_new": ("NEW", "")},
                "sops_third_party": {"plugin_b": ("B", "")},
            }
        )

        PluginSyncService.sync_api(space_id=115)

        entries = {
            (e.source_key, e.plugin_code): e
            for e in SpacePluginCatalogEntry.objects.filter(space_id=115, plugin_type=PluginType.API)
        }
        # 按 plugin_id 继承老开关状态，哪怕归属到不同的 api_key
        assert entries[("sops_builtin", "plugin_a")].status == PluginCatalogStatus.ENABLE
        assert entries[("sops_builtin", "plugin_a")].ever_enabled is True
        assert entries[("sops_third_party", "plugin_b")].status == PluginCatalogStatus.DISABLED
        assert entries[("sops_third_party", "plugin_b")].ever_enabled is False
        assert entries[("sops_builtin", "brand_new")].status == PluginCatalogStatus.PENDING_REVIEW

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_legacy_state_only_used_for_new_entries(self, mock_service):
        """已有目录条目不因存量开关快照被覆盖，保持原有状态。"""
        SpaceOpenPluginAvailability.objects.create(
            space_id=1, source_key="sops", plugin_id="v4_plugin", enabled=False
        )
        existing = SpacePluginCatalogEntry.objects.create(
            space_id=1,
            plugin_type=PluginType.API,
            source_key="sops_builtin",
            plugin_code="v4_plugin",
            status=PluginCatalogStatus.ENABLE,
        )
        mock_service.side_effect = self._collect_side_effect(
            {"sops_builtin": {"v4_plugin": ("V4 插件", "")}}
        )

        PluginSyncService.sync_api(space_id=1)

        existing.refresh_from_db()
        assert existing.status == PluginCatalogStatus.ENABLE

    @patch.object(PluginSyncService, "_collect_api_sources")
    def test_legacy_inheritance_only_applies_on_first_sync(self, mock_service):
        """首轮之后新增的插件即便撞上老开关表的 plugin_id，也按准入策略处理，不再继承。"""
        SpaceOpenPluginAvailability.objects.create(
            space_id=1, source_key="sops", plugin_id="late_plugin", enabled=True
        )
        mock_service.side_effect = self._collect_side_effect(
            {"sops_builtin": {"v4_plugin": ("V4 插件", "")}}
        )
        PluginSyncService.sync_api(space_id=1)

        # 第二轮才出现的新插件，plugin_id 与老开关表相同
        mock_service.side_effect = self._collect_side_effect(
            {"sops_builtin": {"v4_plugin": ("V4 插件", ""), "late_plugin": ("晚到插件", "")}}
        )
        PluginSyncService.sync_api(space_id=1)

        late = SpacePluginCatalogEntry.objects.get(
            space_id=1, plugin_type=PluginType.API, plugin_code="late_plugin"
        )
        assert late.status == PluginCatalogStatus.PENDING_REVIEW
