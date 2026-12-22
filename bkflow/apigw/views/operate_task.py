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
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from webhook.signals import event_broadcast_signal

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.apigw.serializers.task import (
    OperateTaskSerializer,
    UpdateTaskLabelsSerializer,
)
from bkflow.constants import OPERATE_EVENT_MAP
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.utils.tenant import ensure_operator_identity, resolve_internal_tenant_id
from bkflow.utils.trace import CallFrom, append_attributes, start_trace


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def operate_task(request, space_id, task_id, operation):
    data = json.loads(request.body)
    ser = OperateTaskSerializer(data=data)
    ser.is_valid(raise_exception=True)
    ensure_operator_identity(request, ser.validated_data["operator"], space_id)
    with start_trace(
        "operate_task_interface", True, space_id=space_id, task_id=task_id, call_from=CallFrom.APIGW.value
    ):
        append_attributes({"operation": operation})
        tenant_id = resolve_internal_tenant_id(request)
        client = TaskComponentClient(space_id=space_id, tenant_id=tenant_id)
        attribution_data = {}
        if settings.ENABLE_MULTI_TENANT_MODE:
            attribution = client.resolve_task_attribution(task_id, space_id=space_id, tenant_id=tenant_id)
            if isinstance(attribution, dict) and isinstance(attribution.get("data"), dict):
                attribution_data = attribution["data"]
        result = client.operate_task(task_id, operation, data=ser.data)

        if operation in ["pause", "resume", "revoke"]:
            extra_info = {"task_id": task_id, "operation": operation, "username": request.user.username}
            template_id = None
            event_tenant_id = tenant_id
            if settings.ENABLE_MULTI_TENANT_MODE:
                template_id = attribution_data.get("template_id")
                event_tenant_id = attribution_data.get("tenant_id") or tenant_id
                extra_info["space_id"] = int(space_id)
                extra_info["tenant_id"] = event_tenant_id
                if template_id is not None:
                    extra_info["template_id"] = template_id
            from bkflow.utils.webhook import build_task_event_scopes

            event_broadcast_signal.send(
                sender=OPERATE_EVENT_MAP[operation],
                scopes=build_task_event_scopes(int(space_id), event_tenant_id, template_id=template_id),
                extra_info=extra_info,
            )
        return result


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def update_task_labels(request, space_id, task_id):
    data = json.loads(request.body or "{}")
    ser = UpdateTaskLabelsSerializer(data=data, context={"space_id": int(space_id)})
    ser.is_valid(raise_exception=True)

    client = TaskComponentClient(space_id=space_id, tenant_id=resolve_internal_tenant_id(request))
    return client.update_labels(task_id, data={**ser.data, "space_id": space_id})
