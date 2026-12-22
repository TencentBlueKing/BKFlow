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
import logging

from apigw_manager.apigw.decorators import apigw_require
from blueapps.account.decorators import login_exempt
from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from webhook.signals import event_broadcast_signal

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.constants import (
    TemplateOperationSource,
    TemplateOperationType,
    WebhookEventType,
)
from bkflow.exceptions import ValidationError
from bkflow.plugin_catalog.models import TemplatePluginReferenceRole
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.space.configs import FlowVersioning
from bkflow.space.models import SpaceConfig
from bkflow.template.models import Template, TemplateOperationRecord, TemplateSnapshot
from bkflow.template.serializers.template import TemplateReleaseSerializer
from bkflow.template.tenant import ensure_template_writable, resolve_template_tenant_id
from bkflow.utils import err_code
from bkflow.utils.tenant import ensure_operator_identity, resolve_internal_tenant_id
from bkflow.utils.version import bump_custom

logger = logging.getLogger("root")


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def release_template(request, space_id, template_id):
    ensure_operator_identity(request, request.user.username, space_id)
    data = json.loads(request.body)
    try:
        instance = Template.objects.get(id=template_id, space_id=space_id)
    except Template.DoesNotExist:
        return JsonResponse({"result": False, "message": "Template not found"})
    ensure_template_writable(instance, resolve_internal_tenant_id(request))

    if SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) != "true":
        return JsonResponse({"result": False, "message": "当前空间未开启版本管理，无法发布模板", "code": err_code.VALIDATION_ERROR.code})

    ser = TemplateReleaseSerializer(data=data)
    ser.is_valid(raise_exception=True)

    new_version = ser.validated_data["version"]
    if TemplateSnapshot.objects.filter(template_id=instance.id, version=new_version).exists():
        return JsonResponse({"result": False, "message": "版本已存在", "code": err_code.VALIDATION_ERROR.code})

    try:
        bump_custom(new_version, instance.version)
    except ValueError as e:
        logger.error(str(e))
        return JsonResponse({"result": False, "message": f"版本号不符合规范: {str(e)}", "code": err_code.VALIDATION_ERROR.code})

    try:
        with transaction.atomic():
            data = {"username": request.user.username, "is_validate": True, **ser.validated_data}
            snapshot = instance.release_template(data)
            instance.snapshot_id = snapshot.id
            instance.save()
            # 插件引用重算：发布后线上版(role=published)的引用按新发布的这棵树全量重算
            PluginReferenceService.rebuild_template_references(
                space_id=space_id,
                template_id=instance.id,
                role=TemplatePluginReferenceRole.PUBLISHED,
                pipeline_tree=snapshot.data,
            )
    except ValidationError as e:
        return JsonResponse({"result": False, "message": str(e), "code": err_code.VALIDATION_ERROR.code})

    TemplateOperationRecord.objects.create(
        operate_source=TemplateOperationSource.app.name,
        operate_type=TemplateOperationType.release.name,
        instance_id=instance.id,
        operator=request.user.username,
        extra_info={"version": new_version},
    )

    extra_info = {
        "template_id": template_id,
        "version": new_version,
        "username": request.user.username,
    }
    template_tenant_id = instance.tenant_id or resolve_template_tenant_id(request, space_id)
    if settings.ENABLE_MULTI_TENANT_MODE:
        extra_info.update(
            {"space_id": int(space_id), "tenant_id": template_tenant_id, "template_id": template_id}
        )
    from bkflow.utils.webhook import build_template_event_scopes

    event_broadcast_signal.send(
        sender=WebhookEventType.TEMPLATE_RELEASE.value,
        scopes=build_template_event_scopes(int(space_id), template_tenant_id, template_id),
        extra_info=extra_info,
    )

    return JsonResponse({"result": True, "data": instance.to_json(), "code": err_code.SUCCESS.code})
