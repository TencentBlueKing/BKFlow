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
from urllib.parse import urlparse

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import serializers

from bkflow.contrib.api.collections.itsm import BKItsmClient
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.space.tenant import ensure_space_tenant
from bkflow.utils.handlers import handle_api_error
from bkflow.utils.tenant import get_request_tenant_id
from packages.bkapi.bk_itsm4.shortcuts import get_client_by_username

logger = logging.getLogger("root")

# 审批状态对应审批结果value
TRANSITION_MAP = {True: "TONGYI", False: "JUJUE"}


class ITSMViewRequestSerializer(serializers.Serializer):
    space_id = serializers.IntegerField(help_text="空间ID")
    task_id = serializers.IntegerField(help_text="任务ID")
    node_id = serializers.CharField(help_text="节点ID")
    is_passed = serializers.BooleanField(help_text="是否通过")
    message = serializers.CharField(help_text="审批备注", allow_blank=True)


class ITSMViewResponse(serializers.Serializer):
    result = serializers.BooleanField(read_only=True, help_text="请求结果")
    message = serializers.CharField(read_only=True, help_text="请求结果失败时返回信息")


def _extract_output_value(node_outputs, key):
    """从节点输出列表中按 key 取 value，找不到时返回空字符串"""
    for node_output in node_outputs:
        if node_output.get("key") == key:
            return node_output.get("value", "")
    return ""


def _get_common_data(request):
    """
    审批接口的公共预处理：解析请求体、校验参数、拉取节点输出。

    返回 (error_response, serializer_data, node_outputs)：
    - 校验/查询失败时，error_response 为可直接返回的 JsonResponse；
      serializer_data / node_outputs 为 None。
    - 校验通过时，error_response 为 None。
    """
    try:
        data = json.loads(request.body)
    except (TypeError, ValueError):
        return JsonResponse({"result": False, "message": "请求体不是合法的 JSON"}), None, None

    # 由于序列化器 bool 字段会默认给值，所以需要提前在序列化器校验之前校验 is_passed
    if "is_passed" not in data:
        return JsonResponse({"result": False, "message": "is_passed 该字段是必填项"}), None, None

    serializer = ITSMViewRequestSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    serializer_data = serializer.data
    tenant_id = ensure_space_tenant(request, serializer_data["space_id"])

    # 判断是否是拒绝，如果是拒绝并且没有填写备注则失败
    if not serializer_data["is_passed"] and not serializer_data["message"]:
        return JsonResponse({"result": False, "message": "审批拒绝后需填入备注"}), None, None

    # 通过 TaskComponentClient 获取当前任务节点详情
    operator = request.user.username
    task_client = TaskComponentClient(space_id=serializer_data["space_id"], tenant_id=tenant_id)
    task_detail = task_client.get_task_detail(task_id=serializer_data["task_id"])
    if not task_detail.get("result") or str((task_detail.get("data") or {}).get("space_id")) != str(
        serializer_data["space_id"]
    ):
        return JsonResponse({"result": False, "message": "任务不存在或不属于当前空间"}), None, None
    node_detail = task_client.get_task_node_detail(
        task_id=serializer_data["task_id"],
        node_id=serializer_data["node_id"],
        username=operator,
    )

    if not node_detail["result"]:
        message = node_detail["message"]
        logger.error(message)
        return JsonResponse({"result": False, "message": message}), None, None

    node_outputs = node_detail["data"]["outputs"]
    if not node_outputs:
        return JsonResponse({"result": False, "message": "获取该节点输出参数为空"}), None, None

    return None, serializer_data, node_outputs


def _approve_legacy(request, serializer_data, node_outputs):
    operator = request.user.username

    # 从node_outputs中获取单号
    sn = ""
    for node_output in node_outputs:
        if node_output["key"] == "sn":
            sn = node_output["value"]
            break
    if not sn:
        return JsonResponse({"result": False, "message": "该审批节点输出参数中没有itsm单据(sn)"})

    # 创建client
    client = BKItsmClient(username=operator)

    # 获取单据信息查询节点id
    ticket_info_result = client.get_ticket_info(sn)
    if not ticket_info_result["result"]:
        message = handle_api_error("itsm", "get_ticket_info", serializer_data, ticket_info_result)
        logger.error(message)
        result = {"result": False, "message": message}
        return JsonResponse(result)

    # 获取当前单据的步骤
    ticket_info_data = ticket_info_result["data"]
    current_steps = ticket_info_data["current_steps"]

    # 获取itsm节点id部分
    state_id = ""
    # 由于标准运维生成的审批流程是itsm特定的,所以当审批步骤的name为"内置审批节点"时
    # 则可以认为该节点是审批节点
    for current_step in current_steps:
        if current_step["name"] == "内置审批节点":
            state_id = current_step["state_id"]
            break
    if not state_id:
        return JsonResponse({"result": False, "message": "该审批流程已结束"})

    # 构建审批表单字段列表参数
    fields = []
    # 获取该单据下该节点的字段
    ticket_fields = ticket_info_data["fields"]
    for ticket_field in reversed(ticket_fields):
        if ticket_field["name"] == "备注":
            field = {"key": ticket_field["key"], "value": serializer_data["message"]}
            fields.append(field)
        elif ticket_field["name"] == "审批意见":
            field = {"key": ticket_field["key"], "value": str(serializer_data["is_passed"]).lower()}
            fields.append(field)
        # 由于审批时,审批通过和审批拒绝时的"备注"字段是不同的,并且不可区分
        # 所以不管是通过还是拒绝,都需要将两个备注字段赋值写入
        # 并且审批是否通过的布尔值小写写入,所以一共需要写入三个字段
        # 所以此处判断fields长度为3时即可以认为两个备注和一个审批意见都已写入,使用break结束循环
        if len(fields) == 3:
            break

    # 构建请求参数
    kwargs = {"operator": operator, "sn": sn, "state_id": state_id, "action_type": "TRANSITION", "fields": fields}

    itsm_result = client.operate_node(**kwargs)

    # 判断api请求结果是否成功
    if not itsm_result["result"]:
        message = handle_api_error("itsm", "operate_node", kwargs, itsm_result)
        logger.error(message)
        result = {"result": False, "message": message}
        return JsonResponse(result)

    return JsonResponse({"result": True, "data": None})


def _approve(request):
    error_response, serializer_data, node_outputs = _get_common_data(request)
    if error_response is not None:
        return error_response

    operator = request.user.username

    # 从节点输出中获取 itsm 工单 id
    ticket_id = _extract_output_value(node_outputs, "id")
    if not ticket_id:
        return _approve_legacy(request, serializer_data, node_outputs)

    tenant_id = get_request_tenant_id(request)
    client = get_client_by_username(username=operator, stage=settings.BK_APIGW_STAGE_NAME)

    # 拉取工单详情，先校验 result 再读 data，避免接口失败时直接 KeyError
    ticket_info_result = client.api.ticket_detail({"id": ticket_id}, headers={"X-Bk-Tenant-Id": tenant_id})
    if not ticket_info_result["result"]:
        message = handle_api_error("bk-itsm4", "ticket_detail", {"id": ticket_id}, ticket_info_result)
        logger.error(message)
        return JsonResponse({"result": False, "message": message})

    ticket_info_data = ticket_info_result.get("data") or {}
    current_processors = ticket_info_data.get("current_processors") or []
    if not current_processors:
        return JsonResponse({"result": False, "message": "该工单当前没有可处理的审批任务"})

    task_id = current_processors[0].get("task_id", "")
    if not task_id:
        return JsonResponse({"result": False, "message": "无法从工单详情中获取审批任务ID"})

    kwargs = {
        "ticket_id": ticket_id,
        "task_id": task_id,
        "operator": operator,
        "operator_type": "user",
        "system_id": ticket_info_data.get("system_id") or "",
        "action": "approve" if serializer_data["is_passed"] else "refuse",
        "desc": serializer_data["message"],
    }

    itsm_result = client.api.handle_approval_node(kwargs, headers={"X-Bk-Tenant-Id": tenant_id})
    if not itsm_result["result"]:
        message = handle_api_error("bk-itsm4", "handle_approval_node", kwargs, itsm_result)
        logger.error(message)
        return JsonResponse({"result": False, "message": message})

    return JsonResponse({"result": True, "data": None})


def _legacy_approve_request_allowed(request):
    """旧审批路由兼容 AJAX 客户端，但拒绝普通跨站表单提交。"""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    origin = request.headers.get("Origin") or request.headers.get("Referer")
    if not origin:
        return False
    return urlparse(origin).netloc == request.get_host()


@require_POST
def itsm_approve_new(request):
    return _approve(request)


@csrf_exempt
@require_POST
def itsm_approve(request):
    """保留旧路由；要求 AJAX 标记或同源来源，作为 CSRF 的过渡防护。"""
    if not _legacy_approve_request_allowed(request):
        return JsonResponse({"result": False, "message": "invalid request origin"}, status=403)
    return _approve(request)
