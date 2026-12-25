"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import pytest

from bkflow.exceptions import ValidationError
from bkflow.plugin_catalog.constants import EXPIRED_REASON
from bkflow.plugin_catalog.models import PluginCatalogStatus, PluginType, SpacePluginCatalogEntry
from bkflow.plugin_catalog.services.plugin_guard_service import PluginGuardService
from bkflow.plugin_catalog.services.plugin_service import PluginService

SPACE_ID = 1


def make_entry(
    plugin_code,
    *,
    status=PluginCatalogStatus.ENABLE,
    disable_reason="",
    replace_plugin=None,
):
    return SpacePluginCatalogEntry.objects.create(
        space_id=SPACE_ID,
        plugin_type=PluginType.BUILTIN,
        source_key="",
        plugin_code=plugin_code,
        plugin_name=plugin_code,
        plugin_desc="",
        status=status,
        disable_reason=disable_reason,
        replace_plugin=replace_plugin,
        ever_enabled=True,
        updated_by="tester",
    )


def identity(plugin_code):
    return {"plugin_type": PluginType.BUILTIN, "source_key": "", "plugin_code": plugin_code}


@pytest.mark.django_db
class TestUpdateReason:
    """编辑未启用配置：原因字段名与模型字段一致（disable_reason）。"""

    def test_update_reason_saves_disable_reason(self):
        entry = make_entry("p_disabled", status=PluginCatalogStatus.DISABLED)

        updated = PluginService.update_reason(
            space_id=SPACE_ID, entry_id=entry.id, disable_reason="已统一迁移到新插件"
        )

        assert updated.disable_reason == "已统一迁移到新插件"
        assert updated.status == PluginCatalogStatus.DISABLED

    def test_update_reason_rejects_enabled_entry(self):
        """只有「已停用」态才允许编辑未启用配置。"""
        entry = make_entry("p_enabled")

        with pytest.raises(ValidationError):
            PluginService.update_reason(space_id=SPACE_ID, entry_id=entry.id, disable_reason="随便写")

    def test_update_reason_rejects_reason_over_200_chars(self):
        entry = make_entry("p_disabled", status=PluginCatalogStatus.DISABLED)

        with pytest.raises(ValidationError):
            PluginService.update_reason(space_id=SPACE_ID, entry_id=entry.id, disable_reason="x" * 201)

    def test_update_reason_keeps_replace_plugin_when_not_passed(self):
        """不传建议替换插件时保持原样（不是清空）。"""
        target = make_entry("p_target")
        entry = make_entry("p_disabled", status=PluginCatalogStatus.DISABLED, replace_plugin=target)

        updated = PluginService.update_reason(
            space_id=SPACE_ID, entry_id=entry.id, disable_reason="原因"
        )

        assert updated.replace_plugin_id == target.id

    def test_update_reason_sets_replace_plugin(self):
        target = make_entry("p_target")
        entry = make_entry("p_disabled", status=PluginCatalogStatus.DISABLED)

        updated = PluginService.update_reason(
            space_id=SPACE_ID,
            entry_id=entry.id,
            disable_reason="原因",
            replace_plugin_id=target.id,
        )

        assert updated.replace_plugin_id == target.id

    def test_update_reason_rejects_self_as_replace_plugin(self):
        entry = make_entry("p_disabled", status=PluginCatalogStatus.DISABLED)

        with pytest.raises(ValidationError):
            PluginService.update_reason(
                space_id=SPACE_ID,
                entry_id=entry.id,
                disable_reason="原因",
                replace_plugin_id=entry.id,
            )

    def test_update_reason_rejects_unavailable_replace_plugin(self):
        """建议替换插件必须处于可用状态。"""
        target = make_entry("p_target", status=PluginCatalogStatus.DISABLED)
        entry = make_entry("p_disabled", status=PluginCatalogStatus.DISABLED)

        with pytest.raises(ValidationError):
            PluginService.update_reason(
                space_id=SPACE_ID,
                entry_id=entry.id,
                disable_reason="原因",
                replace_plugin_id=target.id,
            )


@pytest.mark.django_db
class TestBatchGetStatus:
    """批量查插件状态：返回字段是 disable_reason（与画布提示条口径一致）。"""

    def test_result_uses_disable_reason_key(self):
        make_entry("p_disabled", status=PluginCatalogStatus.DISABLED, disable_reason="已停用的原因")

        results = PluginGuardService.batch_get_status(
            space_id=SPACE_ID, identities=[identity("p_disabled")]
        )

        assert len(results) == 1
        assert "disable_reason" in results[0]
        assert "reason" not in results[0]
        assert results[0]["status"] == PluginCatalogStatus.DISABLED
        assert results[0]["disable_reason"] == "已停用的原因"

    def test_expired_uses_fixed_reason(self):
        make_entry("p_expired", status=PluginCatalogStatus.EXPIRED)

        results = PluginGuardService.batch_get_status(
            space_id=SPACE_ID, identities=[identity("p_expired")]
        )

        assert results[0]["status"] == PluginCatalogStatus.EXPIRED
        assert results[0]["disable_reason"] == EXPIRED_REASON

    def test_unknown_plugin_defaults_to_enable(self):
        """目录里查不到的插件按可用处理，不返回异常。"""
        results = PluginGuardService.batch_get_status(
            space_id=SPACE_ID, identities=[identity("p_missing")]
        )

        assert results[0]["status"] == PluginCatalogStatus.ENABLE
        assert results[0]["disable_reason"] == ""

    def test_empty_identities_returns_empty(self):
        assert PluginGuardService.batch_get_status(space_id=SPACE_ID, identities=[]) == []
