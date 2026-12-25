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

import django_filters
from django.db.models import Q
from django.utils.timezone import localtime
from django_filters.filterset import FilterSet
from django_filters.rest_framework.backends import DjangoFilterBackend
from drf_yasg.utils import swagger_auto_schema
from rest_framework import mixins
from rest_framework.decorators import action
from rest_framework.response import Response

import env
from bkflow.bk_plugin.models import (
    BKPlugin,
    BKPluginAuthorization,
    get_default_list_config,
)
from bkflow.bk_plugin.permissions import BKPluginManagerPermission
from bkflow.bk_plugin.serializer import (
    AuthListQuerySerializer,
    AuthListSerializer,
    BKPluginAuthSerializer,
    BKPluginSerializer,
)
from bkflow.constants import ALL_SPACE, WHITE_LIST
from bkflow.exceptions import ValidationError
from bkflow.plugin_catalog.services.sync_service import PluginSyncService
from bkflow.plugin_catalog.tasks import sync_bk_plugin_catalog_task
from bkflow.space.models import Space
from bkflow.space.tenant import TenantScopeMixin
from bkflow.utils.mixins import BKFLOWCommonMixin, BKFLOWDefaultPagination
from bkflow.utils.permissions import AdminPermission
from bkflow.utils.tenant import get_request_tenant_id
from bkflow.utils.views import SimpleGenericViewSet

logger = logging.getLogger("root")


class BKPluginFilterSet(FilterSet):
    manager = django_filters.CharFilter(field_name="managers", method="filter_by_manager")
    space_id = django_filters.CharFilter(field_name="space_id", method="filter_by_space_id")
    search_term = django_filters.CharFilter(field_name="search_term", method="filter_by_search_term")

    class Meta:
        model = BKPlugin
        fields = {
            "code": ["exact"],
            "name": ["exact", "icontains"],
            "tag": ["exact"],
        }

    @staticmethod
    def filter_by_manager(queryset, name, value):
        return BKPlugin.objects.filter_by_manager(queryset, value)

    @staticmethod
    def filter_by_space_id(queryset, name, value):
        if env.ENABLE_BK_PLUGIN_AUTHORIZATION:
            authorized_codes = BKPluginAuthorization.objects.get_codes_by_space_id(value)
            queryset = queryset.filter(code__in=authorized_codes)
        return queryset

    @staticmethod
    def filter_by_search_term(queryset, name, value):
        return queryset.filter(Q(name__icontains=value) | Q(code__icontains=value))


class BKPluginAuthFilterSet(FilterSet):
    class Meta:
        model = BKPluginAuthorization
        fields = {
            "status": ["exact"],
            "status_updator": ["exact"],
        }


class BKPluginTenantMixin(TenantScopeMixin):
    """插件编码全局唯一，使用范围与负责人管理范围分别受租户约束。"""

    tenant_plugin_management = False

    def _tenant_queryset(self, queryset):
        queryset = super()._tenant_queryset(queryset)
        if self._tenant_enabled() and queryset.model is BKPlugin:
            tenant_ids = [get_request_tenant_id(self.request)]
            if not self.tenant_plugin_management:
                tenant_ids.append("system")
            queryset = queryset.filter(tenant_id__in=tenant_ids)
        return queryset


class BKPluginManagerViewSet(BKPluginTenantMixin, BKFLOWCommonMixin, mixins.ListModelMixin, mixins.UpdateModelMixin):
    tenant_plugin_management = True
    queryset = BKPlugin.objects.all()
    serializer_class = BKPluginSerializer
    list_serializer_class = BKPluginAuthSerializer
    partial_update_serializer_class = BKPluginAuthSerializer
    filterset_class = BKPluginFilterSet
    permission_classes = [AdminPermission | BKPluginManagerPermission]
    lookup_field = "code"

    @swagger_auto_schema(query_serializer=AuthListQuerySerializer)
    def list(self, request, *args, **kwargs):
        query_serializer = AuthListQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        plugins = self.filter_queryset(self.get_queryset())
        filtered_plugins = BKPlugin.objects.filter_by_manager(plugins, request.user.username)
        filtered_authorization = BKPluginAuthFilterSet(
            query_serializer.validated_data, queryset=BKPluginAuthorization.objects.all()
        ).qs
        authorization_dict = {auth.code: auth for auth in filtered_authorization}
        result_data = []
        space_queryset = self._tenant_queryset(Space.objects.all())
        for plugin in filtered_plugins:
            status_param = query_serializer.validated_data.get("status")
            updator_param = query_serializer.validated_data.get("status_updator")
            authorization = (
                authorization_dict.get(plugin.code)
                if authorization_dict.get(plugin.code)
                else BKPluginAuthorization(code=plugin.code)
            )
            # 二次过滤，处理没有授权记录的情况
            if (status_param is not None and status_param != authorization.status) or (
                updator_param and updator_param != authorization.status_updator
            ):
                continue
            data = {
                "code": plugin.code,
                "name": plugin.name,
                "managers": plugin.managers,
                **(
                    {
                        "status": authorization.status,
                        "status_updator": authorization.status_updator,
                        "status_update_time": (
                            localtime(authorization.status_update_time).strftime("%Y-%m-%d %H:%M:%S%z")
                            if authorization.status_update_time
                            else authorization.status_update_time
                        ),
                    }
                ),
            }
            space_ids = [space_id for space_id in authorization.config[WHITE_LIST]]
            if space_ids == [ALL_SPACE]:
                authorization.config = get_default_list_config()
            else:
                space_infos = space_queryset.filter(id__in=space_ids).values("id", "name")
                authorization.config[WHITE_LIST] = list(space_infos)
            data["config"] = authorization.config
            result_data.append(data)

        serializer = AuthListSerializer(data=result_data, many=True)
        serializer.is_valid(raise_exception=True)
        paged_data = self.pagination_class().paginate_queryset(serializer.validated_data, request)
        return Response(
            {"result": True, "message": None, "data": {"count": len(serializer.validated_data), "plugins": paged_data}}
        )

    def _trigger_catalog_sync_after_auth_change(self, code, old_white_list, new_white_list):
        """蓝鲸插件授权变更后，异步同步受影响空间的插件目录（只同步蓝鲸一类）。

        授权变更影响的是白名单里的所有空间，且"取消授权"涉及旧白名单里的空间，
        所以取新旧并集。ALL_SPACE 展开为所有**已完成插件管理初始化**的空间
        （非 ready 空间没有目录条目，不做插件管理相关同步）。
        投递失败只记日志，授权保存本身不受影响，等周期同步兜底。
        """
        def _space_ids(white_list):
            return {sid for sid in (white_list or []) if sid and sid != ALL_SPACE}

        try:
            space_ids = _space_ids(old_white_list) | _space_ids(new_white_list)
            if ALL_SPACE in (old_white_list or []) or ALL_SPACE in (new_white_list or []):
                # ALL_SPACE 变更影响所有空间：只对已完成目录初始化的空间同步
                space_ids |= {str(sid) for sid in PluginSyncService.iter_ready_spaces()}

            for sid in sorted(space_ids, key=lambda x: int(x)):
                try:
                    sync_bk_plugin_catalog_task.delay(space_id=int(sid), trigger="auth_change")
                except Exception:
                    logger.exception(
                        "[插件目录同步] 蓝鲸授权变更后触发同步失败: code=%s, space_id=%s", code, sid
                    )
        except Exception:
            logger.exception("[插件目录同步] 蓝鲸授权变更后触发同步异常: code=%s", code)

    def update(self, request, *args, **kwargs):
        code = kwargs["code"]
        # 无论是否开启多租户，都必须先取对象并执行负责人对象权限；
        # 多租户下租户管理员也不能代管非本人负责的共享插件，单租户允许平台超管代管。
        plugin = self.get_object()
        is_manager = isinstance(plugin.managers, list) and request.user.username in plugin.managers
        if self._tenant_enabled():
            if not is_manager:
                from rest_framework.exceptions import PermissionDenied

                raise PermissionDenied("只有插件负责人可以修改共享插件授权，租户管理员不能代管其他身份的插件")
        elif not request.user.is_superuser and not is_manager:
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("只有插件负责人可以修改共享插件授权，租户管理员不能代管其他身份的插件")
        authorization, _ = BKPluginAuthorization.objects.get_or_create(code=code)
        # 保存前记录旧白名单（ser.save() 会改写 authorization.config）
        old_white_list = list(authorization.config.get(WHITE_LIST, []))
        ser = self.get_serializer(authorization, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        if "status" in ser.validated_data:
            ser.context.update({"username": request.user.username})
        try:
            ser.save()
        except ValidationError as e:
            return Response({"result": False, "data": None, "message": e.message})
        new_white_list = ser.instance.config.get(WHITE_LIST, [])
        self._trigger_catalog_sync_after_auth_change(code, old_white_list, new_white_list)
        return Response({"result": True, "message": None, "data": ser.data})


class BKPluginViewSet(BKPluginTenantMixin, SimpleGenericViewSet):
    queryset = BKPlugin.objects.all()
    serializer_class = BKPluginSerializer
    pagination_class = BKFLOWDefaultPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = BKPluginFilterSet
    permission_classes = []

    def list(self, request):
        plugins_queryset = self.filter_queryset(self.get_queryset())
        paged_data = self.pagination_class().paginate_queryset(plugins_queryset, request)
        serializer = self.get_serializer(paged_data, many=True)
        return Response(
            {"result": True, "message": None, "data": {"count": len(plugins_queryset), "plugins": serializer.data}}
        )

    @action(detail=False, methods=["GET"], url_path="is_manager", pagination_class=None)
    def is_manager(self, request):
        queryset = self.get_queryset()
        if self._tenant_enabled():
            queryset = queryset.filter(tenant_id=get_request_tenant_id(request))
        is_manager = BKPlugin.objects.filter_by_manager(queryset, request.user.username).exists()
        return Response({"result": True, "message": None, "data": {"is_manager": is_manager}})
