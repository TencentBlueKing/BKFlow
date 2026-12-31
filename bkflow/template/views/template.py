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
from copy import deepcopy

import django_filters
from blueapps.account.decorators import login_exempt
from django.conf import settings
from django.db import transaction
from django.db.models import Q, Subquery
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django_filters.rest_framework import CharFilter, DjangoFilterBackend, FilterSet
from drf_yasg.utils import swagger_auto_schema
from rest_framework import mixins
from rest_framework import serializers as drf_serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet
from webhook.api import verify_webhook_endpoint
from webhook.signals import event_broadcast_signal

from bkflow.apigw.serializers.credential import CredentialSerializer
from bkflow.apigw.serializers.task import (
    CreateMockTaskWithPipelineTreeSerializer,
    CreateTaskSerializer,
)
from bkflow.apigw.serializers.template import CreateTemplateSerializer
from bkflow.constants import (
    RecordType,
    TaskTriggerMethod,
    TemplateOperationSource,
    TemplateOperationType,
    WebhookEventType,
)
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.contrib.operation_record.decorators import record_operation
from bkflow.decision_table.models import DecisionTable
from bkflow.exceptions import APIResponseError, ValidationError
from bkflow.label.models import Label, TemplateLabelRelation
from bkflow.pipeline_web.drawing_new.constants import CANVAS_WIDTH, POSITION
from bkflow.pipeline_web.drawing_new.drawing import draw_pipeline as draw_pipeline_tree
from bkflow.pipeline_web.preview import preview_template_tree
from bkflow.pipeline_web.preview_base import PipelineTemplateWebPreviewer
from bkflow.plugin.services.open_plugin_snapshot import OpenPluginSnapshotService
from bkflow.plugin_catalog.models import TemplatePluginReferenceRole
from bkflow.plugin_catalog.services.reference_service import PluginReferenceService
from bkflow.space.configs import (
    FlowVersioning,
    GatewayExpressionConfig,
    UniformApiConfig,
    UniformAPIConfigHandler,
)
from bkflow.space.credential.resolver import is_space_credential_allowed
from bkflow.space.credential.scope_validator import filter_credentials_by_scope
from bkflow.space.exceptions import SpaceConfigDefaultValueNotExists
from bkflow.space.models import Credential, SpaceConfig
from bkflow.space.permissions import SpaceSuperuserPermission
from bkflow.space.tenant import TenantScopeMixin, ensure_space_management_permission, ensure_space_tenant
from bkflow.space.utils import build_default_pipeline_tree_with_space_id
from bkflow.template.exceptions import AnalysisConstantsRefException
from bkflow.template.models import (
    Template,
    TemplateMockData,
    TemplateMockScheme,
    TemplateOperationRecord,
    TemplateReference,
    TemplateSnapshot,
    Trigger,
)
from bkflow.template.permissions import (
    ScopePermission,
    TemplateMockPermission,
    TemplatePermission,
    TemplateRelatedResourcePermission,
)
from bkflow.template.serializers.template import (
    AdminTemplateSerializer,
    BaseTemplateSerializer,
    DrawPipelineSerializer,
    PreviewTaskTreeSerializer,
    TemplateBatchDeleteSerializer,
    TemplateCopySerializer,
    TemplateDetailSerializer,
    TemplateMockDataBatchCreateSerializer,
    TemplateMockDataListSerializer,
    TemplateMockDataQuerySerializer,
    TemplateMockDataSerializer,
    TemplateMockSchemeSerializer,
    TemplateOperationRecordSerializer,
    TemplatePrepareExtraInfoSerializer,
    TemplateRelatedResourceSerializer,
    TemplateReleaseSerializer,
    TemplateSerializer,
    TemplateSnapshotSerializer,
    TemplateUpdateLabelSerializer,
    WebhookConfigQuerySerializer,
)
from bkflow.template.tenant import (
    ensure_template_writable,
    get_deleted_subprocess_ids,
    get_space_or_none,
    get_task_notify_config,
    get_template_read_pipeline_tree,
    get_valid_published_snapshot,
    is_shared_system_template,
    is_template_readable,
    public_template_fields,
    resolve_template_tenant_id,
    validate_template_references,
    writable_templates,
)
from bkflow.template.utils import analysis_pipeline_constants_ref
from bkflow.utils.mixins import BKFLOWCommonMixin, BKFLOWNoMaxLimitPagination
from bkflow.utils.permissions import AdminPermission, AppInternalPermission
from bkflow.utils.pipeline import (
    build_default_pipeline_tree,
    replace_subprocess_version,
)
from bkflow.utils.ssl import resolve_outbound_ssl_verify
from bkflow.utils.tenant import resolve_internal_tenant_id
from bkflow.utils.validate import OutboundCallbackValidator
from bkflow.utils.version import bump_custom
from bkflow.utils.views import AdminModelViewSet, SimpleGenericViewSet, UserModelViewSet
from bkflow.utils.webhook import (
    build_task_event_scopes,
    build_template_event_scopes,
    clear_scope_webhooks,
)

logger = logging.getLogger("root")


class TemplateFilterSet(FilterSet):
    label = CharFilter(method="filter_by_labels")

    class Meta:
        model = Template
        fields = {
            "id": ["exact"],
            "space_id": ["exact"],
            "name": ["icontains"],
            "creator": ["exact"],
            "updated_by": ["exact"],
            "scope_value": ["exact"],
            "scope_type": ["exact"],
            "is_enabled": ["exact"],
            "create_at": ["gte", "lte"],
            "update_at": ["gte", "lte"],
        }

    def filter_by_labels(self, queryset, name, value):
        """
        根据逗号/加号/换行分隔的 label 字符串过滤任务。
        URL Query Param 示例: ?label=tag1,tag2+tag3\ntag4
        """
        space_id = self.request.GET.get("space_id", -1)
        # 支持逗号、加号或换行分隔，并去除空项与两端空白
        label_ids = Label.get_label_ids_by_names(value, space_id=space_id)
        if not label_ids:
            return queryset.filter(id__in=[])

        template_ids_subquery = TemplateLabelRelation.objects.filter(label_id__in=label_ids).values("template_id")
        return queryset.filter(id__in=Subquery(template_ids_subquery))


class TemplateSnapshotFilterSet(FilterSet):
    desc = django_filters.CharFilter(field_name="desc", lookup_expr="icontains")

    class Meta:
        model = TemplateSnapshot
        fields = {
            "version": ["exact"],
            "operator": ["exact"],
        }


class AdminTemplateViewSet(TenantScopeMixin, AdminModelViewSet):
    queryset = Template.objects.filter(is_deleted=False).order_by("-id")
    serializer_class = AdminTemplateSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = TemplateFilterSet
    pagination_class = BKFLOWNoMaxLimitPagination
    permission_classes = [AdminPermission | SpaceSuperuserPermission]

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)

        serializer = self.get_serializer(page if page is not None else queryset, many=True)
        data = []
        tenant_id = resolve_internal_tenant_id(request)
        template_ids = [obj["id"] for obj in serializer.data]
        has_trigger_template_ids = set(
            Trigger.objects.filter(template_id__in=template_ids).values_list("template_id", flat=True)
        )
        templates_labels = TemplateLabelRelation.objects.fetch_objects_labels(template_ids)
        for template in serializer.data:
            if tenant_id and template.get("tenant_id") == "system" and tenant_id != "system":
                template = public_template_fields(template)
            else:
                template["has_interval_trigger"] = template["id"] in has_trigger_template_ids
            template["labels"] = templates_labels.get(template["id"], [])
            data.append(template)
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @swagger_auto_schema(method="POST", operation_description="创建流程", request_body=CreateTemplateSerializer)
    @action(methods=["POST"], detail=False, url_path=r"create_default_template/(?P<space_id>\d+)")
    def create_template(self, request, space_id, *args, **kwargs):
        ser = CreateTemplateSerializer(data=request.data, context={"request": request, "space_id": int(space_id)})
        ser.is_valid(raise_exception=True)

        pipeline_tree = build_default_pipeline_tree_with_space_id(space_id)
        # 涉及到两张表的创建，需要那个开启事物，确保两张表全部都创建成功
        with transaction.atomic():
            label_ids = ser.validated_data.pop("label_ids", [])
            username = request.user.username
            if SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true":
                snapshot = TemplateSnapshot.create_unpublished_snapshot(pipeline_tree, username, draft=True)
            else:
                snapshot = TemplateSnapshot.create_snapshot(pipeline_tree, username, "1.0.0")
            template = Template.objects.create(
                **ser.validated_data,
                snapshot_id=snapshot.id,
                space_id=space_id,
                updated_by=username,
                creator=username,
                tenant_id=resolve_template_tenant_id(request, space_id),
            )
            snapshot.template_id = template.id
            snapshot.save(update_fields=["template_id"])
            # 同步标签
            TemplateLabelRelation.objects.set_labels(template.id, label_ids)

        return Response({"result": True, "data": template.to_json()})

    def check_object_permissions(self, request, obj):
        super().check_object_permissions(request, obj)
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_space_management_permission(request, obj.space_id)
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                ensure_template_writable(obj, resolve_internal_tenant_id(request))

    @action(methods=["POST"], detail=True)
    def clone(self, request, pk=None):
        """在源流程所属范围内创建副本，保存编辑后的画布，不复制触发器和回调。"""
        source = self.get_object()
        if str(request.data.get("space_id")) != str(source.space_id):
            raise drf_serializers.ValidationError(_("克隆流程的空间与源流程不一致"))

        data = {
            "name": request.data.get("name"),
            "desc": request.data.get("desc", source.desc),
            "pipeline_tree": request.data.get("pipeline_tree"),
            "labels": request.data.get("labels", []),
            "space_id": source.space_id,
            "scope_type": source.scope_type,
            "scope_value": source.scope_value,
            "triggers": [],
        }
        serializer = TemplateDetailSerializer(data=data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        serializer.check_plugin_authorization(serializer.validated_data["pipeline_tree"], source.space_id)
        label_ids = set(serializer.validated_data["labels"])
        if Label.objects.filter(id__in=label_ids, space_id__in=[-1, source.space_id]).count() != len(label_ids):
            raise drf_serializers.ValidationError(_("标签不存在或不属于当前空间"))

        with transaction.atomic():
            self.perform_create(serializer)
            TemplateLabelRelation.objects.set_labels(serializer.instance.id, label_ids)
            return Response(serializer.data)

    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @swagger_auto_schema(method="POST", operation_description="创建任务", request_body=CreateTaskSerializer)
    @action(methods=["POST"], detail=False, url_path=r"create_task/(?P<space_id>\d+)")
    def create_task(self, request, space_id, *args, **kwargs):
        ser = CreateTaskSerializer(data=request.data, context={"space_id": int(space_id)})
        ser.is_valid(raise_exception=True)
        try:
            template = Template.objects.get(id=ser.data["template_id"], space_id=space_id)
        except Template.DoesNotExist:
            raise ValidationError(
                _("模版不存在，space_id={space_id}, template_id={template_id}").format(
                    space_id=space_id, template_id=ser.data["template_id"]
                )
            )
        if settings.ENABLE_MULTI_TENANT_MODE and not is_template_readable(
            template, ensure_space_tenant(request, template.space_id)
        ):
            raise ValidationError(_("模版不存在或不属于当前租户"))
        if not template.has_published_version():
            return Response(exception=True, data={"message": _("模板没有正式版本，无法创建任务")})

        create_task_data = dict(ser.data)
        create_task_data["scope_type"] = template.scope_type
        create_task_data["scope_value"] = template.scope_value
        create_task_data["space_id"] = space_id

        task_tenant_id = ensure_space_tenant(request, template.space_id)
        pre_pipeline_tree = deepcopy(get_template_read_pipeline_tree(template, task_tenant_id))
        flow_version_config = SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true"
        pre_pipeline_tree = replace_subprocess_version(pre_pipeline_tree, flow_version_config)

        PipelineTemplateWebPreviewer.preview_pipeline_tree_exclude_task_nodes(pre_pipeline_tree)
        create_task_data["pipeline_tree"] = pre_pipeline_tree
        create_task_data["trigger_method"] = TaskTriggerMethod.manual.name
        create_task_data.setdefault("extra_info", {}).update(
            {"notify_config": get_task_notify_config(template, task_tenant_id)}
        )
        try:
            create_task_data["extra_info"] = OpenPluginSnapshotService.prepare_task_extra_info(
                space_id=int(space_id),
                pipeline_tree=pre_pipeline_tree,
                extra_info=create_task_data.get("extra_info"),
                username=request.user.username,
                scope_type=template.scope_type,
                scope_id=template.scope_value,
                tenant_id=task_tenant_id,
            )
        except drf_serializers.ValidationError as error:
            detail = error.detail[0] if isinstance(error.detail, list) and error.detail else error.detail
            raise ValidationError(str(detail))
        create_task_data["extra_info"]["template_version"] = template.version
        create_task_data["tenant_id"] = task_tenant_id
        client = TaskComponentClient(space_id=space_id, tenant_id=resolve_internal_tenant_id(request))
        result = client.create_task(create_task_data)
        if not result["result"]:
            return Response(exception=True, data=result["data"])

        task_data = result["data"]
        task_extra_info = {
            "task_id": task_data["id"],
            "task_name": task_data["name"],
            "template_id": task_data["template_id"],
            "parameters": task_data["parameters"],
            "trigger_source": TaskTriggerMethod.manual.name,
        }
        if settings.ENABLE_MULTI_TENANT_MODE:
            task_extra_info.update({"space_id": int(space_id), "tenant_id": task_tenant_id})
        event_broadcast_signal.send(
            sender=WebhookEventType.TASK_CREATE.value,
            scopes=build_task_event_scopes(
                int(space_id), task_tenant_id, template_id=task_data.get("template_id"), template=template
            ),
            extra_info=task_extra_info,
        )

        return Response(task_data)

    @swagger_auto_schema(method="POST", operation_description="流程批量删除", request_body=TemplateBatchDeleteSerializer)
    @action(methods=["POST"], detail=False, url_path="batch_delete")
    def batch_delete(self, request, *args, **kwargs):
        ser = TemplateBatchDeleteSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        space_id = ser.validated_data["space_id"]
        is_full = ser.validated_data["is_full"]
        template_ids = ser.validated_data.get("template_ids") or []

        # 固定通过校验的可写集合，后续清理不得重新展开整个空间。
        ensure_space_management_permission(request, space_id)
        tenant_id = resolve_internal_tenant_id(request)
        template_scope = writable_templates(space_id, tenant_id)
        if not is_full:
            template_scope = template_scope.filter(id__in=template_ids)
        valid_ids = set(template_scope.values_list("id", flat=True))
        if not is_full and valid_ids != set(template_ids):
            return Response(exception=True, data={"detail": "template does not belong to the specified space"})
        template_ids = sorted(valid_ids)
        if not template_ids:
            return Response({"delete_num": 0})

        failed_data = {}
        decision_templates = list(
            DecisionTable.objects.filter(template_id__in=template_ids, is_deleted=False).values(
                "id", "name", "template_id"
            )
        )
        if decision_templates:
            decision_template_map = {}
            template_map = dict(
                Template.objects.filter(id__in=template_ids, is_deleted=False).values_list("id", "name")
            )
            for dec in decision_templates:
                if dec["template_id"] not in decision_template_map:
                    template_name = template_map.get(dec["template_id"])
                    decision_template_map[dec["template_id"]] = {"template_name": template_name, "decision_info": []}

                decision_template_map[dec["template_id"]]["decision_info"].append(
                    {"id": dec["id"], "name": dec["name"]}
                )
            if decision_template_map:
                failed_data["decision_detail"] = decision_template_map

        template_references_obj = TemplateReference.objects.filter(subprocess_template_id__in=template_ids)
        root_template_ids = list(template_references_obj.values_list("root_template_id", flat=True))
        template_references = template_references_obj.values("subprocess_template_id", "root_template_id")

        if template_references:
            sub_root_map = {}
            all_needed_template_ids = set(map(str, template_ids)) | set(root_template_ids)
            templates = Template.objects.filter(id__in=list(all_needed_template_ids), is_deleted=False)
            templates_map = {str(t.id): t.name for t in templates}

            for ref in template_references:
                template_key = ref["subprocess_template_id"]
                root_id = ref["root_template_id"]
                # 如果父流程也在删除列表中或父流程已经被删除了，则跳过
                if (int(root_id) in template_ids) or (root_id not in templates_map):
                    continue
                sub_template_name = templates_map.get(ref["subprocess_template_id"])
                if template_key not in sub_root_map:
                    sub_root_map[template_key] = {"sub_template_name": sub_template_name, "referenced": []}

                sub_root_map[template_key]["referenced"].append(
                    {"root_template_id": root_id, "root_template_name": templates_map.get(str(root_id))}
                )
            if sub_root_map:
                failed_data["sub_root_map"] = dict(sub_root_map)

        if failed_data:
            return Response(exception=True, data=failed_data)

        with transaction.atomic():
            to_delete_ids = template_ids
            update_num = template_scope.filter(id__in=to_delete_ids).update(is_deleted=True)
            if update_num != len(to_delete_ids):
                raise PermissionDenied("流程归属或状态已变更，请刷新后重试")

            # 流程删除后清理其插件引用记录（引用统计不再把已删流程算进去）
            PluginReferenceService.clear_template_references(space_id=space_id, template_ids=to_delete_ids)

            clear_result = clear_scope_webhooks([str(tid) for tid in to_delete_ids])
            if not clear_result["result"]:
                message = clear_result["message"]
                logger.error(message)
                raise Exception(message)
            trigger_ids = Trigger.objects.filter(space_id=space_id, template_id__in=to_delete_ids).values_list(
                "id", flat=True
            )
            Trigger.objects.batch_delete_by_ids(
                space_id=space_id,
                trigger_ids=list(trigger_ids),
                tenant_id=tenant_id,
            )
            TemplateLabelRelation.objects.filter(template_id__in=to_delete_ids).delete()

        return Response({"delete_num": update_num})

    @swagger_auto_schema(method="POST", operation_description="流程模版复制", request_body=TemplateCopySerializer)
    @action(methods=["POST"], detail=False, url_path="template_copy")
    def copy_template(self, request, *args, **kwargs):
        ser = TemplateCopySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        space_id = ser.validated_data["space_id"]
        template_id = ser.validated_data["template_id"]
        copy_subprocess = ser.validated_data.get("copy_subprocess", False)
        name = ser.validated_data.get("name")
        desc = ser.validated_data.get("desc")
        try:
            # 收集本次复制新建的所有模板 id（含递归复制的子流程），复制完成后逐个补做插件引用重算
            created_template_ids = []
            template = Template.objects.copy_template(
                template_id,
                space_id,
                request.user.username,
                name,
                desc,
                copy_subprocess,
                tenant_id=resolve_template_tenant_id(request, space_id),
                created_template_ids=created_template_ids,
            )
            # 插件引用重算：放在 view 层而不是 `TemplateManager.copy_template` 里，是为了让
            # template.models 不反向依赖 plugin_catalog，保持依赖方向单一（plugin_catalog -> template）。
            for new_template_id in created_template_ids:
                new_template = Template.objects.get(id=new_template_id)
                snapshot = TemplateSnapshot.objects.filter(id=new_template.snapshot_id).first()
                role = (
                    TemplatePluginReferenceRole.DRAFT
                    if snapshot is not None and snapshot.draft
                    else TemplatePluginReferenceRole.PUBLISHED
                )
                PluginReferenceService.rebuild_template_references(
                    space_id=space_id,
                    template_id=new_template_id,
                    role=role,
                    pipeline_tree=new_template.pipeline_tree,
                )
        except Template.DoesNotExist:
            err_msg = f"模版不存在, space_id={space_id}, template_id={template_id}"
            logger.error(str(err_msg))
            return Response(exception=True, data={"detail": err_msg})
        except ValidationError as e:
            logger.error(str(e))
            return Response(exception=True, data={"detail": str(e)})
        return Response(data={"template_id": template.id, "template_name": template.name})


class TemplateVersionViewSet(
    TenantScopeMixin,
    SimpleGenericViewSet,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
):
    queryset = TemplateSnapshot.objects.filter(is_deleted=False)
    serializer_class = TemplateSnapshotSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = TemplateSnapshotFilterSet
    pagination_class = BKFLOWNoMaxLimitPagination
    MOCK_ABOVE_ACTIONS = []
    EDIT_ABOVE_ACTIONS = ["delete_snapshot", "clear_draft_snapshot"]
    permission_classes = [
        AdminPermission | SpaceSuperuserPermission | TemplatePermission | TemplateMockPermission | ScopePermission
    ]

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        template = Template.objects.filter(id=instance.template_id).first()
        if template is None:
            return Response(exception=True, data={"detail": "模板不存在"})
        space_id = template.space_id
        data = TemplateSnapshotSerializer(instance).data
        flow_version_config = SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true"
        pipeline_tree = replace_subprocess_version(instance.data, flow_version_config)
        data["pipeline_tree"] = pipeline_tree
        return Response(data=data)

    def list(self, request, *args, **kwargs):
        template_id = request.query_params.get("template_id")
        if not template_id:
            return Response({"detail": "template_id 参数不能为空"}, status=400)
        template = Template.objects.filter(id=template_id).first()
        if template is None:
            return Response(exception=True, data={"detail": "模板不存在"})
        self.check_object_permissions(request, template)
        queryset = self.filter_queryset(self.get_queryset().filter(template_id=template_id))
        page = self.paginate_queryset(queryset)
        if page is not None:
            return self.get_paginated_response(self.get_serializer(page, many=True).data)
        return Response(self.get_serializer(queryset, many=True).data)

    @action(methods=["POST"], detail=True, url_path="delete_snapshot")
    def delete_snapshot(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            template_obj = Template.objects.get(id=instance.template_id)
        except Template.DoesNotExist:
            return Response(exception=True, data={"detail": "模板不存在"})
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(template_obj, resolve_internal_tenant_id(request))

        if SpaceConfig.get_config(space_id=template_obj.space_id, config_name=FlowVersioning.name) != "true":
            return Response(exception=True, data={"detail": "版本管理功能未开启，无法删除快照"})

        # 流程正在使用的快照禁止删除
        if template_obj.snapshot_id == instance.id:
            return Response(exception=True, data={"detail": "该版本是流程正在使用的快照，无法删除"})

        # 正式版本（已发布、存在版本号）禁止删除，仅允许删除草稿或自动保存的快照
        if instance.version:
            return Response(exception=True, data={"detail": "正式版本快照无法删除"})

        instance.delete()
        return Response({"detail": "快照已成功删除"})

    @action(methods=["POST"], detail=False, url_path="clear_draft_snapshot")
    def clear_draft_snapshot(self, request, *args, **kwargs):
        """清空模板的草稿快照（draft=True 且未软删、非流程正在使用的快照）"""
        template_id = request.data.get("template_id")
        if not template_id:
            return Response(exception=True, data={"detail": "template_id 参数不能为空"})
        try:
            template = Template.objects.get(id=template_id)
        except Template.DoesNotExist:
            return Response(exception=True, data={"detail": "模板不存在"})
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(template, resolve_internal_tenant_id(request))

        # detail=False 不会触发 has_object_permission，需手动校验目标模板的编辑权限
        self.check_object_permissions(request, template)

        if SpaceConfig.get_config(space_id=template.space_id, config_name=FlowVersioning.name) != "true":
            return Response(exception=True, data={"detail": "版本管理功能未开启，无法清空草稿"})

        # 删该模板下所有草稿快照，排除流程正在使用的快照
        TemplateSnapshot.objects.filter(template_id=template.id, draft=True).delete()
        return Response({"detail": "草稿已清空"})


class TemplateViewSet(TenantScopeMixin, UserModelViewSet):
    queryset = Template.objects.filter(is_deleted=False)
    serializer_class = TemplateDetailSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = TemplateFilterSet
    EDIT_ABOVE_ACTIONS = [
        "update",
        "partial_update",
        "update_labels",
        "release_template",
        "rollback_template",
        "auto_save_template",
    ]
    MOCK_ABOVE_ACTIONS = ["create_mock_task"]
    pagination_class = BKFLOWNoMaxLimitPagination
    permission_classes = [
        AdminPermission | SpaceSuperuserPermission | TemplatePermission | TemplateMockPermission | ScopePermission
    ]

    @action(methods=["GET"], detail=False, url_path="list_template")
    def list_template(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        scope_value = request.query_params.get("scope_value")
        scope_type = request.query_params.get("scope_type")
        empty_scope = request.query_params.get("empty_scope")
        space_id = request.query_params.get("space_id")

        # list_template 是 detail=False，权限只校验请求 space_id；
        # queryset 必须同步收敛到该空间，避免枚举其他空间模板。
        if space_id:
            queryset = queryset.filter(space_id=space_id)
        elif not getattr(request.user, "is_superuser", False):
            return Response(exception=True, data={"detail": "space_id 参数不能为空"})

        if scope_type is None and scope_value is None and empty_scope:
            queryset = queryset.filter(scope_type__isnull=True, scope_value__isnull=True)

        if SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true":
            template_snapshot_ids = list(queryset.values_list("snapshot_id", flat=True))
            draft_snapshot_ids = list(
                TemplateSnapshot.objects.filter(id__in=template_snapshot_ids, draft=False).values_list("id", flat=True)
            )
            queryset = queryset.filter(snapshot_id__in=draft_snapshot_ids)

        page = self.paginate_queryset(queryset)

        serializer = BaseTemplateSerializer(page if page is not None else queryset, many=True)
        data = serializer.data
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @record_operation(RecordType.template.name, TemplateOperationType.update.name, TemplateOperationSource.app.name)
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(instance, resolve_internal_tenant_id(request))
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        labels = TemplateLabelRelation.objects.fetch_labels(instance.id)
        data = deepcopy(serializer.data)
        data["labels"] = labels
        return Response(data)

    @swagger_auto_schema(method="POST", operation_description="更新标签", request_body=TemplateUpdateLabelSerializer)
    @action(detail=True, methods=["post"], url_path="update_labels")
    def update_labels(self, request, *args, **kwargs):
        template = self.get_object()
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(template, resolve_internal_tenant_id(request))
        ser = TemplateUpdateLabelSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        label_ids = ser.validated_data["label_ids"]
        with transaction.atomic():
            TemplateLabelRelation.objects.set_labels(template.id, label_ids)
        return Response(label_ids)

    @action(methods=["POST"], detail=False)
    def analysis_constants_ref(self, request, *args, **kwargs):
        """
        @summary：计算模板中的变量引用
        @param request:
        @return:
        """
        tree = request.data
        try:
            result = analysis_pipeline_constants_ref(tree)
        except Exception:
            logger.exception("[analysis_constants_ref] error")
            raise AnalysisConstantsRefException()

        data = {"defined": {}, "nodefined": {}}
        defined_keys = tree.get("constants", {}).keys()
        if result:
            for k, v in result.items():
                if k in defined_keys:
                    data["defined"][k] = v
                else:
                    data["nodefined"][k] = v

        return Response(data)

    @swagger_auto_schema(methods=["post"], operation_description="画布排版", request_body=DrawPipelineSerializer)
    @action(methods=["POST"], detail=False)
    def draw_pipeline(self, request, *args, **kwargs):
        serializer = DrawPipelineSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data
        pipeline_tree = validated_data["pipeline_tree"]

        draw_kwargs = {"canvas_width": validated_data.get("canvas_width", CANVAS_WIDTH)}
        for kw in POSITION.keys():
            if kw in validated_data:
                draw_kwargs[kw] = tuple(validated_data[kw])
        try:
            draw_pipeline_tree(pipeline_tree, **draw_kwargs)
        except Exception as e:
            message = _(f"流程自动排版失败: 流程排版发生异常: {e}, 请检查流程 | draw_pipeline")
            logger.exception(message)
            raise e

        return Response({"pipeline_tree": pipeline_tree})

    @swagger_auto_schema(methods=["get"], operation_description="流程操作记录")
    @action(detail=True, methods=["get"], url_path="get_template_operation_record")
    def get_task_operation_record(self, request, *args, **kwargs):
        template = self.get_object()
        instance_id = template.id
        queryset = TemplateOperationRecord.objects.filter(instance_id=instance_id)
        model_ser = TemplateOperationRecordSerializer(queryset, many=True)
        return Response(
            {
                "result": True,
                "message": "success",
                "data": model_ser.data,
            }
        )

    @action(detail=True, methods=["get"], url_path="get_space_related_configs")
    def get_space_related_configs(self, request, *args, **kwargs):
        template = self.get_object()
        try:
            data = {
                GatewayExpressionConfig.name: SpaceConfig.get_config(template.space_id, GatewayExpressionConfig.name)
            }
        except SpaceConfigDefaultValueNotExists as e:
            logger.error(f"space_id={template.space_id}, config_name={GatewayExpressionConfig.name}, error={e}")
            raise
        # 增加 uniform api 的配置项返回；共享模板的使用方不能读取空间归属租户的私有配置
        uniform_api_config = {}
        if not settings.ENABLE_MULTI_TENANT_MODE or is_space_credential_allowed(
            template.space_id, resolve_internal_tenant_id(request)
        ):
            uniform_api_config = SpaceConfig.get_config(space_id=template.space_id, config_name=UniformApiConfig.name)
            if uniform_api_config:
                uniform_api_config = UniformAPIConfigHandler(uniform_api_config).handle().dict()
        data.update({UniformApiConfig.name: uniform_api_config})
        return Response(data)

    @swagger_auto_schema(methods=["post"], operation_description="流程树预览", request_body=PreviewTaskTreeSerializer)
    @action(detail=True, methods=["post"], url_path="preview_task_tree")
    def preview_task_tree(self, request, *args, **kwargs):
        template = self.get_object()
        serializer = PreviewTaskTreeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if (
            settings.ENABLE_MULTI_TENANT_MODE
            and serializer.validated_data.get("is_draft")
        ):
            ensure_template_writable(template, resolve_internal_tenant_id(request))

        try:
            appoint_node_ids = serializer.validated_data["appoint_node_ids"]
            is_draft = serializer.validated_data["is_draft"]
            version = serializer.validated_data.get("version")
            try:
                if is_draft:
                    draft_snapshot = (
                        TemplateSnapshot.objects.filter(template_id=template.id, is_deleted=False, draft=True)
                        .order_by("-id")
                        .first()
                    )
                    pipeline_tree = draft_snapshot.data
                else:
                    pipeline_tree = get_template_read_pipeline_tree(
                        template, resolve_internal_tenant_id(request), version
                    )
            except Exception as e:
                message = f"[preview task tree] error: {e}"
                logger.exception(message)
                return Response(exception=True, data={"detail": str(e)})

            if not pipeline_tree:
                return Response(exception=True, data={"detail": "该模板暂无流程数据，无法预览"})

            flow_version_config = (
                SpaceConfig.get_config(space_id=template.space_id, config_name=FlowVersioning.name) == "true"
            )
            pipeline_tree = replace_subprocess_version(pipeline_tree, flow_version_config)

            if not serializer.validated_data["is_all_nodes"]:
                exclude_task_nodes_id = PipelineTemplateWebPreviewer.get_template_exclude_task_nodes_with_appoint_nodes(
                    pipeline_tree, appoint_node_ids
                )
            else:
                exclude_task_nodes_id = None
            data = preview_template_tree(pipeline_tree, exclude_task_nodes_id)
        except Exception as e:
            message = f"[preview task tree] error: {e}"
            logger.exception(message)
            raise

        mock_data_instances = TemplateMockData.objects.filter(
            template_id=template.id, space_id=template.space_id, node_id__in=appoint_node_ids
        )
        mock_data = TemplateMockDataSerializer(instance=mock_data_instances, many=True)
        data["mock_data"] = mock_data.data
        data["version"] = template.version
        data["name"] = template.name
        data["outputs"] = template.outputs(version)
        return Response(data)

    @swagger_auto_schema(
        method="POST", operation_description="创建Mock任务", request_body=CreateMockTaskWithPipelineTreeSerializer
    )
    @action(methods=["POST"], detail=True, url_path="create_mock_task")
    def create_mock_task(self, request, *args, **kwargs):
        template = self.get_object()
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(template, resolve_internal_tenant_id(request))
        ser = CreateMockTaskWithPipelineTreeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        include_node_ids = ser.validated_data.get("include_node_ids", [])
        pipeline_tree = ser.validated_data["pipeline_tree"]

        if include_node_ids:
            exclude_task_nodes_id = PipelineTemplateWebPreviewer.get_template_exclude_task_nodes_with_appoint_nodes(
                pipeline_tree, include_node_ids
            )
            PipelineTemplateWebPreviewer.preview_pipeline_tree_exclude_task_nodes(
                pipeline_tree=pipeline_tree, exclude_task_nodes_id=exclude_task_nodes_id
            )

        create_task_data = dict(ser.data)
        create_task_data.update(
            {
                "template_id": template.id,
                "space_id": template.space_id,
                "scope_type": template.scope_type,
                "scope_value": template.scope_value,
                "pipeline_tree": pipeline_tree,
                "mock_data": ser.validated_data["mock_data"],
                "create_method": "MOCK",
                "trigger_method": TaskTriggerMethod.manual.name,
            }
        )
        DEFAULT_NOTIFY_CONFIG = {
            "notify_type": {"fail": [], "success": []},
            "notify_receivers": {"more_receiver": "", "receiver_group": []},
        }
        create_task_data.setdefault("extra_info", {}).update(
            {"notify_config": template.notify_config or DEFAULT_NOTIFY_CONFIG}
        )
        try:
            create_task_data["extra_info"] = OpenPluginSnapshotService.prepare_task_extra_info(
                space_id=int(template.space_id),
                pipeline_tree=pipeline_tree,
                extra_info=create_task_data.get("extra_info"),
                username=request.user.username,
                scope_type=template.scope_type,
                scope_id=template.scope_value,
                tenant_id=ensure_space_tenant(request, template.space_id),
            )
        except drf_serializers.ValidationError as error:
            detail = error.detail[0] if isinstance(error.detail, list) and error.detail else error.detail
            raise ValidationError(str(detail))
        create_task_data["tenant_id"] = ensure_space_tenant(request, template.space_id)

        client = TaskComponentClient(space_id=template.space_id, tenant_id=resolve_internal_tenant_id(request))
        result = client.create_task(create_task_data)
        if not result["result"]:
            raise APIResponseError(result["message"])
        return Response(result["data"])

    @swagger_auto_schema(method="GET", operation_description="批量获取模板版本")
    @action(methods=["GET"], detail=False, url_path="batch_get_template_version")
    def batch_get_template_version(self, request, *args, **kwargs):
        template_ids = request.GET.get("template_ids")
        space_id = request.GET.get("space_id")
        if not template_ids:
            return Response(exception=True, data={"message": "template_ids is required"})
        if not space_id:
            return Response(exception=True, data={"message": "space_id is required"})
        template_ids = template_ids.split(",")
        template_objs = Template.objects.filter(id__in=template_ids, space_id=space_id)
        data = [
            {"template_id": template_obj.id, "name": template_obj.name, "version": template_obj.version}
            for template_obj in template_objs
        ]
        return Response(data=data)

    @action(methods=["GET"], detail=True, url_path="get_draft_template")
    def get_draft_template(self, request, *args, **kwargs):
        template_obj = self.get_object()
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(template_obj, resolve_internal_tenant_id(request))
        if SpaceConfig.get_config(space_id=template_obj.space_id, config_name=FlowVersioning.name) != "true":
            return Response(exception=True, data={"message": "当前空间未开启版本管理, 无法获取草稿"})

        # 获取草稿或自动保存的最新一条记录（排除已软删的正式发布版本）
        draft_snapshot = (
            TemplateSnapshot.objects.filter(template_id=template_obj.id, is_deleted=False)
            .filter(Q(draft=True) | Q(auto_save=True))
            .order_by("-id")
            .first()
        )
        if not draft_snapshot:
            try:
                draft_snapshot = TemplateSnapshot.objects.get(id=template_obj.snapshot_id)
            except TemplateSnapshot.DoesNotExist:
                logger.exception(f"template_id={template_obj.id}, snapshot_id={template_obj.snapshot_id} not found")
                draft_snapshot = TemplateSnapshot(
                    data=build_default_pipeline_tree("empty"),
                    md5sum="",
                    template_id=template_obj.id,
                    version=None,
                )
        data = TemplateSnapshotSerializer(draft_snapshot).data
        flow_version_config = (
            SpaceConfig.get_config(space_id=template_obj.space_id, config_name=FlowVersioning.name) == "true"
        )
        pipeline_tree = replace_subprocess_version(draft_snapshot.data, flow_version_config)

        data["pipeline_tree"] = pipeline_tree
        data["deleted_subprocess_ids"] = get_deleted_subprocess_ids(template_obj.space_id, pipeline_tree)
        return Response(data=data)

    @action(methods=["GET"], detail=True, url_path="calculate_version")
    def calculate_version(self, request, *args, **kwargs):
        try:
            template_version = getattr(self.get_object(), "version", None)
            new_version = bump_custom(template_version) if template_version else "1.0.0"
        except ValueError as e:
            logger.error(str(e))
            return Response(exception=True, data={"detail": str(e)})
        return Response({"version": new_version})

    @swagger_auto_schema(method="POST", operation_description="发布模板", request_body=TemplateReleaseSerializer)
    @action(methods=["POST"], detail=True, url_path="release_template")
    def release_template(self, request, *args, **kwargs):
        instance = self.get_object()
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(instance, resolve_internal_tenant_id(request))
        if SpaceConfig.get_config(space_id=instance.space_id, config_name=FlowVersioning.name) != "true":
            return Response(exception=True, data={"detail": "当前空间未开启版本管理，无法发布模板"})
        ser = TemplateReleaseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        new_version = ser.validated_data["version"]
        if TemplateSnapshot.objects.filter(template_id=instance.id, version=new_version).exists():
            return Response(exception=True, data={"detail": "版本已存在"})
        try:
            bump_custom(new_version, instance.version)
        except ValueError as e:
            logger.error(str(e))
            return Response(exception=True, data={"detail": f"版本号不符合规范: {str(e)}"})

        try:
            with transaction.atomic():
                data = {"username": request.user.username, "is_validate": True, **ser.validated_data}
                snapshot = instance.release_template(data)
                instance.snapshot_id = snapshot.id
                instance.save()
                # 插件引用重算：发布后线上版(role=published)的引用按新发布的这棵树全量重算
                PluginReferenceService.rebuild_template_references(
                    space_id=instance.space_id,
                    template_id=instance.id,
                    role=TemplatePluginReferenceRole.PUBLISHED,
                    pipeline_tree=snapshot.data,
                )
        except ValidationError as e:
            return Response(exception=True, data={"detail": str(e)})

        TemplateOperationRecord.objects.create(
            operate_source=TemplateOperationSource.app.name,
            operate_type=TemplateOperationType.release.name,
            instance_id=instance.id,
            operator=request.user.username,
            extra_info={"version": new_version},
        )

        release_extra_info = {
            "template_id": instance.id,
            "version": new_version,
            "username": request.user.username,
        }
        release_tenant_id = instance.tenant_id or resolve_template_tenant_id(request, instance.space_id)
        if settings.ENABLE_MULTI_TENANT_MODE:
            release_extra_info.update(
                {"space_id": instance.space_id, "tenant_id": release_tenant_id}
            )
        event_broadcast_signal.send(
            sender=WebhookEventType.TEMPLATE_RELEASE.value,
            scopes=build_template_event_scopes(
                instance.space_id, release_tenant_id, instance.id, template=instance
            ),
            extra_info=release_extra_info,
        )

        return Response(data=self.get_serializer(instance).data)

    @action(methods=["POST"], detail=True, url_path="rollback_template")
    def rollback_template(self, request, *args, **kwargs):
        instance = self.get_object()
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(instance, resolve_internal_tenant_id(request))
        if SpaceConfig.get_config(space_id=instance.space_id, config_name=FlowVersioning.name) != "true":
            return Response(exception=True, data={"detail": "当前空间未开启版本管理，无法回滚模板"})
        version = request.data.get("version")
        if not version:
            return Response({"detail": "version 参数不能为空"})
        try:
            snapshot = TemplateSnapshot.objects.get(template_id=instance.id, version=version)
        except TemplateSnapshot.DoesNotExist:
            return Response(exception=True, data={"detail": "版本不存在"})

        TemplateSnapshot.create_unpublished_snapshot(
            pipeline_tree=snapshot.data,
            username=request.user.username,
            desc=f"基于v{version}",
            draft=True,
            template_id=instance.id,
        )

        # 回滚是把历史版本内容写回草稿，因此重算草稿(role=draft)的插件引用
        PluginReferenceService.rebuild_template_references(
            space_id=instance.space_id,
            template_id=instance.id,
            role=TemplatePluginReferenceRole.DRAFT,
            pipeline_tree=snapshot.data,
        )

        TemplateOperationRecord.objects.create(
            operate_source=TemplateOperationSource.app.name,
            operate_type=TemplateOperationType.rollback.name,
            instance_id=instance.id,
            operator=request.user.username,
            extra_info={"version": version},
        )
        return Response(data=snapshot.data)

    @action(methods=["POST"], detail=True, url_path="auto_save_template")
    def auto_save_template(self, request, *args, **kwargs):
        template = self.get_object()
        if settings.ENABLE_MULTI_TENANT_MODE:
            ensure_template_writable(template, resolve_internal_tenant_id(request))
        if SpaceConfig.get_config(space_id=template.space_id, config_name=FlowVersioning.name) != "true":
            return Response(exception=True, data={"detail": "当前空间未开启版本管理，无法自动保存模板"})
        pipeline_tree = request.data.get("pipeline_tree")
        if not pipeline_tree:
            return Response(exception=True, data={"detail": "pipeline_tree 参数不能为空"})
        username = request.user.username
        # 自动保存超出最大数量时，删除最早的自动保存
        auto_snapshots = TemplateSnapshot.objects.filter(template_id=template.id, auto_save=True)
        if auto_snapshots.count() >= settings.MAX_AUTO_SAVE_SNAPSHOT_COUNT:
            auto_snapshots.order_by("id").first().delete()

        TemplateSnapshot.create_unpublished_snapshot(
            pipeline_tree=pipeline_tree,
            username=username,
            desc=f"基于v{template.version}" if template.version else None,
            auto_save=True,
            template_id=template.id,
        )
        return Response(data={"message": "success"})

    @swagger_auto_schema(
        method="get",
        operation_description="获取流程有权限的凭证列表",
    )
    @action(methods=["GET"], detail=True, url_path="credentials")
    def credentials(self, request, *args, **kwargs):
        """
        获取当前流程有权限的凭证列表
        根据 Template 的 scope_type 和 scope_value 来过滤凭证
        """
        template = self.get_object()
        if settings.ENABLE_MULTI_TENANT_MODE and not is_space_credential_allowed(
            template.space_id, resolve_internal_tenant_id(request)
        ):
            # 共享模板的使用方不能读取空间归属租户的全局凭证配置。
            return Response({"results": [], "count": 0})

        # 获取当前空间下的所有凭证
        credentials_queryset = Credential.objects.filter(space_id=template.space_id, is_deleted=False)

        # 根据模板的作用域过滤凭证
        filtered_credentials = filter_credentials_by_scope(
            credentials_queryset, template.scope_type, template.scope_value
        )

        # 序列化凭证数据
        serializer = CredentialSerializer(filtered_credentials, many=True)

        return Response({"results": serializer.data, "count": len(serializer.data)})

    @swagger_auto_schema(method="POST", operation_summary="验证Webhook配置", request_body=WebhookConfigQuerySerializer)
    @action(methods=["POST"], detail=False)
    def verify_webhook_configuration(self, request, *args, **kwargs):
        serializer = WebhookConfigQuerySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        verify_data = serializer.validated_data.copy()
        verify_data["url"] = verify_data.pop("endpoint")
        # 默认开启证书校验；自签名/内网 Webhook 可按需关闭 BKAPP_WEBHOOK_VERIFY_SSL 或开启 BKAPP_SKIP_OUTBOUND_SSL_VERIFY。
        verify_data["verify"] = getattr(settings, "WEBHOOK_VERIFY_SSL", resolve_outbound_ssl_verify())

        valid_url, _allowed_domains = OutboundCallbackValidator.validate(verify_data["url"])
        if not valid_url:
            return Response({"detail": "webhook host is not allowed"}, exception=True)

        try:
            verify_result = verify_webhook_endpoint(verify_data)
        except Exception:
            logger.exception("[verify_webhook_configuration] request failed")
            return Response({"detail": "webhook request failed"}, exception=True)

        if verify_result.exe_data:
            return Response({"detail": "webhook request failed"}, exception=True)

        if verify_result.ok:
            return Response({"detail": "success"})

        logger.warning(
            "[verify_webhook_configuration] remote status=%s", getattr(verify_result, "response_status_code", None)
        )
        return Response({"detail": "webhook request failed"}, exception=True)


@method_decorator(login_exempt, name="dispatch")
class TemplateInternalViewSet(TenantScopeMixin, BKFLOWCommonMixin, mixins.RetrieveModelMixin, SimpleGenericViewSet):
    tenant_internal_api = True
    queryset = Template.objects.filter()
    serializer_class = TemplateSerializer
    permission_classes = [AdminPermission | AppInternalPermission]

    def get_queryset(self):
        """模板内部读取绑定调用空间；单租户兼容旧 Engine 不传空间的请求。"""
        queryset = super().get_queryset()
        if settings.ENABLE_MULTI_TENANT_MODE:
            from rest_framework.exceptions import PermissionDenied

            space_id = self.request.query_params.get("space_id")
            if not space_id or not str(space_id).isdigit() or int(space_id) <= 0:
                raise PermissionDenied("内部模板读取缺少有效的空间 ID")
            queryset = queryset.filter(space_id=int(space_id), is_deleted=False)
        return queryset

    @action(methods=["GET"], detail=True)
    def get_template_data(self, request, *args, **kwargs):
        template = self.get_object()
        version = request.query_params.get("version")
        published_snapshot = get_valid_published_snapshot(template, version)
        if published_snapshot is None:
            logger.warning("[get_template_data] 模板(%s)没有有效正式版本，无法获取数据", template.id)
            return Response({})
        read_tenant_id = None
        if settings.ENABLE_MULTI_TENANT_MODE:
            read_tenant_id = self._verify_internal_template_tenant(request, template)
        pipeline_tree = deepcopy(published_snapshot.data)
        validate_template_references(
            template.space_id, pipeline_tree, tenant_id=read_tenant_id or template.tenant_id
        )
        subproc_data = self.get_serializer(template).data
        # 去除子流程中未被引用的变量
        PipelineTemplateWebPreviewer.preview_pipeline_tree_exclude_task_nodes(pipeline_tree)
        flow_version_config = (
            SpaceConfig.get_config(space_id=template.space_id, config_name=FlowVersioning.name) == "true"
        )
        pipeline_tree = replace_subprocess_version(pipeline_tree, flow_version_config)
        subproc_data["pipeline_tree"] = pipeline_tree
        if settings.ENABLE_MULTI_TENANT_MODE:
            space = get_space_or_none(template.space_id)
            subproc_data["space_tenant_mode"] = getattr(space, "tenant_mode", None) or "single"
            subproc_data["space_tenant_id"] = getattr(space, "tenant_id", None)
            subproc_data.setdefault("tenant_id", template.tenant_id)
            if is_shared_system_template(template) and read_tenant_id and read_tenant_id != template.tenant_id:
                subproc_data.pop("notify_config", None)
                subproc_data.pop("extra_info", None)
                subproc_data["triggers"] = []
                subproc_data["webhook_configs"] = []
                subproc_data["enable_webhook"] = False
        return Response(subproc_data)

    @staticmethod
    def _verify_internal_template_tenant(request, template):
        """校验内部模板读取的租户，global 必须带可读该模板的请求租户。"""
        from rest_framework.exceptions import PermissionDenied

        query_tenant = request.query_params.get("tenant_id")
        space = get_space_or_none(template.space_id)
        if space is None:
            raise PermissionDenied("模板空间不存在或归属异常")
        if getattr(space, "tenant_mode", None) == "global":
            if not query_tenant:
                raise PermissionDenied("全租户空间内部模板读取缺少租户 ID")
            if not is_template_readable(template, query_tenant):
                raise PermissionDenied("模板不存在或不属于当前租户")
            return query_tenant
        if not query_tenant:
            # 单租户沿用旧内部调用协议，仅能读取空间归属一致的本空间模板。
            if template.tenant_id is None:
                return space.tenant_id
            if template.tenant_id != space.tenant_id:
                raise PermissionDenied("模板不存在或不属于当前租户")
            return template.tenant_id
        if not is_template_readable(template, query_tenant):
            raise PermissionDenied("模板不存在或不属于当前租户")
        return query_tenant

    @action(methods=["POST"], detail=False)
    def prepare_task_extra_info(self, request, *args, **kwargs):
        ser = TemplatePrepareExtraInfoSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        validated = ser.validated_data
        extra_info = OpenPluginSnapshotService.prepare_task_extra_info(
            space_id=validated["space_id"],
            pipeline_tree=validated["pipeline_tree"],
            extra_info=validated.get("extra_info"),
            username=validated.get("username"),
            scope_type=validated.get("scope_type"),
            scope_id=validated.get("scope_id"),
            tenant_id=validated.get("tenant_id"),
        )
        return Response({"extra_info": extra_info})


class TemplateMockDataViewSet(
    TenantScopeMixin,
    BKFLOWCommonMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    SimpleGenericViewSet,
):
    DEFAULT_PERMISSION = TemplateRelatedResourcePermission.MOCK_PERMISSION

    queryset = TemplateMockData.objects.filter()
    filter_backends = [DjangoFilterBackend]
    serializer_class = TemplateMockDataSerializer
    permission_classes = [AdminPermission | SpaceSuperuserPermission | TemplateRelatedResourcePermission]

    @swagger_auto_schema(
        query_serializer=TemplateMockDataQuerySerializer,
        responses={200: TemplateMockDataListSerializer},
    )
    def list(self, request, *args, **kwargs):
        ser = TemplateMockDataQuerySerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        mock_data = TemplateMockData.objects.filter(**ser.validated_data).all()
        response_ser = TemplateMockDataSerializer(mock_data, many=True)
        return Response(response_ser.data)

    @swagger_auto_schema(
        methods=["post"],
        request_body=TemplateMockDataBatchCreateSerializer,
        responses={200: TemplateMockDataListSerializer},
    )
    @action(methods=["post"], detail=False)
    def batch_create(self, request, *args, **kwargs):
        ser = TemplateMockDataBatchCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        operator = request.user.username
        space_id = ser.validated_data["space_id"]
        template_id = ser.validated_data["template_id"]
        mock_data = ser.validated_data["data"]
        objs = TemplateMockData.objects.batch_create(operator, space_id, template_id, mock_data)
        response_ser = TemplateMockDataSerializer(objs, many=True)
        return Response(response_ser.data)

    @swagger_auto_schema(
        methods=["post"],
        request_body=TemplateMockDataBatchCreateSerializer,
        responses={200: TemplateMockDataListSerializer},
    )
    @action(methods=["post"], detail=False)
    def batch_update(self, request, *args, **kwargs):
        ser = TemplateMockDataBatchCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        operator = request.user.username
        space_id = ser.validated_data["space_id"]
        template_id = ser.validated_data["template_id"]
        mock_data = ser.validated_data["data"]
        objs = TemplateMockData.objects.batch_update(operator, space_id, template_id, mock_data)
        response_ser = TemplateMockDataSerializer(objs, many=True)
        return Response(response_ser.data)


class TemplateMockSchemeFilterSet(FilterSet):
    class Meta:
        model = TemplateMockScheme
        fields = {
            "space_id": ["exact"],
            "template_id": ["exact"],
            "operator": ["exact"],
        }


class TemplateMockSchemeViewSet(
    TenantScopeMixin,
    BKFLOWCommonMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    SimpleGenericViewSet,
):
    DEFAULT_PERMISSION = TemplateRelatedResourcePermission.MOCK_PERMISSION

    queryset = TemplateMockScheme.objects.filter()
    serializer_class = TemplateMockSchemeSerializer
    permission_classes = [AdminPermission | SpaceSuperuserPermission | TemplateRelatedResourcePermission]
    filterset_class = TemplateMockSchemeFilterSet

    def perform_create(self, serializer):
        if TemplateMockScheme.objects.filter(
            space_id=serializer.validated_data["space_id"], template_id=serializer.validated_data["template_id"]
        ).exists():
            msg = (
                f"template mock scheme with space id {serializer.validated_data['space_id']} and "
                f"template id {serializer.validated_data['template_id']} has already existed."
            )
            logger.error(msg)
            raise ValidationError(msg)
        user = serializer.context.get("request").user
        serializer.save(operator=user.username)

    def perform_update(self, serializer):
        user = serializer.context.get("request").user
        serializer.save(operator=user.username)


class TemplateMockTaskViewSet(TenantScopeMixin, mixins.ListModelMixin, GenericViewSet):
    DEFAULT_PERMISSION = TemplateRelatedResourcePermission.MOCK_PERMISSION
    permission_classes = [AdminPermission | SpaceSuperuserPermission | TemplateRelatedResourcePermission]

    @swagger_auto_schema(query_serializer=TemplateRelatedResourceSerializer)
    def list(self, request, *args, **kwargs):
        ser = TemplateRelatedResourceSerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        space_id, template_id = ser.validated_data["space_id"], ser.validated_data["template_id"]
        client = TaskComponentClient(space_id=space_id, tenant_id=resolve_internal_tenant_id(request))
        result = client.task_list(data={"template_id": template_id, "space_id": space_id, "create_method": "MOCK"})
        return Response(result)
