"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from bkflow.plugin_catalog.serializers.canvas import (
    PluginPickerQuerySerializer,
    PluginStatusQuerySerializer,
    PluginVersionDiffSerializer,
    PluginVersionsQuerySerializer,
)
from bkflow.plugin_catalog.serializers.plugins import (
    PluginAiClassifySerializer,
    PluginBatchCategorySerializer,
    PluginBatchStatusSerializer,
    PluginDisableReasonSerializer,
    PluginListQuerySerializer,
    PluginReferenceListQuerySerializer,
    PluginStatusUpdateSerializer,
    PluginUpdateSerializer,
)
from bkflow.plugin_catalog.serializers.directory import (
    DirectoryDeleteSerializer,
    DirectoryManageSaveSerializer,
)
from bkflow.plugin_catalog.serializers.strategy import StrategySaveSerializer

SPACE_ID = 1


class TestPluginListQuerySerializer:
    """插件列表入参解析：多值参数是逗号分隔的字符串，不是 JSON 数组。"""

    def test_directory_id_is_comma_separated(self):
        ser = PluginListQuerySerializer(data={"space_id": SPACE_ID, "directory_id": "1,3"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["directory_id"] == ["1", "3"]

    def test_directory_id_defaults_to_empty(self):
        ser = PluginListQuerySerializer(data={"space_id": SPACE_ID})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["directory_id"] == []

    def test_recommended_true(self):
        ser = PluginListQuerySerializer(data={"space_id": SPACE_ID, "recommended": "true"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["recommended"] is True

    def test_recommended_false(self):
        ser = PluginListQuerySerializer(data={"space_id": SPACE_ID, "recommended": "false"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["recommended"] is False

    def test_recommended_defaults_to_none(self):
        """不传时是 None（不限），不能是 False（否则普通列表会只剩未推荐插件）。"""
        ser = PluginListQuerySerializer(data={"space_id": SPACE_ID})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["recommended"] is None

    def test_status_is_comma_separated(self):
        ser = PluginListQuerySerializer(data={"space_id": SPACE_ID, "status": "enable,disabled"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["status"] == ["enable", "disabled"]

    def test_status_all_cannot_mix_with_others(self):
        ser = PluginListQuerySerializer(data={"space_id": SPACE_ID, "status": "all,enable"})

        assert not ser.is_valid()
        assert "status" in ser.errors

    def test_keyword_is_comma_separated(self):
        ser = PluginListQuerySerializer(data={"space_id": SPACE_ID, "keyword": "通知,执行"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["keyword"] == ["通知", "执行"]

    def test_space_id_is_required(self):
        ser = PluginListQuerySerializer(data={})

        assert not ser.is_valid()
        assert "space_id" in ser.errors


class TestPluginDisableReasonSerializer:
    """编辑未启用配置入参：原因字段名是 disable_reason。"""

    def test_disable_reason_is_parsed(self):
        ser = PluginDisableReasonSerializer(data={"space_id": SPACE_ID, "disable_reason": "已停用的原因"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["disable_reason"] == "已停用的原因"

    def test_legacy_reason_field_is_ignored(self):
        """旧字段名 reason 不再被识别（DRF 忽略未知字段）。"""
        ser = PluginDisableReasonSerializer(data={"space_id": SPACE_ID, "reason": "旧字段"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["disable_reason"] == ""

    def test_replace_plugin_id_defaults_to_none(self):
        """不传建议替换插件时不改动（字段不进 validated_data，下游用 .get() 兜底为 None）。"""
        ser = PluginDisableReasonSerializer(data={"space_id": SPACE_ID, "disable_reason": "原因"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data.get("replace_plugin_id") is None

    def test_replace_plugin_id_accepts_null(self):
        ser = PluginDisableReasonSerializer(
            data={"space_id": SPACE_ID, "disable_reason": "原因", "replace_plugin_id": None}
        )

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["replace_plugin_id"] is None

    def test_replace_plugin_id_rejects_blank_string(self):
        """空串不是「不传」：不选建议替换插件时直接不传该字段（或传 null）。"""
        ser = PluginDisableReasonSerializer(
            data={"space_id": SPACE_ID, "disable_reason": "原因", "replace_plugin_id": ""}
        )

        assert not ser.is_valid()
        assert "replace_plugin_id" in ser.errors

    def test_replace_plugin_id_accepts_integer(self):
        ser = PluginDisableReasonSerializer(
            data={"space_id": SPACE_ID, "disable_reason": "原因", "replace_plugin_id": 12}
        )

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["replace_plugin_id"] == 12


ALL_SERIALIZERS = [
    PluginListQuerySerializer,
    PluginUpdateSerializer,
    PluginStatusUpdateSerializer,
    PluginReferenceListQuerySerializer,
    PluginDisableReasonSerializer,
    PluginBatchCategorySerializer,
    PluginBatchStatusSerializer,
    PluginAiClassifySerializer,
    DirectoryManageSaveSerializer,
    DirectoryDeleteSerializer,
    StrategySaveSerializer,
    PluginPickerQuerySerializer,
    PluginStatusQuerySerializer,
    PluginVersionsQuerySerializer,
    PluginVersionDiffSerializer,
]


class TestSpaceIdInheritance:
    """所有插件管理 serializer 的 space_id 都来自同一个基类，不各处抄一遍。"""

    def test_all_have_required_space_id(self):
        for serializer_class in ALL_SERIALIZERS:
            fields = serializer_class().fields
            assert "space_id" in fields, serializer_class.__name__
            assert fields["space_id"].required is True, serializer_class.__name__

    def test_space_id_appears_once(self):
        """space_id 只能有一个定义（子类重复定义会把父类的悄悄覆盖掉）。"""
        for serializer_class in ALL_SERIALIZERS:
            names = list(serializer_class().fields)
            assert names.count("space_id") == 1, serializer_class.__name__


class TestDirectoryDeleteSerializer:
    """删除目录入参：逗号分隔的目录 id 列表（预览与执行删除共用这一套参数）。"""

    def test_directory_ids_is_comma_separated_ids(self):
        ser = DirectoryDeleteSerializer(data={"space_id": SPACE_ID, "directory_ids": "12,15"})

        assert ser.is_valid(), ser.errors
        assert ser.validated_data["directory_ids"] == [12, 15]

    def test_directory_ids_rejects_non_integer(self):
        ser = DirectoryDeleteSerializer(data={"space_id": SPACE_ID, "directory_ids": "12,abc"})

        assert not ser.is_valid()
        assert "directory_ids" in ser.errors

    def test_directory_ids_requires_at_least_one(self):
        ser = DirectoryDeleteSerializer(data={"space_id": SPACE_ID, "directory_ids": ""})

        assert not ser.is_valid()
        assert "directory_ids" in ser.errors
