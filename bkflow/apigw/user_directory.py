# -*- coding: utf-8 -*-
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

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import PermissionDenied

from packages.bkapi.bk_user.client import Client

logger = logging.getLogger(__name__)
DIRECTORY_TIMEOUT_SECONDS = 5


def _lookup_tenant_user(tenant_id, username):
    """只使用 BKFlow 自身的应用身份查询，禁止代入目标用户的身份。"""
    client = Client(endpoint=settings.BK_API_URL_TMPL, stage=settings.BK_APIGW_STAGE_NAME)
    client.update_bkapi_authorization(bk_app_code=settings.BK_APP_CODE, bk_app_secret=settings.BK_APP_SECRET)
    response = client.api.retrieve_user.request(
        path_params={"bk_username": username},
        headers={"X-Bk-Tenant-Id": tenant_id},
        timeout=DIRECTORY_TIMEOUT_SECONDS,
        allow_redirects=False,
        verify=True,
    )
    if response.status_code != 200:
        logger.warning("Tenant user lookup failed: HTTP %s", response.status_code)
        return None
    client.check_response_apigateway_error(response)
    body = response.json()
    if not isinstance(body, dict) or body.get("result", True) is not True or str(body.get("code", 0)) != "0":
        return None
    return body.get("data")


def ensure_active_tenant_user(tenant_id, username):
    """每次签发或复用前按请求租户核实目标，无法核实时统一拒绝。"""
    denied = _("无法确认目标用户为当前租户的有效用户")
    if not tenant_id or not re.fullmatch(r"[a-zA-Z0-9_@.-]+", username) or username in {".", ".."}:
        raise PermissionDenied(denied)
    try:
        user = _lookup_tenant_user(tenant_id, username)
    except Exception as exc:
        logger.warning("Tenant user lookup unavailable: %s", type(exc).__name__)
        raise PermissionDenied(denied) from None
    if (
        not isinstance(user, dict)
        or user.get("tenant_id") != tenant_id
        or user.get("bk_username") != username
        or user.get("status") != "enabled"
    ):
        raise PermissionDenied(denied)
