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

from blueapps.account.decorators import login_exempt
from django.conf import settings
from django.utils.decorators import method_decorator
from django_filters import FilterSet
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from bkflow.constants import VariableType
from bkflow.space.permissions import SpaceSuperuserPermission
from bkflow.space.tenant import TenantScopeMixin, ensure_space_management_permission
from bkflow.utils.permissions import AdminPermission, AppInternalPermission
from bkflow.utils.views import AdminModelViewSet
from bkflow.variable_manager.models import VariableManager
from bkflow.variable_manager.serializers import VariableManagerSerializer


class VariableFilterSet(FilterSet):
    class Meta:
        model = VariableManager
        fields = {
            "id": ["exact"],
            "space_id": ["exact"],
            "variable_type": ["exact"],
            "key": ["exact"],
            "name": ["icontains"],
            "creator": ["exact"],
        }


class VariableViewSet(TenantScopeMixin, AdminModelViewSet):
    queryset = VariableManager.objects.filter(is_deleted=False)
    permission_classes = [AdminPermission | SpaceSuperuserPermission]
    serializer_class = VariableManagerSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = VariableFilterSet

    def check_permissions(self, request):
        super().check_permissions(request)
        if settings.ENABLE_MULTI_TENANT_MODE:
            space_id = request.query_params.get("space_id") or (
                request.data.get("space_id") if hasattr(request.data, "get") else None
            )
            lookup = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
            if not space_id and lookup:
                space_id = VariableManager.objects.filter(pk=lookup).values_list("space_id", flat=True).first()
            if space_id:
                ensure_space_management_permission(request, space_id)


@method_decorator(login_exempt, name="dispatch")
class VariableInternalViewSet(TenantScopeMixin, AdminModelViewSet):
    tenant_internal_api = True
    queryset = VariableManager.objects.all()
    permission_classes = [AdminPermission | AppInternalPermission]

    @action(methods=["GET"], detail=False)
    def get_variable(self, request):
        space_id = request.query_params["space_id"]
        tenant_id = request.query_params.get("tenant_id")
        if settings.ENABLE_MULTI_TENANT_MODE:
            from bkflow.space.models import Space
            from bkflow.utils.tenant import GLOBAL_TENANT_ID

            if not isinstance(tenant_id, str) or not tenant_id.strip():
                raise PermissionDenied("内部调用缺少可信租户")
            space = Space.objects.filter(id=space_id, is_deleted=False).only("tenant_mode", "tenant_id").first()
            if space is None:
                raise PermissionDenied("空间不存在")
            if space.tenant_mode == "global":
                if space.tenant_id != GLOBAL_TENANT_ID:
                    raise PermissionDenied("空间归属无效")
                # 首期空间变量未划分共享范围前，默认不向业务租户注入 system 空间变量
                if tenant_id != GLOBAL_TENANT_ID:
                    return Response({})
            elif space.tenant_id != tenant_id:
                raise PermissionDenied("空间不属于当前租户")
        variables = self.queryset.filter(
            space_id=space_id, variable_type=VariableType.SPACE.value, is_deleted=False
        ).only("key", "value")
        data = {"${_space_%s}" % c.key: c.value for c in variables}
        return Response(data)
