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

from rest_framework.exceptions import PermissionDenied

from bkflow.permission.models import TokenPermissionType
from bkflow.permission.permissions import BaseMockTokenPermission, BaseTokenPermission
from bkflow.permission.services import get_valid_token
from bkflow.template.models import Template, TemplateSnapshot
from bkflow.template.serializers.template import TemplateRelatedResourceSerializer


def resolve_scoped_request_data(request):
    """合并 query 与 body 的空间/模板坐标，并拒绝二者不一致的走私请求。

    非 GET 请求以 body 为准；body 未提供时兼容旧客户端从 query 传参。
    query 与 body 同时出现且值不同，直接拒绝，不能只按其中一处鉴权、
    另一处执行业务。
    """
    query = getattr(request, "query_params", None) or getattr(request, "GET", {})
    data = getattr(request, "data", None)
    data = data if hasattr(data, "get") else {}
    resolved = {}
    for key in ("space_id", "template_id"):
        query_value = query.get(key)
        data_value = data.get(key)
        if query_value is not None and data_value is not None and str(query_value) != str(data_value):
            raise PermissionDenied(f"{key} mismatch between query and body")
        value = data_value if data_value is not None else query_value
        if value is not None:
            resolved[key] = value
    return resolved


class TemplateResourceTargetMixin:
    """解析对象级模板资源鉴权所需的 (space_id, template_id)。"""

    STATELESS_DETAIL_FALSE_ACTIONS = {"analysis_constants_ref", "draw_pipeline"}
    SPACE_TOKEN_LIST_ACTIONS = {"list_template", "batch_get_template_version"}
    WEBHOOK_VERIFY_ACTIONS = {"verify_webhook_configuration"}

    @staticmethod
    def get_resource_target(obj):
        """快照不存储空间信息，鉴权坐标取自其所属模板；资源无效时返回 None。"""
        if isinstance(obj, TemplateSnapshot):
            template = Template.objects.filter(id=obj.template_id).first()
            if template is None:
                return None
            return template.space_id, template.id
        space_id = getattr(obj, "space_id", None)
        if space_id is None:
            return None
        return space_id, obj.id

    @staticmethod
    def _is_detail_request(view):
        lookup_field = getattr(view, "lookup_field", "pk")
        lookup_kwarg = getattr(view, "lookup_url_kwarg", None) or lookup_field
        return view.kwargs.get(lookup_kwarg) is not None

    def _has_space_token(self, request, space_id, required_permissions=None):
        if space_id in (None, ""):
            return False
        token = get_valid_token(getattr(request, "token", ""), request.user.username, space_id, request)
        if token is None:
            return False
        resource_type = self.get_resource_type()
        for grant in token.get_grants():
            if grant.resource_type != resource_type:
                continue
            if required_permissions is None or grant.permission_type in required_permissions:
                return True
        return False

    def _check_template_version_list_permission(self, request, view):
        template_id = getattr(request, "query_params", request.GET).get("template_id")
        if not template_id:
            return False
        try:
            template = Template.objects.filter(id=int(template_id)).first()
        except (TypeError, ValueError):
            return False
        if template is None:
            return False
        return self.has_object_permission(request, view, template)

    def _has_detail_false_permission(self, request, view, allow_stateless=False):
        action = getattr(view, "action", None)
        if allow_stateless and action in self.STATELESS_DETAIL_FALSE_ACTIONS:
            return bool(getattr(request.user, "is_authenticated", False))
        # clear_draft_snapshot 在视图内部手动调用 check_object_permissions(request, template)
        if action == "clear_draft_snapshot":
            return True
        if action == "list":
            return self._check_template_version_list_permission(request, view)
        if action in self.SPACE_TOKEN_LIST_ACTIONS:
            space_id = resolve_scoped_request_data(request).get("space_id")
            return self._has_space_token(request, space_id)
        if action in self.WEBHOOK_VERIFY_ACTIONS:
            space_id = resolve_scoped_request_data(request).get("space_id")
            return self._has_space_token(
                request,
                space_id,
                required_permissions={TokenPermissionType.EDIT.value, TokenPermissionType.MOCK.value},
            )
        return False


class TemplatePermission(TemplateResourceTargetMixin, BaseTokenPermission):
    def get_resource_type(self):
        return "TEMPLATE"

    def has_permission(self, request, view):
        if view.action in getattr(view, "MOCK_ABOVE_ACTIONS", ()):
            return False
        if self._is_detail_request(view):
            return True
        return self._has_detail_false_permission(request, view, allow_stateless=True)

    def has_object_permission(self, request, view, obj):
        if view.action in getattr(view, "MOCK_ABOVE_ACTIONS", ()):
            return False

        target = self.get_resource_target(obj)
        if target is None:
            return False
        space_id, template_id = target

        has_edit_permission = self.has_edit_permission(
            request.user.username,
            space_id,
            template_id,
            request.token,
            request=request,
            target_resource_type="TEMPLATE",
        )

        if view.action in getattr(view, "EDIT_ABOVE_ACTIONS", ()):
            return has_edit_permission

        has_view_permission = self.has_view_permission(
            request.user.username,
            space_id,
            template_id,
            request.token,
            request=request,
            target_resource_type="TEMPLATE",
        )
        return has_view_permission or has_edit_permission


class ScopePermission(TemplateResourceTargetMixin, BaseTokenPermission):
    def get_resource_type(self):
        return "SCOPE"

    def has_permission(self, request, view):
        if view.action in getattr(view, "MOCK_ABOVE_ACTIONS", ()):
            return False
        if self._is_detail_request(view):
            return True
        return self._has_detail_false_permission(request, view, allow_stateless=False)

    def has_object_permission(self, request, view, obj):
        target = self.get_resource_target(obj)
        if target is None:
            return False
        space_id, template_id = target

        has_mock_permission = self.has_mock_permission(
            request.user.username,
            space_id,
            template_id,
            request.token,
            request=request,
            target_resource_type="TEMPLATE",
        )
        if view.action in getattr(view, "MOCK_ABOVE_ACTIONS", ()):
            return has_mock_permission

        has_edit_permission = self.has_edit_permission(
            request.user.username,
            space_id,
            template_id,
            request.token,
            request=request,
            target_resource_type="TEMPLATE",
        )
        if view.action in getattr(view, "EDIT_ABOVE_ACTIONS", ()):
            return has_edit_permission or has_mock_permission

        has_view_permission = self.has_view_permission(
            request.user.username,
            space_id,
            template_id,
            request.token,
            request=request,
            target_resource_type="TEMPLATE",
        )
        has_operate_permission = False
        if view.action in ["preview_task_tree"]:
            has_operate_permission = self.has_operate_permission(
                request.user.username,
                space_id,
                template_id,
                request.token,
                request=request,
                target_resource_type="TEMPLATE",
            )
        return has_view_permission or has_edit_permission or has_operate_permission or has_mock_permission


class TemplateMockPermission(TemplateResourceTargetMixin, BaseMockTokenPermission):
    def has_permission(self, request, view):
        if self._is_detail_request(view):
            return True
        if getattr(view, "action", None) == "clear_draft_snapshot":
            return True
        if getattr(view, "action", None) == "list":
            return self._check_template_version_list_permission(request, view)
        return False

    def has_object_permission(self, request, view, obj):
        target = self.get_resource_target(obj)
        if target is None:
            return False
        space_id, template_id = target
        return self.has_mock_permission(
            request.user.username,
            space_id,
            template_id,
            request.token,
            request=request,
            target_resource_type="TEMPLATE",
        )


class TemplateRelatedResourcePermission(BaseMockTokenPermission):
    EDIT_PERMISSION = "edit"
    VIEW_PERMISSION = "view"
    MOCK_PERMISSION = "mock"
    DEFAULT_PERMISSION = VIEW_PERMISSION

    def get_resource_type(self):
        return "TEMPLATE"

    def get_action_perm(self, view):
        return getattr(view, "PERM_MAPPINGS", {}).get(
            view.action, getattr(view, "DEFAULT_PERMISSION", self.DEFAULT_PERMISSION)
        )

    def resolve_scope(self, request):
        return resolve_scoped_request_data(request)

    def _verify_scope_permission(self, request, view, space_id, template_id):
        action_perms = self.get_action_perm(view)
        if isinstance(action_perms, str):
            action_perms = (action_perms,)
        template_permission = any(
            getattr(self, f"has_{action_perm}_permission")(
                request.user.username,
                space_id,
                template_id,
                request.token,
                request=request,
                target_resource_type="TEMPLATE",
            )
            for action_perm in action_perms
        )
        if not template_permission:
            return self.has_scope_mock_permission(
                request.user.username,
                space_id,
                template_id,
                request.token,
                request=request,
                target_resource_type="TEMPLATE",
            )
        return template_permission

    def has_permission(self, request, view):
        ser = TemplateRelatedResourceSerializer(data=self.resolve_scope(request))
        ser.is_valid(raise_exception=True)
        space_id, template_id = ser.validated_data["space_id"], ser.validated_data["template_id"]
        return self._verify_scope_permission(request, view, space_id, template_id)

    def has_object_permission(self, request, view, obj):
        obj_space_id = getattr(obj, "space_id", None)
        obj_template_id = getattr(obj, "template_id", None)
        if obj_space_id is None or obj_template_id is None:
            return False
        scope = self.resolve_scope(request)
        if scope.get("space_id") is not None and str(scope["space_id"]) != str(obj_space_id):
            return False
        if scope.get("template_id") is not None and str(scope["template_id"]) != str(obj_template_id):
            return False
        return self._verify_scope_permission(request, view, obj_space_id, obj_template_id)
