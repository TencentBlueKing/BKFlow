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
import re
from urllib.parse import quote, unquote

from django.conf import settings
from django.http import JsonResponse
from drf_yasg.utils import swagger_auto_schema
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from bkflow.utils.tenant import get_request_tenant_id
from plugin_service import env
from plugin_service.api_decorators import inject_plugin_client, validate_params
from plugin_service.conf import PLUGIN_DISTRIBUTOR_NAME, PLUGIN_LOGGER
from plugin_service.exceptions import PluginServiceException
from plugin_service.plugin_client import PluginServiceApiClient
from plugin_service.serializers import (
    DetailResponseSerializer,
    LogQuerySerializer,
    LogResponseSerializer,
    MetaResponseSerializer,
    PluginAppDetailResponseSerializer,
    PluginCodeQuerySerializer,
    PluginDetailListQuerySerializer,
    PluginDetailListResponseSerializer,
    PluginDetailQuerySerializer,
    PluginListQuerySerializer,
    PluginListResponseSerializer,
    PluginTagListResponseSerializer,
    PluginTagsListQuerySerializer,
)

SYSTEM_TENANT_ID = "system"
logger = logging.getLogger(PLUGIN_LOGGER)

PLUGIN_CODE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


def _safe_plugin_code(plugin_code):
    if not isinstance(plugin_code, str) or not PLUGIN_CODE_PATTERN.fullmatch(plugin_code):
        return None
    return plugin_code


def _safe_data_api_path(data_api_path):
    """拒绝路径穿越（含二次编码）和控制字符，并按段编码后转发。"""
    if not isinstance(data_api_path, str) or not data_api_path:
        return None
    decoded = data_api_path
    for _ in range(3):
        next_decoded = unquote(decoded)
        if next_decoded == decoded:
            break
        decoded = next_decoded
    if any(ord(char) < 32 for char in decoded):
        return None
    path_part, separator, query = decoded.partition("?")
    if path_part.startswith("/") or "\\" in path_part:
        return None
    segments = path_part.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        return None
    safe_path = "/".join(quote(segment, safe="") for segment in segments)
    if separator:
        safe_path = f"{safe_path}?{query}"
    return safe_path


def _space_exists(space_id):
    from bkflow.space.models import Space

    return Space.objects.filter(id=space_id, is_deleted=False).exists()


def _get_request_tenant_id(request):
    """关闭多租户时维持旧请求，不向旧 PaaS 注入租户头。"""
    if not getattr(settings, "ENABLE_MULTI_TENANT_MODE", False):
        return None
    return get_request_tenant_id(request)


def _fetch_all_plugins_for_tenant(tenant_id, search_term=None, distributor_code_name=None, **extra_kwargs):
    """从指定租户拉取全量已部署插件（自动翻页）"""
    all_plugins = []
    offset = env.FETCH_PLUGIN_OFFSET
    batch_size = env.FETCH_PLUGIN_SIZE
    for _page in range(max(1, env.FETCH_PLUGIN_MAX_PAGES)):
        result = PluginServiceApiClient.get_plugin_detail_list(
            search_term=search_term,
            tenant_id=tenant_id,
            limit=batch_size,
            offset=offset,
            order_by="name",
            include_addresses=0,
            distributor_code_name=distributor_code_name,
            **extra_kwargs,
        )
        if not result["result"]:
            return result
        plugins = result["data"]["plugins"]
        all_plugins.extend(plugins)
        if not plugins or len(plugins) < batch_size or result["data"]["count"] <= offset + batch_size:
            break
        offset += batch_size
    else:
        logger.warning(
            "[_fetch_all_plugins_for_tenant] reached max pages=%s count=%s",
            env.FETCH_PLUGIN_MAX_PAGES,
            len(all_plugins),
        )
    return {"result": True, "data": {"plugins": all_plugins}}


@swagger_auto_schema(
    method="GET",
    operation_summary="获取插件服务列表信息",
    query_serializer=PluginListQuerySerializer,
    responses={200: PluginListResponseSerializer},
)
@api_view(["GET"])
@validate_params(PluginListQuerySerializer)
def get_plugin_list(request: Request):
    """获取插件服务列表信息"""
    search_term = request.validated_data.get("search_term")
    limit = request.validated_data.get("limit")
    offset = request.validated_data.get("offset")
    tag_id = request.validated_data.get("tag_id")
    tenant_id = _get_request_tenant_id(request)
    extra_kwargs = {}
    if tag_id is not None:
        extra_kwargs["tag_id"] = tag_id
    result = PluginServiceApiClient.get_plugin_list(
        search_term=search_term,
        limit=limit,
        offset=offset,
        distributor_code_name=PLUGIN_DISTRIBUTOR_NAME,
        tenant_id=tenant_id,
        **extra_kwargs,
    )
    return JsonResponse(result)


@swagger_auto_schema(
    method="GET",
    operation_summary="获取插件Tag列表信息",
    query_serializer=PluginTagsListQuerySerializer,
    responses={200: PluginTagListResponseSerializer},
)
@api_view(["GET"])
def get_plugin_tags(request: Request):
    """获取插件tag列表信息"""
    tenant_id = _get_request_tenant_id(request)
    result = PluginServiceApiClient.get_plugin_tags_list(tenant_id=tenant_id)
    if request.query_params.get("with_unknown_tag") and result.get("result") and isinstance(result["data"], list):
        result["data"].append({"code_name": "OTHER", "name": "未分类", "id": -1})
    return JsonResponse(result)


@swagger_auto_schema(
    method="GET",
    operation_summary="获取插件服务列表及详情信息",
    query_serializer=PluginDetailListQuerySerializer,
    responses={200: PluginDetailListResponseSerializer},
)
@api_view(["GET"])
@validate_params(PluginDetailListQuerySerializer)
def get_plugin_detail_list(request: Request):
    """获取插件服务列表及详情信息"""
    search_term = request.validated_data.get("search_term")
    exclude_not_deployed = request.validated_data.get("exclude_not_deployed")
    tag_id = request.validated_data.get("tag_id")
    extra_kwargs = {}
    if tag_id is not None:
        extra_kwargs["tag_id"] = tag_id

    enable_multi_tenant = getattr(settings, "ENABLE_MULTI_TENANT_MODE", False)
    user_tenant_id = _get_request_tenant_id(request)

    if enable_multi_tenant and user_tenant_id:
        return _get_plugin_detail_list_multi_tenant(
            search_term=search_term,
            exclude_not_deployed=exclude_not_deployed,
            user_tenant_id=user_tenant_id,
            **extra_kwargs,
        )

    return _get_plugin_detail_list_single_tenant(request, search_term, exclude_not_deployed, **extra_kwargs)


def _get_plugin_detail_list_single_tenant(request, search_term, exclude_not_deployed, **extra_kwargs):
    """非多租户模式：保持原有分页逻辑"""
    fetch_all = request.validated_data.get("fetch_all")
    limit = request.validated_data.get("limit")
    offset = request.validated_data.get("offset")

    # 滚动加载获取已部署对应环境插件
    if not fetch_all and exclude_not_deployed:
        plugins = []
        cur_offset = offset
        # 考虑到会有一些未部署到对应环境的情况，这里适当放大limit，减少请求次数
        cur_limit = limit * 2
        while True:
            result = PluginServiceApiClient.get_plugin_detail_list(
                search_term=search_term,
                limit=cur_limit,
                offset=cur_offset,
                order_by="name",
                include_addresses=0,
                distributor_code_name=PLUGIN_DISTRIBUTOR_NAME,
                **extra_kwargs,
            )
            if not result["result"]:
                return JsonResponse(result)
            cur_plugins = result["data"]["plugins"]
            plugins.extend(
                [
                    (idx + cur_offset, plugin)
                    for idx, plugin in enumerate(cur_plugins)
                    if plugin["deployed_statuses"][env.APIGW_ENVIRONMENT]["deployed"]
                ]
            )
            cur_offset = cur_offset + cur_limit
            if result["data"]["count"] <= cur_offset or len(plugins) >= limit:
                break
        plugins = plugins[:limit]
        next_offset = plugins[-1][0] + 1 if len(plugins) > 0 else cur_offset
        return JsonResponse(
            {
                "result": True,
                "message": None,
                "data": {
                    "next_offset": next_offset,
                    "plugins": [plugin[1] for plugin in plugins],
                    "return_plugin_count": len(plugins),
                },
            }
        )

    if not fetch_all:
        extra_kwargs.update({"limit": limit, "offset": offset})
    result = PluginServiceApiClient.get_plugin_detail_list(
        search_term=search_term,
        order_by="name",
        include_addresses=0,
        distributor_code_name=PLUGIN_DISTRIBUTOR_NAME,
        **extra_kwargs,
    )
    if not result["result"]:
        return JsonResponse(result)

    plugins = (
        [
            plugin
            for plugin in result["data"]["plugins"]
            if plugin["deployed_statuses"][env.APIGW_ENVIRONMENT]["deployed"]
        ]
        if exclude_not_deployed
        else result["data"]["plugins"]
    )

    response = {
        "data": {
            "next_offset": -1 if fetch_all else limit + offset,
            "plugins": plugins,
            "return_plugin_count": len(plugins),
        },
        "result": True,
        "message": None,
    }
    return JsonResponse(response)


def _get_plugin_detail_list_multi_tenant(search_term, exclude_not_deployed, user_tenant_id, **extra_kwargs):
    """多租户模式：从 system 租户和用户租户各拉一次，合并返回全量列表"""
    common_kwargs = dict(search_term=search_term, distributor_code_name=PLUGIN_DISTRIBUTOR_NAME, **extra_kwargs)

    system_result = _fetch_all_plugins_for_tenant(tenant_id=SYSTEM_TENANT_ID, **common_kwargs)
    if not system_result["result"]:
        return JsonResponse(system_result)

    tenant_result = _fetch_all_plugins_for_tenant(tenant_id=user_tenant_id, **common_kwargs)
    if not tenant_result["result"]:
        return JsonResponse(tenant_result)

    all_plugins = system_result["data"]["plugins"] + tenant_result["data"]["plugins"]

    # 按 plugin code 去重（理论上不会重复，保险起见）
    seen_codes = set()
    unique_plugins = []
    for plugin in all_plugins:
        code = plugin.get("plugin", {}).get("code", "")
        if code not in seen_codes:
            seen_codes.add(code)
            unique_plugins.append(plugin)

    if exclude_not_deployed:
        unique_plugins = [
            p for p in unique_plugins if p.get("deployed_statuses", {}).get(env.APIGW_ENVIRONMENT, {}).get("deployed")
        ]

    return JsonResponse(
        {
            "result": True,
            "message": None,
            "data": {
                "next_offset": -1,
                "plugins": unique_plugins,
                "return_plugin_count": len(unique_plugins),
            },
        }
    )


@swagger_auto_schema(
    method="GET",
    operation_summary="获取插件服务详情",
    query_serializer=PluginDetailQuerySerializer,
    responses={200: DetailResponseSerializer},
)
@api_view(["GET"])
@validate_params(PluginDetailQuerySerializer)
@inject_plugin_client
def get_plugin_detail(request: Request):
    """获取插件服务详情"""
    plugin_version = request.validated_data.get("plugin_version")
    with_app_detail = request.validated_data.get("with_app_detail")
    plugin_detail = request.plugin_client.get_detail(plugin_version)
    if not plugin_detail["result"]:
        return JsonResponse(plugin_detail)
    if with_app_detail:
        tenant_id = _get_request_tenant_id(request)
        app_detail = PluginServiceApiClient.get_plugin_app_detail(
            request.validated_data.get("plugin_code"), tenant_id=tenant_id
        )
        if not app_detail["result"]:
            return JsonResponse(app_detail)
        plugin_detail["data"]["app"] = app_detail["data"]
    return JsonResponse(plugin_detail)


@swagger_auto_schema(
    method="GET",
    operation_summary="获取插件服务元信息",
    query_serializer=PluginCodeQuerySerializer,
    responses={200: MetaResponseSerializer},
)
@api_view(["GET"])
@validate_params(PluginCodeQuerySerializer)
@inject_plugin_client
def get_meta(request: Request):
    """获取插件服务元信息"""
    return JsonResponse(request.plugin_client.get_meta())


@swagger_auto_schema(
    method="POST",
    operation_summary="获取插件服务执行日志",
    request_body=LogQuerySerializer,
    responses={200: LogResponseSerializer},
)
@api_view(["POST"])
@validate_params(LogQuerySerializer)
def get_logs(request: Request):
    """获取插件服务执行日志"""
    trace_id = request.validated_data.get("trace_id")
    scroll_id = request.validated_data.get("scroll_id")
    plugin_code = _safe_plugin_code(request.validated_data.get("plugin_code"))
    if plugin_code is None:
        return JsonResponse({"message": "invalid plugin_code", "result": False, "data": None}, status=400)
    tenant_id = _get_request_tenant_id(request)
    result = PluginServiceApiClient.get_plugin_logs(plugin_code, trace_id, scroll_id, tenant_id=tenant_id)
    if result["result"]:
        logs = [
            f'[{log["ts"]}]{log["detail"]["json.levelname"]}-{log["detail"]["json.funcName"]}: '
            f'{log["detail"]["json.message"]}'
            for log in result["data"]["logs"]
        ]
        result["data"]["logs"] = "\n".join(logs)
    return JsonResponse(result)


@swagger_auto_schema(
    method="GET",
    operation_summary="获取插件服务App详情",
    query_serializer=PluginCodeQuerySerializer,
    responses={200: PluginAppDetailResponseSerializer},
)
@api_view(["GET"])
@validate_params(PluginCodeQuerySerializer)
def get_plugin_app_detail(request: Request):
    """获取插件服务App详情"""
    plugin_code = _safe_plugin_code(request.validated_data.get("plugin_code"))
    if plugin_code is None:
        return JsonResponse({"message": "invalid plugin_code", "result": False, "data": None}, status=400)
    tenant_id = _get_request_tenant_id(request)
    result = PluginServiceApiClient.get_plugin_app_detail(plugin_code, tenant_id=tenant_id)
    return JsonResponse(result)


@swagger_auto_schema(
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    operation_summary="获取插件服务提供的数据接口数据",
    responses={200: "插件数据接口返回"},
)
@api_view(["GET", "POST", "PUT", "PATCH", "DELETE"])
def get_plugin_api_data(request: Request, space_id: str, plugin_code: str, data_api_path: str):
    """获取插件服务提供的数据接口数据"""
    from bkflow.space.tenant import ensure_space_tenant

    safe_plugin_code = _safe_plugin_code(plugin_code)
    safe_data_api_path = _safe_data_api_path(data_api_path)
    if safe_plugin_code is None or safe_data_api_path is None:
        return JsonResponse({"message": "invalid plugin path", "result": False, "data": None}, status=400)

    try:
        space_id = int(space_id)
    except (TypeError, ValueError):
        return JsonResponse({"message": "invalid space_id", "result": False, "data": None}, status=400)
    if not _space_exists(space_id):
        return JsonResponse({"message": "space does not exist", "result": False, "data": None}, status=403)
    ensure_space_tenant(request, space_id)
    if settings.ENABLE_BK_PLUGIN_AUTHORIZATION:
        from bkflow.bk_plugin.models import BKPluginAuthorization

        authorized_codes = BKPluginAuthorization.objects.get_codes_by_space_id(str(space_id))
        if safe_plugin_code not in authorized_codes:
            return JsonResponse(
                {"message": "plugin is not authorized for the space", "result": False, "data": None},
                status=403,
            )

    tenant_id = _get_request_tenant_id(request)
    try:
        client = PluginServiceApiClient(safe_plugin_code, tenant_id=tenant_id)
    except PluginServiceException as e:
        message = f"[get_plugin_api_data] error: {e}"
        logger.error(message)
        return JsonResponse({"message": message, "result": False, "data": None})
    # 注入插件特定前缀HEADER
    http_headers = {
        key[5:].replace("_", "-"): value for key, value in request.META.items() if key.startswith("HTTP_BK_PLUGIN_")
    }
    params = {
        "method": request.method,
        "url": "/" + safe_data_api_path,
        "username": request.user.username,
        "data": request.data,
    }
    # 对于get请求带参数的情况，直接将参数拼接到url中
    query_params = request.query_params.copy()
    query_params.pop("space_id", None)
    if query_params:
        params["url"] = params["url"].rstrip("/") + "/?" + query_params.urlencode()

    token = request.COOKIES.get(env.APIGW_USER_AUTH_KEY_NAME)
    inject_authorization = {env.APIGW_USER_AUTH_KEY_NAME: token} if token else {}
    result = client.dispatch_plugin_api_request(
        params, inject_headers=http_headers, inject_authorization=inject_authorization
    )
    # 如果请求成功，只返回接口原始data数据
    result = result["data"] if result.get("result") else result
    return Response(result)


def _infer_legacy_plugin_space(plugin_code):
    """旧路径没有空间段时，仅在插件只授权给一个具体空间时自动推断。"""
    from bkflow.bk_plugin.models import AuthStatus, BKPluginAuthorization
    from bkflow.constants import ALL_SPACE

    spaces = set()
    for authorization in BKPluginAuthorization.objects.filter(code=plugin_code, status=AuthStatus.authorized.value):
        for item in authorization.white_list or []:
            space_id = item.get("id") if isinstance(item, dict) else item
            if space_id in (ALL_SPACE, None, ""):
                return None
            spaces.add(str(space_id))
            if len(spaces) > 1:
                return None
    return spaces.pop() if len(spaces) == 1 else None


@api_view(["GET", "POST", "PUT", "PATCH", "DELETE"])
def get_plugin_api_data_legacy(request: Request, plugin_code: str, data_api_path: str):
    """兼容旧插件表单路径；迁移期后应使用带 space_id 的新路径。"""
    space_id = request.query_params.get("space_id")
    if not space_id and settings.ENABLE_BK_PLUGIN_AUTHORIZATION:
        space_id = _infer_legacy_plugin_space(plugin_code)
    if not space_id:
        return JsonResponse(
            {"message": "space_id is required for legacy plugin data path", "result": False, "data": None},
            status=400,
        )
    return get_plugin_api_data(request, str(space_id), plugin_code, data_api_path)
