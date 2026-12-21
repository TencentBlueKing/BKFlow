from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied

from bkflow.permission.services import get_valid_token
from bkflow.space.configs import SuperusersConfig
from bkflow.space.models import SpaceConfig
from bkflow.utils.permissions import SPACE_PERMISSION_DENIED_CODE, mark_permission_denied_code


def get_request_space_id(request):
    """POST 使用 body 空间，其他请求保持 query 优先。"""
    if request.method.upper() == "POST":
        query_space_id = request.query_params.get("space_id")
        body_space_id = request.data.get("space_id")
        if query_space_id is not None and body_space_id is not None and str(query_space_id) != str(body_space_id):
            raise PermissionDenied("query 与 body 的 space_id 不一致")
        return body_space_id
    return request.query_params.get("space_id") or request.data.get("space_id")


class PluginSpaceConsistencyPermission(permissions.BasePermission):
    """拒绝 POST query 与 body 中相互冲突的空间 ID。"""

    def has_permission(self, request, view):
        get_request_space_id(request)
        return True


class PluginTokenPermissions(permissions.BasePermission):
    """根据 token 判断用户请求的空间是否对应"""

    def has_permission(self, request, view):
        space_id = get_request_space_id(request)
        if not space_id:
            return False
        return get_valid_token(request.token, request.user.username, space_id, request) is not None


class PluginSpaceSuperuserPermission(permissions.BasePermission):
    """根据判断用户是否是请求空间管理员"""

    FAIL_CODE = SPACE_PERMISSION_DENIED_CODE

    def has_permission(self, request, view):
        space_id = get_request_space_id(request)
        if not space_id:
            mark_permission_denied_code(request, self.FAIL_CODE)
            return False
        space_superusers = SpaceConfig.get_config(space_id, SuperusersConfig.name)
        is_space_superuser = request.user.username in space_superusers
        setattr(request, "is_space_superuser", is_space_superuser)
        if not is_space_superuser:
            mark_permission_denied_code(request, self.FAIL_CODE)
        return is_space_superuser
