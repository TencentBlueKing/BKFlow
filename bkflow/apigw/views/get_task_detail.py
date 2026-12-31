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
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from bkflow.apigw.decorators import check_jwt_and_space, is_global_gateway_request, return_json_response
from bkflow.apigw.utils import global_task_result
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.template.models import Template
from bkflow.utils.tenant import resolve_internal_tenant_id
from bkflow.utils.webhook import get_webhook_delivery_history_by_delivery_id


@login_exempt
@csrf_exempt
@require_GET
@apigw_require
@return_json_response
@check_jwt_and_space
def get_task_detail(request, space_id, task_id):
    tenant_id = resolve_internal_tenant_id(request)
    client_kwargs = {"space_id": space_id}
    if tenant_id:
        client_kwargs["tenant_id"] = tenant_id
    client = TaskComponentClient(**client_kwargs)
    result = client.get_task_detail(task_id)
    if not isinstance(result, dict) or not result.get("result"):
        if is_global_gateway_request(request):
            return global_task_result(request, result)
        result = result if isinstance(result, dict) else {}
        return {"result": False, "data": {}, "code": 500, "message": result.get("message", "Failed to get task detail")}
    template_id = result["data"].get("template_id")
    if settings.ENABLE_MULTI_TENANT_MODE:
        result["data"]["webhook_delivery_history"] = get_webhook_delivery_history_by_delivery_id(
            str(task_id), space_id=space_id, template_id=template_id
        )
    else:
        result["data"]["webhook_delivery_history"] = get_webhook_delivery_history_by_delivery_id(str(task_id))
    template = Template.objects.filter(id=template_id, space_id=space_id).first() if template_id else None
    result["data"]["template_name"] = template.name if template else ""
    return result
