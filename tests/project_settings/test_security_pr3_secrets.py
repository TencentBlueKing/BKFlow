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

import pytest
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


def test_callback_key_required():
    """发布与启动都应拒绝空值和格式错误的回调密钥。"""
    for key in ("", "invalid"):
        process_env = {
            "BKPAAS_ENVIRONMENT": "prod",
            "BKFLOW_DEFAULT_CALLBACK_KEY": key,
            "APP_INTERNAL_TOKEN": "fixture-token",
        }
        for check in (_run_pre_release_secret_check, _check_runtime_key):
            result = check(process_env)
            assert result.returncode != 0
            assert "BKFLOW_DEFAULT_CALLBACK_KEY" in result.stderr


@pytest.mark.parametrize(
    "module,peer_name",
    [("interface", "DEFAULT_ENGINE_APP_INTERNAL_TOKEN"), ("engine", "INTERFACE_APP_INTERNAL_TOKEN")],
)
def test_explicit_tokens_required(module, peer_name):
    """两个调用方向都可沿用显式配置的值，缺少任一端的 token 时停止发布。"""
    config = {
        "BKFLOW_MODULE_TYPE": module,
        "BKPAAS_ENVIRONMENT": "prod",
        "BKFLOW_DEFAULT_CALLBACK_KEY": urlsafe_b64encode(os.urandom(32)).decode(),
        "APP_INTERNAL_TOKEN": os.urandom(16).hex(),
        peer_name: os.urandom(16).hex(),
    }
    for check in (_run_pre_release_secret_check, _check_runtime_key):
        result = check(config)
        assert result.returncode == 0, result.stderr
        missing = check({**config, "APP_INTERNAL_TOKEN": ""})
        assert missing.returncode != 0
        assert "APP_INTERNAL_TOKEN" in missing.stderr

    missing_peer = _run_pre_release_secret_check({**config, peer_name: " "})
    assert missing_peer.returncode != 0
    assert peer_name in missing_peer.stderr
    engine_name = peer_name if module == "interface" else "APP_INTERNAL_TOKEN"
    too_long = _run_pre_release_secret_check({**config, engine_name: "x" * 33})
    assert too_long.returncode != 0
    assert engine_name in too_long.stderr


def test_missing_peer_stops_before_migration(tmp_path):
    """执行真实发布脚本，仅用替身记录是否运行了管理命令。"""
    wrapper = tmp_path / "python"
    marker = tmp_path / "manage-called"
    wrapper.write_text(
        "#!/bin/bash\n" 'if [ "$1" = "manage.py" ]; then touch "$MARKER"; exit 0; fi\n' 'exec "$PYTHON" "$@"\n'
    )
    wrapper.chmod(0o755)
    result = subprocess.run(
        ["bash", str(PRE_RELEASE)],
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "PYTHON": sys.executable,
            "MARKER": str(marker),
            "BKPAAS_ENVIRONMENT": "prod",
            "BKFLOW_MODULE_TYPE": "engine",
            "APP_INTERNAL_TOKEN": "fixture-token",
            "BKFLOW_DEFAULT_CALLBACK_KEY": urlsafe_b64encode(os.urandom(32)).decode(),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "INTERFACE_APP_INTERNAL_TOKEN" in result.stderr
    assert not marker.exists()


def test_legacy_encrypted_deployment_variables():
    """旧平台加密变量在发布和启动时均先还原，再用于配置校验。"""
    from blue_krill.encrypt.handler import EncryptHandler

    secret = urlsafe_b64encode(os.urandom(32)).decode()
    handler = EncryptHandler(encrypt_cipher_type="FernetCipher", secret_key=secret.encode())
    values = {
        "APP_INTERNAL_TOKEN": os.urandom(16).hex(),
        "DEFAULT_ENGINE_APP_INTERNAL_TOKEN": os.urandom(16).hex(),
        "BKFLOW_DEFAULT_CALLBACK_KEY": urlsafe_b64encode(os.urandom(32)).decode(),
    }
    config = {
        "BKPAAS_ENVIRONMENT": "prod",
        "BKFLOW_MODULE_TYPE": "interface",
        "BKPAAS_ENCRYPT_SECRET_KEY": secret,
        "BKPAAS_ENCRYPTED_ENV_KEYS": ",".join(values),
        **{name: "bkpaas_enc$" + handler.encrypt(value) for name, value in values.items()},
    }
    for check in (_run_pre_release_secret_check, _check_runtime_key):
        result = check(config)
        assert result.returncode == 0, result.stderr
