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

import base64
import binascii
import json

from django.conf import settings
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from pipeline.exceptions import PipelineException
from rest_framework import serializers

from bkflow.constants import MAX_LEN_OF_TASK_NAME, USER_NAME_MAX_LENGTH, ValidateType
from bkflow.label.models import Label
from bkflow.pipeline_validate.handler import ValidatorHandler
from bkflow.template.models import TemplateMockData
from bkflow.utils.strings import standardize_pipeline_node_name


def _validate_task_label_ids(label_ids, space_id):
    if not label_ids:
        return

    if space_id is None:
        raise serializers.ValidationError(_("space_id 不能为空"))

    if not Label.objects.check_label_ids(label_ids):
        raise serializers.ValidationError(_("标签不存在，请检查 label_ids"))

    if settings.ENABLE_MULTI_TENANT_MODE:
        invalid_space_labels = Label.objects.filter(id__in=label_ids).exclude(
            Q(space_id=-1) | Q(space_id=int(space_id))
        )
        if invalid_space_labels.exists():
            raise serializers.ValidationError(_("标签不存在或不属于当前空间"))

    invalid_scope_label_ids = list(
        Label.objects.filter(id__in=label_ids)
        .exclude(Q(label_scope__contains=["task"]) | Q(label_scope__contains=["common"]))
        .values_list("id", flat=True)
    )
    if invalid_scope_label_ids:
        raise serializers.ValidationError(_("标签范围校验失败，请选择 task 或 common 范围的标签"))

    parent_label_ids = list(
        Label.objects.filter(space_id=int(space_id), parent_id__in=label_ids)
        .values_list("parent_id", flat=True)
        .distinct()
    )
    if parent_label_ids:
        raise serializers.ValidationError(_("父标签不能单独作为标签使用，请选择具体的子标签"))


class CredentialsValidationMixin(serializers.Serializer):
    """凭证验证 Mixin，提供 credentials 字段和验证逻辑"""

    credentials = serializers.DictField(
        help_text=_("凭证字典，key为凭证的key，value为base64 encode的json序列化的字典"),
        required=False,
        default={},
    )

    def validate_credentials(self, value):
        """验证并反序列化credentials中的base64编码的json字符串"""
        if not value:
            return {}

        decoded_credentials = {}
        for cred_key, cred_value in value.items():
            if not isinstance(cred_value, str):
                raise serializers.ValidationError(_("凭证 {key} 的值必须是base64编码的json字符串").format(key=cred_key))

            try:
                # 解码base64
                credential_json = base64.b64decode(cred_value).decode("utf-8")
                # 解析json
                credential_dict = json.loads(credential_json)

                # 验证是否为字典类型
                if not isinstance(credential_dict, dict):
                    raise serializers.ValidationError(_("凭证 {key} 解码后的内容必须是json对象").format(key=cred_key))

                decoded_credentials[cred_key] = credential_dict
            except binascii.Error:
                raise serializers.ValidationError(_("凭证 {key} 的值不是有效的base64编码").format(key=cred_key))
            except json.JSONDecodeError as e:
                raise serializers.ValidationError(
                    _("凭证 {key} 解码后的内容不是有效的json格式: {error}").format(key=cred_key, error=str(e))
                )
            except UnicodeDecodeError:
                raise serializers.ValidationError(_("凭证 {key} 解码后的内容不是有效的UTF-8编码").format(key=cred_key))

        return decoded_credentials


class CreateTaskSerializer(CredentialsValidationMixin, serializers.Serializer):
    template_id = serializers.IntegerField(help_text=_("模版ID"))
    name = serializers.CharField(help_text=_("任务名"), max_length=MAX_LEN_OF_TASK_NAME, required=False)
    creator = serializers.CharField(help_text=_("创建者"), max_length=USER_NAME_MAX_LENGTH, required=True)
    description = serializers.CharField(help_text=_("任务描述"), required=False, allow_blank=True)
    constants = serializers.JSONField(help_text=_("任务启动参数"), required=False, default={})
    custom_span_attributes = serializers.DictField(
        help_text=_("自定义 Span 属性，会添加到所有节点上报的 Span 中"), required=False, default={}
    )
    label_ids = serializers.ListField(help_text=_("标签ID列表"), child=serializers.IntegerField(), required=False)

    def validate(self, attrs):
        if "label_ids" in attrs:
            _validate_task_label_ids(attrs.get("label_ids") or [], self.context.get("space_id"))
        return attrs


class CreateTaskByAppSerializer(serializers.Serializer):
    """创建任务序列化器（用于基于 bk_app_code 的接口，creator 从网关认证用户获取）"""

    template_id = serializers.IntegerField(help_text=_("模版ID"))
    name = serializers.CharField(help_text=_("任务名"), max_length=MAX_LEN_OF_TASK_NAME, required=False)
    description = serializers.CharField(help_text=_("任务描述"), required=False, allow_blank=True)
    constants = serializers.JSONField(help_text=_("任务启动参数"), required=False, default={})
    custom_span_attributes = serializers.DictField(
        help_text=_("自定义 Span 属性，会添加到所有节点上报的 Span 中"), required=False, default={}
    )


class TaskMockDataSerializer(serializers.Serializer):
    nodes = serializers.ListSerializer(help_text=_("要 Mock 执行的节点 ID 列表"), child=serializers.CharField(), default=[])
    outputs = serializers.JSONField(help_text=_('节点 Mock 输出, 形如{"node_id": {"output1": "output_value1"}}'), default={})
    mock_data_ids = serializers.JSONField(
        help_text=_("节点 Mock 数据，当 outputs 为空时会提取对应 mock_data_ids 设置 outputs，否则仅记录作用"),
        default={},
    )


class CreateMockTaskBaseSerializer(CredentialsValidationMixin, serializers.Serializer):
    name = serializers.CharField(help_text=_("任务名"), max_length=MAX_LEN_OF_TASK_NAME, required=True)
    creator = serializers.CharField(help_text=_("创建者"), max_length=USER_NAME_MAX_LENGTH, required=True)
    mock_data = TaskMockDataSerializer(help_text=_("Mock 数据"), default=TaskMockDataSerializer())
    description = serializers.CharField(help_text=_("任务描述"), required=False, allow_blank=True)
    constants = serializers.JSONField(help_text=_("任务启动参数"), default={})
    custom_span_attributes = serializers.DictField(
        help_text=_("自定义 Span 属性，会添加到所有节点上报的 Span 中"), required=False, default={}
    )


class CreateMockTaskWithPipelineTreeSerializer(CreateMockTaskBaseSerializer):
    pipeline_tree = serializers.JSONField(help_text=_("任务树"), required=True)
    include_node_ids = serializers.ListField(
        child=serializers.CharField(allow_blank=False), help_text=_("包含的节点ID列表"), required=False
    )


class CreateMockTaskWithTemplateIdSerializer(CreateMockTaskBaseSerializer):
    template_id = serializers.IntegerField(help_text=_("模版ID"))

    def validate(self, attrs):
        if attrs["mock_data"]["mock_data_ids"] and not attrs["mock_data"]["outputs"]:
            mock_data = TemplateMockData.objects.filter(
                template_id=attrs["template_id"], id__in=list(attrs["mock_data"]["mock_data_ids"].values())
            ).values("id", "data")
            mock_data = {item["id"]: item["data"] for item in mock_data}
            outputs = {}
            for node_id, mock_data_id in attrs["mock_data"]["mock_data_ids"].items():
                if node_id not in attrs["mock_data"].get("nodes"):
                    continue
                if mock_data_id not in mock_data:
                    raise serializers.ValidationError(
                        f"mock data of node {node_id} with mock_data_id {mock_data_id} not found"
                    )
                outputs[node_id] = mock_data[mock_data_id]
            attrs["mock_data"]["outputs"] = outputs
        return attrs


class CreateTaskWithoutTemplateSerializer(CredentialsValidationMixin, serializers.Serializer):
    name = serializers.CharField(help_text=_("任务名"), max_length=MAX_LEN_OF_TASK_NAME, required=False)
    creator = serializers.CharField(help_text=_("创建者"), max_length=USER_NAME_MAX_LENGTH, required=True)
    scope_type = serializers.CharField(help_text=_("任务范围类型"), max_length=128, required=False)
    scope_value = serializers.CharField(help_text=_("任务范围值"), max_length=128, required=False)
    description = serializers.CharField(help_text=_("任务描述"), required=False, allow_blank=True)
    constants = serializers.JSONField(help_text=_("任务启动参数"), required=False, default={})
    credentials = serializers.JSONField(help_text=_("任务凭证"), required=False, default={})
    pipeline_tree = serializers.JSONField(help_text=_("任务树"), required=True)
    notify_config = serializers.JSONField(help_text=_("通知配置"), required=False, default={})
    custom_span_attributes = serializers.DictField(
        help_text=_("自定义 Span 属性，会添加到所有节点上报的 Span 中"), required=False, default={}
    )


class PipelineTreeSerializer(serializers.Serializer):
    pipeline_tree = serializers.JSONField(help_text=_("任务树"), required=True)

    def validate_pipeline_tree(self, pipeline_tree):
        try:
            standardize_pipeline_node_name(pipeline_tree)
            ValidatorHandler.validate(pipeline_tree, validate_type=ValidateType.TASK)
        except PipelineException as e:
            raise serializers.ValidationError(_("流程树校验失败: {}").format(str(e)))


class GetTaskListSerializer(serializers.Serializer):
    scope_type = serializers.CharField(help_text=_("流程范围类型"), max_length=128, required=False)
    scope_value = serializers.CharField(help_text=_("流程范围值"), max_length=128, required=False)
    offset = serializers.IntegerField(help_text=_("偏移量"), required=False, default=0)
    limit = serializers.IntegerField(help_text=_("返回数量"), required=False, default=100)
    create_at_start = serializers.DateTimeField(help_text=_("创建时间开始"), required=False)
    create_at_end = serializers.DateTimeField(help_text=_("创建时间结束"), required=False)
    creator = serializers.CharField(help_text=_("创建者"), max_length=USER_NAME_MAX_LENGTH, required=False)
    name = serializers.CharField(help_text=_("任务名"), max_length=MAX_LEN_OF_TASK_NAME, required=False)
    id = serializers.IntegerField(help_text=_("任务ID"), required=False)
    task_id_list = serializers.ListField(
        help_text=_("任务ID列表，按列表精确过滤；GET 重复 key 传参，例如 ?task_id_list=1&task_id_list=3"),
        child=serializers.IntegerField(),
        required=False,
        min_length=1,
        max_length=50,
        error_messages={
            "min_length": _("task_id_list 不能为空，至少需要包含一个任务ID"),
            "max_length": _("task_id_list 不能超过50个长度"),
        },
    )
    executor = serializers.CharField(help_text=_("执行者"), max_length=USER_NAME_MAX_LENGTH, required=False)
    template_id = serializers.IntegerField(help_text=_("流程ID"), required=False)
    label = serializers.CharField(help_text=_("标签名称"), required=False)
    is_child_taskflow = serializers.CharField(help_text=_("过滤子任务"), required=False, default="false")

    def validate_task_id_list(self, value):
        return ",".join(str(i) for i in value)


class GetTasksStatesSerializer(serializers.Serializer):
    task_ids = serializers.ListField(required=True, child=serializers.IntegerField())


class OperateTaskSerializer(serializers.Serializer):
    operator = serializers.CharField(help_text=_("操作人"), max_length=USER_NAME_MAX_LENGTH, required=True)


class OperateTaskNodeSerializer(serializers.Serializer):
    operator = serializers.CharField(help_text=_("操作人"), max_length=USER_NAME_MAX_LENGTH, required=True)


class StrictStringField(serializers.CharField):
    default_error_messages = {"invalid_type": _("必须是字符串类型")}

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid_type")
        return super().to_internal_value(data)


class SkipExgOperationSerializer(serializers.Serializer):
    flow_id = StrictStringField(help_text=_("跳过的互斥网关连线 ID"), required=True)


class SkipCpgOperationSerializer(serializers.Serializer):
    flow_ids = serializers.ListField(
        help_text=_("跳过的并行网关连线 ID 列表"),
        child=StrictStringField(),
        required=True,
        allow_empty=False,
    )
    converge_gateway_id = StrictStringField(help_text=_("汇聚网关节点 ID"), required=True)


class OpenPluginCallbackSerializer(serializers.Serializer):
    open_plugin_run_id = serializers.CharField(help_text=_("开放插件运行实例 ID"), required=True)
    status = serializers.CharField(help_text=_("开放插件运行状态"), required=True)
    outputs = serializers.DictField(help_text=_("开放插件输出"), required=False)
    error_message = serializers.CharField(help_text=_("失败原因"), required=False, allow_blank=True)
    truncated = serializers.BooleanField(help_text=_("输出是否被截断"), required=False)
    truncated_fields = serializers.ListField(
        help_text=_("被截断的字段列表"),
        child=serializers.CharField(),
        required=False,
    )


class GetTaskNodeDetailSerializer(serializers.Serializer):
    loop = serializers.IntegerField(help_text=_("循环次数"), required=False)
    component_code = serializers.CharField(help_text=_("组件code"), max_length=128, required=False)
    include_snapshot_config = serializers.BooleanField(
        help_text=_("是否在返回结果中包含节点配置快照(snapshot_config)，默认不返回"), required=False, default=False
    )


class BatchTaskSerializer(serializers.Serializer):
    is_full = serializers.BooleanField(required=False, default=False)
    is_mock = serializers.BooleanField(required=False)
    task_ids = serializers.ListField(required=False, child=serializers.IntegerField(), default=[])

    def validate(self, attrs):
        if attrs.get("is_full") and "is_mock" not in attrs:
            raise serializers.ValidationError("is_mock must exist when delete all tasks")

        return attrs


class UpdateTaskLabelsSerializer(serializers.Serializer):
    label_ids = serializers.ListField(help_text=_("标签ID列表"), required=True, child=serializers.IntegerField())

    def validate_label_ids(self, value):
        _validate_task_label_ids(value, self.context.get("space_id"))
        return value


class GetNodeOutputsSerializer(serializers.Serializer):
    task_id = serializers.IntegerField(required=True)
    node_ids = serializers.ListField(child=serializers.CharField())


class GetTaskPipelineSerializer(serializers.Serializer):
    task_ids = serializers.CharField(help_text=_("任务ID，多个用逗号分隔"), required=True)

    def validate_task_ids(self, value):
        """校验逗号分隔的任务 ID 列表，每个 ID 必须是正整数。"""
        raw_items = str(value).split(",")
        task_ids = []
        for raw in raw_items:
            raw = raw.strip()
            if not raw:
                raise serializers.ValidationError(_("task_ids 包含空的任务ID，请检查逗号分隔格式"))
            try:
                task_id = int(raw)
            except (TypeError, ValueError):
                raise serializers.ValidationError(_("task_ids 包含非数字的任务ID: {}").format(raw))
            if task_id <= 0:
                raise serializers.ValidationError(_("task_ids 包含非法的任务ID: {}").format(raw))
            task_ids.append(task_id)

        if not task_ids:
            raise serializers.ValidationError(_("task_ids 不能为空"))

        return ",".join(str(t) for t in task_ids)
