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

from django.conf import settings
from django.urls import re_path

from module_settings import BKFLOWModuleType

urlpatterns = []

if settings.BKFLOW_MODULE.type == BKFLOWModuleType.interface:
    from bkflow.apigw.views.apply_token import apply_token
    from bkflow.apigw.views.apply_token_by_username import apply_token_by_username
    from bkflow.apigw.views.apply_webhook_configs import apply_webhook_configs
    from bkflow.apigw.views.batch_delete_template import batch_delete_template
    from bkflow.apigw.views.create_credential import create_credential
    from bkflow.apigw.views.create_label import create_label
    from bkflow.apigw.views.create_mock_task import create_mock_task
    from bkflow.apigw.views.create_space import create_space
    from bkflow.apigw.views.create_task import create_task
    from bkflow.apigw.views.create_task_by_app import create_task_by_app
    from bkflow.apigw.views.create_task_without_template import (
        create_task_without_template,
    )
    from bkflow.apigw.views.create_template import create_template
    from bkflow.apigw.views.create_template_with_a2flow import (
        create_template_with_a2flow,
    )
    from bkflow.apigw.views.create_variable import create_variable
    from bkflow.apigw.views.delete_label import delete_label
    from bkflow.apigw.views.delete_task import delete_task
    from bkflow.apigw.views.delete_template import delete_template
    from bkflow.apigw.views.delete_variable import delete_variable
    from bkflow.apigw.views.get_label_detail import get_label_detail
    from bkflow.apigw.views.get_label_list import get_label_list
    from bkflow.apigw.views.get_label_ref_count import get_label_ref_count
    from bkflow.apigw.views.get_label_tree import get_label_tree
    from bkflow.apigw.views.get_node_outputs import get_node_outputs
    from bkflow.apigw.views.get_plugin_outputs import get_plugin_outputs
    from bkflow.apigw.views.get_plugin_schema import get_plugin_schema
    from bkflow.apigw.views.get_space_configs import get_space_configs
    from bkflow.apigw.views.get_task_detail import get_task_detail
    from bkflow.apigw.views.get_task_list import get_task_list
    from bkflow.apigw.views.get_task_node_detail import get_task_node_detail
    from bkflow.apigw.views.get_task_operation_record import get_task_operation_record
    from bkflow.apigw.views.get_task_states import get_task_states
    from bkflow.apigw.views.get_task_states_by_app import get_task_states_by_app
    from bkflow.apigw.views.get_tasks_pipeline import get_tasks_pipeline
    from bkflow.apigw.views.get_tasks_states import get_tasks_states
    from bkflow.apigw.views.get_template_detail import get_template_detail
    from bkflow.apigw.views.get_template_detail_by_app import get_template_detail_by_app
    from bkflow.apigw.views.get_template_list import get_template_list
    from bkflow.apigw.views.get_template_mock_data import get_template_mock_data
    from bkflow.apigw.views.get_variable_list import get_variable_list
    from bkflow.apigw.views.grant_apigw_permissions_to_app import (
        grant_apigw_permissions_to_app,
    )
    from bkflow.apigw.views.list_plugins import list_plugins
    from bkflow.apigw.views.operate_task import operate_task, update_task_labels
    from bkflow.apigw.views.operate_task_by_app import operate_task_by_app
    from bkflow.apigw.views.operate_task_node import operate_task_node
    from bkflow.apigw.views.release_template import release_template
    from bkflow.apigw.views.render_current_constants import render_current_constants
    from bkflow.apigw.views.renew_space_config import renew_space_config
    from bkflow.apigw.views.revoke_token import revoke_token
    from bkflow.apigw.views.rollback_template import rollback_template
    from bkflow.apigw.views.update_credential import update_credential
    from bkflow.apigw.views.update_label import update_label
    from bkflow.apigw.views.update_template import (
        update_template,
        update_template_labels,
    )
    from bkflow.apigw.views.update_variable import update_variable
    from bkflow.apigw.views.validate_a2flow import validate_a2flow
    from bkflow.apigw.views.validate_pipeline_tree import validate_pipeline_tree

    urlpatterns += [
        re_path(r"^create_space/$", create_space),
        re_path(r"^grant_apigw_permissions_to_app/$", grant_apigw_permissions_to_app),
        re_path(r"^space/(?P<space_id>\d+)/apply_token/$", apply_token),
        re_path(r"^space/(?P<space_id>\d+)/apply_token_by_username/$", apply_token_by_username),
        re_path(r"^space/(?P<space_id>\d+)/revoke_token/$", revoke_token),
        re_path(r"^space/(?P<space_id>\d+)/create_template/$", create_template),
        re_path(r"^space/(?P<space_id>\d+)/get_template_list/$", get_template_list),
        re_path(r"^space/(?P<space_id>\d+)/create_label/$", create_label),
        re_path(r"^space/(?P<space_id>\d+)/get_label_list/$", get_label_list),
        re_path(r"^space/(?P<space_id>\d+)/get_label_tree/$", get_label_tree),
        re_path(r"^space/(?P<space_id>\d+)/label/(?P<label_id>\d+)/get_label_detail/$", get_label_detail),
        re_path(r"^space/(?P<space_id>\d+)/update_label/(?P<label_id>\d+)/$", update_label),
        re_path(r"^space/(?P<space_id>\d+)/delete_label/(?P<label_id>\d+)/$", delete_label),
        re_path(r"^space/(?P<space_id>\d+)/get_label_ref_count/$", get_label_ref_count),
        re_path(r"^space/(?P<space_id>\d+)/template/(?P<template_id>\d+)/get_template_detail/$", get_template_detail),
        re_path(
            r"^space/(?P<space_id>\d+)/template/(?P<template_id>\d+)/get_template_mock_data/$", get_template_mock_data
        ),
        re_path(r"^space/(?P<space_id>\d+)/renew_space_config/$", renew_space_config),
        re_path(r"^space/(?P<space_id>\d+)/get_space_configs/$", get_space_configs),
        re_path(r"^space/(?P<space_id>\d+)/update_template/(?P<template_id>\d+)/$", update_template),
        re_path(r"^space/(?P<space_id>\d+)/template/(?P<template_id>\d+)/update_labels/$", update_template_labels),
        re_path(r"^space/(?P<space_id>\d+)/delete_template/(?P<template_id>\d+)/$", delete_template),
        re_path(r"^space/(?P<space_id>\d+)/create_task/$", create_task),
        re_path(r"^space/(?P<space_id>\d+)/create_mock_task/$", create_mock_task),
        re_path(r"^space/(?P<space_id>\d+)/create_task_without_template/$", create_task_without_template),
        re_path(r"^space/(?P<space_id>\d+)/validate_pipeline_tree/$", validate_pipeline_tree),
        re_path(r"^space/(?P<space_id>\d+)/create_template_with_a2flow/$", create_template_with_a2flow),
        re_path(r"^space/(?P<space_id>\d+)/create_credential/$", create_credential),
        re_path(r"^space/(?P<space_id>\d+)/credential/(?P<credential_id>\d+)/$", update_credential),
        re_path(r"^space/(?P<space_id>\d+)/get_task_list/$", get_task_list),
        re_path(r"^space/(?P<space_id>\d+)/task/(?P<task_id>\d+)/get_task_detail/$", get_task_detail),
        re_path(r"^space/(?P<space_id>\d+)/task/(?P<task_id>\d+)/get_task_states/$", get_task_states),
        re_path(r"^space/(?P<space_id>\d+)/get_tasks_states/$", get_tasks_states),
        re_path(
            r"^space/(?P<space_id>\d+)/task/(?P<task_id>\d+)/node/(?P<node_id>\w+)/get_task_node_detail/$",
            get_task_node_detail,
        ),
        re_path(
            r"^space/(?P<space_id>\d+)/task/(?P<task_id>\d+)/node/(?P<node_id>\w+)/operate_node/(?P<operation>\w+)/$",
            operate_task_node,
        ),
        re_path(r"^space/(?P<space_id>\d+)/task/(?P<task_id>\d+)/operate_task/(?P<operation>\w+)/$", operate_task),
        re_path(r"^space/(?P<space_id>\d+)/task/(?P<task_id>\d+)/update_labels/$", update_task_labels),
        re_path(r"^space/(?P<space_id>\d+)/apply_webhook_configs/$", apply_webhook_configs),
        re_path(r"^space/(?P<space_id>\d+)/delete_task/$", delete_task),
        re_path(r"^space/(?P<space_id>\d+)/template/(?P<template_id>\d+)/release_template/$", release_template),
        re_path(r"^space/(?P<space_id>\d+)/template/(?P<template_id>\d+)/rollback_template/$", rollback_template),
        re_path(r"^space/(?P<space_id>\d+)/list_plugins/$", list_plugins),
        re_path(r"^space/(?P<space_id>\d+)/get_plugin_schema/$", get_plugin_schema),
        re_path(r"^space/(?P<space_id>\d+)/validate_a2flow/$", validate_a2flow),
        re_path(r"^space/(?P<space_id>\d+)/create_variable/$", create_variable),
        re_path(r"^space/(?P<space_id>\d+)/variable/(?P<variable_id>\d+)/update_variable/$", update_variable),
        re_path(r"^space/(?P<space_id>\d+)/get_variable_list/$", get_variable_list),
        re_path(r"^space/(?P<space_id>\d+)/variable/(?P<variable_id>\d+)/delete_variable/$", delete_variable),
        # 基于 bk_app_code 权限控制的接口
        re_path(r"^template/(?P<template_id>\d+)/get_template_detail_by_app/$", get_template_detail_by_app),
        re_path(r"^template/(?P<template_id>\d+)/create_task_by_app/$", create_task_by_app),
        re_path(r"^task/(?P<task_id>\d+)/operate_task_by_app/(?P<operation>\w+)/$", operate_task_by_app),
        re_path(r"^task/(?P<task_id>\d+)/get_task_states_by_app/$", get_task_states_by_app),
        re_path(r"^space/(?P<space_id>\d+)/get_plugin_outputs/$", get_plugin_outputs),
        re_path(r"^space/(?P<space_id>\d+)/batch_delete_template/$", batch_delete_template),
        re_path(
            r"^space/(?P<space_id>\d+)/task/(?P<task_id>\d+)/get_task_operation_record/$",
            get_task_operation_record,
        ),
        re_path(r"^space/(?P<space_id>\d+)/get_node_outputs/$", get_node_outputs),
        re_path(r"^space/(?P<space_id>\d+)/get_tasks_pipeline/$", get_tasks_pipeline),
        re_path(r"^space/(?P<space_id>\d+)/task/(?P<task_id>\d+)/render_current_constants/$", render_current_constants),
    ]
