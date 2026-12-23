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
from rest_framework import serializers

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.apigw.serializers.task import CreateTaskWithoutTemplateSerializer
from bkflow.bk_plugin.models import BKPluginAuthorization
from bkflow.constants import TaskTriggerMethod
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.exceptions import PluginUnAuthorization
from bkflow.plugin.services.open_plugin_snapshot import OpenPluginSnapshotService
from bkflow.space.models import Space


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def create_task_without_template(request, space_id):
    data = json.loads(request.body)
    ser = CreateTaskWithoutTemplateSerializer(data=data)
    ser.is_valid(raise_exception=True)

    try:
        BKPluginAuthorization.objects.check_pipeline_tree_authorization(ser.validated_data["pipeline_tree"], space_id)
    except PluginUnAuthorization as e:
        raise serializers.ValidationError(str(e))

    create_task_data = dict(ser.validated_data)
    create_task_data["space_id"] = space_id
    create_task_data["tenant_id"] = Space.objects.get(id=space_id).tenant_id
    create_task_data["trigger_method"] = TaskTriggerMethod.api.name
    DEFAULT_NOTIFY_CONFIG = {
        "notify_type": {"fail": [], "success": []},
        "notify_receivers": {"more_receiver": "", "receiver_group": []},
    }
    notify_config = create_task_data.pop("notify_config", {}) or DEFAULT_NOTIFY_CONFIG
    create_task_data.setdefault("extra_info", {}).update({"notify_config": notify_config})

    # 将credentials放入extra_info的custom_context中，以便通过TaskContext和parent_data.inputs获取
    # custom_context用于统一管理自定义上下文数据
    credentials = ser.data.get("credentials", {})
    if credentials:
        create_task_data.setdefault("extra_info", {}).setdefault("custom_context", {})["credentials"] = credentials

    # 将custom_span_attributes放入extra_info的custom_context中，以便通过TaskContext和parent_data.inputs获取
    # 用于传递到节点Span中
    custom_span_attributes = ser.data.get("custom_span_attributes", {})
    if custom_span_attributes:
        create_task_data.setdefault("extra_info", {}).setdefault("custom_context", {})[
            "custom_span_attributes"
        ] = custom_span_attributes

    create_task_data["extra_info"] = OpenPluginSnapshotService.prepare_task_extra_info(
        space_id=int(space_id),
        pipeline_tree=create_task_data["pipeline_tree"],
        extra_info=create_task_data.get("extra_info"),
        username=request.user.username,
        scope_type=create_task_data.get("scope_type"),
        scope_id=create_task_data.get("scope_value"),
    )

    client = TaskComponentClient(space_id=space_id)
    result = client.create_task(create_task_data)
    return result
