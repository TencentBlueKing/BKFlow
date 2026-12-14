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
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_app_desc_celery_commands_use_celery5_syntax():
    app_desc = yaml.safe_load((REPO_ROOT / "app_desc.yaml").read_text(encoding="utf-8"))
    assert app_desc["app_version"] == "1.9.8"

    celery_commands = []
    for module_name, module_cfg in app_desc["modules"].items():
        for proc_name, proc_cfg in module_cfg["processes"].items():
            cmd = proc_cfg["command"]
            if "celery" in cmd:
                celery_commands.append((module_name, proc_name, cmd))
                assert cmd.startswith(
                    "celery -A blueapps.core.celery "
                ), f"{module_name}.{proc_name} must use Celery 5 syntax: {cmd}"
                assert "celery worker -A" not in cmd
                assert "celery beat -A" not in cmd
                assert "manage.py celery" not in cmd

    assert len(celery_commands) == 6


def test_permission_celery_module_importable():
    permission_tasks = importlib.import_module("bkflow.permission.tasks")
    assert hasattr(permission_tasks.delete_expired_token, "delay")


@pytest.mark.parametrize(
    "raw_value,expected",
    [
        (None, True),
        ("1", True),
        ("true", True),
        ("True", True),
        ("0", False),
        ("false", False),
        ("False", False),
        ("off", False),
    ],
)
def test_enable_http_plugin_domains_check_bool_parsing(raw_value, expected):
    sub_env = os.environ.copy()
    sub_env.pop("ENABLE_HTTP_PLUGIN_DOMAINS_CHECK", None)
    if raw_value is not None:
        sub_env["ENABLE_HTTP_PLUGIN_DOMAINS_CHECK"] = raw_value

    result = subprocess.run(
        [sys.executable, "-c", "import env; print(env.ENABLE_HTTP_PLUGIN_DOMAINS_CHECK)"],
        cwd=str(REPO_ROOT),
        env=sub_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == str(expected)
