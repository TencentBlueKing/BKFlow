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

from rest_framework.decorators import action
from rest_framework.response import Response

from bkflow.plugin.permissions import (
    PluginSpaceConsistencyPermission,
    PluginSpaceSuperuserPermission,
    PluginTokenPermissions,
)
from bkflow.plugin_catalog.serializers.catalog import SpaceIdQuerySerializer
from bkflow.plugin_catalog.serializers.node import (
    PluginStatusesSerializer,
    PluginVersionsQuerySerializer,
    VersionDiffSerializer,
)
from bkflow.plugin_catalog.serializers.picker import PluginPickerQuerySerializer
from bkflow.plugin_catalog.services.canvas_picker_service import PluginCanvasPickerService
from bkflow.plugin_catalog.services.canvas_version_service import PluginCanvasVersionService
from bkflow.plugin_catalog.services.guard_service import PluginCatalogGuardService
from bkflow.plugin_catalog.services.migration_service import PluginCatalogMigrationService
from bkflow.space.tenant import TenantScopeMixin
from bkflow.utils.permissions import AdminPermission
from bkflow.utils.views import SimpleGenericViewSet

logger = logging.getLogger("root")


class PluginPickerViewSet(TenantScopeMixin, SimpleGenericViewSet):
    """
    画布统一选择列表：供流程画布的「选择插件」面板使用。

    权限沿用 bkflow/plugin 模块既有组合，画布编辑态常见是 token 鉴权。
    """

    permission_classes = [AdminPermission | PluginSpaceSuperuserPermission | PluginTokenPermissions]

    def list(self, request, *args, **kwargs):
        ser = PluginPickerQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginCanvasPickerService.list_pickable_plugins(
            space_id=data["space_id"],
            directory_id=data["directory_id"],
            plugin_type=data["plugin_type"],
            keyword=data.get("keyword"),
            ordering=data["ordering"],
            page=data["page"],
            page_size=data["page_size"],
        )
        return Response(result)


class PluginNodeViewSet(TenantScopeMixin, SimpleGenericViewSet):
    """
    节点配置面板相关接口：批量查询插件当前状态（渲染「已停用」提示条）、
    查询插件可选版本列表、计算版本切换/换插件时的参数差异。

    节点配置面板属于画布编辑态，权限沿用画布侧的组合。
    """

    permission_classes = [
        PluginSpaceConsistencyPermission,
        AdminPermission | PluginSpaceSuperuserPermission | PluginTokenPermissions,
    ]

    @action(detail=False, methods=["POST"], url_path="statuses")
    def statuses(self, request, *args, **kwargs):
        """批量查询插件当前状态。"""
        ser = PluginStatusesSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        results = PluginCatalogGuardService.batch_get_status(
            space_id=data["space_id"], identities=data["items"]
        )
        return Response({"results": results})

    @action(detail=False, methods=["GET"], url_path="versions")
    def versions(self, request, *args, **kwargs):
        """该插件可选版本列表。"""
        ser = PluginVersionsQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginCanvasVersionService.list_versions(
            space_id=data["space_id"],
            plugin_type=data["plugin_type"],
            source_key=data.get("source_key"),
            plugin_code=data["plugin_code"],
        )
        return Response(result)

    @action(detail=False, methods=["POST"], url_path="version_diff")
    def version_diff(self, request, *args, **kwargs):
        """版本切换/换插件的参数差异计算。"""
        ser = VersionDiffSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginCanvasVersionService.diff(
            space_id=data["space_id"],
            from_identity=data["from_plugin"],
            to_identity=data["to_plugin"],
            current_inputs=data.get("current_inputs"),
        )
        return Response(result)


class PluginCatalogMigrationViewSet(TenantScopeMixin, SimpleGenericViewSet):
    """画布侧只读查询空间是否已启用插件目录。

    面向画布前端的普通编排用户，权限沿用画布侧 picker/node 的组合，
    即持有效 BKFLOW_TOKEN 即可读取。

    仅提供只读状态查询，不提供任何触发迁移的入口（迁移仍只有运维命令一条通道）。
    """

    permission_classes = [AdminPermission | PluginSpaceSuperuserPermission | PluginTokenPermissions]

    @action(detail=False, methods=["GET"], url_path="migration_status")
    def status(self, request, *args, **kwargs):
        ser = SpaceIdQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        space_id = ser.validated_data["space_id"]
        # 与 4.1 空间配置接口返回完全一致的内容（ready/migrated_at/migrated_by/legacy_snapshot）
        return Response({"space_id": space_id, **PluginCatalogMigrationService.get_status_view(space_id)})
