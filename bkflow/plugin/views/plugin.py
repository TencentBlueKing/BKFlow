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

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django_filters import FilterSet
from drf_yasg.utils import swagger_auto_schema
from pipeline.component_framework.models import ComponentModel
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ViewSet

from bkflow.plugin.handlers import PluginQueryDispatcher
from bkflow.plugin.models import SpacePluginConfig as SpacePluginConfigModel
from bkflow.plugin.permissions import (
    PluginSpaceConsistencyPermission,
    PluginSpaceSuperuserPermission,
    PluginTokenPermissions,
)
from bkflow.plugin.serializers.comonent import (
    ComponentDetailQuerySerializer,
    ComponentListQuerySerializer,
    ComponentModelDetailSerializer,
    ComponentModelListSerializer,
    PluginType,
    UniformPluginSerializer,
)
from bkflow.plugin.serializers.plugin_detail import PluginDetailRequestSerializer
from bkflow.plugin.services.plugin_detail import PluginDetailService
from bkflow.plugin.space_plugin_config_parser import SpacePluginConfigParser
from bkflow.plugin_catalog.models import (
    PluginCatalogStatus,
    PluginType as CatalogPluginType,
    SpacePluginCatalogEntry,
)
from bkflow.plugin_catalog.services.migration_service import PluginMigrationService
from bkflow.space.configs import SpacePluginConfig
from bkflow.space.models import SpaceConfig
from bkflow.space.tenant import TenantScopeMixin
from bkflow.utils.mixins import BKFLOWCommonMixin
from bkflow.utils.permissions import AdminPermission
from bkflow.utils.views import ReadOnlyViewSet

logger = logging.getLogger("root")


class PluginDetailView(TenantScopeMixin, APIView):
    """返回三类插件统一的原生表单详情。"""

    permission_classes = [
        PluginSpaceConsistencyPermission,
        AdminPermission | PluginSpaceSuperuserPermission | PluginTokenPermissions,
    ]

    def post(self, request):
        """按认证用户和请求上下文查询插件详情。"""
        serializer = PluginDetailRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        service = PluginDetailService(
            space_id=data["space_id"],
            template_id=data["template_id"],
            operator=request.user.username,
            scope_type=data["scope_type"],
            scope_value=data["scope_value"],
        )
        detail = service.get_detail(
            plugin_type=data["plugin_type"],
            plugin_code=data["plugin_code"],
            plugin_version=data["plugin_version"],
            source_key=data["source_key"],
        )
        return Response({"result": True, "message": "", "data": detail})


class ComponentModelFilter(FilterSet):
    class Meta:
        model = ComponentModel
        fields = ["version"]


class ComponentModelSetViewSet(TenantScopeMixin, BKFLOWCommonMixin, ReadOnlyViewSet):
    queryset = ComponentModel.objects.filter(status=True).exclude(code__in=["remote_plugin", "uniform_api"])
    retrieve_queryset = ComponentModel.objects.filter(status=True).order_by("name")
    serializer_class = ComponentModelListSerializer
    retrieve_serializer_class = ComponentModelDetailSerializer
    filterset_class = ComponentModelFilter
    pagination_class = None
    lookup_field = "code"
    permission_classes = [AdminPermission | PluginSpaceSuperuserPermission | PluginTokenPermissions]

    def get_queryset(self):
        queryset = super().get_queryset()

        # 通过 serializer 统一解析入参，复用 BooleanField 校验逻辑
        params_ser = ComponentListQuerySerializer(data=self.request.query_params)
        params_ser.is_valid(raise_exception=True)
        validated = params_ser.validated_data

        # 过滤系统配置插件
        space_id = validated["space_id"]
        system_allow_list = SpacePluginConfigModel.objects.get_space_allow_list(space_id)
        space_plugins = set(settings.SPACE_PLUGIN_LIST) - set(system_allow_list)
        if space_plugins:
            queryset = queryset.exclude(code__in=list(space_plugins))

        if PluginMigrationService.is_ready(space_id):
            # 已迁移空间：内置插件可见性统一由插件目录 status 决定，
            # 与 PluginSchemaService.list_plugins / PluginCanvasService.list_pickable_plugins 保持一致，
            # 不再套用旧的 SpacePluginConfig 黑白名单，也不允许 skip_space_config 绕过目录状态。
            enabled_builtin_codes = SpacePluginCatalogEntry.objects.filter(
                space_id=space_id,
                plugin_type=CatalogPluginType.BUILTIN,
                status=PluginCatalogStatus.ENABLE,
                is_deleted=False,
            ).values_list("plugin_code", flat=True)
            return queryset.filter(code__in=enabled_builtin_codes)

        if validated.get("skip_space_config", False):
            # skip_space_config 仅允许系统管理员或空间管理员使用，防止普通 Token 绕过插件过滤
            if not (
                self.request.user.is_superuser or PluginSpaceSuperuserPermission().has_permission(self.request, self)
            ):
                raise PermissionDenied(_("仅系统管理员或空间管理员可使用 skip_space_config 参数"))
        else:
            # 过滤空间配置插件
            scope_type = validated.get("scope_type")
            scope_id = validated.get("scope_id")
            scope_code = f"{scope_type}_{scope_id}"
            space_plugin_config = SpaceConfig.get_config(space_id=space_id, config_name=SpacePluginConfig.name)
            if space_plugin_config:
                parser = SpacePluginConfigParser(space_plugin_config)
                queryset = parser.get_filtered_plugin_qs(scope_code, queryset)
        return queryset

    @swagger_auto_schema(query_serializer=ComponentListQuerySerializer)
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @swagger_auto_schema(query_serializer=ComponentDetailQuerySerializer)
    def retrieve(self, request, *args, **kwargs):
        query_ser = ComponentDetailQuerySerializer(
            data=request.query_params, context={"plugin_code": kwargs[self.lookup_field]}
        )
        query_ser.is_valid(raise_exception=True)
        return super().retrieve(request, *args, **kwargs)


class UniformPluginViewSet(TenantScopeMixin, ViewSet):
    @action(detail=False, methods=["post"])
    def get_plugin_detail(self, request, *args, **kwargs):
        serializer = UniformPluginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plugin_data = {}
        for plugin_type in PluginType:
            if plugin_type.value not in serializer.validated_data:
                continue
            try:
                dispatcher = PluginQueryDispatcher(plugin_type=plugin_type.value, data=serializer.validated_data)
                plugin_detail = dispatcher.instance.get_plugin_detail()
                plugin_data[plugin_type.value] = plugin_detail
            except Exception as e:
                err_msg = f"Failed to retrieve plugin details for {plugin_type}: {e}"
                logger.error(err_msg)
                return Response(exception=True, data={"detail": err_msg})

        return Response({"data": plugin_data})
