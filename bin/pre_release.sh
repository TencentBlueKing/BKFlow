#!/bin/bash
# 必需的初始化失败时立即退出；不把后续命令的成功当作迁移成功。
python - <<'PY' || exit $?
import os
import sys
from base64 import urlsafe_b64decode

environment = (os.getenv("BKPAAS_ENVIRONMENT") or os.getenv("BK_ENV") or "development").lower()
is_prod_or_stag = environment in ("prod", "stag", "production", "testing")
if not is_prod_or_stag:
    sys.exit(0)

from blueapps.contrib.encrypt import decrypt_encrypted_environment

decrypt_encrypted_environment()

key = os.getenv("BKFLOW_DEFAULT_CALLBACK_KEY", "").strip()
if not key:
    sys.stderr.write(
        "缺少环境变量 BKFLOW_DEFAULT_CALLBACK_KEY。\n"
        "升级时请在同一环境的所有模块配置原回调密钥，换钥会导致在途节点回调失效。\n"
        "首次部署请执行 python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\" 生成，"
        "写入该环境变量后重新发布。\n"
    )
    sys.exit(1)
try:
    raw_key = urlsafe_b64decode(key.encode("utf-8"))
except Exception:
    raw_key = b""
if len(raw_key) != 32:
    sys.stderr.write("BKFLOW_DEFAULT_CALLBACK_KEY 必须是 44 位 URL-safe Base64，解码后为 32 字节。\n")
    sys.exit(1)

module_type = os.getenv("BKFLOW_MODULE_TYPE", "")
required_tokens = ["APP_INTERNAL_TOKEN"]
if module_type == "engine":
    required_tokens.append("INTERFACE_APP_INTERNAL_TOKEN")
elif module_type == "interface":
    required_tokens.append("DEFAULT_ENGINE_APP_INTERNAL_TOKEN")

for name in required_tokens:
    token = os.getenv(name, "")
    if not token.strip():
        sys.exit(f"缺少环境变量 {name}，升级时请配置原模块的 token。")
    if name == "DEFAULT_ENGINE_APP_INTERNAL_TOKEN" or (module_type == "engine" and name == "APP_INTERNAL_TOKEN"):
        if len(token) > 32:
            sys.exit(f"{name} 不能超过 32 个字符。")
PY

run_required() {
  "$@" || { status=$?; echo "required release step failed: $*" >&2; exit "$status"; }
}
run_cache_table() {
  # Django 在表已存在时以失败退出。首次发布仍要建表，重复发布跳过这一步。
  output=$(python manage.py createcachetable django_cache 2>&1)
  status=$?
  if [ -n "$output" ]; then
    printf '%s\n' "$output" >&2
  fi
  if [ "$status" -eq 0 ]; then
    return 0
  fi
  case "$output" in
    *"Cache table 'django_cache' already exists."*)
      echo "django_cache already exists, skip createcachetable" >&2
      return 0
      ;;
  esac
  echo "required release step failed: python manage.py createcachetable django_cache" >&2
  exit "$status"
}
run_required python manage.py migrate
run_cache_table
run_required python manage.py update_component_models
run_required python manage.py update_variable_models
run_required python manage.py sync_superuser
if [ "$BKPAAS_APP_MODULE_NAME" == "default" ]; then
  run_required python manage.py sync_saas_apigw
  run_required python manage.py sync_default_module
  python manage.py register_bkflow_to_bknotice || echo "optional notice registration failed" >&2
  python manage.py sync_webhook_events . webhook_resources.yaml
else
  echo "current module is not 'default', skip interface-only release steps"
fi
