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

from drf_yasg.utils import swagger_auto_schema
from rest_framework.decorators import action
from rest_framework.response import Response

from bkflow.plugin_catalog.models import SpacePluginCatalogEntry
from bkflow.plugin_catalog.permissions import PLUGIN_CATALOG_ADMIN_PERMISSIONS
from bkflow.plugin_catalog.serializers.base import SpaceScopedSerializer
from bkflow.plugin_catalog.serializers.plugins import (
    PluginAiClassifySerializer,
    PluginBatchCategorySerializer,
    PluginBatchStatusSerializer,
    PluginDisableReasonSerializer,
    PluginListQuerySerializer,
    PluginReferenceListQuerySerializer,
    PluginStatusUpdateSerializer,
    PluginUpdateSerializer,
)
from bkflow.plugin_catalog.services.ai_classify_service import AiClassifyService
from bkflow.plugin_catalog.services.plugin_service import PluginService
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.plugin_catalog.views.base import PluginCatalogErrorMixin, request_id
from bkflow.space.tenant import TenantScopeMixin
from bkflow.utils.views import SimpleGenericViewSet

logger = logging.getLogger("root")


class PluginAdminViewSet(PluginCatalogErrorMixin, TenantScopeMixin, SimpleGenericViewSet):
    """
    插件列表管理视图
    """

    permission_classes = PLUGIN_CATALOG_ADMIN_PERMISSIONS
    queryset = SpacePluginCatalogEntry.objects.all()
    lookup_value_regex = r"\d+"

    @swagger_auto_schema(
        operation_summary="插件列表：过滤、筛选、分页",
        query_serializer=PluginListQuerySerializer,
    )
    def list(self, request, *args, **kwargs):
        """
        列表页数据，过滤筛选
        """
        ser = PluginListQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        common_filters = {
            "space_id": data["space_id"],
            "directory_id": data["directory_id"],
            "plugin_type": data["plugin_type"],
            "source_key": data["source_key"],
            "keyword": data["keyword"],
            # recommended 是独立维度，与 directory_id 叠加使用
            "recommended": data["recommended"],
        }
        # 目录 -> 子目录的展开只查一次，避免后续反复查库
        directory_scope = PluginService.resolve_directory_scope(data["space_id"], data["directory_id"])
        result = PluginService.list_entries(
            status=data["status"],
            ordering=data["ordering"],
            page=data["page"],
            page_size=data["page_size"],
            directory_scope=directory_scope,
            **common_filters,
        )
        result["status_counts"] = PluginService.get_status_counts(
            directory_scope=directory_scope, **common_filters
        )
        result["filter_options"] = PluginService.get_filter_options(
            space_id=data["space_id"],
            directory_id=data["directory_id"],
            status=data["status"],
            plugin_type=data["plugin_type"],
            source_key=data["source_key"],
            recommended=data["recommended"],
            keyword=data["keyword"],
            directory_scope=directory_scope,
        )
        return Response(result)

    @swagger_auto_schema(
        method="get",
        operation_summary="插件摘要：目录树与各状态数量",
        query_serializer=SpaceScopedSerializer,
    )
    @action(detail=False, methods=["GET"], url_path="summary")
    def summary(self, request, *args, **kwargs):
        """
        插件摘要，请求一个大概的数据，包括左边的目录和数量
        """
        ser = SpaceScopedSerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        return Response(PluginService.get_summary(space_id=ser.validated_data["space_id"]))

    @swagger_auto_schema(
        method="post",
        operation_summary="批量修改一批插件的目录",
        request_body=PluginBatchCategorySerializer,
    )
    @action(detail=False, methods=["POST"], url_path="batch_category")
    def batch_category(self, request, *args, **kwargs):
        """
        列表页批量修改一批插件的目录
        """
        ser = PluginBatchCategorySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginService.batch_category(
            space_id=data["space_id"],
            ids=data["ids"],
            directory_id=data.get("directory_id"),
            operator=request.user.username,
            request_id=request_id(request),
        )
        return Response(result)

    @swagger_auto_schema(
        method="post",
        operation_summary="批量更新插件状态",
        request_body=PluginBatchStatusSerializer,
    )
    @action(detail=False, methods=["POST"], url_path="batch_status")
    def batch_status(self, request, *args, **kwargs):
        """
        批量更新插件状态
        """
        ser = PluginBatchStatusSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = PluginService.batch_status(
            space_id=data["space_id"],
            ids=data["ids"],
            status=data["status"],
            operator=request.user.username,
            request_id=request_id(request),
        )
        return Response(result)

    @swagger_auto_schema(
        method="post",
        operation_summary="编辑插件（目录 / 推荐），只提交要改的字段",
        request_body=PluginUpdateSerializer,
    )
    @action(detail=True, methods=["POST"], url_path="update_plugin")
    def update_plugin(self, request, pk=None):
        """
        列表页，编辑插件
        """
        ser = PluginUpdateSerializer(data=request.data)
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
            request_id=request_id(request),
            **extra,
        )
        return Response(PluginService.serialize_entries(data["space_id"], [entry])[0])

    @swagger_auto_schema(
        method="post",
        operation_summary="更新单个插件状态（含状态流转时的目录变更）",
        request_body=PluginStatusUpdateSerializer,
    )
    @action(detail=True, methods=["POST"], url_path="status")
    def status(self, request, pk=None):
        """
        列表页，更新单个插件状态，包括状态流转之间的目录更改
        """
        ser = PluginStatusUpdateSerializer(data=request.data)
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
            request_id=request_id(request),
            **extra,
        )
        return Response(PluginService.serialize_entries(data["space_id"], [entry])[0])

    @swagger_auto_schema(
        method="get",
        operation_summary="插件详情：基本信息 + 引用统计 + 引用列表",
        query_serializer=SpaceScopedSerializer,
    )
    @action(detail=True, methods=["GET"], url_path="detail")
    def plugin_detail(self, request, pk=None):
        """
        插件详情：基本信息 + 引用统计 + 首页引用列表
        """
        ser = SpaceScopedSerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        return Response(PluginReferenceService.get_plugin_detail(space_id=ser.validated_data["space_id"], entry_id=pk))

    @swagger_auto_schema(
        method="get",
        operation_summary="插件当前引用流程列表",
        query_serializer=PluginReferenceListQuerySerializer,
    )
    @action(detail=True, methods=["GET"], url_path="references")
    def references(self, request, pk=None):
        """
        当前引用流程列表
        """
        ser = PluginReferenceListQuerySerializer(data=request.query_params)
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

    @swagger_auto_schema(
        method="post",
        operation_summary="编辑未启用配置（未启用原因 + 建议替换插件）",
        request_body=PluginDisableReasonSerializer,
    )
    @action(detail=True, methods=["POST"], url_path="reason")
    def reason(self, request, pk=None):
        """
        编辑未启用配置：未启用原因 + 建议替换插件
        """
        ser = PluginDisableReasonSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        entry = PluginService.update_reason(
            space_id=data["space_id"],
            entry_id=pk,
            disable_reason=data.get("disable_reason", ""),
            replace_plugin_id=data.get("replace_plugin_id"),
            operator=request.user.username,
            request_id=request_id(request),
        )
        return Response(PluginService.serialize_entries(data["space_id"], [entry])[0])

    @swagger_auto_schema(
        method="post",
        operation_summary="AI 分类建议（只给建议、不写库）",
        request_body=PluginAiClassifySerializer,
    )
    @action(detail=False, methods=["POST"], url_path="ai_classify")
    def ai_classify(self, request, *args, **kwargs):
        """
        AI 分类建议（只给建议、不写库），前端编辑某个插件的目录时，调用ai分类
        """
        ser = PluginAiClassifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        result = AiClassifyService.classify_by_entry_ids(
            space_id=data["space_id"],
            entry_ids=data["ids"],
            username=request.user.username,
        )
        return Response(result)

    @swagger_auto_schema(
        method="delete",
        operation_summary="取消插件推荐",
        query_serializer=SpaceScopedSerializer,
    )
    @action(detail=True, methods=["DELETE"], url_path="recommend")
    def recommend_cancel(self, request, pk=None):
        """
        取消插件推荐
        """
        ser = SpaceScopedSerializer(data=request.data or request.query_params)
        ser.is_valid(raise_exception=True)
        space_id = ser.validated_data["space_id"]
        entry = PluginService.cancel_recommend(
            space_id=space_id,
            entry_id=pk,
            operator=request.user.username,
            request_id=request_id(request),
        )
        return Response(PluginService.serialize_entries(space_id, [entry])[0])
