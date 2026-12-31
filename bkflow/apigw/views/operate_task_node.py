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
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.apigw.serializers.task import (
    OpenPluginCallbackSerializer,
    OperateTaskNodeSerializer,
)
from bkflow.apigw.utils import global_task_result, validate_global_node_operation
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.utils.tenant import ensure_operator_identity, resolve_internal_tenant_id
from bkflow.utils.trace import CallFrom, append_attributes, start_trace


def _build_open_plugin_callback_payload(data):
    callback_payload = {
        "open_plugin_run_id": data["open_plugin_run_id"],
        "status": data["status"],
    }
    for key in ("outputs", "error_message", "truncated", "truncated_fields", "_callback_token"):
        if key in data:
            callback_payload[key] = data[key]
    return callback_payload


def _is_open_plugin_callback_request(operation, request):
    return operation == "callback" and bool(request.META.get("HTTP_X_CALLBACK_TOKEN"))


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@return_json_response
@check_jwt_and_space
def operate_task_node(request, space_id, task_id, node_id, operation):
    data = json.loads(request.body)
    is_open_plugin_callback = _is_open_plugin_callback_request(operation, request)
    if is_open_plugin_callback:
        ser = OpenPluginCallbackSerializer(data=data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
    else:
        ser = OperateTaskNodeSerializer(data=data)
        ser.is_valid(raise_exception=True)
        ensure_operator_identity(request, ser.validated_data["operator"], space_id)
        validate_global_node_operation(request, operation)

    with start_trace(
        "operate_task_node_interface",
        True,
        space_id=space_id,
        task_id=task_id,
        node_id=node_id,
        call_from=CallFrom.APIGW.value,
    ):
        append_attributes({"operation": operation})
        client = TaskComponentClient(space_id=space_id, tenant_id=resolve_internal_tenant_id(request))
        forward_task_id = int(task_id) if is_open_plugin_callback else task_id
        if is_open_plugin_callback:
            data["_callback_token"] = request.META.get("HTTP_X_CALLBACK_TOKEN", "")
            data = {"operator": "system", "data": _build_open_plugin_callback_payload(data)}
        result = client.node_operate(forward_task_id, node_id, operation, data)
        if is_open_plugin_callback:
            return result
        return global_task_result(request, result)
