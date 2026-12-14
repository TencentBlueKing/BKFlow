# -*- coding: utf-8 -*-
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
import importlib


def test_task_celery_module_importable():
    task_celery_tasks = importlib.import_module("bkflow.task.celery.tasks")
    for task_name in (
        "auto_retry_node",
        "send_task_message",
        "dispatch_timeout_nodes",
        "execute_node_timeout_strategy",
    ):
        task_obj = getattr(task_celery_tasks, task_name)
        assert hasattr(task_obj, "delay")
        assert hasattr(task_obj, "apply_async")
