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

from bkflow.exceptions import ValidationError
from bkflow.plugin.services.plugin_schema_service import PluginSchemaService
from bkflow.plugin_catalog.constants import EXPIRED_REASON
from bkflow.plugin_catalog.models import PluginCatalogStatus, PluginType, SpacePluginCatalogEntry
from bkflow.plugin_catalog.services.canvas_service import PluginCanvasService

SPACE_ID = 1


def make_entry(plugin_code, *, status=PluginCatalogStatus.ENABLE, disable_reason=""):
    return SpacePluginCatalogEntry.objects.create(
        space_id=SPACE_ID,
        plugin_type=PluginType.BUILTIN,
        source_key="",
        plugin_code=plugin_code,
        plugin_name=plugin_code,
        plugin_desc="",
        status=status,
        disable_reason=disable_reason,
        ever_enabled=True,
        updated_by="tester",
    )


def identity(plugin_code, version="1.0"):
    return {
        "plugin_type": PluginType.BUILTIN,
        "source_key": "",
        "plugin_code": plugin_code,
        "plugin_version": version,
    }


@pytest.mark.django_db
class TestVersionDiffUnavailable:
    """版本差异接口：插件不启用时直接报错，不做降级。"""

    def test_diff_rejects_expired_from_plugin(self):
        make_entry("p_from", status=PluginCatalogStatus.EXPIRED)
        make_entry("p_to")

        with pytest.raises(ValidationError) as exc:
            PluginCanvasService.version_diff(
                space_id=SPACE_ID,
                from_identity=identity("p_from"),
                to_identity=identity("p_to"),
            )

        assert EXPIRED_REASON in str(exc.value)

    def test_diff_rejects_disabled_to_plugin(self):
        make_entry("p_from")
        make_entry("p_to", status=PluginCatalogStatus.DISABLED, disable_reason="已停用")

        with pytest.raises(ValidationError) as exc:
            PluginCanvasService.version_diff(
                space_id=SPACE_ID,
                from_identity=identity("p_from"),
                to_identity=identity("p_to"),
            )

        assert "已停用" in str(exc.value)

    def test_diff_error_mentions_which_side_is_unavailable(self):
        """报错文案要能区分是「切换前」还是「目标」插件不可用。"""
        make_entry("p_from")
        make_entry("p_to", status=PluginCatalogStatus.EXPIRED)

        with pytest.raises(ValidationError) as exc:
            PluginCanvasService.version_diff(
                space_id=SPACE_ID,
                from_identity=identity("p_from"),
                to_identity=identity("p_to"),
            )

        assert "目标插件" in str(exc.value)


@pytest.mark.django_db
class TestVersionDiffResult:
    """版本差异计算：返回结构固定为 {kept, added, inputs}。"""

    @patch.object(PluginSchemaService, "get_plugin_schema")
    def test_diff_result_only_has_kept_added_inputs(self, mock_get_schema):
        mock_get_schema.side_effect = [
            {"inputs": [{"key": "a", "name": "参数A"}], "outputs": []},
            {"inputs": [{"key": "a", "name": "参数A"}], "outputs": []},
        ]

        result = PluginCanvasService.version_diff(
            space_id=SPACE_ID,
            from_identity=identity("p_from"),
            to_identity=identity("p_to", "2.0"),
        )

        assert set(result) == {"kept", "added", "inputs"}

    @patch.object(PluginSchemaService, "get_plugin_schema")
    def test_diff_computes_kept_added_and_inputs(self, mock_get_schema):
        """key 与中文名都相同才算保留；改了中文名按新增处理。"""
        mock_get_schema.side_effect = [
            {
                "inputs": [
                    {"key": "keep", "name": "保留参数", "type": "string"},
                    {"key": "renamed", "name": "旧名字", "type": "string"},
                ],
                "outputs": [],
            },
            {
                "inputs": [
                    {"key": "keep", "name": "保留参数", "type": "string"},
                    {"key": "renamed", "name": "新名字", "type": "string"},
                    {"key": "brand_new", "name": "全新参数", "type": "string"},
                ],
                "outputs": [],
            },
        ]

        result = PluginCanvasService.version_diff(
            space_id=SPACE_ID,
            from_identity=identity("p_from"),
            to_identity=identity("p_to", "2.0"),
            current_inputs={"keep": "值"},
        )

        assert result["kept"] == ["keep"]
        assert sorted(result["added"]) == ["brand_new", "renamed"]
        assert result["inputs"]["keep"]["value"] == "值"
        assert result["inputs"]["renamed"]["to_key"] == "renamed"

    @patch.object(PluginSchemaService, "get_plugin_schema")
    def test_diff_pending_review_is_allowed(self, mock_get_schema):
        """待审核不属于「不启用」，不该被拦。"""
        make_entry("p_from", status=PluginCatalogStatus.PENDING_REVIEW)
        make_entry("p_to")

        mock_get_schema.side_effect = [
            {"inputs": [{"key": "a", "name": "参数A"}], "outputs": []},
            {"inputs": [{"key": "a", "name": "参数A"}], "outputs": []},
        ]

        result = PluginCanvasService.version_diff(
            space_id=SPACE_ID,
            from_identity=identity("p_from"),
            to_identity=identity("p_to"),
        )

        assert result["kept"] == ["a"]
        assert result["added"] == []


class TestGetSchemaConvertsApiKey:
    """`_get_schema` 调 `get_plugin_schema` 前把插件管理口径的 api_key 转成老口径 source_key。"""

    @patch.object(PluginSchemaService, "get_plugin_schema")
    @patch(
        "bkflow.plugin_catalog.services.canvas_service.SourceGroupService.to_legacy_source_key",
        return_value="bkfara",
    )
    def test_api_plugin_source_key_is_converted(self, mock_convert, mock_get_schema):
        mock_get_schema.return_value = {"inputs": [], "outputs": []}

        PluginCanvasService._get_schema(
            SPACE_ID,
            {
                "plugin_type": PluginType.API,
                "source_key": "sops_builtin",
                "plugin_code": "p_api",
                "plugin_version": "1.0",
            },
        )

        mock_convert.assert_called_once_with(SPACE_ID, "sops_builtin")
        assert mock_get_schema.call_args.kwargs["source_key"] == "bkfara"
        assert mock_get_schema.call_args.kwargs["plugin_type"] == "uniform_api"

    @patch.object(PluginSchemaService, "get_plugin_schema")
    @patch("bkflow.plugin_catalog.services.canvas_service.SourceGroupService.to_legacy_source_key")
    def test_non_api_plugin_does_not_convert(self, mock_convert, mock_get_schema):
        mock_get_schema.return_value = {"inputs": [], "outputs": []}

        PluginCanvasService._get_schema(SPACE_ID, identity("p_builtin"))

        mock_convert.assert_not_called()
        assert mock_get_schema.call_args.kwargs["source_key"] is None
