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
See the License for the specific language governing permissions and limitations under the License.

We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from bkflow.plugin_catalog.constants import DEFAULT_ORDERING_FIELD
from bkflow.plugin_catalog.models import PluginCatalogStatus, PluginType
from bkflow.plugin_catalog.serializers.base import (
    CommaSeparatedListField,
    SpaceScopedSerializer,
)


class PluginListQuerySerializer(SpaceScopedSerializer):
    """插件列表查询参数。数组型参数统一用逗号分隔：`?status=enable,disabled`。"""

    directory_id = CommaSeparatedListField(
        required=False,
        default=list,
        help_text=_(
            "目录筛选，多值用逗号分隔的字符串（多值 OR；不是 JSON 数组）："
            "all(全部) / recommend(空间推荐) / uncategorized(未分类) / 具体目录 id；"
            "具体目录会自动包含其二级子目录"
        ),
    )
    recommended = serializers.BooleanField(
        required=False,
        allow_null=True,
        default=None,
        help_text=_(
            "是否只返回空间推荐的插件；只有传 true 才过滤，不传或传 false 都表示不限。"
            "与 directory_id 是两个独立维度，可叠加：recommended=true + directory_id=<具体目录>"
        ),
    )
    status = CommaSeparatedListField(
        choices=[status for status, _label in PluginCatalogStatus.CHOICES] + ["all"],
        required=False,
        default=list,
        help_text=_(
            "状态筛选，多值用逗号分隔的字符串（不是 JSON 数组）；不传或传 all = 全部。all 不能与其他状态混传"
        ),
    )
    plugin_type = CommaSeparatedListField(
        choices=[plugin_type for plugin_type, _label in PluginType.CHOICES],
        required=False,
        default=list,
        help_text=_("插件类型筛选，多值用逗号分隔的字符串（不是 JSON 数组）；多值 OR"),
    )
    source_key = CommaSeparatedListField(
        child=serializers.CharField(),
        required=False,
        default=list,
        help_text=_(
            "来源筛选，多值用逗号分隔的字符串（不是 JSON 数组）；多值 OR。取值同来源分组接口返回的来源 id"
        ),
    )
    keyword = CommaSeparatedListField(
        child=serializers.CharField(),
        required=False,
        default=list,
        help_text=_(
            "关键词筛选，多值用逗号分隔的字符串（不是 JSON 数组）；"
            "多值 OR，匹配插件名称 / 插件描述 / 最近修改人"
        ),
    )
    ordering = serializers.ChoiceField(
        choices=[
            # 默认排序：推荐项整体在前，组内按最近更新时间倒序
            "recommend",
            f"-{DEFAULT_ORDERING_FIELD}",
            DEFAULT_ORDERING_FIELD,
            "-ref_count",
            "ref_count",
            "plugin_name",
            "-plugin_name",
        ],
        required=False,
        default="recommend",
        help_text=_(
            "排序方式：recommend(默认，推荐项在前、组内按最近更新倒序) / "
            "-update_at、update_at(最近更新) / -ref_count、ref_count(引用数) / "
            "plugin_name、-plugin_name(名称)"
        ),
    )
    page = serializers.IntegerField(required=False, default=1, min_value=1)
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, max_value=200)

    def validate_status(self, value):
        # `all` 表示"全部"，不能与其他状态混传（混传语义无意义且容易误用）
        if "all" in value and len(value) > 1:
            raise serializers.ValidationError("status=all 不能与其他状态同时传入")
        return value


class PluginUpdateSerializer(SpaceScopedSerializer):
    """编辑单条插件（目录 + 推荐），两个字段均为可选，只提交的字段才会被改写。"""

    directory_id = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    recommended = serializers.BooleanField(required=False)


class PluginDisableReasonBaseSerializer(SpaceScopedSerializer):
    """
    未启用原因 + 建议替换插件。
    """

    disable_reason = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        max_length=200,
        help_text=_(
            "未启用原因，选填：管理员停用时填用户填写的原因；"
            "审核不通过时填固定文案「审核不通过」。不填时前端统一显示「该插件已被空间管理停用」"
        ),
    )
    replace_plugin_id = serializers.IntegerField(required=False, allow_null=True)


class PluginStatusUpdateSerializer(PluginDisableReasonBaseSerializer):
    """更新单个插件的状态（状态流转时还能改目录 / 未启用原因）。"""

    status = serializers.ChoiceField(choices=[s for s, _label in PluginCatalogStatus.CHOICES])
    target_directory_id = serializers.CharField(required=False, allow_null=True, allow_blank=True)

    def validate(self, attrs):
        if attrs["status"] == PluginCatalogStatus.ENABLE and "target_directory_id" not in self.initial_data:
            raise serializers.ValidationError("启用插件需要指定 target_directory_id（可为空表示未分类）")
        return attrs


class PluginDisableReasonSerializer(PluginDisableReasonBaseSerializer):
    """编辑未启用配置（未启用原因 + 建议替换插件），仅「未启用」态可改。"""


class PluginReferenceListQuerySerializer(SpaceScopedSerializer):
    """插件被哪些流程引用的列表查询参数。"""

    scope = serializers.ChoiceField(choices=["all", "published", "draft"], required=False, default="all")
    keyword = serializers.CharField(required=False, allow_blank=True, default="")
    ordering = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text=_(
            "排序：maintainer / -maintainer（按维护人）；`-` 前缀为降序。"
            "不传则按最近更新倒序。不支持的字段回落到默认顺序"
        ),
    )
    page = serializers.IntegerField(required=False, default=1, min_value=1)
    page_size = serializers.IntegerField(required=False, default=10, min_value=1, max_value=200)


class PluginBatchCategorySerializer(SpaceScopedSerializer):
    """批量修改一批插件的归属目录。"""

    ids = serializers.ListField(child=serializers.IntegerField(), min_length=1)
    directory_id = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class PluginBatchStatusSerializer(SpaceScopedSerializer):
    """批量更新一批插件的状态。"""

    ids = serializers.ListField(child=serializers.IntegerField(), min_length=1)
    status = serializers.ChoiceField(choices=[s for s, _label in PluginCatalogStatus.CHOICES])


class PluginAiClassifySerializer(SpaceScopedSerializer):
    """AI 分类建议的入参：单个或多个插件条目 id。"""

    ids = serializers.ListField(child=serializers.IntegerField(), min_length=1, help_text=_("插件条目 id 列表"))
