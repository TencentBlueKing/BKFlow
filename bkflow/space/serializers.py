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

import logging

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from bkflow.exceptions import ValidationError
from bkflow.space.configs import SpaceConfigHandler, SpaceConfigValueType
from bkflow.space.models import CredentialScope, Space, SpaceConfig
from bkflow.utils.tenant import TenantIDField, get_request_tenant_id

logger = logging.getLogger(__name__)


class SpaceSerializer(serializers.ModelSerializer):
    create_at = serializers.DateTimeField(format="%Y-%m-%d %H:%M:%S%z", read_only=True)
    update_at = serializers.DateTimeField(format="%Y-%m-%d %H:%M:%S%z", read_only=True)
    platform_url = serializers.URLField(help_text=_("平台地址"), required=True, max_length=128)
    tenant_id = TenantIDField(required=False)
    tenant_mode = serializers.ChoiceField(choices=["single", "global"], required=False, allow_null=True)

    def validate(self, attrs):
        if settings.ENABLE_MULTI_TENANT_MODE:
            tenant_id = get_request_tenant_id(self.context.get("request"))
            if attrs.get("tenant_id", tenant_id) != tenant_id:
                raise serializers.ValidationError("空间租户必须与当前身份一致")
            if self.instance and self.instance.tenant_id != tenant_id:
                raise serializers.ValidationError("不允许修改其他租户的空间")
            if not self.instance:
                attrs["tenant_id"] = tenant_id
        tenant_mode = attrs.get("tenant_mode")
        if self.instance:
            if tenant_mode is not None and tenant_mode != (self.instance.tenant_mode or "single"):
                raise serializers.ValidationError({"tenant_mode": "不允许修改空间租户模式"})
            attrs.pop("tenant_mode", None)
            if self.instance.tenant_mode == "global" and "app_code" in attrs:
                if attrs["app_code"] != self.instance.app_code:
                    raise serializers.ValidationError({"app_code": "不允许更换全租户空间的绑定应用"})
                attrs.pop("app_code")
            if self.instance.tenant_mode == "global" and "tenant_id" in attrs:
                if attrs["tenant_id"] != self.instance.tenant_id:
                    raise serializers.ValidationError({"tenant_id": "不允许修改全租户空间归属"})
        else:
            tenant_mode = tenant_mode or "single"
            if tenant_mode == "global" and not settings.ENABLE_MULTI_TENANT_MODE:
                raise serializers.ValidationError({"tenant_id": "关闭多租户时不支持创建全租户空间"})
            attrs["tenant_mode"] = tenant_mode
        return attrs

    class Meta:
        model = Space
        fields = "__all__"


class SpaceConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = SpaceConfig
        fields = "__all__"

    def get_fields(self):
        fields = super().get_fields()
        # 创建时允许写入 space_id；更新时只能使用数据库对象上的空间，禁止改挂配置。
        if self.instance is not None:
            fields["space_id"].read_only = True
        return fields

    def validate(self, attrs):
        try:
            SpaceConfigHandler.validate(
                attrs["name"],
                attrs["text_value"] if attrs["value_type"] == SpaceConfigValueType.TEXT.value else attrs["json_value"],
            )
        except ValidationError as e:
            raise serializers.ValidationError(e)
        if attrs.get("name") == "superusers":
            space_id = attrs.get("space_id") or getattr(self.instance, "space_id", None)
            if settings.ENABLE_MULTI_TENANT_MODE and space_id:
                from bkflow.space.tenant import validate_global_space_superusers

                space = Space.objects.filter(id=space_id).only("tenant_mode").first()
                if space is not None and space.tenant_mode == "global":
                    try:
                        validate_global_space_superusers(attrs.get("json_value"))
                    except ValidationError as e:
                        raise serializers.ValidationError({"json_value": str(e)})
        return attrs


class SpaceConfigBaseQuerySerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))


class CredentialScopeSerializer(serializers.ModelSerializer):
    """凭证作用域序列化器"""

    class Meta:
        model = CredentialScope
        fields = ["scope_type", "scope_value"]


class CredentialBaseQuerySerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))


class SpaceConfigBatchApplySerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))
    configs = serializers.DictField(help_text=_("空间配置"))

    def validate_configs(self, configs):
        try:
            SpaceConfigHandler.validate_configs(configs)
        except ValidationError as e:
            logger.exception(f"[validate_configs] error: {e}")
            raise serializers.ValidationError(e.message)

        # 批量入口不处理 REF 类型配置，避免只更新 Interface 而漏掉引擎同步
        for name in configs:
            if SpaceConfigHandler.get_config(name).value_type == SpaceConfigValueType.REF.value:
                raise serializers.ValidationError(_("批量应用暂不支持引用类型配置: {name}").format(name=name))
        return configs


class SpaceConfigVerifySerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))
    name = serializers.CharField(help_text=_("配置项名称"))
    value = serializers.JSONField(help_text=_("待验证的配置值"), required=False)
    params = serializers.DictField(help_text=_("验证参数"), required=False, default=dict)


class SpaceOpenPluginListQuerySerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))
    source_key = serializers.CharField(help_text=_("开放插件来源标识"), required=False, allow_blank=False)


class SpaceOpenPluginToggleSerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))
    source_key = serializers.CharField(help_text=_("开放插件来源标识"))
    plugin_id = serializers.CharField(help_text=_("开放插件ID"))
    enabled = serializers.BooleanField(help_text=_("是否开启"))


class SpaceOpenPluginBulkActionSerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))
    source_key = serializers.CharField(help_text=_("开放插件来源标识"), required=False, allow_blank=False)


class SpaceOpenPluginDisableSourceSerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))
    source_key = serializers.CharField(help_text=_("开放插件来源标识"))


class SpacePluginConfigQuerySerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"))
    config_name = serializers.CharField(help_text=_("配置名称，仅支持 space_plugin_config"))

    def validate_config_name(self, value):
        from bkflow.space.configs import SpacePluginConfig

        if value != SpacePluginConfig.name:
            raise serializers.ValidationError(_("只能查询空间插件配置"))
        return value
