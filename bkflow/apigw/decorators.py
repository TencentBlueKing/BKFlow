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

import logging
from functools import wraps

from django.conf import settings
from django.http import JsonResponse
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from bkflow.apigw.exceptions import GatewayResourceNotFound
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.space.models import Space
from bkflow.template.models import Template
from bkflow.template.tenant import is_template_readable
from bkflow.utils import err_code
from bkflow.utils.drf_error_handler import format_drf_serializers_exception
from bkflow.utils.tenant import get_apigw_request_tenant_id, verified_gateway_username, verify_global_gateway_app

logger = logging.getLogger(__name__)


def return_json_response(view_func):
    """
    将返回的dict数据转为JsonResponse
    @param view_func:
    @return:
    """

    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        try:
            result = view_func(request, *args, **kwargs)
        except GatewayResourceNotFound:
            result = {"result": False, "message": str(_("资源不存在或不可见")), "code": "not_found", "data": None}
        except PermissionDenied as e:
            return JsonResponse({"result": False, "message": str(e), "code": 403, "data": None}, status=403)
        except serializers.ValidationError as e:
            logger.exception(f"[return_json_response] validation error: {e}")
            result = {
                "result": False,
                "message": format_drf_serializers_exception(e),
                # 需要定义返回code
                "code": err_code.VALIDATION_ERROR.code,
                "data": None,
            }
        except Exception as e:
            logger.exception(f"[return_json_response] exception: {e}")
            # global 请求不向调用方透传未识别异常的内部细节，仅保留脱敏提示；single 保持原有协议。
            message = str(_("任务服务请求失败")) if is_global_gateway_request(request) else str(e)
            result = {
                "result": False,
                "message": message,
                # 需要定义返回code
                "code": 500,
                "data": None,
            }
        # 内部业务错误码仅在服务间传递，任何对外响应均不暴露该字段。
        if isinstance(result, dict):
            result = dict(result)
            result.pop("error_code", None)
            if hasattr(request, "trace_id"):
                result["trace_id"] = request.trace_id
            result = JsonResponse(result)
        return result

    return _wrapped_view


def is_global_gateway_request(request):
    """仅对已经过网关与空间校验的 global 请求应用新协议。"""
    space = getattr(request, "verified_gateway_space", None)
    return settings.ENABLE_MULTI_TENANT_MODE and getattr(space, "tenant_mode", None) == "global"


def check_apigw_space_tenant(request, space_id, *, require_user=False):
    """租户约束独立于应用授权及本地鉴权豁免；应用态不要求用户身份。

    global 空间允许任意已认证请求租户进入，资源归属由后续查询与授权判断；
    single 空间保持请求租户与空间所有者等值检查。
    """
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return
    tenant_id = get_apigw_request_tenant_id(request)
    space = Space.objects.filter(id=space_id, is_deleted=False).first()
    if space is None:
        raise PermissionDenied("空间不存在或不属于本次请求租户")
    if space.tenant_mode == "global":
        if space.tenant_id != "system":
            raise PermissionDenied("全租户空间归属不合法")
        verify_global_gateway_app(request, space.app_code)
        if require_user:
            verified_gateway_username(request, tenant_id)
    elif space.tenant_id != tenant_id:
        raise PermissionDenied("空间不存在或不属于本次请求租户")
    request.verified_gateway_space = space


def check_jwt_and_space(view_func):
    """
    检查请求的app_code 和 space_id 是否一致
    @param view_func:
    @return:
    """

    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        exempt = getattr(settings, "BK_APIGW_REQUIRE_EXEMPT", False)
        if exempt and not settings.ENABLE_MULTI_TENANT_MODE:
            return view_func(request, *args, **kwargs)
        route_kwargs = getattr(getattr(request, "resolver_match", None), "kwargs", {})
        space_id = kwargs.get("space_id", route_kwargs.get("space_id"))
        if space_id is not None:
            check_apigw_space_tenant(request, space_id)
        elif settings.ENABLE_MULTI_TENANT_MODE:
            get_apigw_request_tenant_id(request)
        if exempt:
            return view_func(request, *args, **kwargs)

        if space_id is not None:
            space = getattr(request, "verified_gateway_space", None) or Space.objects.filter(id=space_id).first()
            if space is None:
                return JsonResponse(
                    status=403,
                    data={
                        "result": False,
                        "message": _("空间不存在，space_id={}").format(space_id),
                    },
                )
            if space.app_code != request.app.bk_app_code:
                return JsonResponse(
                    status=403,
                    data={
                        "result": False,
                        "message": _("当前应用无权操作此空间，app={}").format(request.app.bk_app_code),
                    },
                )

        return view_func(request, *args, **kwargs)

    return _wrapped_view


def check_template_bk_app_code(view_func):
    """
    检查请求的 bk_app_code 是否与模板绑定的 bk_app_code 一致
    用于基于 bk_app_code 的流程权限控制
    @param view_func:
    @return:
    """

    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        exempt = getattr(settings, "BK_APIGW_REQUIRE_EXEMPT", False)

        template_id = request.resolver_match.kwargs.get("template_id")
        if template_id is None:
            return JsonResponse(
                status=400,
                data={
                    "result": False,
                    "message": _("template_id 是必填参数"),
                },
            )

        template = Template.objects.filter(id=template_id, is_deleted=False).first()
        if template is None:
            return JsonResponse(
                status=404,
                data={
                    "result": False,
                    "message": _("模板不存在，template_id={}").format(template_id),
                },
            )

        # 将 template 和 space_id 挂载到 request 上，方便后续使用
        request.template = template
        request.space_id = template.space_id
        if settings.ENABLE_MULTI_TENANT_MODE:
            request_tenant = get_apigw_request_tenant_id(request)
            if not is_template_readable(template, request_tenant):
                raise PermissionDenied(_("模板不存在或不属于当前租户"))
        check_apigw_space_tenant(request, template.space_id, require_user=True)

        # 如果 exempt，跳过权限检查，直接执行视图函数
        if exempt and not settings.ENABLE_MULTI_TENANT_MODE:
            return view_func(request, *args, **kwargs)

        # 检查模板是否绑定了 bk_app_code
        if not template.bk_app_code:
            return JsonResponse(
                status=403,
                data={
                    "result": False,
                    "message": _("模板未绑定任何 bk_app_code，template_id={}").format(template_id),
                },
            )

        # 检查请求的 bk_app_code 是否与模板绑定的 bk_app_code 一致
        request_app_code = request.app.bk_app_code
        if template.bk_app_code != request_app_code:
            return JsonResponse(
                status=403,
                data={
                    "result": False,
                    "message": _("当前应用无权操作此模板，app={}，模板绑定的 app={}").format(request_app_code, template.bk_app_code),
                },
            )

        return view_func(request, *args, **kwargs)

    return _wrapped_view


def check_task_bk_app_code(view_func):
    """
    检查请求的 bk_app_code 是否与任务所属模板绑定的 bk_app_code 一致
    用于基于 bk_app_code 的任务权限控制
    @param view_func:
    @return:
    """

    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        exempt = getattr(settings, "BK_APIGW_REQUIRE_EXEMPT", False)
        if exempt and not settings.ENABLE_MULTI_TENANT_MODE:
            return view_func(request, *args, **kwargs)
        request_tenant = None
        if settings.ENABLE_MULTI_TENANT_MODE:
            request_tenant = get_apigw_request_tenant_id(request)

        task_id = request.resolver_match.kwargs.get("task_id")
        if task_id is None:
            return JsonResponse(
                status=400,
                data={
                    "result": False,
                    "message": _("task_id 是必填参数"),
                },
            )

        # 多租户仅按请求租户定位任务最小归属，单租户保持原任务详情查询
        try:
            if settings.ENABLE_MULTI_TENANT_MODE:
                client = TaskComponentClient(space_id=0, tenant_id=request_tenant)
                task_result = client.resolve_task_attribution(task_id, tenant_id=request_tenant)
            else:
                client = TaskComponentClient(space_id=0)
                task_result = client.get_task_detail(task_id)
        except Exception as e:
            logger.exception(f"[check_task_bk_app_code] get task detail error: {e}")
            return JsonResponse(
                status=500,
                data={
                    "result": False,
                    "message": _("获取任务详情失败，task_id={}").format(task_id),
                },
            )

        if not task_result.get("result"):
            return JsonResponse(
                status=404,
                data={
                    "result": False,
                    "message": _("任务不存在，task_id={}").format(task_id),
                },
            )

        task_data = task_result.get("data", {})
        task_template_id = task_data.get("template_id")
        task_space_id = task_data.get("space_id")
        if settings.ENABLE_MULTI_TENANT_MODE and task_data.get("tenant_id") != request_tenant:
            raise PermissionDenied(_("任务不属于当前租户"))
        check_apigw_space_tenant(request, task_space_id, require_user=True)

        # 获取任务关联的模板
        if not task_template_id:
            return JsonResponse(
                status=403,
                data={
                    "result": False,
                    "message": _("任务未关联任何模板，task_id={}").format(task_id),
                },
            )

        template = Template.objects.filter(id=task_template_id, is_deleted=False).first()
        if template is None:
            return JsonResponse(
                status=404,
                data={
                    "result": False,
                    "message": _("任务关联的模板不存在，task_id={}，template_id={}").format(task_id, task_template_id),
                },
            )

        if settings.ENABLE_MULTI_TENANT_MODE and template.space_id != task_space_id:
            raise PermissionDenied("任务与关联模板的空间不一致")
        if settings.ENABLE_MULTI_TENANT_MODE and not is_template_readable(template, request_tenant):
            raise PermissionDenied("任务关联模板不可读或尚未发布共享正式版本")

        # 检查模板是否绑定了 bk_app_code
        if not template.bk_app_code:
            return JsonResponse(
                status=403,
                data={
                    "result": False,
                    "message": _("任务关联的模板未绑定任何 bk_app_code，task_id={}，template_id={}").format(
                        task_id, task_template_id
                    ),
                },
            )

        # 检查请求的 bk_app_code 是否与模板绑定的 bk_app_code 一致
        request_app_code = request.app.bk_app_code
        if template.bk_app_code != request_app_code:
            return JsonResponse(
                status=403,
                data={
                    "result": False,
                    "message": _("当前应用无权操作此任务，app={}，模板绑定的 app={}").format(request_app_code, template.bk_app_code),
                },
            )

        # 将 task_data, template 和 space_id 挂载到 request 上，方便后续使用
        request.task_data = task_data
        request.template = template
        request.space_id = task_space_id

        return view_func(request, *args, **kwargs)

    return _wrapped_view
