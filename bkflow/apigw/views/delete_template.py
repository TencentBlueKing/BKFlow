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

from apigw_manager.apigw.decorators import apigw_require
from blueapps.account.decorators import login_exempt
from django.db import transaction
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.decision_table.models import DecisionTable
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.template.models import Template, TemplateReference, Trigger
from bkflow.template.tenant import ensure_template_writable
from bkflow.utils import err_code
from bkflow.utils.tenant import resolve_internal_tenant_id
from bkflow.utils.webhook import clear_scope_webhooks


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@return_json_response
@check_jwt_and_space
def delete_template(request, space_id, template_id):
    template = (
        Template.objects.filter(space_id=space_id, id=template_id)
        .only("is_deleted", "tenant_id", "space_id")
        .first()
    )
    if template is None:
        return {
            "result": False,
            "data": {},
            "code": err_code.VALIDATION_ERROR.code,
            "message": _("模板不存在或不属于当前空间"),
        }
    if template.is_deleted:
        return {"result": True, "data": {}, "code": err_code.SUCCESS.code}
    ensure_template_writable(template, resolve_internal_tenant_id(request))

    failed_data = {}
    decision_templates = DecisionTable.objects.filter(space_id=space_id, template_id=template_id, is_deleted=False)
    template_references = TemplateReference.objects.filter(subprocess_template_id=template_id)

    if decision_templates.exists():
        failed_data["decision_templates"] = list(decision_templates.values_list("id", flat=True))
    if template_references.exists():
        failed_data["parent_templates"] = list(template_references.values_list("root_template_id", flat=True))
    # 如果存在任何引用，返回错误信息
    if failed_data:
        return {
            "result": False,
            "data": failed_data,
            "code": err_code.VALIDATION_ERROR.code,
            "message": _("模板被引用，无法删除"),
        }

    # 如果没有引用，执行删除操作，统一事务控制
    with transaction.atomic():
        Template.objects.filter(space_id=space_id, id=template_id).update(is_deleted=True)
        # 流程删除后清理其插件引用记录
        PluginReferenceService.clear_template_references(space_id=space_id, template_ids=[template_id])
        trigger_ids = Trigger.objects.filter(template_id=template_id).values_list("id", flat=True)
        trigger_kwargs = {"space_id": space_id, "trigger_ids": list(trigger_ids)}
        if settings.ENABLE_MULTI_TENANT_MODE:
            trigger_kwargs["tenant_id"] = resolve_internal_tenant_id(request)
        Trigger.objects.batch_delete_by_ids(**trigger_kwargs)
        result = clear_scope_webhooks([str(template_id)])
        if not result.get("result"):
            raise Exception(result.get("message", "Failed to clear webhooks"))

    return {"result": True, "data": {}, "code": err_code.SUCCESS.code}
