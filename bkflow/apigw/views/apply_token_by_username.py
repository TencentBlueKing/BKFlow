"""
接入应用为指定用户申请 BKFlow Token。

该入口与普通 apply_token 分离，由调用方显式传入票据被授权用户。
调用应用仍需通过 API 网关认证、资源权限和目标空间绑定校验。
"""
import json

from apigw_manager.apigw.decorators import apigw_require
from blueapps.account.decorators import login_exempt
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from pytimeparse import parse

from bkflow.apigw.decorators import check_jwt_and_space, return_json_response
from bkflow.apigw.exceptions import CreateTokenException
from bkflow.apigw.serializers.token import TokenResourceValidator
from bkflow.apigw.serializers.token_by_username import (
    ApiGwTokenByUsernameSerializer,
    CompositeTokenByUsernameSerializer,
)
from bkflow.permission.grants import Grant
from bkflow.permission.services import issue_token
from bkflow.space.configs import TokenAutoRenewalConfig, TokenExpirationConfig
from bkflow.space.models import SpaceConfig
from bkflow.utils import err_code


@login_exempt
@csrf_exempt
@require_POST
@apigw_require
@check_jwt_and_space
@return_json_response
def apply_token_by_username(request, space_id):
    """
    data : {
        "space_id": 1,
        "user": "xxx",
        "resource_type": "TEMPLATE",
        "resource_id": 1,
        "permission_type": "VIEW"
    }
    """
    data = json.loads(request.body)

    legacy_keys = {"resource_type", "resource_id", "permission_type"}
    is_composite_request = isinstance(data, dict) and not (legacy_keys & data.keys()) and "grants" in data
    if is_composite_request:
        if not settings.TOKEN_COMPOSITE_ENABLED:
            raise CreateTokenException(_("组合 Token 申请功能未启用"))
        ser = CompositeTokenByUsernameSerializer(data=data, context={"space_id": space_id})
    else:
        ser = ApiGwTokenByUsernameSerializer(data=data)
    ser.is_valid(raise_exception=True)
    username = ser.validated_data["username"]

    # 获取空间下的过期时间配置
    expiration = SpaceConfig.get_config(space_id, config_name=TokenExpirationConfig.name)

    try:
        expiration_seconds = parse(expiration)
        if expiration_seconds is None:
            raise ValueError("Invalid token expiration")
    except Exception:
        raise CreateTokenException()

    if is_composite_request:
        grants = ser.validated_data["grants"]
    else:
        TokenResourceValidator(space_id, ser.data["resource_type"], ser.data["resource_id"]).validate()
        grants = [
            Grant(
                resource_type=ser.validated_data["resource_type"],
                resource_id=ser.validated_data["resource_id"],
                permission_type=ser.validated_data["permission_type"],
            )
        ]

    token = issue_token(
        space_id,
        username,
        grants,
        expiration_seconds,
        SpaceConfig.get_config(space_id, TokenAutoRenewalConfig.name) == "true",
    )
    if is_composite_request:
        response_data = {
            "space_id": int(token.space_id),
            "user": token.user,
            "token": token.token,
            "expired_time": token.expired_time,
            "grants": [grant.as_dict() for grant in token.get_grants()],
        }
    else:
        response_data = token.to_json()
    return {"result": True, "data": response_data, "code": err_code.SUCCESS.code}
