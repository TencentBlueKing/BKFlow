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
from rest_framework.exceptions import PermissionDenied

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.apigw.serializers.template import BatchDeleteTemplateSerializer
from bkflow.decision_table.models import DecisionTable
from bkflow.label.models import TemplateLabelRelation
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.template.models import Template, TemplateReference, Trigger
from bkflow.template.tenant import writable_templates
from bkflow.utils import err_code
from bkflow.utils.tenant import resolve_internal_tenant_id
from bkflow.utils.webhook import clear_scope_webhooks


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def batch_delete_template(request, space_id):
    data = json.loads(request.body)
    ser = BatchDeleteTemplateSerializer(data=data)
    ser.is_valid(raise_exception=True)

    template_ids = ser.validated_data["template_ids"]

    # 先收敛出本空间且当前租户可写集合的模板 id，避免跨空间或跨租户误删
    tenant_id = resolve_internal_tenant_id(request)
    valid_qs = writable_templates(space_id, tenant_id).filter(id__in=template_ids)
    valid_ids = set(valid_qs.values_list("id", flat=True))
    invalid_ids = set(template_ids) - valid_ids
    if invalid_ids:
        return {
            "result": False,
            "data": {},
            "code": err_code.VALIDATION_ERROR.code,
            "message": _("模板不存在或不属于当前空间: {}").format(sorted(invalid_ids)),
        }

    failed_data = {}
    decision_templates = list(
        DecisionTable.objects.filter(template_id__in=valid_ids, space_id=space_id, is_deleted=False).values(
            "id", "name", "template_id"
        )
    )
    if decision_templates:
        decision_template_map = {}
        for dec in decision_templates:
            if dec["template_id"] not in decision_template_map:
                decision_template_map[dec["template_id"]] = []

            decision_template_map[dec["template_id"]].append({"id": dec["id"], "name": dec["name"]})
        if decision_template_map:
            failed_data["decision_info"] = decision_template_map

    template_references_obj = TemplateReference.objects.filter(subprocess_template_id__in=valid_ids)
    root_template_ids = list(template_references_obj.values_list("root_template_id", flat=True))
    template_references = template_references_obj.values("subprocess_template_id", "root_template_id")

    if template_references:
        sub_root_map = {}
        all_needed_template_ids = set(map(str, valid_ids)) | set(root_template_ids)
        # 父流程名称只取本空间的，避免越权泄露其它空间的模板名
        templates = Template.objects.filter(space_id=space_id, id__in=list(all_needed_template_ids), is_deleted=False)
        templates_map = {str(t.id): t.name for t in templates}

        for ref in template_references:
            template_key = ref["subprocess_template_id"]
            root_id = ref["root_template_id"]
            # 如果父流程也在删除列表中或父流程已经被删除了，则跳过
            if (int(root_id) in valid_ids) or (root_id not in templates_map):
                continue
            if template_key not in sub_root_map:
                sub_root_map[template_key] = []

            sub_root_map[template_key].append(
                {"root_template_id": root_id, "root_template_name": templates_map.get(str(root_id))}
            )
        if sub_root_map:
            failed_data["root_template_info"] = dict(sub_root_map)

    if failed_data:
        return {
            "result": False,
            "data": failed_data,
            "code": err_code.VALIDATION_ERROR.code,
            "message": _("模板被引用，无法删除"),
        }

    with transaction.atomic():
        if valid_qs.filter(id__in=valid_ids).update(is_deleted=True) != len(valid_ids):
            raise PermissionDenied(_("流程归属或状态已变更，请刷新后重试"))
        # 流程删除后清理其插件引用记录
        PluginReferenceService.clear_template_references(space_id=space_id, template_ids=valid_ids)
        clear_result = clear_scope_webhooks([str(tid) for tid in valid_ids])
        if not clear_result["result"]:
            message = clear_result["message"]
            raise Exception(message)
        trigger_ids = Trigger.objects.filter(space_id=space_id, template_id__in=valid_ids).values_list("id", flat=True)
        trigger_kwargs = {"space_id": space_id, "trigger_ids": list(trigger_ids)}
        if settings.ENABLE_MULTI_TENANT_MODE:
            trigger_kwargs["tenant_id"] = tenant_id
        Trigger.objects.batch_delete_by_ids(**trigger_kwargs)
        TemplateLabelRelation.objects.filter(template_id__in=valid_ids).delete()

    return {"result": True, "data": {}, "code": err_code.SUCCESS.code}
