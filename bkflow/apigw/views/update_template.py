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

import json

from apigw_manager.apigw.decorators import apigw_require
from blueapps.account.decorators import login_exempt
from django.conf import settings
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.apigw.exceptions import UpdateTemplateException
from bkflow.apigw.serializers.template import (
    UpdateTemplateLabelsSerializer,
    UpdateTemplateSerializer,
)
from bkflow.constants import (
    DraftOperation,
    TemplateOperationSource,
    TemplateOperationType,
)
from bkflow.exceptions import ValidationError
from bkflow.label.models import Label, TemplateLabelRelation
from bkflow.label.serializers import LabelSerializer
from bkflow.plugin_catalog.models import TemplatePluginReferenceRole
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.space.configs import FlowVersioning
from bkflow.space.models import SpaceConfig
from bkflow.template.models import (
    Template,
    TemplateOperationRecord,
    TemplateSnapshot,
    Trigger,
)
from bkflow.template.serializers.trigger import TriggerSerializer
from bkflow.template.tenant import ensure_template_writable
from bkflow.utils import err_code
from bkflow.utils.canvas import OperateType
from bkflow.utils.pipeline import replace_pipeline_tree_node_ids
from bkflow.utils.tenant import ensure_operator_identity
from bkflow.utils.version import bump_custom
from bkflow.utils.webhook import apply_webhook_configs, clear_scope_webhooks


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def update_template(request, space_id, template_id):
    data = json.loads(request.body)

    ser = UpdateTemplateSerializer(
        data=data, context={"request": request, "space_id": int(space_id), "template_id": int(template_id)}
    )

    try:
        ser.is_valid(raise_exception=True)
    except Exception as e:
        raise ValidationError(e)

    validated_data_dict = dict(ser.data)

    auto_release = validated_data_dict.pop("auto_release", False)
    version = validated_data_dict.pop("version", None)
    triggers = validated_data_dict.pop("triggers", None)

    pipeline_tree = validated_data_dict.pop("pipeline_tree", None)
    if pipeline_tree:
        replace_pipeline_tree_node_ids(pipeline_tree, OperateType.CREATE_TEMPLATE.value)

    label_ids = validated_data_dict.pop("label_ids", None)
    if label_ids is not None:
        label_ids = list(set(label_ids))

    validated_data_dict["updated_by"] = validated_data_dict.pop("operator", None) or request.user.username
    ensure_operator_identity(request, validated_data_dict["updated_by"], space_id)
    with transaction.atomic():
        try:
            template = Template.objects.get(id=template_id, space_id=space_id, is_deleted=False)
        except Template.DoesNotExist:
            raise UpdateTemplateException(_(f"模板不存在，template_id:{template_id}"))
        from bkflow.utils.tenant import resolve_internal_tenant_id

        ensure_template_writable(template, resolve_internal_tenant_id(request))

        # 添加更新记录
        TemplateOperationRecord.objects.create(
            operate_source=TemplateOperationSource.api.name,
            operate_type=TemplateOperationType.update.name,
            instance_id=template.id,
            operator=validated_data_dict["updated_by"],
        )

        if pipeline_tree:
            if SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true":
                draft_desc = f"基于v{template.version}" if template.version else None
                snapshot_obj = TemplateSnapshot.objects.filter(template_id=template.id, draft=True)
                if snapshot_obj.count() >= settings.MAX_TEMPLATE_DRAFT_COUNT:
                    draft_operation = validated_data_dict.get("draft_operation")
                    if draft_operation == DraftOperation.CLEAR_KEEP_LATEST:
                        TemplateSnapshot.objects.filter(template_id=template.id, draft=True).delete()
                    else:  # 默认 delete_oldest：删除最旧的一条草稿，再创建新草稿
                        oldest_snapshot = snapshot_obj.order_by("id").first()
                        if oldest_snapshot is not None:
                            oldest_snapshot.delete()
                snapshot = TemplateSnapshot.create_unpublished_snapshot(
                    pipeline_tree,
                    validated_data_dict["updated_by"],
                    draft=True,
                    template_id=template.id,
                    desc=draft_desc,
                )
                if not template.has_published_version():
                    validated_data_dict["snapshot_id"] = snapshot.id

                # 插件引用重算：草稿(role=draft)
                PluginReferenceService.rebuild_template_references(
                    space_id=space_id,
                    template_id=template.id,
                    role=TemplatePluginReferenceRole.DRAFT,
                    pipeline_tree=pipeline_tree,
                )
                if auto_release:
                    if version:
                        release_version = version
                    elif template.snapshot_version:
                        release_version = bump_custom(template.snapshot_version)
                    else:
                        release_version = "1.0.0"

                    if TemplateSnapshot.objects.filter(template_id=template.id, version=release_version).exists():
                        raise UpdateTemplateException(_(f"版本号已存在: {version}"))
                    try:
                        bump_custom(release_version, template.snapshot_version)
                    except Exception as e:
                        raise UpdateTemplateException(_(f"版本号不符合规范: {str(e)}"))

                    snapshot = template.release_template(
                        {
                            "version": release_version,
                            "username": validated_data_dict["updated_by"],
                            "is_validate": False,
                        }
                    )
                    validated_data_dict["snapshot_id"] = snapshot.id
                    # 插件引用重算：自动发布后线上版(role=published)
                    PluginReferenceService.rebuild_template_references(
                        space_id=space_id,
                        template_id=template.id,
                        role=TemplatePluginReferenceRole.PUBLISHED,
                        pipeline_tree=pipeline_tree,
                    )

                    # 添加发布记录
                    TemplateOperationRecord.objects.create(
                        operate_source=TemplateOperationSource.api.name,
                        operate_type=TemplateOperationType.release.name,
                        instance_id=template.id,
                        operator=validated_data_dict["updated_by"],
                        extra_info={"version": release_version},
                    )
            else:
                if not template.snapshot_version:
                    current_version = "1.0.0"
                else:
                    current_version = bump_custom(template.snapshot_version)
                snapshot = TemplateSnapshot.create_snapshot(
                    pipeline_tree, validated_data_dict["updated_by"], current_version
                )
                validated_data_dict["snapshot_id"] = snapshot.id
                snapshot.template_id = template.id
                snapshot.save(update_fields=["template_id"])

        for key, value in validated_data_dict.items():
            setattr(template, key, value)
        try:
            template.save()
        except Exception as e:
            raise UpdateTemplateException(_(f"保存模板失败，错误: {str(e)}"))

        # 批量修改流程绑定的触发器:
        try:
            if triggers is not None:
                Trigger.objects.compare_constants(
                    template.pipeline_tree.get("constants", {}),
                    (pipeline_tree or template.pipeline_tree).get("constants", {}),
                    triggers,
                )
                Trigger.objects.batch_modify_triggers(template, triggers, validated_data_dict["updated_by"])
        except Exception as e:
            raise UpdateTemplateException(_(f"更新失败，错误: {str(e)}"))

        enable_webhook = validated_data_dict.pop("enable_webhook", None)
        webhook_configs = validated_data_dict.pop("webhook_configs", [])
        if enable_webhook is True and webhook_configs:
            apply_result = apply_webhook_configs(webhook_configs, str(template.id))
            if not apply_result["result"]:
                message = apply_result["message"]
                raise UpdateTemplateException(_(f"保存模板失败，错误: {str(message)}"))
        elif enable_webhook is False:
            clear_scope_webhooks([str(template.id)])

        if label_ids is not None:
            TemplateLabelRelation.objects.set_labels(template.id, label_ids)

    template = Template.objects.get(id=template_id)

    resp_data = template.to_json()
    template_triggers = Trigger.objects.filter(template_id=template.id, is_deleted=False)
    resp_data["triggers"] = TriggerSerializer(template_triggers, many=True).data

    current_label_ids = list(
        TemplateLabelRelation.objects.filter(template_id=template.id).values_list("label_id", flat=True)
    )
    resp_data["labels"] = (
        LabelSerializer(Label.objects.filter(id__in=current_label_ids), many=True).data if current_label_ids else []
    )

    return {"result": True, "data": resp_data, "code": err_code.SUCCESS.code}


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def update_template_labels(request, space_id, template_id):
    data = json.loads(request.body or "{}")
    ser = UpdateTemplateLabelsSerializer(data=data, context={"space_id": int(space_id)})
    ser.is_valid(raise_exception=True)

    label_ids = list(set(ser.validated_data.get("label_ids", [])))

    with transaction.atomic():
        try:
            template = Template.objects.get(id=template_id, space_id=space_id, is_deleted=False)
        except Template.DoesNotExist:
            raise UpdateTemplateException(_(f"模板不存在，template_id:{template_id}"))
        from bkflow.utils.tenant import resolve_internal_tenant_id

        ensure_template_writable(template, resolve_internal_tenant_id(request))
        TemplateLabelRelation.objects.set_labels(template.id, label_ids)

    return {"result": True, "data": label_ids, "code": err_code.SUCCESS.code}
