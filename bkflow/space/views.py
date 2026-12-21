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
from blueapps.account.decorators import login_exempt
from django.conf import settings
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils.decorators import method_decorator
from django_filters.rest_framework import DjangoFilterBackend, FilterSet
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet
from webhook.signals import event_broadcast_signal

from bkflow.apigw.serializers.credential import (
    CreateCredentialSerializer,
    CredentialSerializer,
    UpdateCredentialSerializer,
)
from bkflow.apigw.serializers.space import CreateSpaceSerializer
from bkflow.constants import WebhookScopeType
from bkflow.exceptions import APIRequestError, ValidationError
from bkflow.plugin.services.open_plugin_catalog import OpenPluginCatalogService
from bkflow.plugin_catalog.services.migration_service import PluginMigrationService
from bkflow.plugin_catalog.tasks import sync_space_plugin_catalog_task
from bkflow.space.configs import (
    ApiGatewayCredentialConfig,
    SpaceConfigHandler,
    SpaceConfigVerifyNotSupported,
    SpacePluginConfig,
    SuperusersConfig,
    UniformApiConfig,
)
from bkflow.space.exceptions import SpaceConfigDefaultValueNotExists
from bkflow.space.models import (
    Credential,
    CredentialScope,
    CredentialScopeLevel,
    CredentialType,
    Space,
    SpaceConfig,
    SpaceCreateType,
)
from bkflow.space.permissions import (
    SpaceConfigExemptionPermission,
    SpaceExemptionPermission,
    SpaceSuperuserPermission,
)
from bkflow.space.serializers import (
    CredentialBaseQuerySerializer,
    CredentialScopeSerializer,
    SpaceConfigBaseQuerySerializer,
    SpaceConfigBatchApplySerializer,
    SpaceConfigSerializer,
    SpaceConfigVerifySerializer,
    SpaceOpenPluginBulkActionSerializer,
    SpaceOpenPluginDisableSourceSerializer,
    SpaceOpenPluginListQuerySerializer,
    SpaceOpenPluginToggleSerializer,
    SpacePluginConfigQuerySerializer,
    SpaceSerializer,
)
from bkflow.space.services import create_space as create_space_service
from bkflow.space.tenant import (
    TenantScopeMixin,
    ensure_space_management_permission,
)
from bkflow.utils.api_client import ApiGwClient, HttpRequestResult
from bkflow.utils.mixins import BKFLOWDefaultPagination, BKFlowOrderingFilter
from bkflow.utils.permissions import AdminPermission, AppInternalPermission
from bkflow.utils.views import AdminModelViewSet, SimpleGenericViewSet

logger = logging.getLogger("root")


class CredentialConfigViewSet(TenantScopeMixin, AdminModelViewSet):
    """
    凭证接口
    """

    queryset = Credential.objects.filter(is_deleted=False)
    serializer_class = CredentialSerializer
    permission_classes = [AdminPermission | SpaceSuperuserPermission]
    pagination_class = BKFLOWDefaultPagination
    filter_backends = [DjangoFilterBackend, BKFlowOrderingFilter]
    ordering_fields = ["id", "name", "type", "create_at", "update_at"]
    ordering = ["-create_at"]  # 默认按创建时间倒序

    def get_object(self):
        pk = self.kwargs.get(self.lookup_field)
        obj = self.get_queryset().get(pk=pk)
        # 覆写 get_object 后必须显式执行对象级权限，否则带 pk 的请求会在
        # has_permission 阶段被放行，跨空间覆写/删除凭证。
        self.check_object_permissions(self.request, obj)
        return obj

    def check_permissions(self, request):
        super().check_permissions(request)
        if settings.ENABLE_MULTI_TENANT_MODE:
            space_id = request.query_params.get("space_id") or request.data.get("space_id")
            if not space_id:
                lookup = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
                if lookup:
                    space_id = Credential.objects.filter(pk=lookup).values_list("space_id", flat=True).first()
            if space_id:
                ensure_space_management_permission(request, space_id)

    def get_queryset(self):
        queryset = super().get_queryset()
        serializer = CredentialBaseQuerySerializer(data=self.request.query_params)
        serializer.is_valid(raise_exception=True)
        space_id = serializer.validated_data.get("space_id")
        queryset = queryset.filter(space_id=space_id, is_deleted=False)
        return queryset

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        return Response(self.fill_credential_scopes(serializer.data))

    def fill_credential_scopes(self, credential_data):
        """
        填充凭证作用域
        """
        scopes = CredentialScope.objects.filter(credential_id=credential_data["id"])
        credential_data["scopes"] = CredentialScopeSerializer(scopes, many=True).data
        return credential_data

    def update_scopes(self, credential, scope_level, scopes, update=False):
        """
        更新凭证作用域
        """
        # 创建凭证作用域
        if scope_level == CredentialScopeLevel.PART.value:
            if update:
                CredentialScope.objects.filter(credential_id=credential.id).delete()

            if scopes:
                scope_objects = [
                    CredentialScope(
                        credential_id=credential.id,
                        scope_type=scope.get("scope_type"),
                        scope_value=scope.get("scope_value"),
                    )
                    for scope in scopes
                ]
                CredentialScope.objects.bulk_create(scope_objects)

    def create(self, request, *args, **kwargs):
        credential_serializer = CreateCredentialSerializer(data=request.data)
        credential_serializer.is_valid(raise_exception=True)
        credential_data = credential_serializer.validated_data

        serializer = CredentialBaseQuerySerializer(data=self.request.query_params)
        serializer.is_valid(raise_exception=True)
        space_id = serializer.validated_data.get("space_id")

        try:
            with transaction.atomic():
                credential = Credential.create_credential(
                    space_id=space_id,
                    name=credential_data["name"],
                    type=credential_data["type"],
                    content=credential_data["content"],
                    creator=request.user.username,
                    desc=credential_data.get("desc"),
                    scope_level=credential_data.get("scope_level"),
                )
                self.update_scopes(
                    credential, credential_data.get("scope_level"), credential_data.get("scopes"), update=False
                )
        except DatabaseError as e:
            err_msg = f"创建凭证失败 {str(e)}"
            logger.error(err_msg)
            return Response(exception=True, data={"detail": err_msg})

        response_serializer = CredentialSerializer(credential)
        return Response(self.fill_credential_scopes(response_serializer.data), status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
        except Credential.DoesNotExist as e:
            err_msg = f"更新凭证不存在 {str(e)}"
            logger.error(err_msg)
            return Response(err_msg, status=404)

        serializer = UpdateCredentialSerializer(instance=instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        try:
            with transaction.atomic():
                # 更新凭证基本信息
                scopes_data = serializer.validated_data.pop("scopes", None)
                content_data = serializer.validated_data.pop("content", None)

                for attr, value in serializer.validated_data.items():
                    setattr(instance, attr, value)

                instance.updated_by = request.user.username

                if content_data is not None:
                    # 使用 update_credential 方法更新，确保经过类型校验和数据转换（内部会 save）
                    instance.update_credential(content_data)
                else:
                    updated_keys = list(serializer.validated_data.keys()) + ["updated_by", "update_at"]
                    instance.save(update_fields=updated_keys)

                self.update_scopes(instance, serializer.validated_data.get("scope_level"), scopes_data, update=True)
        except DatabaseError as e:
            err_msg = f"更新凭证失败 {str(e)}"
            logger.error(err_msg)
            return Response(exception=True, data={"detail": err_msg})
        # 序列化更新后的对象
        response_serializer = CredentialSerializer(instance)
        return Response(response_serializer.data, status=status.HTTP_200_OK)

    def destroy(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                instance = self.get_object()
                CredentialScope.objects.filter(credential_id=instance.id).delete()
                instance.hard_delete()
        except Credential.DoesNotExist as e:
            err_msg = f"删除凭证不存在 {str(e)}"
            logger.error(err_msg)
            return Response(err_msg, status=404)
        return Response()


class SpaceFilterSet(FilterSet):
    id_or_name = django_filters.CharFilter(method="filter_by_id_or_name")

    class Meta:
        model = Space
        fields = {"id": ["exact"], "name": ["exact", "icontains"]}

    @staticmethod
    def filter_by_id_or_name(queryset, name, value):
        if value:
            filter_qs = Q(name__icontains=value)
            if value.isdigit():
                filter_qs = filter_qs | Q(id=value)
            return queryset.filter(filter_qs)
        return queryset


class SpaceViewSet(TenantScopeMixin, AdminModelViewSet):
    queryset = Space.objects.filter(is_deleted=False)
    serializer_class = SpaceSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = SpaceFilterSet
    pagination_class = BKFLOWDefaultPagination
    permission_classes = [AdminPermission | SpaceSuperuserPermission | SpaceExemptionPermission]

    def create(self, request, *args, **kwargs):
        serializer = CreateSpaceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data
        is_global = validated_data["tenant_mode"] == "global"
        if settings.ENABLE_MULTI_TENANT_MODE:
            from bkflow.utils.tenant import get_request_tenant_id

            request_tenant = get_request_tenant_id(request)
            if validated_data["tenant_id"] != request_tenant:
                raise PermissionDenied("空间租户必须与当前用户租户一致")
            if is_global and (
                request_tenant != "system"
                or getattr(request.user, "is_authenticated", False) is not True
                or getattr(request.user, "is_active", True) is False
            ):
                raise PermissionDenied("全租户空间仅允许有效的 system 用户创建")
            if is_global:
                from bkflow.space.tenant import is_effective_system_user

                if not is_effective_system_user(request.user.username):
                    raise PermissionDenied("全租户空间仅允许有效的 system 用户创建")
        if is_global and not settings.ENABLE_GLOBAL_TENANT_SPACE_CREATE:
            raise PermissionDenied("全租户空间创建未开启")

        if is_global or not request.user.is_superuser:
            app_code = validated_data["app_code"]
            url = f'{settings.PAASV3_APIGW_API_HOST.rstrip("/")}/prod/system/uni_applications/query/by_id/'
            client = ApiGwClient()
            try:
                tenant_id = validated_data["tenant_id"]
                query_data: HttpRequestResult = client.request(
                    url,
                    method="GET",
                    data={"id": app_code},
                    headers={"X-Bk-Tenant-Id": tenant_id} if settings.ENABLE_MULTI_TENANT_MODE else {},
                )
            except APIRequestError as e:
                logger.exception(f"SpaceViewSet 创建空间异常, app_code={app_code}, err={e}")
                raise APIException(e)
            if query_data.result is False:
                raise APIException(query_data.message)
            resp_list = query_data.json_resp or []
            if is_global and (query_data.result is not True or not isinstance(resp_list, list)):
                raise PermissionDenied("无法确认所选应用身份")
            app_info = resp_list[0] if resp_list else None
            if is_global:
                matches = [
                    item
                    for item in resp_list
                    if isinstance(item, dict)
                    and (item.get("app_code") or item.get("code") or item.get("id")) == app_code
                ]
                if len(matches) != 1:
                    raise PermissionDenied("无法确认所选应用身份")
                app_info = matches[0]
                if not request.user.is_superuser and not isinstance(app_info.get("developers"), list):
                    raise PermissionDenied("无法确认应用开发者身份")
                if app_info.get("app_tenant_mode") != "global" or app_info.get("app_tenant_id") != "":
                    raise PermissionDenied("所选应用不是全租户应用")
            if not request.user.is_superuser and (
                not app_info or request.user.username not in app_info.get("developers", [])
            ):
                logger.error(f"app info error: {query_data.json_resp}")
                raise APIException(f"{request.user.username} is not the developer of the app {app_code}")

        space = create_space_service(
            validated_data,
            create_type=SpaceCreateType.WEB.value,
            operator=request.user.username,
            global_identity_verified=is_global,
        )
        # 新空间插件目录必然是空库，初始化插件同步目录执行即可
        try:
            PluginMigrationService.initialize_space(space_id=space.id, operator=request.user.username)
        except Exception:
            logger.exception("新空间插件目录初始化失败，可由 initialize_plugin_catalog 命令补做: space_id=%s", space.id)
        return Response(self.get_serializer(space).data, status=status.HTTP_201_CREATED)

    def get_object(self):
        obj = super().get_object()
        if settings.ENABLE_MULTI_TENANT_MODE and getattr(obj, "tenant_mode", None) == "global":
            from bkflow.space.tenant import is_effective_space_admin

            if not is_effective_space_admin(self.request, obj.id):
                raise PermissionDenied("全租户空间仅允许有效的 system 空间管理员访问")
        return obj

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        if settings.ENABLE_MULTI_TENANT_MODE:
            from bkflow.space.tenant import is_effective_space_admin
            from bkflow.utils.tenant import get_request_tenant_id

            queryset = queryset.filter(tenant_id=get_request_tenant_id(request))
        if not request.user.is_superuser:
            space_ids = SpaceConfig.objects.get_space_ids_of_superuser(request.user.username)
            queryset = queryset.filter(id__in=space_ids)
        if settings.ENABLE_MULTI_TENANT_MODE:
            global_space_ids = list(queryset.filter(tenant_mode="global").values_list("id", flat=True))
            allowed_global_ids = [
                space_id for space_id in global_space_ids if is_effective_space_admin(request, space_id)
            ]
            queryset = queryset.filter(~Q(tenant_mode="global") | Q(id__in=allowed_global_ids))

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def get_meta(self, request, *args, **kwargs):
        meta_info = {}
        for f in Space._meta.get_fields():
            meta_info[f.name] = {"verbose_name": f.verbose_name}
            if getattr(f, "choices"):
                meta_info[f.name].update({"choices": [{"value": c[0], "text": c[1]} for c in f.choices]})
        return Response(meta_info)


@method_decorator(login_exempt, name="dispatch")
class SpaceInternalViewSet(TenantScopeMixin, AdminModelViewSet):
    tenant_internal_api = True
    queryset = Space.objects.filter(is_deleted=False)
    serializer_class = SpaceSerializer
    permission_classes = [AdminPermission | AppInternalPermission]
    CREDENTIAL_CONFIG_KEY = "default"

    @action(detail=False, methods=["POST"])
    def broadcast_task_events(self, request, *args, **kwargs):
        data = request.data
        space_id = data["space_id"]
        template_id = data.get("template_id")
        task_id = data.get("task_id")
        event = data["event"]
        raw_extra_info = data.get("extra_info") or {}
        tenant_id = data.get("tenant_id")

        if settings.ENABLE_MULTI_TENANT_MODE:
            from bkflow.utils.tenant import GLOBAL_TENANT_ID

            if not isinstance(tenant_id, str) or not tenant_id.strip():
                raise PermissionDenied("事件缺少可信租户归属")
            space = Space.objects.filter(id=space_id, is_deleted=False).first()
            if space is None or (space.tenant_mode == "global" and space.tenant_id != GLOBAL_TENANT_ID):
                raise PermissionDenied("事件空间归属无效")
            if space.tenant_mode != "global" and space.tenant_id != tenant_id:
                raise PermissionDenied("事件租户与空间归属不一致")
            if task_id:
                from bkflow.contrib.api.collections.task import TaskComponentClient

                attribution = TaskComponentClient(space_id=space_id, tenant_id=tenant_id).resolve_task_attribution(
                    task_id, space_id=space_id, tenant_id=tenant_id
                )
                attribution_data = (attribution or {}).get("data") or {}
                if (
                    not (attribution or {}).get("result")
                    or str(attribution_data.get("space_id")) != str(space_id)
                    or attribution_data.get("tenant_id") != tenant_id
                ):
                    raise PermissionDenied("事件任务归属与声明不一致")
                if (
                    template_id is not None
                    and attribution_data.get("template_id") is not None
                    and str(attribution_data["template_id"]) != str(template_id)
                ):
                    raise PermissionDenied("事件模板归属与任务不一致")

        from bkflow.utils.webhook import build_task_event_scopes

        extra_info = dict(raw_extra_info)
        if settings.ENABLE_MULTI_TENANT_MODE:
            extra_info["space_id"] = space_id
            if tenant_id is not None:
                extra_info["tenant_id"] = tenant_id
            if template_id is not None:
                extra_info["template_id"] = template_id
            if task_id is not None:
                extra_info["task_id"] = task_id

        scopes = build_task_event_scopes(
            space_id, tenant_id, template_id=template_id, single_template_scope=bool(template_id and task_id)
        )
        space_scopes = [scope for scope in scopes if scope[0] == WebhookScopeType.SPACE.value]
        if space_scopes:
            from webhook.base_models import Scope

            event_broadcast_signal.send(
                sender=event,
                scopes=[Scope(type=scope_type, code=code) for scope_type, code in space_scopes],
                extra_info=extra_info,
            )
        if task_id and template_id:
            template_scopes = [scope for scope in scopes if scope[0] == WebhookScopeType.TEMPLATE.value]
            if template_scopes:
                from webhook.base_models import Scope

                template_extra_info = dict(extra_info)
                template_extra_info["delivery_id"] = task_id
                event_broadcast_signal.send(
                    sender=event,
                    scopes=[Scope(type=scope_type, code=code) for scope_type, code in template_scopes],
                    extra_info=template_extra_info,
                )
        return Response("success")

    def get_credential_config(self, config, space_id, scope):
        try:
            credential_name = config
            # 如果是字符串直接查询对应凭证 否则提取对应 {scope_type}_{scope_id} 下的内容
            if isinstance(config, dict):
                # 提取过程中 需要考虑划分到其他没有配置凭证的 {scope_type}_{scope_id} 下的流程 使用 default 默认凭证
                credential_name = config.get(scope, config.get(self.CREDENTIAL_CONFIG_KEY))
            value = Credential.objects.get(
                space_id=space_id, name=credential_name, type=CredentialType.BK_APP.value
            ).value
        except (Credential.DoesNotExist, SpaceConfigDefaultValueNotExists) as e:
            logger.exception("CredentialViewSet 获取空间下的凭证异常, space_id={}, err={}, ".format(space_id, e))
            value = {}
        return value

    @action(detail=False, methods=["GET"])
    def get_space_infos(self, request, *args, **kwargs):
        data = request.query_params
        credential_allowed = True
        if settings.ENABLE_MULTI_TENANT_MODE:
            from bkflow.utils.tenant import GLOBAL_TENANT_ID

            tenant_id = data.get("tenant_id")
            if not isinstance(tenant_id, str) or not tenant_id.strip():
                raise PermissionDenied("内部调用缺少可信租户")
            space = Space.objects.filter(id=data.get("space_id"), is_deleted=False).first()
            if space is None or (space.tenant_mode == "global" and space.tenant_id != GLOBAL_TENANT_ID):
                raise PermissionDenied("空间不存在或归属无效")
            if space.tenant_mode == "global":
                credential_allowed = tenant_id == GLOBAL_TENANT_ID
            else:
                if space.tenant_id != tenant_id:
                    raise PermissionDenied("空间不存在或不属于当前租户")
                credential_allowed = True
        configs = {}
        for config_name in filter(None, data.get("config_names", "").split(",")):
            if config_name == "credential":
                if not credential_allowed:
                    value = {}
                else:
                    value = SpaceConfig.get_config(data["space_id"], ApiGatewayCredentialConfig.name)
                    scope = data.get("scope", self.CREDENTIAL_CONFIG_KEY)
                    value = self.get_credential_config(config=value, space_id=data["space_id"], scope=scope)
            else:
                value = SpaceConfig.get_config(space_id=data["space_id"], config_name=config_name)
            configs[config_name] = value
        infos = {
            "configs": configs,
        }

        if data.get("include_tenant") == "1":
            infos["tenant_id"] = Space.objects.get(id=data["space_id"]).tenant_id
        return Response(infos)


class SpaceConfigFilterSet(FilterSet):
    class Meta:
        model = SpaceConfig
        fields = {"space_id": ["exact"], "name": ["exact"]}


class SpaceConfigAdminViewSet(TenantScopeMixin, ModelViewSet, SimpleGenericViewSet):
    queryset = SpaceConfig.objects.all()
    serializer_class = SpaceConfigSerializer
    permission_classes = [AdminPermission | SpaceSuperuserPermission]

    def check_permissions(self, request):
        super().check_permissions(request)
        if settings.ENABLE_MULTI_TENANT_MODE:
            space_id = request.query_params.get("space_id") or request.data.get("space_id")
            if not space_id and self.request.method not in ("GET", "HEAD", "OPTIONS"):
                lookup = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
                if lookup:
                    space_id = SpaceConfig.objects.filter(pk=lookup).values_list("space_id", flat=True).first()
            if not space_id:
                lookup = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
                if lookup:
                    space_id = SpaceConfig.objects.filter(pk=lookup).values_list("space_id", flat=True).first()
            if space_id:
                ensure_space_management_permission(request, space_id)

    def list(self, request, *args, **kwargs):
        if not request.user.is_superuser:
            # 空间管理员不应该调用
            raise PermissionDenied()
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        queryset = super().get_queryset()
        if settings.ENABLE_MULTI_TENANT_MODE and self.action == "list":
            from bkflow.space.tenant import is_effective_space_admin

            global_space_ids = list(Space.objects.filter(tenant_mode="global").values_list("id", flat=True))
            allowed_global_ids = [
                space_id for space_id in global_space_ids if is_effective_space_admin(self.request, space_id)
            ]
            queryset = queryset.filter(~Q(space_id__in=global_space_ids) | Q(space_id__in=allowed_global_ids))
        return queryset

    def process_config(self, config_dict):
        if not config_dict.get("default_value"):
            config_dict["default_value"] = None
        return config_dict

    @swagger_auto_schema(method="get", operation_summary="获取所有空间配置元信息", query_serializer=SpaceConfigBaseQuerySerializer)
    @action(detail=False, methods=["GET"])
    def config_meta(self, request, *args, **kwargs):
        configs = SpaceConfigHandler.get_all_configs(only_public=True)
        return Response({name: self.process_config(config.to_dict()) for name, config in configs.items()})

    @swagger_auto_schema(
        method="post",
        operation_summary="批量应用空间配置",
        request_body=SpaceConfigBatchApplySerializer,
    )
    @action(detail=False, methods=["POST"])
    def batch_apply(self, request, *args, **kwargs):
        ser = SpaceConfigBatchApplySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        space_id, configs = ser.validated_data["space_id"], ser.validated_data["configs"]
        for config_name in configs:
            self._ensure_config_writable(space_id, config_name)
        SpaceConfig.objects.batch_update(space_id=space_id, configs=configs)
        return Response(SpaceConfig.objects.get_space_config_info(space_id=space_id, simplified=False))

    @swagger_auto_schema(method="get", operation_summary="获取空间下所有配置", query_serializer=SpaceConfigBaseQuerySerializer)
    @action(detail=False, methods=["GET"])
    def get_all_space_configs(self, request, *args, **kwargs):
        ser = SpaceConfigBaseQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        return Response(
            SpaceConfig.objects.get_space_config_info(space_id=ser.validated_data["space_id"], simplified=False)
        )

    @swagger_auto_schema(
        method="post",
        operation_summary="验证空间配置",
        request_body=SpaceConfigVerifySerializer,
    )
    @action(detail=False, methods=["POST"])
    def verify(self, request, *args, **kwargs):
        ser = SpaceConfigVerifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        try:
            config_cls = SpaceConfigHandler.get_config(data["name"])
        except Exception as e:
            return Response({"ok": False, "error": {"message": str(e)}})
        try:
            # 注入操作人
            params = dict(data.get("params", {}))
            params["operator"] = request.user.username
            params.pop("space_id", None)
            params.pop("value", None)
            verify_data = config_cls.verify(space_id=data["space_id"], value=data.get("value"), **params)
            return Response({"ok": True, "data": verify_data})
        except SpaceConfigVerifyNotSupported as e:
            return Response({"ok": False, "error": {"message": str(e), "not_supported": True}})
        except Exception as e:
            logger.error(f"[space_config verify] name={data['name']} error: {e}")
            return Response({"ok": False, "error": {"message": str(e)}})

    @swagger_auto_schema(
        method="get", operation_summary="获取空间开放插件列表", query_serializer=SpaceOpenPluginListQuerySerializer
    )
    @action(detail=False, methods=["GET"], url_path="open_plugins")
    def list_open_plugins(self, request, *args, **kwargs):
        ser = SpaceOpenPluginListQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        return Response(OpenPluginCatalogService.list_space_plugins(**ser.validated_data))

    @swagger_auto_schema(method="post", operation_summary="切换空间开放插件状态", request_body=SpaceOpenPluginToggleSerializer)
    @action(detail=False, methods=["POST"], url_path="open_plugins/toggle")
    def toggle_open_plugin(self, request, *args, **kwargs):
        ser = SpaceOpenPluginToggleSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        availability = OpenPluginCatalogService.toggle_plugin(**ser.validated_data)
        return Response(
            {
                "space_id": availability.space_id,
                "source_key": availability.source_key,
                "plugin_id": availability.plugin_id,
                "enabled": availability.enabled,
            }
        )

    @swagger_auto_schema(
        method="post",
        operation_summary="开启当前可见开放插件",
        request_body=SpaceOpenPluginBulkActionSerializer,
    )
    @action(detail=False, methods=["POST"], url_path="open_plugins/enable_all")
    def enable_all_open_plugins(self, request, *args, **kwargs):
        ser = SpaceOpenPluginBulkActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        updated = OpenPluginCatalogService.enable_all_visible_plugins(**ser.validated_data)
        return Response({"updated_count": len(updated)})

    @swagger_auto_schema(
        method="post",
        operation_summary="按来源关闭开放插件",
        request_body=SpaceOpenPluginDisableSourceSerializer,
    )
    @action(detail=False, methods=["POST"], url_path="open_plugins/disable_source")
    def disable_source_open_plugins(self, request, *args, **kwargs):
        ser = SpaceOpenPluginDisableSourceSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        OpenPluginCatalogService.disable_source_plugins(**ser.validated_data)
        return Response({"source_key": ser.validated_data["source_key"], "enabled": False})

    @swagger_auto_schema(
        method="get",
        operation_summary="查询空间插件目录迁移状态",
        query_serializer=SpaceConfigBaseQuerySerializer,
    )
    @action(detail=False, methods=["GET"], url_path="plugin_catalog_migration")
    def plugin_catalog_migration(self, request, *args, **kwargs):
        """
        `legacy_snapshot` 已加工成前端可直接渲染成「迁移前的配置（只读）」表格的结构
        （过滤方式 / 操作 / 按 scope 覆盖 / 快照），前端不用再解析旧配置的原始 JSON。
        """
        ser = SpaceConfigBaseQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        space_id = ser.validated_data["space_id"]
        return Response({"space_id": space_id, **PluginMigrationService.get_status_view(space_id)})

    def _ensure_config_writable(self, space_id, config_name):
        """
        迁移完成后，旧的内置插件黑白名单配置（space_plugin_config）降级为只读历史配置，
        不再允许写入，插件的可见/隐藏/下架与分类改在「插件管理」维护。
        """
        if config_name != SpacePluginConfig.name:
            return
        if PluginMigrationService.is_ready(space_id):
            raise ValidationError("本空间已启用插件目录，插件的可见/隐藏/下架与分类请前往「插件管理」维护")

    def _trigger_plugin_catalog_sync(self, space_id):
        """
        界面保存 API 插件配置后，异步触发一次插件目录同步
        """
        try:
            sync_space_plugin_catalog_task.delay(space_id=space_id, trigger="config_change")
        except Exception:
            logger.exception("[插件目录同步] 配置保存后触发同步失败，等周期调度: space_id=%s", space_id)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self._ensure_config_writable(request.data["space_id"], serializer.validated_data.get("name"))
        try:
            SpaceConfig.objects.create_space_config(space_id=request.data["space_id"], data=serializer.validated_data)
        except Exception as e:
            err_msg = f"创建空间配置失败: {str(e)}"
            logger.error(err_msg)
            return Response(exception=True, data={"detail": err_msg})
        if serializer.validated_data.get("name") == UniformApiConfig.name:
            self._trigger_plugin_catalog_sync(request.data["space_id"])
        return Response(serializer.validated_data)

    def partial_update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        # 更新时空间归属以数据库对象为准，禁止通过请求体把配置迁到其他空间。
        space_id = instance.space_id
        serializer.validated_data["space_id"] = space_id
        self._ensure_config_writable(space_id, serializer.validated_data.get("name"))

        try:
            SpaceConfig.objects.update_space_config(
                space_id=space_id, data=serializer.validated_data, instance=instance
            )
            if instance.name == UniformApiConfig.name:
                self._trigger_plugin_catalog_sync(space_id)
            return Response(serializer.validated_data)
        except Exception as e:
            err_msg = f"更新空间配置失败: {str(e)}"
            logger.error(err_msg)
            return Response(exception=True, data={"detail": err_msg})

    def destroy(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            SpaceConfig.objects.delete_space_config(pk=instance.pk)
            return Response(instance.pk)
        except PermissionDenied:
            raise
        except Exception as e:
            err_msg = f"删除空间配置失败: {str(e)}"
            logger.error(err_msg)
            return Response(exception=True, data={"detail": err_msg})


class SpaceConfigViewSet(TenantScopeMixin, ModelViewSet, SimpleGenericViewSet):
    queryset = SpaceConfig.objects.all()
    serializer_class = SpaceConfigSerializer
    permission_classes = [SpaceConfigExemptionPermission | AdminPermission | SpaceSuperuserPermission]
    pagination_class = BKFLOWDefaultPagination
    tenant_lookup_as_space_id_actions = ("check_space_config",)

    def check_permissions(self, request):
        super().check_permissions(request)
        if settings.ENABLE_MULTI_TENANT_MODE and self.action not in self.tenant_lookup_as_space_id_actions:
            if self.action in ("list", "retrieve", "get_control_config", "get_space_plugin_config"):
                return
            space_id = request.query_params.get("space_id") or (
                request.data.get("space_id") if hasattr(request.data, "get") else None
            )
            lookup = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
            if lookup:
                resolved = SpaceConfig.objects.filter(pk=lookup).values_list("space_id", flat=True).first()
                if resolved:
                    space_id = resolved
            if not space_id and lookup:
                space_id = lookup
            if space_id:
                ensure_space_management_permission(request, space_id)

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == "list":
            # 列表只返回请求空间下的配置；权限类校验的是请求 space_id 的超管身份，
            # 不能让 queryset 继续返回全平台配置。
            space_id = self.request.query_params.get("space_id")
            if space_id:
                queryset = queryset.filter(space_id=space_id)
            elif not getattr(getattr(self.request, "user", None), "is_superuser", False):
                return queryset.none()
        return queryset

    def process_config(self, config_dict):
        if not config_dict.get("default_value"):
            config_dict["default_value"] = None
        return config_dict

    @action(methods=["GET"], detail=False)
    def get_control_config(self, request, *args, **kwargs):
        try:
            configs = SpaceConfigHandler.get_control_configs()
            return Response({name: self.process_config(config.to_dict()) for name, config in configs.items()})
        except Exception as e:
            err_msg = f"获取控制配置失败 {str(e)}"
            logger.error(err_msg)
            return Response(exception=True, data={"detail": err_msg})

    @action(methods=["GET"], detail=True)
    def check_space_config(self, request, *args, **kwargs):
        space_id = kwargs.get("pk")
        name = request.query_params.get("name")
        if not name:
            return Response(exception=True, data={"detail": "name 配置名称不能为空"})
        try:
            superusers = SpaceConfig.get_config(space_id=space_id, config_name=SuperusersConfig.name)
            config_cls = SpaceConfigHandler.get_config(name)
            is_control = getattr(config_cls, "control", False)
            if not is_control:
                ensure_space_management_permission(request, space_id)
            if request.user.username not in superusers and not is_control:
                return Response(exception=True, data={"detail": "您无权限查看此配置"})
            config = SpaceConfig.get_config(space_id, name)
            return Response({"value": config}, status=200)
        except Exception as e:
            err_msg = f"检查空间配置失败：space_id: {space_id}, name: {name}, error: {str(e)}"
            logger.error(err_msg)
            return Response(exception=True, data={"detail": err_msg})

    @swagger_auto_schema(method="get", operation_summary="获取空间插件配置", query_serializer=SpacePluginConfigQuerySerializer)
    @action(detail=False, methods=["GET"])
    def get_space_plugin_config(self, request, *args, **kwargs):
        ser = SpacePluginConfigQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        value = SpaceConfig.get_config(space_id=ser.validated_data["space_id"], config_name=SpacePluginConfig.name)
        return Response({"value": value})
