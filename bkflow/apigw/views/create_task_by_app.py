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
from django.utils.translation import gettext_lazy as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from webhook.signals import event_broadcast_signal

from bkflow.apigw.decorators import check_template_bk_app_code, return_json_response
from bkflow.apigw.serializers.task import CreateTaskByAppSerializer
from bkflow.apigw.utils import global_task_result
from bkflow.constants import TaskTriggerMethod, WebhookEventType
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.exceptions import ValidationError
from bkflow.plugin.services.open_plugin_snapshot import OpenPluginSnapshotService
from bkflow.space.models import Space
from bkflow.template.tenant import get_task_notify_config, get_template_read_pipeline_tree
from bkflow.utils.tenant import resolve_internal_tenant_id, resolve_task_tenant_id
from bkflow.utils.trace import CallFrom, trace_view


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@trace_view(attr_keys=["template_id"], call_from=CallFrom.APIGW.value)
@return_json_response
@check_template_bk_app_code
def create_task_by_app(request, template_id):
    """
    通过 bk_app_code 权限校验创建任务
    请求方的 bk_app_code 需要与模板绑定的 bk_app_code 一致
    创建者从网关认证的用户信息中获取
    """
    data = json.loads(request.body)
    # 使用装饰器中的 template_id
    data["template_id"] = int(template_id)
    ser = CreateTaskByAppSerializer(data=data)
    ser.is_valid(raise_exception=True)

    # template 和 space_id 已经在装饰器中挂载到 request 上
    template = request.template
    space_id = request.space_id

    # 模板仅存在草稿版本、没有正式版本时不允许创建任务
    if not template.has_published_version():
        raise ValidationError(_("模版没有正式版本，不允许创建任务"))
    if settings.ENABLE_MULTI_TENANT_MODE:
        pipeline_tree = get_template_read_pipeline_tree(template, resolve_internal_tenant_id(request))
    else:
        pipeline_tree = template.pipeline_tree

    create_task_data = dict(ser.data)
    # 从网关认证的用户信息中获取创建者
    create_task_data["creator"] = request.user.username
    create_task_data["scope_type"] = template.scope_type
    create_task_data["scope_value"] = template.scope_value
    create_task_data["space_id"] = space_id
    create_task_data["pipeline_tree"] = pipeline_tree
    create_task_data["trigger_method"] = TaskTriggerMethod.api.name
    space = Space.objects.get(id=space_id)
    create_task_data["tenant_id"] = resolve_task_tenant_id(request, space)
    create_task_data.setdefault("extra_info", {}).update(
        {"notify_config": get_task_notify_config(template, create_task_data["tenant_id"])}
    )
    create_task_data["extra_info"]["template_version"] = template.version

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
        pipeline_tree=pipeline_tree,
        extra_info=create_task_data.get("extra_info"),
        username=request.user.username,
        scope_type=template.scope_type,
        scope_id=template.scope_value,
        tenant_id=create_task_data.get("tenant_id"),
    )

    client = TaskComponentClient(space_id=space_id, tenant_id=resolve_internal_tenant_id(request))
    result = global_task_result(request, client.create_task(create_task_data))

    if result.get("result") is not True or not isinstance(result.get("data"), dict):
        return result

    task_data = result["data"]
    task_tenant_id = create_task_data.get("tenant_id")
    extra_info = {
        "task_id": task_data["id"],
        "task_name": task_data["name"],
        "template_id": task_data["template_id"],
        "parameters": task_data["parameters"],
        "trigger_source": TaskTriggerMethod.api.name,
    }
    if settings.ENABLE_MULTI_TENANT_MODE:
        extra_info.update({"space_id": int(space_id), "tenant_id": task_tenant_id})
    from bkflow.utils.webhook import build_task_event_scopes

    event_broadcast_signal.send(
        sender=WebhookEventType.TASK_CREATE.value,
        scopes=build_task_event_scopes(
            int(space_id), task_tenant_id, template_id=task_data.get("template_id")
        ),
        extra_info=extra_info,
    )
    return result
