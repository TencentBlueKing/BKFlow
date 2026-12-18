"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND,
either express or implied. See the License for the
specific language governing permissions and limitations under the License.

We undertake not to change the open source license (MIT license) applicable

to the current version of the project delivered to anyone in the future.
"""

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from bkflow.plugin_catalog.models import PluginType
from bkflow.plugin_catalog.serializers.base import (
    SourceKeyNormalizedMixin,
    SpaceScopedSerializer,
)
from bkflow.plugin_catalog.services.canvas_service import PluginCanvasService


class PluginPickerQuerySerializer(SpaceScopedSerializer):
    """
    画布统一选择列表入参。
    """

    directory_id = serializers.CharField(
        help_text=_("all/recommend/uncategorized/具体目录id（含子级）"), required=False, default="all"
    )
    plugin_type = serializers.ChoiceField(
        choices=["all", PluginType.BUILTIN, PluginType.BK_PLUGIN, PluginType.API],
        required=False,
        default="all",
        help_text=_("插件类型筛选，与管理侧三类型枚举一致"),
    )
    keyword = serializers.CharField(help_text=_("模糊匹配插件名称/插件编码"), required=False, allow_blank=True, default="")
    ordering = serializers.ChoiceField(
        choices=list(PluginCanvasService.ORDERING_CHOICES),
        required=False,
        default="recommend",
        help_text=_(
            "recommend(默认，推荐优先)/-publish_time/publish_time/plugin_name/-plugin_name/-usage_count/usage_count"
        ),
    )
    page = serializers.IntegerField(required=False, default=1, min_value=1)
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, max_value=200)


class PluginIdentityBaseSerializer(SourceKeyNormalizedMixin, serializers.Serializer):
    """
    插件身份：来源类型 + 来源 key + 插件 code。
    """

    plugin_type = serializers.ChoiceField(choices=[p for p, _label in PluginType.CHOICES])
    source_key = serializers.CharField(required=False, allow_blank=True, default="")
    plugin_code = serializers.CharField()


class PluginIdentitySerializer(PluginIdentityBaseSerializer):
    """
    插件身份 + 版本（画布节点引用插件时用）。
    """

    plugin_version = serializers.CharField(required=False, allow_blank=True, default="")


class PluginStatusQuerySerializer(SpaceScopedSerializer):
    """
    批量查询插件当前状态：节点配置面板打开时一次性查出画布内所有节点的插件状态。
    """

    items = PluginIdentitySerializer(many=True, help_text=_("画布内节点引用的插件身份列表"))


class PluginVersionsQuerySerializer(SpaceScopedSerializer, PluginIdentityBaseSerializer):
    """插件可选版本列表。

    builtin/bk_plugin 的 source_key 恒为空串，无法放进 URL 路径段，
    因此用 query 参数形式传插件身份。
    """


class PluginVersionDiffSerializer(SpaceScopedSerializer):
    """版本切换/换插件的参数差异计算。"""

    from_plugin = PluginIdentitySerializer()
    to_plugin = PluginIdentitySerializer()
    current_inputs = serializers.DictField(required=False, default=dict)
