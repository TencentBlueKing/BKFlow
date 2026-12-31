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
import itertools
import logging

from django.conf import settings
from rest_framework import permissions

from bkflow.space.configs import SuperusersConfig
from bkflow.space.models import Space, SpaceConfig
from bkflow.space.tenant import is_effective_space_admin
from bkflow.template.models import Template, TemplateSnapshot
from bkflow.utils.permissions import SPACE_PERMISSION_DENIED_CODE, mark_permission_denied_code

logger = logging.getLogger("root")


class SpaceExemptionPermission(permissions.BasePermission):
    def has_permission(self, request, view):
        if view.action in ["create", "list"]:
            return True


class SpaceConfigExemptionPermission(permissions.BasePermission):
    def has_permission(self, request, view):
        if view.action in ["get_control_config", "check_space_config", "get_space_plugin_config"]:
            return True


class SpaceSuperuserPermission(permissions.BasePermission):
    obj_actions = ["retrieve", "update", "partial_update", "destroy"]

    FAIL_CODE = SPACE_PERMISSION_DENIED_CODE

    def has_permission(self, request, view):
        if settings.BLOCK_ADMIN_PERMISSION:
            # 平台侧全局关闭了管理员权限，与「不是空间管理员」不是一回事，不打标记
            return False

        lookup_field = getattr(view, "lookup_field", "pk")
        lookup_kwarg = getattr(view, "lookup_url_kwarg", None) or lookup_field
        if view.kwargs.get(lookup_kwarg) is not None:
            return True

        if view.basename == "space":
            if not settings.ENABLE_MULTI_TENANT_MODE:
                superusers = SpaceConfig.objects.filter(name=SuperusersConfig.name).values_list("json_value", flat=True)
                superusers = list(itertools.chain(*superusers))
                is_superuser = request.user.username in superusers
                if not is_superuser:
                    mark_permission_denied_code(request, self.FAIL_CODE)
                return is_superuser
            space_ids = SpaceConfig.objects.get_space_ids_of_superuser(request.user.username)
            is_superuser = any(is_effective_space_admin(request, space_id) for space_id in space_ids)
            if not is_superuser:
                mark_permission_denied_code(request, self.FAIL_CODE)
            return is_superuser

        if view.action in self.obj_actions:
            # 在 has_object_permission 中校验
            return True
        candidate_space_ids = {
            int(space_id)
            for space_id in [
                request.query_params.get("space_id"),
                request.data.get("space_id"),
                view.kwargs.get("space_id"),
            ]
            if space_id
        }
        if len(candidate_space_ids) != 1:
            logger.info(f"校验空间id不唯一: {candidate_space_ids}")
            mark_permission_denied_code(request, self.FAIL_CODE)
            return False
        space_id = candidate_space_ids.pop()
        is_space_superuser = is_effective_space_admin(request, space_id)
        setattr(request, "is_space_superuser", is_space_superuser)
        if not is_space_superuser:
            mark_permission_denied_code(request, self.FAIL_CODE)
        return is_space_superuser

    def has_object_permission(self, request, view, obj):
        if settings.BLOCK_ADMIN_PERMISSION:
            return False
        if isinstance(obj, Space):
            space_id = obj.id
        elif isinstance(obj, TemplateSnapshot):
            try:
                template = Template.objects.get(id=obj.template_id)
                space_id = template.space_id
            except Template.DoesNotExist:
                mark_permission_denied_code(request, self.FAIL_CODE)
                return False
        else:
            space_id = obj.space_id
        is_space_superuser = is_effective_space_admin(request, space_id)
        setattr(request, "is_space_superuser", is_space_superuser)
        if not is_space_superuser:
            mark_permission_denied_code(request, self.FAIL_CODE)
        return is_space_superuser
