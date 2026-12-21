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

import django_filters
from django.conf import settings
from django.db.models import Count, Exists, OuterRef
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.label.models import TemplateLabelRelation
from bkflow.label.permissions import LabelPermission
from bkflow.space.models import Space
from bkflow.space.permissions import SpaceSuperuserPermission
from bkflow.space.tenant import TenantScopeMixin
from bkflow.template.models import Template
from bkflow.utils.mixins import BKFLOWNoMaxLimitPagination
from bkflow.utils.permissions import AdminPermission
from bkflow.utils.tenant import resolve_internal_tenant_id
from bkflow.utils.views import AdminModelViewSet

from .models import Label, build_label_scope_filter
from .serializers import LabelRefSerializer, LabelSerializer


class LabelFilter(django_filters.FilterSet):
    """标签过滤集：指定必须过滤字段"""

    space_id = django_filters.NumberFilter(required=True, method="filter_space_id")
    label_scope = django_filters.CharFilter(method="filter_label_scope")
    parent_id = django_filters.NumberFilter(method="filter_parent_id")
    name = django_filters.CharFilter(method="filter_name")
    is_default = django_filters.BooleanFilter(method="filter_is_default")

    class Meta:
        model = Label
        fields = ["space_id", "label_scope", "parent_id", "name", "is_default"]

    def filter_space_id(self, queryset, name, value):
        return queryset.filter(space_id__in=[-1, value])

    def filter_label_scope(self, queryset, name, value):
        return queryset.filter(build_label_scope_filter(value, "common"))

    def filter_parent_id(self, queryset, name, value):
        return queryset.filter(parent_id=value)

    def filter_name(self, queryset, name, value):
        return queryset.filter(name__icontains=value)

    def filter_is_default(self, queryset, name, value):
        return queryset.filter(is_default=value)

    def filter_queryset(self, queryset):
        """
        重写父类方法，处理默认值逻辑 + 搜索兼容
        """
        queryset = super().filter_queryset(queryset)

        params = self.data

        has_parent_id = "parent_id" in params

        if not has_parent_id:
            return queryset.filter(parent_id__isnull=True)

        return queryset


class LabelViewSet(TenantScopeMixin, AdminModelViewSet):
    """
    标签管理 ViewSet
    """

    tenant_allow_global_labels = True
    swagger_tags = ["label"]
    queryset = Label.objects.all().order_by("-updated_at")
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "description"]
    ordering_fields = ["created_at", "updated_at", "name"]
    serializer_class = LabelSerializer
    pagination_class = BKFLOWNoMaxLimitPagination
    EDIT_ABOVE_ACTIONS = ["create", "update", "partial_update", "destroy"]
    permission_classes = [AdminPermission | SpaceSuperuserPermission | LabelPermission]

    def get_serializer_class(self):
        if self.action == "create":
            from .serializers import LabelCreateSerializer

            return LabelCreateSerializer
        if self.action in ["update", "partial_update"]:
            from .serializers import LabelUpdateSerializer

            return LabelUpdateSerializer
        return super().get_serializer_class()

    def get_filterset_class(self):
        if self.action in ["list", "retrieve"]:
            return LabelFilter
        return None

    def check_permissions(self, request):
        if settings.ENABLE_MULTI_TENANT_MODE and self.action in self.EDIT_ABOVE_ACTIONS:
            from bkflow.space.tenant import is_effective_space_admin

            space_id = request.data.get("space_id") if hasattr(request.data, "get") else None
            label = None
            lookup = self.kwargs.get(getattr(self, "lookup_url_kwarg", None) or self.lookup_field)
            if self.action != "create" and lookup:
                label = Label.objects.filter(pk=lookup).values("space_id", "is_default").first()
                if label:
                    space_id = label["space_id"]
            if (label and label["is_default"]) or str(space_id) == "-1":
                raise PermissionDenied("默认标签只读，不允许修改或删除")
            if space_id not in (None, ""):
                space = Space.objects.filter(id=space_id, is_deleted=False).values("tenant_mode").first()
                if space and space["tenant_mode"] == "global":
                    if not is_effective_space_admin(request, space_id):
                        raise PermissionDenied("空间公共标签仅允许空间管理员维护")
        super().check_permissions(request)

    def get_queryset(self):
        queryset = super().get_queryset()
        child_subquery = Label.objects.filter(parent_id=OuterRef("pk"))

        filterset_class = self.get_filterset_class()
        if filterset_class:
            filterset = filterset_class(self.request.query_params, queryset=queryset, request=self.request)
            if not filterset.is_valid():
                return queryset.none()
            queryset = filterset.qs

        queryset = queryset.annotate(has_children=Exists(child_subquery))
        return queryset

    def create(self, request, *args, **kwargs):
        """
        覆盖 create 方法：
        1. 如果 name 是 '一级/二级' 格式，则查找或自动创建 '一级' 标签。
        2. 将 '二级' 标签关联到其父级 ID 下。
        """
        data = request.data.copy()
        name_parts = data.get("name", "").split("/")

        if len(name_parts) == 2:
            parent_name = name_parts[0].strip()  # 一级标签名称
            child_name = name_parts[1].strip()  # 二级标签名称

            parent_label_pk = None

            try:
                # 尝试查找已存在的父标签 (一级标签，parent_id为空)
                parent_label = Label.objects.get(
                    name=parent_name, space_id=data.get("space_id"), parent_id__isnull=True
                )
                parent_label_pk = parent_label.pk
            except Label.DoesNotExist:
                # 如果一级标签不存在，则自动创建
                data["name"] = parent_name
                parent_serializer = self.get_serializer(data=data)
                # 校验并保存一级标签
                parent_serializer.is_valid(raise_exception=True)
                parent_instance = parent_serializer.save()
                parent_label_pk = parent_instance.pk

            # 填充 parent_id 并修正 name 字段 (用于创建二级标签)
            data["parent_id"] = parent_label_pk
            data["name"] = child_name

        # 创建一级/二级标签
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def destroy(self, request, *args, **kwargs):
        """删除标签，级联删除子标签"""
        instance = self.get_object()

        need_delete_label_ids = [instance.pk]
        # 如果是一级标签，删除所有子标签
        if instance.parent_id is None:
            sub_label_ids = Label.objects.filter(parent_id=instance.pk).values_list("id", flat=True)
            need_delete_label_ids.extend(sub_label_ids)

        # 删除任务标签关系通过任务组件接口完成，此处不做处理
        client = TaskComponentClient(space_id=instance.space_id, tenant_id=resolve_internal_tenant_id(request))
        result = client.delete_task_label_relation({"label_ids": need_delete_label_ids})
        if not result["result"]:
            return Response(result, status=status.HTTP_400_BAD_REQUEST)

        # 删除模板标签关系
        TemplateLabelRelation.objects.filter(label_id__in=need_delete_label_ids).delete()

        Label.objects.filter(id__in=need_delete_label_ids).delete()

        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"], serializer_class=LabelRefSerializer)
    def get_label_ref_count(self, request, *args, **kwargs):
        """获取标签引用数量"""
        ser = LabelRefSerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        validated_params = ser.validated_data

        space_id = validated_params["space_id"]
        label_ids = validated_params["label_ids"].split(",")
        # 过滤所有子标签
        all_child_label_ids = Label.objects.filter(space_id=space_id, parent_id__in=label_ids).values("id", "parent_id")
        label_child_map = {}
        for item in all_child_label_ids:
            if not str(item["parent_id"]) in label_child_map:
                label_child_map[str(item["parent_id"])] = [str(item["id"])]
            else:
                label_child_map[str(item["parent_id"])].append(str(item["id"]))

        all_query_label_ids = list(
            set(label_ids + [str(num) for value_list in label_child_map.values() for num in value_list])
        )
        # 调用任务组件接口获取任务引用数量
        client = TaskComponentClient(space_id=space_id, tenant_id=resolve_internal_tenant_id(request))
        result = client.get_task_label_ref_count(space_id, ",".join(all_query_label_ids))
        if not result["result"]:
            return Response(result)
        label_task_ref_count_map = result["data"]

        # 仅统计属于当前空间且当前租户可见归属的模板，避免统计到其他租户/空间的引用
        template_qs = Template.objects.filter(space_id=space_id)
        if settings.ENABLE_MULTI_TENANT_MODE:
            from django.db.models import Q

            from bkflow.utils.tenant import get_request_tenant_id

            tenant_id = get_request_tenant_id(request)
            space_row = Space.objects.filter(id=space_id, is_deleted=False).only("tenant_mode").first()
            if space_row and space_row.tenant_mode == "global":
                template_qs = template_qs.filter(tenant_id=tenant_id)
            else:
                template_qs = template_qs.filter(Q(tenant_id=tenant_id) | Q(tenant_id__isnull=True))
        space_template_ids = template_qs.values_list("id", flat=True)

        # 获取模板引用数量
        aggregation_qs = (
            TemplateLabelRelation.objects.filter(label_id__in=all_query_label_ids)
            .filter(template_id__in=space_template_ids)
            .values("label_id")
            .annotate(count=Count("id"))
        )
        label_template_count_map = {item["label_id"]: item["count"] for item in aggregation_qs}

        # 合并结果
        ref_result = {}
        for label_id in label_ids:
            if label_id in label_child_map:
                # 如果存在子标签，统计子标签的引用数量
                child_label_ids = label_child_map[label_id]
                template_count = sum(label_template_count_map.get(int(child_id), 0) for child_id in child_label_ids)
                task_count = sum(label_task_ref_count_map.get(str(child_id), 0) for child_id in child_label_ids)
            else:
                template_count = label_template_count_map.get(int(label_id), 0)
                task_count = label_task_ref_count_map.get(label_id, 0)

            ref_result[label_id] = {
                "template_count": template_count,
                "task_count": task_count,
            }

        return Response(ref_result)
