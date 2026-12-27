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
if (os.getenv("BKFLOW_ALLOW_LEGACY_DEPLOY_SECRETS", "").strip().lower() in ("1", "true", "yes", "on")):
    sys.stderr.write("WARNING: BKFLOW_ALLOW_LEGACY_DEPLOY_SECRETS is enabled; rotate secrets before production release.\n")
    sys.exit(0)

known_internal_tokens = {
    "df1da1fc5b134858b0743838d7db256b",
    "a35230d7a282485dba66a867e07d8125",
}
known_callback_keys = {
    "jbSH1_3PFsM8WRZZpUXJPhlJuvuA44A7Ov0nPhFk5ZY=",
}
internal_token = os.getenv("APP_INTERNAL_TOKEN", "")
if not internal_token or internal_token in known_internal_tokens:
    sys.stderr.write("APP_INTERNAL_TOKEN 未配置或仍使用仓库默认值，请在当前环境轮换后重新发布。\n")
    sys.exit(1)

module_type = os.getenv("BKFLOW_MODULE_TYPE", "")
if module_type == "engine":
    interface_token = os.getenv("INTERFACE_APP_INTERNAL_TOKEN", "")
    if not interface_token or interface_token in known_internal_tokens:
        sys.stderr.write("engine 模块缺少 INTERFACE_APP_INTERNAL_TOKEN 或仍使用仓库默认值，请在当前环境轮换后重新发布。\n")
        sys.exit(1)
if module_type == "interface":
    engine_token = os.getenv("DEFAULT_ENGINE_APP_INTERNAL_TOKEN", "")
    if not engine_token or engine_token in known_internal_tokens:
        sys.stderr.write("interface 模块缺少 DEFAULT_ENGINE_APP_INTERNAL_TOKEN 或仍使用仓库默认值，请在当前环境轮换后重新发布。\n")
        sys.exit(1)

key = os.getenv("BKFLOW_DEFAULT_CALLBACK_KEY", "").strip()
if not key:
    sys.stderr.write(
        "缺少环境变量 BKFLOW_DEFAULT_CALLBACK_KEY。\n"
        "请执行 python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\" 生成，"
        "写入该环境变量后重新发布。\n"
    )
    sys.exit(1)
if key in known_callback_keys:
    sys.stderr.write("BKFLOW_DEFAULT_CALLBACK_KEY 仍使用仓库默认值，请生成新密钥并写入环境变量后重新发布。\n")
    sys.exit(1)
try:
    raw_key = urlsafe_b64decode(key.encode("utf-8"))
except Exception:
    raw_key = b""
if len(raw_key) != 32:
    sys.stderr.write("BKFLOW_DEFAULT_CALLBACK_KEY 必须是 44 位 URL-safe Base64，解码后为 32 字节。\n")
    sys.exit(1)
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
