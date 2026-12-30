"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from bkflow.exceptions import BKFLOWException, NotFoundError, ValidationError
from bkflow.utils.views import SimpleGenericViewSet
from rest_framework.response import Response


class PluginCatalogErrorMixin:
    """
    插件目录（管理后台）接口统一的错误响应约定。
    这里统一改成：
    - HTTP 状态码：参数/业务校验错误 400、资源不存在 404、其它 500
    - 响应体：`{"result": false, "data": null, "code": <与状态码一致>, "message": "..."}`
    """

    def handle_exception(self, exc):
        if isinstance(exc, BKFLOWException):
            status_code = self._error_status_code(exc)
            response = Response(
                {"result": False, "data": None, "code": status_code, "message": str(exc)},
                status=status_code,
            )
            response.exception = True
            # 标记一下：finalize_response 里据此跳过父类「异常一律改成 200」的逻辑
            response.plugin_catalog_error = True
            return response
        return super().handle_exception(exc)

    @staticmethod
    def _error_status_code(exc):
        if isinstance(exc, NotFoundError):
            return 404
        if isinstance(exc, ValidationError):
            return 400
        return 500

    def finalize_response(self, request, response, *args, **kwargs):
        if getattr(response, "plugin_catalog_error", False):
            # 已是标准错误响应：保留真实状态码，只借用 DRF 的收尾逻辑（渲染器协商等），
            # 绕过父类把状态码强制改成 200 的那段。
            return super(SimpleGenericViewSet, self).finalize_response(request, response, *args, **kwargs)
        return super().finalize_response(request, response, *args, **kwargs)


def request_id(request):
    """取请求链路 ID，便于变更记录与网关/前端日志对齐；未启用时返回空串。

    插件目录的各 view（目录管理、插件列表等）都要往变更记录里带链路 ID，
    """
    return getattr(request, "request_id", "") or ""
