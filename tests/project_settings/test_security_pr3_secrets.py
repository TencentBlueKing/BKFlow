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
"""

import os
import subprocess
import sys
from base64 import urlsafe_b64encode
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PRE_RELEASE = REPO_ROOT / "bin" / "pre_release.sh"
APP_DESC = REPO_ROOT / "app_desc.yaml"

KNOWN_SECRET_NAMES = {
    "APP_INTERNAL_TOKEN",
    "INTERFACE_APP_INTERNAL_TOKEN",
    "DEFAULT_ENGINE_APP_INTERNAL_TOKEN",
    "BKFLOW_DEFAULT_CALLBACK_KEY",
}


def _run_pre_release_secret_check(extra_env):
    env = {
        "PATH": f"{Path(sys.executable).parent}:{os.environ.get('PATH', '')}",
        "BKPAAS_ENVIRONMENT": "prod",
        "BKFLOW_MODULE_TYPE": "interface",
        "APP_INTERNAL_TOKEN": "rotated-interface-token",
        "DEFAULT_ENGINE_APP_INTERNAL_TOKEN": "rotated-engine-token",
        "BKFLOW_DEFAULT_CALLBACK_KEY": urlsafe_b64encode(os.urandom(32)).decode(),
    }
    env.update(extra_env)
    # 只执行脚本前半段 Python 校验块，不依赖 manage.py
    script_lines = PRE_RELEASE.read_text(encoding="utf-8").splitlines()
    py_end = script_lines.index("PY")
    py_code = "\n".join(script_lines[3:py_end])
    return subprocess.run([sys.executable, "-c", py_code], env=env, capture_output=True, text=True)


def test_app_desc_contains_no_hardcoded_internal_secrets():
    """app_desc.yaml 不包含静态默认内部令牌或回调密钥。"""
    content = yaml.safe_load(APP_DESC.read_text(encoding="utf-8"))
    modules = content.get("modules") or []
    if isinstance(modules, dict):
        modules = list(modules.values())
    for module_cfg in modules:
        if not isinstance(module_cfg, dict):
            continue
        module_name = module_cfg.get("name", "unknown")
        spec_env = ((module_cfg.get("spec") or {}).get("configuration") or {}).get("env") or []
        legacy_env = module_cfg.get("envVariables") or []
        for item in [*spec_env, *legacy_env]:
            assert item.get("name") not in KNOWN_SECRET_NAMES, f"{module_name} still hardcodes {item.get('name')}"


def _check_runtime_key(process_env):
    """在独立进程加载实际启动配置并核对显式传入的密钥。"""
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import env, os; assert env.CALLBACK_KEY == os.environ['BKFLOW_DEFAULT_CALLBACK_KEY'].encode()",
        ],
        cwd=REPO_ROOT,
        env=process_env,
        capture_output=True,
        text=True,
    )


def test_callback_key_survives_upgrade():
    """启动配置必须保留升级前签发的回调链接所用密钥。"""
    key = urlsafe_b64encode(os.urandom(32)).decode()
    for environment in ("prod", "stag"):
        process_env = {
            "BKPAAS_ENVIRONMENT": environment,
            "APP_INTERNAL_TOKEN": "fixture-token",
            "BKFLOW_DEFAULT_CALLBACK_KEY": key,
        }
        result = _run_pre_release_secret_check(process_env)
        assert result.returncode == 0, result.stderr
        result = _check_runtime_key(process_env)
        assert result.returncode == 0, result.stderr


def test_callback_key_required_even_with_legacy_tokens():
    """内部令牌兼容开关不能跳过回调密钥检查。"""
    for key in ("", "invalid"):
        process_env = {
            "BKPAAS_ENVIRONMENT": "prod",
            "BKFLOW_DEFAULT_CALLBACK_KEY": key,
            "BKFLOW_ALLOW_LEGACY_DEPLOY_SECRETS": "1",
        }
        for check in (_run_pre_release_secret_check, _check_runtime_key):
            result = check(process_env)
            assert result.returncode != 0
            assert "BKFLOW_DEFAULT_CALLBACK_KEY" in result.stderr


def test_pre_release_accepts_configured_key_and_rejects_default_tokens():
    """显式配置的回调密钥可沿用，模块间令牌仍需独立配置。"""
    ok = _run_pre_release_secret_check({})
    assert ok.returncode == 0, ok.stderr

    # interface 侧默认 engine token 必须被拒
    bad_engine_tok = _run_pre_release_secret_check(
        {"BKFLOW_MODULE_TYPE": "interface", "DEFAULT_ENGINE_APP_INTERNAL_TOKEN": "a35230d7a282485dba66a867e07d8125"}
    )
    assert bad_engine_tok.returncode != 0
    assert "DEFAULT_ENGINE_APP_INTERNAL_TOKEN" in bad_engine_tok.stderr

    # engine 侧默认 interface token 必须被拒
    bad_iface_tok = _run_pre_release_secret_check(
        {"BKFLOW_MODULE_TYPE": "engine", "INTERFACE_APP_INTERNAL_TOKEN": "df1da1fc5b134858b0743838d7db256b"}
    )
    assert bad_iface_tok.returncode != 0
    assert "INTERFACE_APP_INTERNAL_TOKEN" in bad_iface_tok.stderr
