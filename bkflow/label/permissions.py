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

from bkflow.permission.permissions import BaseTokenPermission
from bkflow.permission.services import get_valid_token


class LabelPermission(BaseTokenPermission):
    def get_resource_type(self):
        return "LABEL"

    def has_permission(self, request, view):
        lookup_field = getattr(view, "lookup_field", "pk")
        lookup_kwarg = getattr(view, "lookup_url_kwarg", None) or lookup_field
        if view.kwargs.get(lookup_kwarg) is not None:
            return True
        if view.action in ("list", "get_label_ref_count"):
            space_id = getattr(request, "query_params", request.GET).get("space_id")
            if not space_id:
                return False
            return get_valid_token(getattr(request, "token", ""), request.user.username, space_id, request) is not None
        return False

    def has_object_permission(self, request, view, obj):
        has_edit_permission = self.has_edit_permission(request.user.username, obj.space_id, obj.id, request.token)

        if view.action in view.EDIT_ABOVE_ACTIONS:
            return has_edit_permission

        has_view_permission = self.has_view_permission(request.user.username, obj.space_id, obj.id, request.token)
        return has_view_permission or has_edit_permission
