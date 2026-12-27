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

from rest_framework import mixins, status
from rest_framework.exceptions import ErrorDetail
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet, ModelViewSet

from bkflow.utils.handlers import handle_plain_log
from bkflow.utils.mixins import CustomViewSetMixin
from bkflow.utils.permissions import (
    PERMISSION_DENIED_CODE,
    PERMISSION_DENIED_CODE_ATTR,
    AdminPermission,
)

logger = logging.getLogger("root")

_SENSITIVE_LOG_KEY_KEYWORDS = (
    "password",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "private_key",
    "credential",
)
_SENSITIVE_LOG_EXACT_KEYS = frozenset({"content"})


def _sanitize_log_value(value, key=None):
    """递归脱敏请求日志中的敏感字段，避免异常日志明文落盘凭据。"""
    if key is not None:
        key_lower = str(key).lower()
        if key_lower in _SENSITIVE_LOG_EXACT_KEYS or any(word in key_lower for word in _SENSITIVE_LOG_KEY_KEYWORDS):
            return "******"
    if isinstance(value, dict):
        return {k: _sanitize_log_value(v, key=k) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_log_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitize_log_value(item) for item in value)
    return value


class SimpleGenericViewSet(GenericViewSet):
    """
    最基础的视图函数，不支持model, view_set 的 创建，查看，更新，删除方法，只支持用户自定义的action
    """

    EXEMPT_STATUS_CODES = {status.HTTP_204_NO_CONTENT}
    RESPONSE_WRAPPER = None

    def permission_denied(self, request, message=None, code=None):
        """权限校验失败：把权限类记录的**失败原因**映射成可区分的业务 code。

        DRF 默认在 `check_permissions` 失败时统一抛 `PermissionDenied`（code 固定
        `permission_denied`），前端拿到后无法区分「缺空间管理权限」「缺平台权限」
        「多租户校验失败」等场景，只能统一提示。
        """
        code = code or getattr(request, PERMISSION_DENIED_CODE_ATTR, None) or PERMISSION_DENIED_CODE
        super().permission_denied(request, message=message, code=code)

    def default_response_wrapper(self, data):
        return {"result": True, "data": data, "code": "0", "message": ""}

    def finalize_response(self, request, response, *args, **kwargs):
        # 对rest_framework的Response进行统一处理

        if isinstance(response, Response):
            if response.exception is True:
                payload = response.data
                detail = payload.get("detail") if isinstance(payload, dict) else payload
                error = detail or payload or ErrorDetail("Error from API exception", code=500)
                if isinstance(error, list) and error:
                    error = error[0]
                error_code = getattr(error, "code", 500)
                if isinstance(payload, dict) and isinstance(payload.get("code"), (str, int)):
                    error_code = payload["code"]
                raw_params = request.query_params or request.data
                sanitized_params = _sanitize_log_value(dict(raw_params) if hasattr(raw_params, "items") else raw_params)
                logger.error(
                    handle_plain_log(
                        f"[ApiMixin response exception] request: {request.path}, "
                        f"params: {sanitized_params}, response: {response.data}"
                    )
                )
                response.status_code = 200
                response.data = {"result": False, "data": response.data, "code": error_code, "message": str(error)}
            elif self.RESPONSE_WRAPPER and callable(self.RESPONSE_WRAPPER):
                response.data = self.RESPONSE_WRAPPER(response.data)
            elif response.status_code not in self.EXEMPT_STATUS_CODES:
                response.data = self.default_response_wrapper(response.data)

        return super().finalize_response(request, response, *args, **kwargs)


class UserModelViewSet(CustomViewSetMixin, SimpleGenericViewSet, mixins.RetrieveModelMixin, mixins.UpdateModelMixin):
    """
    用户视图的view set 不支持创建，删除，和列表视图
    """


class ReadOnlyViewSet(SimpleGenericViewSet, mixins.ListModelMixin, mixins.RetrieveModelMixin):
    """
    用户视图的view set 不支持创建，删除，和列表视图
    """


class AdminModelViewSet(CustomViewSetMixin, ModelViewSet, SimpleGenericViewSet):
    """
    管理员视角的ViewSet支持所有操作
    """

    permission_classes = [AdminPermission]
