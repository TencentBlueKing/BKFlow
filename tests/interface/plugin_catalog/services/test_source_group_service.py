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

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pipeline.component_framework.models import ComponentModel

from bkflow.plugin_catalog.services.source_group_service import SourceGroupService

SPACE_ID = 1
RESTRICTED_CODE = "job_fast_execute_script"
NORMAL_CODE = "bk_notify"


def mock_api_entries(entries):
    """mock `_load_api_entries`，返回 `{api_key: api_entry}`。"""
    return patch.object(SourceGroupService, "_load_api_entries", return_value=entries)


def make_api_entry(display_name=None, source_key=None):
    return SimpleNamespace(display_name=display_name, source_key=source_key)


@pytest.fixture
def component_models():
    """两条内置插件：一条系统级受限、一条普通插件。"""
    ComponentModel.objects.create(
        code=RESTRICTED_CODE, name="作业平台(JOB)-快速执行脚本", version="v1.0.0", status=True
    )
    ComponentModel.objects.create(code=NORMAL_CODE, name="蓝鲸服务(BK)-发送通知", version="v1.0", status=True)


@pytest.mark.django_db
class TestCollectBuiltinMetadata:
    """内置插件采集口径必须与老画布 `/api/plugin/` 一致。

    老画布的过滤是 `set(settings.SPACE_PLUGIN_LIST) - set(空间系统级授权 allow_list)`：
    系统级受限内置插件默认所有空间都看不到，只有被单独授权的空间才可见。
    采集侧漏掉这层过滤时，会出现「插件管理里能看到、画布里选不到」的插件。
    """

    def test_restricted_builtin_is_collected_when_space_is_authorized(self, component_models):
        """空间已获系统级授权 → 受限内置插件照常采集。"""
        with (
            patch(
                "bkflow.plugin_catalog.services.source_group_service.settings.SPACE_PLUGIN_LIST",
                [RESTRICTED_CODE],
            ),
            patch(
                "bkflow.plugin_catalog.services.source_group_service.SpacePluginConfigModel.objects."
                "get_space_allow_list",
                return_value=[RESTRICTED_CODE],
            ),
        ):
            metadata = SourceGroupService.collect_visible_builtin_metadata(SPACE_ID)

        assert RESTRICTED_CODE in metadata
        assert NORMAL_CODE in metadata

    def test_restricted_builtin_is_skipped_when_space_is_not_authorized(self, component_models):
        """空间未获授权 → 受限内置插件不采集（与老画布过滤一致）。"""
        with (
            patch(
                "bkflow.plugin_catalog.services.source_group_service.settings.SPACE_PLUGIN_LIST",
                [RESTRICTED_CODE],
            ),
            patch(
                "bkflow.plugin_catalog.services.source_group_service.SpacePluginConfigModel.objects."
                "get_space_allow_list",
                return_value=[],
            ),
        ):
            metadata = SourceGroupService.collect_visible_builtin_metadata(SPACE_ID)

        assert RESTRICTED_CODE not in metadata
        assert NORMAL_CODE in metadata

    def test_restricted_builtin_is_skipped_when_no_allow_list_record(self, component_models):
        """空间没有系统级授权记录（allow_list 为空）→ 受限插件同样不可见。"""
        with (
            patch(
                "bkflow.plugin_catalog.services.source_group_service.settings.SPACE_PLUGIN_LIST",
                [RESTRICTED_CODE],
            ),
            patch(
                "bkflow.plugin_catalog.services.source_group_service.SpacePluginConfigModel.objects."
                "get_space_allow_list",
                return_value=None,
            ),
        ):
            metadata = SourceGroupService.collect_visible_builtin_metadata(SPACE_ID)

        assert RESTRICTED_CODE not in metadata

    def test_collect_without_space_id_keeps_all_builtins(self, component_models):
        """不传 space_id（无空间上下文）→ 不做系统级过滤，保持全量。"""
        with patch(
            "bkflow.plugin_catalog.services.source_group_service.settings.SPACE_PLUGIN_LIST",
            [RESTRICTED_CODE],
        ):
            metadata = SourceGroupService.collect_visible_builtin_metadata(None)

        assert RESTRICTED_CODE in metadata
        assert NORMAL_CODE in metadata

    def test_disabled_component_is_not_collected(self, component_models):
        """组件被下线（status=False）→ 不采集（沿用原有口径）。"""
        ComponentModel.objects.filter(code=NORMAL_CODE).update(status=False)

        with patch(
            "bkflow.plugin_catalog.services.source_group_service.settings.SPACE_PLUGIN_LIST",
            [],
        ):
            metadata = SourceGroupService.collect_visible_builtin_metadata(SPACE_ID)

        assert NORMAL_CODE not in metadata
        assert RESTRICTED_CODE in metadata


class TestApiGroupUsesApiKey:
    """插件目录管理统一以 api_key 作为来源标识，配置里的 source_key 只用于老链路。"""

    def test_api_group_children_use_api_key_as_id_and_display_name_as_name(self):
        """来源分组 id 取 api_key，展示名取 display_name；两个来源共用同一 source_key 也不冲突。"""
        entries = {
            "sops_builtin": make_api_entry(display_name="标准运维内置插件", source_key="bkfara"),
            "sops_third_party": make_api_entry(display_name="标准运维第三方插件", source_key="bkfara"),
            "no_display": make_api_entry(display_name=None, source_key=None),
        }
        with mock_api_entries(entries):
            group = SourceGroupService._api_group(SPACE_ID)

        assert group["id"] == "api"
        children = {child["id"]: child["name"] for child in group["children"]}
        assert children == {
            "sops_builtin": "标准运维内置插件",
            "sops_third_party": "标准运维第三方插件",
            "no_display": "no_display",
        }

    def test_to_legacy_source_key_uses_configured_source_key(self):
        """有显式 source_key 时转为老口径；未配置时原样返回 api_key。"""
        entries = {
            "sops_builtin": make_api_entry(source_key="bkfara"),
            "default": make_api_entry(source_key=None),
        }
        with mock_api_entries(entries):
            assert SourceGroupService.to_legacy_source_key(SPACE_ID, "sops_builtin") == "bkfara"
            assert SourceGroupService.to_legacy_source_key(SPACE_ID, "default") == "default"

    def test_to_legacy_source_key_falls_back_when_api_key_not_found(self):
        """找不到配置（如已删除来源）时原样返回，空值同样原样返回。"""
        with mock_api_entries({}):
            assert SourceGroupService.to_legacy_source_key(SPACE_ID, "unknown") == "unknown"
            assert SourceGroupService.to_legacy_source_key(SPACE_ID, "") == ""
