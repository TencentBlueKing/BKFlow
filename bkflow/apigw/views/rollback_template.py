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
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.constants import TemplateOperationSource, TemplateOperationType
from bkflow.plugin_catalog.models import TemplatePluginReferenceRole
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.space.configs import FlowVersioning
from bkflow.space.models import SpaceConfig
from bkflow.template.models import Template, TemplateOperationRecord, TemplateSnapshot
from bkflow.template.serializers.template import TemplateRollbackSerializer
from bkflow.template.tenant import ensure_template_writable
from bkflow.utils import err_code
from bkflow.utils.tenant import ensure_operator_identity, resolve_internal_tenant_id

logger = logging.getLogger("root")


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def rollback_template(request, space_id, template_id):
    ensure_operator_identity(request, request.user.username, space_id)
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError as e:
        logger.error(f"[rollback_template] JSONDecodeError: {e}")
        return JsonResponse({"result": False, "message": "请求体不是有效的 JSON 格式", "code": err_code.VALIDATION_ERROR.code})

    try:
        instance = Template.objects.get(id=template_id, space_id=space_id)
    except Template.DoesNotExist:
        return JsonResponse({"result": False, "message": "Template not found", "code": err_code.VALIDATION_ERROR.code})
    ensure_template_writable(instance, resolve_internal_tenant_id(request))

    if SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) != "true":
        return JsonResponse({"result": False, "message": "当前空间未开启版本管理，无法回滚模板", "code": err_code.VALIDATION_ERROR.code})

    ser = TemplateRollbackSerializer(data=data)
    ser.is_valid(raise_exception=True)

    version = ser.validated_data["version"]

    try:
        snapshot = TemplateSnapshot.objects.get(template_id=instance.id, version=version)
    except TemplateSnapshot.DoesNotExist:
        return JsonResponse({"result": False, "message": f"版本 {version} 不存在", "code": err_code.VALIDATION_ERROR.code})

    TemplateSnapshot.create_unpublished_snapshot(
        pipeline_tree=snapshot.data,
        username=request.user.username,
        desc=f"基于v{version}",
        draft=True,
        template_id=instance.id,
    )

    # 回滚是把历史版本内容写回草稿，重算草稿(role=draft)的插件引用
    PluginReferenceService.rebuild_template_references(
        space_id=space_id,
        template_id=instance.id,
        role=TemplatePluginReferenceRole.DRAFT,
        pipeline_tree=snapshot.data,
    )

    TemplateOperationRecord.objects.create(
        operate_source=TemplateOperationSource.api.name,
        operate_type=TemplateOperationType.rollback.name,
        instance_id=instance.id,
        operator=request.user.username,
        extra_info={"version": version},
    )

    return JsonResponse({"result": True, "data": snapshot.data, "code": err_code.SUCCESS.code})
