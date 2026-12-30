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
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from webhook.signals import event_broadcast_signal

from bkflow.ai_decision.inference import available as ai_decision_available
from bkflow.bk_plugin.models import BKPluginAuthorization
from bkflow.constants import (
    MAX_LEN_OF_TEMPLATE_NAME,
    DraftOperation,
    TemplateOperationSource,
    TemplateOperationType,
    ValidateType,
    WebhookEventType,
)
from bkflow.exceptions import ValidationError
from bkflow.label.models import Label, TemplateLabelRelation
from bkflow.permission.models import TEMPLATE_PERMISSION_TYPE
from bkflow.permission.services import iter_user_grants
from bkflow.pipeline_validate.handler import ValidatorHandler
from bkflow.pipeline_web.preview_base import PipelineTemplateWebPreviewer
from bkflow.plugin.services.open_plugin_snapshot import OpenPluginSnapshotService
from bkflow.plugin_catalog.models import TemplatePluginReferenceRole
from bkflow.plugin_catalog.services.plugin_guard_service import PluginGuardService
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.space.configs import (
    FlowVersioning,
    GatewayExpressionConfig,
    TemplateTriggerConfig,
)
from bkflow.space.models import Space, SpaceConfig
from bkflow.template.models import (
    Template,
    TemplateMockData,
    TemplateMockScheme,
    TemplateOperationRecord,
    TemplateSnapshot,
    Trigger,
)
from bkflow.template.serializers.trigger import TriggerSerializer
from bkflow.template.tenant import (
    get_deleted_subprocess_ids,
    get_template_read_pipeline_tree,
    is_shared_system_template,
    resolve_template_tenant_id,
    validate_template_references,
)
from bkflow.template.utils import (
    send_callback,
    validate_pipeline_tree_gateway_expression,
)
from bkflow.utils.pipeline import (
    build_default_pipeline_tree,
    replace_subprocess_version,
)
from bkflow.utils.version import bump_custom
from bkflow.utils.webhook import (
    apply_webhook_configs,
    build_template_event_scopes,
    clear_scope_webhooks,
    get_webhook_configs,
)

logger = logging.getLogger("root")


class BaseTemplateSerializer(serializers.ModelSerializer):
    create_at = serializers.DateTimeField(format="%Y-%m-%d %H:%M:%S%z")
    update_at = serializers.DateTimeField(format="%Y-%m-%d %H:%M:%S%z")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if settings.ENABLE_MULTI_TENANT_MODE:
            data["tenant_id"] = instance.tenant_id
        return data

    class Meta:
        model = Template
        fields = (
            "id",
            "name",
            "creator",
            "create_at",
            "updated_by",
            "update_at",
            "snapshot_id",
            "scope_type",
            "scope_value",
            "source",
            "is_enabled",
            "version",
            "space_id",
        )


class AdminTemplateSerializer(BaseTemplateSerializer):
    class Meta(BaseTemplateSerializer.Meta):
        fields = BaseTemplateSerializer.Meta.fields + (
            "notify_config",
            "subprocess_info",
        )


class TemplateSerializer(serializers.ModelSerializer):
    pipeline_tree = serializers.JSONField(required=True)

    snapshot_id = serializers.IntegerField(help_text=_("快照ID"), required=False, read_only=True)
    notify_config = serializers.JSONField(help_text=_("配置"), required=False)
    version = serializers.CharField(help_text=_("版本"), read_only=True)
    desc = serializers.CharField(help_text=_("流程说明"), required=False, allow_blank=True, allow_null=True)
    triggers = TriggerSerializer(many=True, required=True, allow_null=True)
    subprocess_info = serializers.JSONField(help_text=_("子流程信息"), read_only=True)
    labels = serializers.ListField(help_text=_("标签"), child=serializers.IntegerField(), required=False)
    webhook_configs = serializers.JSONField(help_text="webhook配置", required=False)
    enable_webhook = serializers.BooleanField(help_text="是否启用webhook", required=False)
    # 草稿记录达到最大数量时如何操作
    draft_operation = serializers.CharField(help_text="草稿操作", required=False, allow_blank=True, allow_null=True)

    def validate_space_id(self, space_id):
        if not Space.objects.filter(id=space_id).exists():
            raise serializers.ValidationError(_("创建失败，对应的空间不存在"))

        return space_id

    def validate_triggers(self, triggers):
        request = self.context.get("request")
        if request.method == "POST":
            space_id = self.initial_data.get("space_id")
        else:
            space_id = self.instance.space_id
        periodic_triggers = [trigger for trigger in triggers if trigger.get("type") == Trigger.TYPE_PERIODIC]
        if len(periodic_triggers) > 1 and SpaceConfig.get_config(space_id, TemplateTriggerConfig.name) == "false":
            raise serializers.ValidationError(_("参数校验失败，该流程只允许有一个定时触发器！"))
        return triggers

    @staticmethod
    def _build_open_plugin_extra_info(
        space_id, pipeline_tree, extra_info, username, scope_type, scope_id, tenant_id=None
    ):
        """写入开放插件引用快照和 schema 快照。"""
        reference_snapshot = OpenPluginSnapshotService.build_reference_snapshot(
            space_id=space_id, pipeline_tree=pipeline_tree
        )
        try:
            schema_snapshot = OpenPluginSnapshotService.build_schema_snapshot(
                space_id=space_id,
                pipeline_tree=pipeline_tree,
                username=username,
                scope_type=scope_type,
                scope_id=scope_id,
                tenant_id=tenant_id,
            )
        except ValueError as e:
            raise serializers.ValidationError(str(e))
        return OpenPluginSnapshotService.merge_snapshots(
            extra_info, reference_snapshot, schema_snapshot=schema_snapshot
        )

    def validate_pipeline_tree(self, pipeline_tree):
        # 校验树的合法性

        if self.context["request"].method == "POST":
            space_id = self.initial_data.get("space_id")
            scope_type = self.initial_data.get("scope_type")
            scope_value = self.initial_data.get("scope_value")
        else:
            space_id = getattr(self.instance, "space_id", None)
            scope_type = getattr(self.instance, "scope_type", None)
            scope_value = getattr(self.instance, "scope_value", None)

        try:
            if not SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true":
                ValidatorHandler.validate(pipeline_tree, validate_type=ValidateType.TEMPLATE)
        except Exception as e:
            logger.exception(f"TemplateSerializer pipeline validate error, err = {e}")
            raise serializers.ValidationError(_(f"参数校验失败，pipeline校验不通过, err={e}"))

        try:
            space_gateway_expression = SpaceConfig.get_config(space_id, GatewayExpressionConfig.name)
            validate_pipeline_tree_gateway_expression(pipeline_tree, space_gateway_expression)
        except ValidationError as e:
            raise serializers.ValidationError(_(f"参数校验失败，pipeline网关表达式校验不通过, err={e}"))

        template_id = getattr(self.instance, "id", None)
        data = PipelineTemplateWebPreviewer.is_circular_reference(
            pipeline_tree, template_id, space_id, scope_type, scope_value
        )
        if data["has_cycle"]:
            raise serializers.ValidationError(
                _(f"更新失败，子流程节点【{data['node_name']}】引用的模板 {data['template_id']} 与当前流程存在循环引用")
            )

        if space_id:
            #  流程保存拦截：管理侧是否允许使用的下架插件校验
            PluginGuardService.check_newly_added_offline_plugins(
                space_id=space_id,
                pipeline_tree=pipeline_tree,
                baseline_pipeline_tree=self._get_baseline_pipeline_tree(),
            )
            OpenPluginSnapshotService.validate_pipeline_tree(space_id=space_id, pipeline_tree=pipeline_tree)
        reference_tenant_id = (
            resolve_template_tenant_id(self.context.get("request"), space_id)
            if settings.ENABLE_MULTI_TENANT_MODE and space_id
            else None
        )
        validate_template_references(space_id, pipeline_tree, tenant_id=reference_tenant_id)

        return pipeline_tree

    def _get_baseline_pipeline_tree(self):
        """保存前的基线流程树：更新草稿时取当前草稿快照，从已发布版本编辑时取当前发布版本；
        新建流程没有基线（None），此时所有节点都视为新增。
        具体取法见 `Template.get_baseline_pipeline_tree()`。"""
        instance = getattr(self, "instance", None)
        if instance is None:
            return None
        return instance.get_baseline_pipeline_tree()

    @transaction.atomic()
    def create(self, validated_data):
        pipeline_tree = validated_data.pop("pipeline_tree", None)
        username = self.context["request"].user.username
        space_id = validated_data.get("space_id") or self.initial_data.get("space_id")
        if space_id is not None:
            validated_data["space_id"] = space_id
        validated_data["tenant_id"] = resolve_template_tenant_id(self.context.get("request"), space_id)
        validated_data["extra_info"] = self._build_open_plugin_extra_info(
            space_id=space_id,
            pipeline_tree=pipeline_tree,
            extra_info=validated_data.get("extra_info"),
            username=username,
            scope_type=validated_data.get("scope_type") or self.initial_data.get("scope_type"),
            scope_id=validated_data.get("scope_value") or self.initial_data.get("scope_value"),
            tenant_id=validated_data["tenant_id"],
        )
        if SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true":
            snapshot = TemplateSnapshot.create_unpublished_snapshot(pipeline_tree, username, draft=True)
            reference_role = TemplatePluginReferenceRole.DRAFT
        else:
            snapshot = TemplateSnapshot.create_snapshot(pipeline_tree, username, "1.0.0")
            reference_role = TemplatePluginReferenceRole.PUBLISHED
        validated_data["snapshot_id"] = snapshot.id
        validated_data.pop("triggers", None)
        validated_data.pop("labels", None)
        validated_data.pop("webhook_configs", None)
        validated_data.pop("enable_webhook", None)
        validated_data.pop("notify_config", None)
        template = super().create(validated_data)

        snapshot.template_id = template.id
        snapshot.save(update_fields=["template_id"])

        create_extra_info = {"template_id": template.id}
        create_tenant_id = template.tenant_id or validated_data.get("tenant_id")
        if settings.ENABLE_MULTI_TENANT_MODE:
            create_extra_info.update({"space_id": template.space_id, "tenant_id": create_tenant_id})
        # 插件引用重算：与流程写入同事务（create 已带 @transaction.atomic），
        # 避免"流程保存成功但引用统计没更新"
        PluginReferenceService.rebuild_template_references(
            space_id=space_id,
            template_id=template.id,
            role=reference_role,
            pipeline_tree=pipeline_tree,
        )
        event_broadcast_signal.send(
            sender=WebhookEventType.TEMPLATE_CREATE.value,
            scopes=build_template_event_scopes(template.space_id, create_tenant_id, template.id, template=template),
            extra_info=create_extra_info,
        )
        return template

    def _sync_template_labels(self, template_id, label_ids):
        """
        创建或更新模板时同步模板标签数据
        """
        label_ids = list(set(label_ids))
        if not Label.objects.check_label_ids(label_ids):
            message = _("流程保存失败: 流程设置的标签不存在, 请检查配置后重试")
            logger.error(message)
            raise serializers.ValidationError(message)
        try:
            TemplateLabelRelation.objects.set_labels(template_id, label_ids)
        except Exception as e:
            logger.error(f"TemplateLabelRelation set_labels error: {e}")
            raise serializers.ValidationError(_("流程保存失败: 标签设置失败, 请检查配置后重试"))

    @staticmethod
    def check_plugin_authorization(pipeline_tree, space_id):
        # 检查新建任务的流程中是否有未二次授权的蓝鲸插件
        try:
            exist_code_list = [
                node["component"]["data"]["plugin_code"]["value"]
                for node in pipeline_tree["activities"].values()
                if node["type"] == "ServiceActivity" and node["component"].get("data", {}).get("plugin_code")
            ]
            BKPluginAuthorization.objects.batch_check_authorization(exist_code_list, str(space_id))
        except Exception as e:
            logger.exception(f"TemplateSerializer plugin authorization error, err = {e}")
            raise serializers.ValidationError(detail={"msg": (f"保存失败,{e}")})

    @transaction.atomic()
    def update(self, instance, validated_data):
        # TODO: 需要校验哪些字段是不可以更新的
        pipeline_tree = validated_data.pop("pipeline_tree", None)
        template_labels = validated_data.pop("labels", None)
        self.check_plugin_authorization(pipeline_tree, instance.space_id)
        pre_pipeline_tree = instance.get_detail_pipeline_tree()
        username = self.context["request"].user.username
        validated_data["extra_info"] = self._build_open_plugin_extra_info(
            space_id=instance.space_id,
            pipeline_tree=pipeline_tree,
            extra_info=validated_data.get("extra_info", instance.extra_info),
            username=username,
            scope_type=validated_data.get("scope_type", instance.scope_type),
            scope_id=validated_data.get("scope_value", instance.scope_value),
            tenant_id=resolve_template_tenant_id(self.context.get("request"), instance.space_id),
        )
        if SpaceConfig.get_config(space_id=instance.space_id, config_name=FlowVersioning.name) == "true":
            draft_desc = f"基于v{instance.version}" if instance.version else None
            snapshot_obj = TemplateSnapshot.objects.filter(template_id=instance.id, draft=True, is_deleted=False)
            if snapshot_obj.count() >= settings.MAX_TEMPLATE_DRAFT_COUNT:
                draft_operation = validated_data.get("draft_operation")
                if draft_operation == DraftOperation.CLEAR_KEEP_LATEST:
                    # 清空草稿，再建新草稿
                    TemplateSnapshot.objects.filter(template_id=instance.id, draft=True).delete()
                else:
                    # 默认 delete_oldest：删除最旧的一条草稿，再创建新草稿
                    oldest_snapshot = snapshot_obj.order_by("id").first()
                    if oldest_snapshot is not None:
                        oldest_snapshot.delete()
            snapshot = TemplateSnapshot.create_unpublished_snapshot(
                pipeline_tree, username, draft=True, template_id=instance.id, desc=draft_desc
            )
            # 判断下此时是否发布过（是否有正式版本），没有的话需要将流程的数据修改为最新的草稿
            if not instance.has_published_version():
                instance.snapshot_id = snapshot.id

            reference_role = TemplatePluginReferenceRole.DRAFT
        else:
            if instance.snapshot_version is None:
                current_version = "1.0.0"
            else:
                current_version = bump_custom(instance.snapshot_version)
            snapshot = TemplateSnapshot.create_snapshot(pipeline_tree, username, current_version)
            instance.snapshot_id = snapshot.id
            snapshot.template_id = instance.id
            snapshot.save(update_fields=["template_id"])
            reference_role = TemplatePluginReferenceRole.PUBLISHED
        if instance.snapshot_id == snapshot.id:
            instance = super().update(instance, validated_data)
        else:
            # 只新增草稿时不覆盖或重建当前发布版的引用。
            fields = {field.name for field in instance._meta.concrete_fields}.intersection(validated_data)
            for name in fields:
                setattr(instance, name, validated_data[name])
            instance.save(update_fields=fields | {"update_at"})

        # 插件引用重算：与流程写入同事务，避免"流程保存成功但引用统计没更新"
        PluginReferenceService.rebuild_template_references(
            space_id=instance.space_id,
            template_id=instance.id,
            role=reference_role,
            pipeline_tree=pipeline_tree,
        )

        if template_labels is not None:
            self._sync_template_labels(instance.id, template_labels)
        # 批量修改流程绑定的触发器:
        try:
            Trigger.objects.compare_constants(
                pre_pipeline_tree.get("constants", {}),
                pipeline_tree.get("constants", {}),
                validated_data.get("triggers"),
            )
            Trigger.objects.batch_modify_triggers(instance, validated_data["triggers"], username)
        except Exception as e:
            logger.exception(f"Triggers update or create failed,{e}")
            raise serializers.ValidationError(detail={"msg": f"更新失败,{e}"})

        enable_webhook = validated_data.get("enable_webhook")
        webhook_configs = validated_data.get("webhook_configs", [])
        if enable_webhook is True and webhook_configs:
            apply_result = apply_webhook_configs(webhook_configs, str(instance.id))
            if not apply_result["result"]:
                message = apply_result["message"]
                logger.error(message)
                raise serializers.ValidationError(message)
        elif enable_webhook is False:
            clear_scope_webhooks([str(instance.id)])

        send_callback(instance.space_id, "template", instance.build_callback_data(operate_type="update"))
        update_extra_info = {"template_id": instance.id}
        update_tenant_id = instance.tenant_id or resolve_template_tenant_id(
            self.context.get("request"), instance.space_id
        )
        if settings.ENABLE_MULTI_TENANT_MODE:
            update_extra_info.update(
                {"space_id": instance.space_id, "tenant_id": update_tenant_id}
            )
        event_broadcast_signal.send(
            sender=WebhookEventType.TEMPLATE_UPDATE.value,
            scopes=build_template_event_scopes(
                instance.space_id, update_tenant_id, instance.id, template=instance
            ),
            extra_info=update_extra_info,
        )
        return instance

    def get_current_user_auth(self, instance):
        if (self.context["request"].user.is_superuser and settings.BLOCK_ADMIN_PERMISSION is False) or getattr(
            self.context["request"], "is_space_superuser", False
        ):
            return TEMPLATE_PERMISSION_TYPE
        username = self.context["request"].user.username
        permissions = iter_user_grants(
            instance.space_id,
            username,
            [("SCOPE", f"{instance.scope_type}_{instance.scope_value}"), ("TEMPLATE", instance.id)],
            request=self.context.get("request"),
        )
        return list({grant.permission_type for grant in permissions})

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        tenant_id = None
        if settings.ENABLE_MULTI_TENANT_MODE and request is not None:
            try:
                from bkflow.utils.tenant import resolve_internal_tenant_id

                tenant_id = resolve_internal_tenant_id(request)
            except Exception:
                tenant_id = None
        shared_readonly = (
            settings.ENABLE_MULTI_TENANT_MODE
            and tenant_id is not None
            and is_shared_system_template(instance)
            and instance.tenant_id != tenant_id
        )
        if shared_readonly:
            pre_pipeline_tree = get_template_read_pipeline_tree(instance, tenant_id)
            data["triggers"] = []
            data["webhook_configs"] = []
            data["enable_webhook"] = False
            data.pop("extra_info", None)
            data.pop("notify_config", None)
        else:
            triggers = Trigger.objects.filter(template_id=instance.id, is_deleted=False)
            data["triggers"] = TriggerSerializer(triggers, many=True).data
            webhook_configs = get_webhook_configs(scope_code=str(instance.id))
            data["webhook_configs"] = webhook_configs
            data["enable_webhook"] = True if webhook_configs else False
        data["auth"] = self.get_current_user_auth(instance)
        if not shared_readonly:
            pre_pipeline_tree = data["pipeline_tree"]
        flow_version_config = (
            SpaceConfig.get_config(space_id=instance.space_id, config_name=FlowVersioning.name) == "true"
        )

        if not pre_pipeline_tree:
            pre_pipeline_tree = build_default_pipeline_tree("empty")
        pre_pipeline_tree = replace_subprocess_version(pre_pipeline_tree, flow_version_config)

        data["ai_decision_available"] = ai_decision_available()
        data["pipeline_tree"] = pre_pipeline_tree
        templates_labels = TemplateLabelRelation.objects.fetch_labels(instance.id)
        data["labels"] = templates_labels
        return data

    class Meta:
        model = Template
        fields = "__all__"
        read_only_fields = ("id", "space_id", "snapshot_id", "tenant_id")


class TemplateDetailTreeField(serializers.JSONField):
    """仅在输出时兼容软删除引用，输入仍由 validate_pipeline_tree 严格校验。"""

    def get_attribute(self, instance):
        return instance.get_detail_pipeline_tree()


class TemplateDetailSerializer(TemplateSerializer):
    """详情及保存草稿后的响应都可能读取含失效引用的已发布版本。"""

    pipeline_tree = TemplateDetailTreeField(required=True)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["deleted_subprocess_ids"] = get_deleted_subprocess_ids(instance.space_id, data["pipeline_tree"])
        return data


class DrawPipelineSerializer(serializers.Serializer):
    pipeline_tree = serializers.JSONField(help_text=_("pipeline tree"), required=True)
    canvas_width = serializers.IntegerField(help_text=_("画布宽度"), required=False)
    activity_size = serializers.ListField(
        child=serializers.IntegerField(), min_length=2, max_length=2, help_text=_("任务节点尺寸"), required=False
    )
    event_size = serializers.ListField(
        child=serializers.IntegerField(), min_length=2, max_length=2, help_text=_("事件节点尺寸"), required=False
    )
    gateway_size = serializers.ListField(
        child=serializers.IntegerField(), min_length=2, max_length=2, help_text=_("网关节点尺寸"), required=False
    )
    start = serializers.ListField(
        child=serializers.IntegerField(), min_length=2, max_length=2, help_text=_("画布起始坐标"), required=False
    )


class TemplateOperationRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = TemplateOperationRecord
        exclude = ["extra_info"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["operate_type_name"] = TemplateOperationType[instance.operate_type].value if instance.operate_type else ""
        data["operate_source_name"] = (
            TemplateOperationSource[instance.operate_source].value if instance.operate_source else ""
        )
        data["version"] = instance.extra_info.get("version")
        return data


class TemplateBatchDeleteSerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"), required=True)
    template_ids = serializers.ListField(help_text=_("模板ID列表"), required=False, child=serializers.IntegerField())
    is_full = serializers.BooleanField(help_text=_("是否全量删除"), required=False, default=False)


class TemplateMockDataSerializer(serializers.ModelSerializer):
    class Meta:
        model = TemplateMockData
        fields = "__all__"
        read_only_fields = ("id", "space_id", "template_id")


class TemplateMockSchemeSerializer(serializers.ModelSerializer):
    class Meta:
        model = TemplateMockScheme
        fields = "__all__"

    def get_fields(self):
        fields = super().get_fields()
        # 更新期禁止通过请求体改写 space_id/template_id 归属。
        if self.instance is not None:
            fields["space_id"].read_only = True
            fields["template_id"].read_only = True
        return fields


class TemplateMockDataListSerializer(serializers.Serializer):
    result = serializers.BooleanField(help_text="请求结果")
    message = serializers.CharField(help_text="请求结果失败时返回信息", default="")
    data = TemplateMockDataSerializer(many=True, help_text="mock数据列表", default=[])


class TemplateMockCreateNodeDataSerializer(serializers.Serializer):
    name = serializers.CharField(help_text=_("mock数据名称"), required=True)
    data = serializers.JSONField(help_text=_("mock数据"), required=True)
    is_default = serializers.BooleanField(help_text=_("是否为默认mock数据"), required=False, default=False)
    id = serializers.IntegerField(help_text=_("mock数据ID"), required=False)


class TemplateMockDataBatchCreateSerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"), required=True)
    template_id = serializers.IntegerField(help_text=_("模板ID"), required=True)
    data = serializers.DictField(
        child=TemplateMockCreateNodeDataSerializer(many=True, help_text=_("mock数据列表"), required=True)
    )


class TemplateMockDataQuerySerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"), required=True)
    template_id = serializers.IntegerField(help_text=_("模板ID"), required=True)
    node_id = serializers.CharField(help_text=_("节点ID"), required=False)


class TemplateRelatedResourceSerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text=_("空间ID"), required=True)
    template_id = serializers.IntegerField(help_text=_("模板ID"), required=True)


class PreviewTaskTreeSerializer(serializers.Serializer):
    appoint_node_ids = serializers.ListSerializer(
        child=serializers.CharField(help_text=_("节点ID")), help_text=_("包含的节点ID列表"), default=[]
    )
    is_all_nodes = serializers.BooleanField(required=False, default=False, help_text=_("preview是否需要过滤节点"))
    version = serializers.CharField(help_text=_("版本号"), required=False)
    is_draft = serializers.BooleanField(help_text=_("是否为草稿"), required=False, default=False)


class TemplateCopySerializer(serializers.Serializer):
    template_id = serializers.IntegerField(help_text=_("模板ID"), required=True)
    name = serializers.CharField(help_text=_("模版名称"), max_length=MAX_LEN_OF_TEMPLATE_NAME, required=False)
    desc = serializers.CharField(help_text=_("描述"), max_length=256, required=False, allow_blank=True)
    space_id = serializers.IntegerField(help_text=_("空间ID"), required=True)
    copy_subprocess = serializers.BooleanField(help_text=_("是否复制子流程"), required=False, default=False)


class TemplateReleaseSerializer(serializers.Serializer):
    force = serializers.BooleanField(help_text=_("是否强制发布"), required=False, default=False)
    version = serializers.CharField(help_text=_("版本号"), required=True)
    desc = serializers.CharField(help_text=_("描述"), required=False, allow_blank=True)


class TemplateRollbackSerializer(serializers.Serializer):
    version = serializers.CharField(help_text=_("需要回滚的版本号"), required=True)


class TemplateSnapshotSerializer(serializers.ModelSerializer):
    create_time = serializers.DateTimeField(format="%Y-%m-%d %H:%M:%S%z")
    update_time = serializers.DateTimeField(format="%Y-%m-%d %H:%M:%S%z")

    class Meta:
        model = TemplateSnapshot
        fields = [
            "id",
            "create_time",
            "update_time",
            "version",
            "template_id",
            "desc",
            "draft",
            "auto_save",
            "creator",
            "operator",
            "md5sum",
        ]


class TemplateUpdateLabelSerializer(serializers.Serializer):
    label_ids = serializers.ListField(help_text=_("标签ID列表"), required=True, child=serializers.IntegerField())


class WebhookConfigQuerySerializer(serializers.Serializer):
    method = serializers.CharField(help_text=_("webhook method"), max_length=255, required=True)
    endpoint = serializers.URLField(help_text=_("webhook endpoint"), max_length=255, required=True)
    headers = serializers.JSONField(help_text=_("webhook headers"), required=False)
    authorization = serializers.JSONField(help_text=_("webhook authorization"), required=False)


class TemplatePrepareExtraInfoSerializer(serializers.Serializer):
    space_id = serializers.IntegerField(required=True, help_text=_("空间ID"))
    pipeline_tree = serializers.JSONField(required=True, help_text=_("流程树"))
    extra_info = serializers.JSONField(required=False, allow_null=True, help_text=_("已有扩展信息"))
    username = serializers.CharField(required=False, allow_blank=True, allow_null=True, help_text=_("操作人"))
    scope_type = serializers.CharField(required=False, allow_blank=True, allow_null=True, help_text=_("作用域类型"))
    scope_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, help_text=_("作用域ID"))
    tenant_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, help_text=_("任务租户"))
