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
import copy

from apigw_manager.apigw.decorators import apigw_require
from blueapps.account.decorators import login_exempt
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET
from rest_framework.exceptions import PermissionDenied

from bkflow.apigw.decorators import check_template_bk_app_code, return_json_response
from bkflow.apigw.serializers.template import TemplateDetailQuerySerializer
from bkflow.apigw.utils import parse_pipeline_tree_to_plugin_schema
from bkflow.pipeline_web.preview import preview_template_tree
from bkflow.pipeline_web.preview_base import PipelineTemplateWebPreviewer
from bkflow.space.configs import FlowVersioning
from bkflow.space.models import SpaceConfig
from bkflow.template.models import TemplateMockData, TemplateMockScheme
from bkflow.template.tenant import (
    get_template_read_pipeline_tree,
    is_shared_system_template,
    is_template_readable,
    public_template_fields,
)
from bkflow.utils import err_code
from bkflow.utils.pipeline import replace_subprocess_version
from bkflow.utils.tenant import resolve_internal_tenant_id


@login_exempt
@csrf_exempt
@require_GET
@apigw_require
@return_json_response
@check_template_bk_app_code
def get_template_detail_by_app(request, template_id):
    """
    通过 bk_app_code 权限校验获取模板详情
    请求方的 bk_app_code 需要与模板绑定的 bk_app_code 一致
    """
    params_validator = TemplateDetailQuerySerializer(data=request.GET)
    params_validator.is_valid(raise_exception=True)
    params = params_validator.validated_data

    # template 已经在装饰器中挂载到 request 上
    template = request.template
    space_id = request.space_id
    tenant_id = resolve_internal_tenant_id(request) if settings.ENABLE_MULTI_TENANT_MODE else None
    if settings.ENABLE_MULTI_TENANT_MODE and not is_template_readable(template, tenant_id):
        raise PermissionDenied("模板不存在或不属于当前租户")
    shared_readonly = (
        settings.ENABLE_MULTI_TENANT_MODE
        and is_shared_system_template(template)
        and template.tenant_id != tenant_id
    )
    read_tree = get_template_read_pipeline_tree(template, tenant_id) if shared_readonly else None

    # 处理 format 参数
    format_type = params.get("format", "raw")

    # 如果是 plugin 格式，返回插件格式数据
    if format_type == "plugin":
        # 从 pipeline_tree 解析 inputs、outputs、context_inputs
        plugin_schema = parse_pipeline_tree_to_plugin_schema(read_tree or template.pipeline_tree)
        # 补充流程本身的基本信息
        plugin_data = {
            "id": template.id,
            "name": template.name,
            "desc": template.desc,
            "version": template.version,
            "space_id": template.space_id,
            "scope_type": template.scope_type,
            "scope_value": template.scope_value,
            "bk_app_code": template.bk_app_code,
            "creator": template.creator,
            "create_at": template.create_at,
            "updated_by": template.updated_by,
            "update_at": template.update_at,
            **plugin_schema,
        }
        return {
            "result": True,
            "data": plugin_data,
            "code": err_code.SUCCESS.code,
        }

    if shared_readonly:
        shared_data = public_template_fields(template.to_json(with_pipeline_tree=False))
        shared_data["pipeline_tree"] = read_tree
        response = {"result": True, "data": shared_data, "code": err_code.SUCCESS.code}
        copy_pipeline_tree = copy.deepcopy(read_tree)
    else:
        response = {
            "result": True,
            "data": template.to_json(with_pipeline_tree=False),
            "code": err_code.SUCCESS.code,
        }
        copy_pipeline_tree = copy.deepcopy(template.get_detail_pipeline_tree())

    if params.get("with_mock_data") and not shared_readonly:
        # 获取当前的 mock scheme
        mock_scheme = TemplateMockScheme.objects.filter(space_id=space_id, template_id=template_id).first()
        if mock_scheme:
            appoint_node_ids = mock_scheme.data.get("nodes", [])
            response["data"]["appoint_node_ids"] = appoint_node_ids
            # 获取当前的 mock data
            mock_data = list(
                TemplateMockData.objects.filter(
                    template_id=template.id, space_id=template.space_id, node_id__in=appoint_node_ids
                ).values("node_id", "data", "is_default")
            )
            response["data"]["mock_data"] = mock_data

            # 仅当有指定的 mock 节点时，才去简化 pipeline_tree
            if appoint_node_ids:
                pipeline_tree = copy_pipeline_tree
                exclude_task_nodes_id = PipelineTemplateWebPreviewer.get_template_exclude_task_nodes_with_appoint_nodes(
                    pipeline_tree, appoint_node_ids
                )
                preview_data = preview_template_tree(pipeline_tree, exclude_task_nodes_id)
                copy_pipeline_tree = preview_data["pipeline_tree"]

    flow_version_config = SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true"
    if copy_pipeline_tree:
        copy_pipeline_tree = replace_subprocess_version(copy_pipeline_tree, flow_version_config)

    response["data"]["pipeline_tree"] = copy_pipeline_tree
    return response
