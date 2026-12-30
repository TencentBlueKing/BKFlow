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

import hmac

from django.conf import settings
from rest_framework import permissions

# 权限失败时返回给前端的业务 code。
# 未在此登记的失败原因统一回落到 DRF 默认的 `permission_denied`。
PERMISSION_DENIED_CODE = "permission_denied"
SPACE_PERMISSION_DENIED_CODE = "space_permission_denied"

# request 上承载「权限失败 code」的属性名。
# 这是一个**通用槽位**：所有权限类都往这里写自己失败的具体 code，
PERMISSION_DENIED_CODE_ATTR = "permission_denied_code"


def mark_permission_denied_code(request, code):
    """在 request 上标记权限失败的业务 code。

    权限类判定失败时调用；注意**只标记、不抛异常**——DRF 的 `A | B` 组合是
    短路求值（`op1.has_permission() or op2.has_permission()`），权限类里抛异常
    会让右侧的权限类不再被检查（平台超管会被空间权限误伤）。
    """
    setattr(request, PERMISSION_DENIED_CODE_ATTR, code)


class AdminPermission(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.user.is_superuser and not getattr(settings, "BLOCK_ADMIN_PERMISSION", False)

    def has_object_permission(self, request, view, obj):
        return request.user.is_superuser and not getattr(settings, "BLOCK_ADMIN_PERMISSION", False)


class AppInternalPermission(permissions.BasePermission):
    """用于内部模块间调用的权限校验"""

    @staticmethod
    def _app_internal_token_validation(request):
        token = getattr(request, "app_internal_token", "")
        expected = getattr(settings, "APP_INTERNAL_TOKEN", "")
        if (
            token and expected and hmac.compare_digest(str(token), str(expected))
        ) or settings.APP_INTERNAL_VALIDATION_SKIP:
            return True
        return False

    def has_permission(self, request, view):
        return self._app_internal_token_validation(request)

    def has_object_permission(self, request, view, obj):
        return self._app_internal_token_validation(request)
