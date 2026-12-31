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

from apigw_manager.apigw.decorators import apigw_require
from blueapps.account.decorators import login_exempt
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework.exceptions import PermissionDenied

from bkflow.apigw.decorators import return_json_response
from bkflow.apigw.serializers.space import CreateSpaceSerializer
from bkflow.apigw.utils import get_space_config_presentation
from bkflow.plugin_catalog.models import CatalogChangeSource
from bkflow.plugin_catalog.services.migration_service import PluginMigrationService
from bkflow.space.models import SpaceCreateType
from bkflow.space.services import create_space as create_space_service
from bkflow.utils import err_code
from bkflow.utils.tenant import get_apigw_request_tenant_id, verified_gateway_username, verify_global_gateway_app


def _verify_global_space_request(request):
    """核验全租户创建身份：原始 JWT 应用字段、system 请求租户和已验证 system 用户。"""
    verify_global_gateway_app(request, getattr(getattr(request, "app", None), "bk_app_code", None))
    headers = getattr(request, "headers", {}) or {}
    if headers.get("X-Bk-Tenant-Id") != "system":
        raise PermissionDenied("全租户空间创建必须显式选择 system 租户")
    username = verified_gateway_username(request, "system")
    from bkflow.space.tenant import is_effective_system_user

    if not is_effective_system_user(username):
        raise PermissionDenied("全租户空间创建需要有效的 system 用户")
    return username


logger = logging.getLogger("root")


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@return_json_response
def create_space(request):
    """
    request.data :  {
        "space_name": "默认空间",
        "platform_url": "http:/xxx.com",
        "app_code": "xxx"
    }
    """
    data = json.loads(request.body)
    raw_app_code = data.get("app_code")
    if hasattr(request, "app") and request.app.bk_app_code not in settings.APP_WHITE_LIST:
        data["app_code"] = request.app.bk_app_code

    ser = CreateSpaceSerializer(data=data)

    ser.is_valid(raise_exception=True)
    if settings.ENABLE_MULTI_TENANT_MODE:
        tenant_id = get_apigw_request_tenant_id(request)
        if ser.validated_data["tenant_id"] != tenant_id:
            raise PermissionDenied("空间租户必须与应用本次请求租户一致")

    is_global = ser.validated_data["tenant_mode"] == "global"
    if is_global and not settings.ENABLE_GLOBAL_TENANT_SPACE_CREATE:
        raise PermissionDenied("全租户空间创建未开启")
    if is_global:
        if not hasattr(request, "app") or raw_app_code != request.app.bk_app_code:
            raise PermissionDenied("全租户空间只能绑定调用应用")
        username = _verify_global_space_request(request)
    else:
        username = request.user.username
    config = ser.validated_data.pop("config", None)
    space = create_space_service(
        ser.validated_data,
        create_type=SpaceCreateType.API.value,
        operator=username,
        extra_config=config,
        global_identity_verified=is_global,
    )
    # 新空间插件目录必然是空库，初始化同步执行即可，不需要 dry-run/重跑能力。
    # 初始化失败不阻塞空间创建：插件目录只是空间的管理视图，缺失时由
    # `manage.py initialize_plugin_catalog --space-id <id>` 补做，
    # 避免把空间创建这条核心链路拖垮。
    try:
        PluginMigrationService.initialize_space(
            space_id=space.id,
            operator=username,
            operate_source=CatalogChangeSource.APIGW,
        )
    except Exception:
        logger.exception("新空间插件目录初始化失败，可由 initialize_plugin_catalog 命令补做: space_id=%s", space.id)

    space_config_presentation = get_space_config_presentation(space.id)
    resp = {"space": space.to_json(), "config": space_config_presentation}
    return {"result": True, "data": resp, "code": err_code.SUCCESS.code}
