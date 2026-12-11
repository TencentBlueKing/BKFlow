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

def _split_comma_values(value):
    """把逗号分隔的值拆成列表。

    - 字符串按逗号切分，逐项去空白、丢掉空项
    - 已经是列表时逐项处理（列表里的字符串同样按逗号切分）
    - 其它类型原样返回，交给字段自己做类型校验
    """
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return value
    items = []
    for item in value:
        if isinstance(item, str):
            items.extend([part.strip() for part in item.split(",") if part.strip()])
        else:
            items.append(item)
    return items


class SpaceScopedSerializer(serializers.Serializer):
    """
    带 space_id 的序列化器基类。
    """

    space_id = serializers.IntegerField(help_text=_("空间ID"))


class CommaSeparatedListField(serializers.ListField):
    """逗号分隔的多值字段。

    - 传 `choices`：逐项校验枚举值（子字段为 ChoiceField）
    - 不传 `choices`：只做拆分，不校验取值
    """

    def __init__(self, choices=None, **kwargs):
        if choices is not None:
            kwargs.setdefault("child", serializers.ChoiceField(choices=choices))
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        return super().to_internal_value(_split_comma_values(data))


class CommaSeparatedIdListField(serializers.CharField):
    """
    逗号分隔的主键 id 列表
    """

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        ids = []
        for part in _split_comma_values(value):
            if not part.lstrip("-").isdigit():
                raise serializers.ValidationError(f"目录 id {part} 不是合法的整数")
            ids.append(int(part))
        if not ids:
            raise serializers.ValidationError("至少要传一个目录 id")
        return list(dict.fromkeys(ids))


class SourceKeyNormalizedMixin:
    """
    对外统一用「来源匹配键」（`builtin` / `bk_plugin` / api 的来源 key），而库里
    builtin / bk_plugin 的 source_key 恒为空串，所以这里翻译回去
    """

    def validate(self, attrs):
        from bkflow.plugin_catalog.services.source_group_service import SourceGroupService

        attrs["source_key"] = SourceGroupService.normalize_source_key(
            attrs["plugin_type"], attrs.get("source_key", "")
        )
        return attrs
