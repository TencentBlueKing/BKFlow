"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the
specific language governing permissions and limitations under the License.

We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import logging

from drf_yasg.utils import swagger_auto_schema
from rest_framework.decorators import action
from rest_framework.response import Response

from bkflow.plugin.permissions import (
    PluginSpaceConsistencyPermission,
    PluginSpaceSuperuserPermission,
    PluginTokenPermissions,
)
from bkflow.plugin_catalog.serializers.base import SpaceScopedSerializer
from bkflow.plugin_catalog.serializers.canvas import (
    PluginPickerQuerySerializer,
    PluginStatusQuerySerializer,
    PluginVersionDiffSerializer,
    PluginVersionsQuerySerializer,
)
from bkflow.plugin_catalog.services.canvas_service import PluginCanvasService
from bkflow.plugin_catalog.services.plugin_guard_service import PluginGuardService
from bkflow.plugin_catalog.services.migration_service import PluginMigrationService
from bkflow.space.tenant import TenantScopeMixin
from bkflow.utils.permissions import AdminPermission
from bkflow.utils.views import SimpleGenericViewSet

logger = logging.getLogger("root")


class PluginCanvasViewSet(TenantScopeMixin, SimpleGenericViewSet):
    """
    画布侧接口：选插件面板、节点配置面板、插件目录迁移状态。
    """

    permission_classes = [
        PluginSpaceConsistencyPermission,
        AdminPermission | PluginSpaceSuperuserPermission | PluginTokenPermissions,
    ]

    @swagger_auto_schema(
        operation_summary="画布统一选择列表：可挑选的插件（筛选 / 搜索 / 排序 / 分页）",
        query_serializer=PluginPickerQuerySerializer,
    )
    @action(detail=False, methods=["GET"], url_path="picker")
    def picker(self, request, *args, **kwargs):
        ser = PluginPickerQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginCanvasService.list_pickable_plugins(
            space_id=data["space_id"],
            directory_id=data["directory_id"],
            plugin_type=data["plugin_type"],
            keyword=data.get("keyword"),
            ordering=data["ordering"],
            page=data["page"],
            page_size=data["page_size"],
        )
        return Response(result)

    @swagger_auto_schema(
        method="post",
        operation_summary="批量查询插件当前状态（渲染「已停用 / 已失效」提示条）",
        request_body=PluginStatusQuerySerializer,
    )
    @action(detail=False, methods=["POST"], url_path="statuses")
    def statuses(self, request, *args, **kwargs):
        """批量查询插件当前状态。"""
        ser = PluginStatusQuerySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        results = PluginGuardService.batch_get_status(
            space_id=data["space_id"], identities=data["items"]
        )
        return Response({"results": results})

    @swagger_auto_schema(
        method="get",
        operation_summary="插件可选版本列表",
        query_serializer=PluginVersionsQuerySerializer,
    )
    @action(detail=False, methods=["GET"], url_path="versions")
    def versions(self, request, *args, **kwargs):
        """该插件可选版本列表。"""
        ser = PluginVersionsQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginCanvasService.list_versions(
            space_id=data["space_id"],
            plugin_type=data["plugin_type"],
            source_key=data.get("source_key"),
            plugin_code=data["plugin_code"],
        )
        return Response(result)

    @swagger_auto_schema(
        method="post",
        operation_summary="版本切换 / 换插件的参数差异计算",
        request_body=PluginVersionDiffSerializer,
    )
    @action(detail=False, methods=["POST"], url_path="version_diff")
    def version_diff(self, request, *args, **kwargs):
        """版本切换/换插件的参数差异计算。"""
        ser = PluginVersionDiffSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginCanvasService.version_diff(
            space_id=data["space_id"],
            from_identity=data["from_plugin"],
            to_identity=data["to_plugin"],
            current_inputs=data.get("current_inputs"),
        )
        return Response(result)

    @swagger_auto_schema(
        method="get",
        operation_summary="空间是否已启用插件目录（只读）",
        query_serializer=SpaceScopedSerializer,
    )
    @action(detail=False, methods=["GET"], url_path="migration_status")
    def migration_status(self, request, *args, **kwargs):
        ser = SpaceScopedSerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        space_id = ser.validated_data["space_id"]
        return Response({"space_id": space_id, **PluginMigrationService.get_status_view(space_id)})
