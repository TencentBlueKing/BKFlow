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

from rest_framework.decorators import action
from rest_framework.response import Response

from bkflow.plugin_catalog.models import SpacePluginCatalogEntry
from bkflow.plugin_catalog.permissions import PLUGIN_CATALOG_ADMIN_PERMISSIONS
from bkflow.plugin_catalog.serializers.catalog import (
    AiClassifySerializer,
    BatchCategorySerializer,
    BatchStatusSerializer,
    EntryListQuerySerializer,
    EntryStatusSerializer,
    EntryUpdateSerializer,
    PluginDetailQuerySerializer,
    ReasonSerializer,
    ReferenceListQuerySerializer,
    SpaceIdQuerySerializer,
)
from bkflow.plugin_catalog.services.ai_classify_service import AiClassifyService
from bkflow.plugin_catalog.services.plugin_query_service import PluginQueryService
from bkflow.plugin_catalog.services.plugin_service import PluginService
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.plugin_catalog.views.base import PluginCatalogErrorMixin
from bkflow.space.tenant import TenantScopeMixin
from bkflow.utils.views import SimpleGenericViewSet

logger = logging.getLogger("root")


def _request_id(request):
    """取请求链路 ID，便于变更记录与网关/前端日志对齐；未启用时返回空串。"""
    return getattr(request, "request_id", "") or ""


class PluginAdminViewSet(PluginCatalogErrorMixin, TenantScopeMixin, SimpleGenericViewSet):
    """
    插件列表管理视图
    """

    permission_classes = PLUGIN_CATALOG_ADMIN_PERMISSIONS
    queryset = SpacePluginCatalogEntry.objects.all()
    lookup_value_regex = r"\d+"

    def list(self, request, *args, **kwargs):
        """
        列表页数据，过滤筛选
        """
        ser = EntryListQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        common_filters = {
            "space_id": data["space_id"],
            "directory_id": data["directory_id"],
            "plugin_type": data["plugin_type"],
            "source_key": data["source_key"],
            "keyword": data["keyword"],
        }
        result = PluginQueryService.list_entries(
            status=data["status"],
            ordering=data["ordering"],
            page=data["page"],
            page_size=data["page_size"],
            **common_filters,
        )
        result["status_counts"] = PluginQueryService.get_status_counts(**common_filters)
        result["filter_options"] = PluginQueryService.get_filter_options(
            space_id=data["space_id"],
            directory_id=data["directory_id"],
            status=data["status"],
            plugin_type=data["plugin_type"],
            source_key=data["source_key"],
            keyword=data["keyword"],
        )
        return Response(result)

    @action(detail=False, methods=["GET"], url_path="summary")
    def summary(self, request, *args, **kwargs):
        """
        插件摘要，请求一个大概的数据，包括左边的目录和数量
        """
        ser = SpaceIdQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        return Response(PluginQueryService.get_summary(space_id=ser.validated_data["space_id"]))

    @action(detail=False, methods=["POST"], url_path="batch_category")
    def batch_category(self, request, *args, **kwargs):
        """
        列表页批量修改一批插件的目录
        """
        ser = BatchCategorySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginService.batch_category(
            space_id=data["space_id"],
            ids=data["ids"],
            directory_id=data.get("directory_id"),
            operator=request.user.username,
            request_id=_request_id(request),
        )
        return Response(result)

    @action(detail=False, methods=["POST"], url_path="batch_status")
    def batch_status(self, request, *args, **kwargs):
        """
        批量更新插件状态
        """
        ser = BatchStatusSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginService.batch_status(
            space_id=data["space_id"],
            ids=data["ids"],
            status=data["status"],
            operator=request.user.username,
            request_id=_request_id(request),
        )
        return Response(result)

    @action(detail=False, methods=["GET"], url_path="recommend")
    def recommend_list(self, request, *args, **kwargs):
        """
        推荐的列表页
        """
        ser = SpaceIdQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        return Response(PluginService.list_recommend(space_id=ser.validated_data["space_id"]))

    @action(detail=True, methods=["POST"], url_path="update_plugin")
    def update_plugin(self, request, pk=None):
        """
        列表页，编辑插件
        """
        ser = EntryUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        extra = {}
        if "directory_id" in request.data:
            extra["directory_id"] = data.get("directory_id")
        if "recommended" in data:
            extra["recommended"] = data["recommended"]
        entry = PluginService.update_entry(
            space_id=data["space_id"],
            entry_id=pk,
            operator=request.user.username,
            request_id=_request_id(request),
            **extra,
        )
        return Response(PluginQueryService.serialize_entries(data["space_id"], [entry])[0])

    @action(detail=True, methods=["POST"], url_path="status")
    def status(self, request, pk=None):
        """
        列表页，更新单个插件状态，包括状态流转之间的目录更改
        """
        ser = EntryStatusSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        extra = {}
        if "target_directory_id" in request.data:
            extra["target_directory_id"] = data.get("target_directory_id")
        entry = PluginService.transition_status(
            space_id=data["space_id"],
            entry_id=pk,
            target_status=data["status"],
            operator=request.
            user.username,
            disable_reason=data.get("disable_reason", ""),
            replace_plugin_id=data.get("replace_plugin_id"),
            request_id=_request_id(request),
            **extra,
        )
        return Response(PluginQueryService.serialize_entries(data["space_id"], [entry])[0])

    @action(detail=True, methods=["GET"], url_path="detail")
    def plugin_detail(self, request, pk=None):
        """
        插件详情：基本信息 + 引用统计 + 首页引用列表
        """
        ser = PluginDetailQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        return Response(PluginReferenceService.get_plugin_detail(space_id=ser.validated_data["space_id"], entry_id=pk))

    @action(detail=True, methods=["GET"], url_path="references")
    def references(self, request, pk=None):
        """
        当前引用流程列表
        """
        ser = ReferenceListQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginReferenceService.list_references(
            space_id=data["space_id"],
            entry_id=pk,
            scope=data["scope"],
            keyword=data.get("keyword"),
            ordering=data.get("ordering", ""),
            page=data["page"],
            page_size=data["page_size"],
        )
        return Response(result)

    @action(detail=True, methods=["POST"], url_path="reason")
    def reason(self, request, pk=None):
        """
        编辑未启用配置：未启用原因 + 建议替换插件
        """
        ser = ReasonSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        entry = PluginService.update_reason(
            space_id=data["space_id"],
            entry_id=pk,
            reason=data.get("reason", ""),
            replace_plugin_id=data.get("replace_plugin_id"),
            operator=request.user.username,
            request_id=_request_id(request),
        )
        return Response(PluginQueryService.serialize_entries(data["space_id"], [entry])[0])

    @action(detail=False, methods=["POST"], url_path="ai_classify")
    def ai_classify(self, request, *args, **kwargs):
        """
        AI 分类建议（只给建议、不写库），前端编辑某个插件的目录时，调用ai分类
        """
        ser = AiClassifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = AiClassifyService.classify_by_entry_ids(
            space_id=data["space_id"],
            entry_ids=data["ids"],
        )
        return Response(result)

    @action(detail=True, methods=["DELETE"], url_path="recommend")
    def recommend_cancel(self, request, pk=None):
        """
        取消插件推荐
        """
        ser = SpaceIdQuerySerializer(data=request.data or request.query_params)
        ser.is_valid(raise_exception=True)
        space_id = ser.validated_data["space_id"]
        entry = PluginService.cancel_recommend(
            space_id=space_id,
            entry_id=pk,
            operator=request.user.username,
            request_id=_request_id(request),
        )
        return Response(PluginQueryService.serialize_entries(space_id, [entry])[0])
