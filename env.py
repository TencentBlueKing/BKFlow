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

import json
import os
from base64 import urlsafe_b64encode
from hashlib import sha256

from bkflow.contrib.diagnostics.config import resolve_switches

_TRUE_ENV_VALUES = frozenset({"1", "true", "yes", "on"})


def _env_bool(name, default=False):
    """解析布尔环境变量，避免字符串 ``"0"`` 被当成真值。"""
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in _TRUE_ENV_VALUES


ENGINE_ADMIN_CROSS_SPACE_COMPAT = _env_bool("ENGINE_ADMIN_CROSS_SPACE_COMPAT", True)
BKFLOW_NO_LIMIT_MAX = int(os.getenv("BKFLOW_NO_LIMIT_MAX", 10000))
ALLOW_LEGACY_DEPLOY_SECRETS = _env_bool("BKFLOW_ALLOW_LEGACY_DEPLOY_SECRETS", False)


def _is_prod_or_stag():
    environment = os.getenv("BKPAAS_ENVIRONMENT") or os.getenv("BK_ENV") or "development"
    return environment.lower() in ("prod", "stag", "production", "testing")


BK_APIGW_NETLOC_PATTERN_ALLOW_PREFIX = _env_bool("BK_APIGW_NETLOC_PATTERN_ALLOW_PREFIX", False)


def _diagnostics_csv(name, default=""):
    """把逗号分隔的流程诊断配置解析为非空字符串列表。"""
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# 在 blueapps 加载登录策略前归一开关；平台变量优先，兼容历史别名。
os.environ.setdefault("BKPAAS_MULTI_TENANT_MODE", os.getenv("ENABLE_MULTI_TENANT_MODE", "false"))

# 新平台默认使用 APIGW；上云旧平台单租户可显式保留 legacy 协议。
BKFLOW_PLATFORM_API_MODE = os.getenv("BKFLOW_PLATFORM_API_MODE", "apigw").lower()
if BKFLOW_PLATFORM_API_MODE not in {"apigw", "legacy"}:
    raise ValueError("BKFLOW_PLATFORM_API_MODE must be apigw or legacy")
BKFLOW_CREDENTIAL_CIPHER = os.getenv("BKFLOW_CREDENTIAL_CIPHER", "SM4").upper()
if BKFLOW_CREDENTIAL_CIPHER not in {"AES", "SM4"}:
    raise ValueError("BKFLOW_CREDENTIAL_CIPHER must be AES or SM4")
BKFLOW_DOC_VERSION = os.getenv("BKFLOW_DOC_VERSION", "")
BKFLOW_DOC_URL_ZH = os.getenv("BKFLOW_DOC_URL_ZH", "")
BKFLOW_DOC_URL_EN = os.getenv("BKFLOW_DOC_URL_EN", "")

# 部署模块相关变量
# 是否开启部分调试日志
ENABLE_DEBUG_LOG = bool(int(os.getenv("ENABLE_DEBUG_LOG", 0)))

# 模块类型，合法值详见 BKFLOWModuleType
BKFLOW_MODULE_TYPE = os.getenv("BKFLOW_MODULE_TYPE")
BKFLOW_MODULE_CODE = os.getenv("BKFLOW_MODULE_CODE")
# 资源隔离级别，合法值详见 BKFLOWResourceIsolationLevel
BKFLOW_RESOURCE_ISOLATION_LEVEL = os.getenv("BKFLOW_RESOURCE_ISOLATION_LEVEL")
BKFLOW_CELERY_BROKER_URL = os.getenv("BKFLOW_CELERY_BROKER_URL", "")
BKFLOW_DATABASE_ENGINE = os.getenv("BKFLOW_DATABASE_ENGINE", "django.db.backends.mysql")
BKFLOW_DATABASE_NAME = os.getenv("BKFLOW_DATABASE_NAME")
BKFLOW_DATABASE_USER = os.getenv("BKFLOW_DATABASE_USER")
BKFLOW_DATABASE_PASSWORD = os.getenv("BKFLOW_DATABASE_PASSWORD", "")
BKFLOW_DATABASE_HOST = os.getenv("BKFLOW_DATABASE_HOST")
BKFLOW_DATABASE_PORT = os.getenv("BKFLOW_DATABASE_PORT")

# CELERY 相关配置
BK_CELERYD_CONCURRENCY = int(os.getenv("BK_CELERYD_CONCURRENCY", 2))
# 是否允许 celery worker 发送监控事件
CELERY_SEND_EVENTS = _env_bool("CELERY_SEND_EVENTS", False)
CELERY_BROKER_POOL_LIMIT = int(os.getenv("CELERY_BROKER_POOL_LIMIT", 10))

# REDIS 相关配置
BKAPP_REDIS_HOST = os.getenv("REDIS_HOST")
BKAPP_REDIS_PORT = os.getenv("REDIS_PORT")
BKAPP_REDIS_PASSWORD = os.getenv("REDIS_PASSWORD")
BKAPP_REDIS_SERVICE_NAME = os.getenv("REDIS_SERVICE_NAME")
BKAPP_REDIS_MODE = os.getenv("REDIS_MODE")
BKAPP_REDIS_DB = os.getenv("REDIS_DB")
BKAPP_REDIS_SENTINEL_PASSWORD = os.getenv("REDIS_SENTINEL_PASSWORD")

# 模块间调用相关配置
APP_INTERNAL_VALIDATION_SKIP = _env_bool("APP_INTERNAL_VALIDATION_SKIP", False)
# 本模块被调用允许通过的 token
APP_INTERNAL_TOKEN = os.getenv("APP_INTERNAL_TOKEN", "")
# 任务模块调用 Interface 模块的 token
INTERFACE_APP_INTERNAL_TOKEN = os.getenv("INTERFACE_APP_INTERNAL_TOKEN", "")
if ALLOW_LEGACY_DEPLOY_SECRETS:
    # 一次性升级过渡：沿用历史默认 token，避免存量 PaaS 未显式声明时模块调用中断。
    if not APP_INTERNAL_TOKEN:
        APP_INTERNAL_TOKEN = (
            "a35230d7a282485dba66a867e07d8125" if BKFLOW_MODULE_TYPE == "engine" else "df1da1fc5b134858b0743838d7db256b"
        )
    if not INTERFACE_APP_INTERNAL_TOKEN:
        INTERFACE_APP_INTERNAL_TOKEN = "df1da1fc5b134858b0743838d7db256b"
# 任务模块调用 Interface 模块的 url
INTERFACE_APP_URL = os.getenv("INTERFACE_APP_URL", "")
# TOKEN保留时间，默认半天
TOKEN_RETENTION_TIME = int(os.getenv("TOKEN_RETENTION_TIME", 12 * 60 * 60))
# 默认启用 grants 格式申请；显式配置时仅 true（不区分大小写）启用。
TOKEN_COMPOSITE_ENABLED = os.getenv("BKAPP_TOKEN_COMPOSITE_ENABLED", "true").lower() == "true"

# 变量名关键字黑名单
VARIABLE_KEY_BLACKLIST = os.getenv("BKAPP_VARIABLE_KEY_BLACKLIST", "context,")

# APIGW 访问地址
BK_APIGW_URL_TMPL = os.getenv("BK_API_URL_TMPL") or os.getenv("BK_COMPONENT_API_URL")
# 显式配置优先，兼容上云存量网关；新部署默认跟随平台实际应用身份。
BK_APIGW_NAME = (os.getenv("BK_APIGW_NAME") or os.getenv("BKPAAS_APP_ID", "")).replace("_", "-")
# 用于校验网关地址是否合法，形如^(?P<api_name>[\w-]+)\.xxx.com
BK_APIGW_NETLOC_PATTERN = os.getenv("BK_APIGW_NETLOC_PATTERN")

# 智能体对话和 LLM 直调共用智能体应用凭证，应用编码同时决定对话网关。
BKFLOW_AI_APP_CODE = os.getenv("BKFLOW_AI_APP_CODE", "").strip()
BKFLOW_AI_APP_SECRET = os.getenv("BKFLOW_AI_APP_SECRET", "").strip()
BKFLOW_AI_APIGW_URL_TMPL = os.getenv("BKFLOW_AI_APIGW_URL_TMPL") or BK_APIGW_URL_TMPL
BKFLOW_AI_LLM_URL = os.getenv("BKFLOW_AI_LLM_URL", "")
BKFLOW_AI_LLM_MODEL = os.getenv("BKFLOW_AI_LLM_MODEL") or "aidev-chat-fast"

BK_ITSM_API_ENTRY = os.getenv("BK_ITSM_API_ENTRY")

# CALLBACK 回调入口，处理走网关回调的场景
BKAPP_INNER_CALLBACK_ENTRY = os.getenv("BKAPP_INNER_CALLBACK_ENTRY", "")

# 默认引擎模块入口
BKAPP_DEFAULT_ENGINE_MODULE_ENTRY = os.getenv("BKAPP_DEFAULT_ENGINE_MODULE_ENTRY", "")

# 默认引擎插件超时时间
BKAPP_API_PLUGIN_REQUEST_TIMEOUT = int(os.getenv("BKAPP_API_PLUGIN_REQUEST_TIMEOUT", 30))

# 开放插件目录同步请求超时和同步周期
OPEN_PLUGIN_CATALOG_SYNC_REQUEST_TIMEOUT = int(os.getenv("BKAPP_OPEN_PLUGIN_CATALOG_SYNC_REQUEST_TIMEOUT", 120))
OPEN_PLUGIN_CATALOG_SYNC_CRONTAB = os.getenv("BKAPP_OPEN_PLUGIN_CATALOG_SYNC_CRONTAB", "*/30 * * * *")

# 开放插件回调 token 有效期（秒）；未配置时对齐节点最长执行时间
_OPEN_PLUGIN_CALLBACK_TOKEN_TTL = os.getenv("BKAPP_OPEN_PLUGIN_CALLBACK_TOKEN_TTL")
OPEN_PLUGIN_CALLBACK_TOKEN_TTL = int(_OPEN_PLUGIN_CALLBACK_TOKEN_TTL) if _OPEN_PLUGIN_CALLBACK_TOKEN_TTL else None
OPEN_PLUGIN_CALLBACK_REF_CLEAN_CRONTAB = os.getenv("BKAPP_OPEN_PLUGIN_CALLBACK_REF_CLEAN_CRONTAB", "0 * * * *")

_KNOWN_CALLBACK_KEYS = {
    "jbSH1_3PFsM8WRZZpUXJPhlJuvuA44A7Ov0nPhFk5ZY=",
}


def _resolve_callback_key():
    """生产/预发布必须显式配置并轮换回调密钥；开发和测试从应用密钥派生。"""
    key = os.getenv("BKFLOW_DEFAULT_CALLBACK_KEY", "").strip()
    if key:
        if _is_prod_or_stag() and key in _KNOWN_CALLBACK_KEYS and not ALLOW_LEGACY_DEPLOY_SECRETS:
            raise RuntimeError("BKFLOW_DEFAULT_CALLBACK_KEY must be rotated outside local development")
        return key.encode("utf-8")
    if _is_prod_or_stag():
        if ALLOW_LEGACY_DEPLOY_SECRETS:
            return b"jbSH1_3PFsM8WRZZpUXJPhlJuvuA44A7Ov0nPhFk5ZY="
        raise RuntimeError("BKFLOW_DEFAULT_CALLBACK_KEY is required in production/staging")
    seed = os.getenv("BKPAAS_APP_SECRET") or "bkflow-dev-callback-key"
    return urlsafe_b64encode(sha256(seed.encode("utf-8")).digest())


CALLBACK_KEY = _resolve_callback_key()


# 启动时校验关键敏感变量
def _validate_critical_env_vars():
    """校验关键环境变量是否已配置，防止运行时错误"""
    known_internal_token_defaults = {
        "df1da1fc5b134858b0743838d7db256b",
        "a35230d7a282485dba66a867e07d8125",
    }
    critical_vars = {
        "APP_INTERNAL_TOKEN": APP_INTERNAL_TOKEN,
        "BKFLOW_DEFAULT_CALLBACK_KEY": CALLBACK_KEY,
    }

    missing_vars = [name for name, value in critical_vars.items() if not value]
    default_vars = [
        name
        for name, value in critical_vars.items()
        if name == "APP_INTERNAL_TOKEN" and value in known_internal_token_defaults
    ]

    environment = os.getenv("BKPAAS_ENVIRONMENT") or os.getenv("BK_ENV", "development")
    is_prod_or_stag = environment.lower() in ("prod", "stag", "production", "testing")

    if (missing_vars or (is_prod_or_stag and default_vars)) and not ALLOW_LEGACY_DEPLOY_SECRETS:
        import sys

        error_msg = (
            f"Critical environment variables are missing or empty: {', '.join(missing_vars)}\n"
            f"Critical environment variables still use repository defaults: {', '.join(default_vars)}\n"
            f"These variables are required for internal service communication and callbacks.\n"
            f"If KMS is enabled, ensure these variables are marked as 'sensitive' in the platform.\n"
            f"If KMS is not enabled, set them in app_desc.yaml or environment configuration."
        )
        print(f"ERROR: {error_msg}", file=sys.stderr)
        if is_prod_or_stag:
            raise RuntimeError(error_msg)


# 执行校验
_validate_critical_env_vars()


BK_PAAS_ESB_HOST = os.getenv("BK_COMPONENT_API_URL", "")

PAASV3_APIGW_API_TOKEN = os.getenv("BKAPP_PAASV3_APIGW_API_TOKEN")

# 启动节点日志数据源拉取
NODE_LOG_DATA_SOURCE = os.getenv("NODE_LOG_DATA_SOURCE", "DATABASE")
NODE_LOG_DATA_SOURCE_CONFIG = json.loads(os.getenv("NODE_LOG_DATA_SOURCE_CONFIG", "{}"))
LOG_PERSISTENT_DAYS = int(os.getenv("LOG_PERSISTENT_DAYS", 7))

ENABLE_OTEL_TRACE = os.getenv("BKAPP_ENABLE_OTEL_TRACE", True if os.getenv("OTEL_BK_DATA_TOKEN") else False)

BKAPP_LOG_SHIELDING_KEYWORDS = os.getenv("BKAPP_LOG_SHIELDING_KEYWORDS", "")

MEMBER_SELECTOR_DATA_HOST = os.getenv("MEMBER_SELECTOR_DATA_HOST", os.getenv("BK_COMPONENT_API_URL", ""))

# 蓝鲸插件授权过滤 APP
PLUGIN_DISTRIBUTOR_NAME = os.getenv("PLUGIN_DISTRIBUTOR_NAME", os.getenv("BKAPP_PLUGIN_DISTRIBUTOR_NAME"))

# 跳过 APIGW 校验
SKIP_APIGW_CHECK = _env_bool("SKIP_APIGW_CHECK", False)
BK_APIGW_REQUIRE_EXEMPT = _env_bool("BK_APIGW_REQUIRE_EXEMPT", False)
BK_APIGW_GRANT_APPS = os.getenv("BK_APIGW_GRANT_APPS").split(",") if os.getenv("BK_APIGW_GRANT_APPS") else []

# APIGW API SERVER服务地址
BKAPP_APIGW_API_HOST = os.getenv("BKAPP_APIGW_API_HOST", "")

# bk notice settings
DISABLE_REGISTER_BKFLOW_TO_BKNOTICE = _env_bool("DISABLE_REGISTER_BKFLOW_TO_BKNOTICE", False)

# ban 掉 admin 权限
BLOCK_ADMIN_PERMISSION = _env_bool("BLOCK_ADMIN_PERMISSION", False)


def _validate_security_bypass_flags():
    """非本地开发环境下禁止开启鉴权/校验跳过开关（Fail-Closed）。"""
    if not _is_prod_or_stag():
        return
    enabled_flags = [
        name
        for name, enabled in (
            ("APP_INTERNAL_VALIDATION_SKIP", APP_INTERNAL_VALIDATION_SKIP),
            ("SKIP_APIGW_CHECK", SKIP_APIGW_CHECK),
            ("BK_APIGW_REQUIRE_EXEMPT", BK_APIGW_REQUIRE_EXEMPT),
        )
        if enabled
    ]
    if enabled_flags:
        raise RuntimeError(f"Security bypass flags must not be enabled in prod/stag: {', '.join(enabled_flags)}")


_validate_security_bypass_flags()

# BKPAAS 相关环境变量
BKPAAS_ENGINE_REGION = os.getenv("BKPAAS_ENGINE_REGION", "default")  # default = open
BKPAAS_DOMAIN = os.getenv("BKPAAS_BK_DOMAIN", "")

# 空间配置
MAX_SPACE_NUM_PER_APP = int(os.getenv("BKAPP_MAX_SPACE_NUM_PER_APP", 100))
# Token 过期时间允许设置的最大值（秒），默认 30 天
BKAPP_TOKEN_EXPIRATION_MAX_EXPIRATION = os.getenv("BKAPP_TOKEN_EXPIRATION_MAX_EXPIRATION", "2592000")

# UniformApiConfig 一键验证接口资源/时间上限
BKAPP_UNIFORM_API_VERIFY_MAX_CATEGORIES = int(os.getenv("BKAPP_UNIFORM_API_VERIFY_MAX_CATEGORIES", 50))
BKAPP_UNIFORM_API_VERIFY_MAX_LIST_REQUESTS = int(os.getenv("BKAPP_UNIFORM_API_VERIFY_MAX_LIST_REQUESTS", 50))
BKAPP_UNIFORM_API_VERIFY_MAX_META_SAMPLES = int(os.getenv("BKAPP_UNIFORM_API_VERIFY_MAX_META_SAMPLES", 5))
BKAPP_UNIFORM_API_VERIFY_MAX_TOTAL_TIMEOUT = int(os.getenv("BKAPP_UNIFORM_API_VERIFY_MAX_TOTAL_TIMEOUT", 60))

BKPAAS_SHARED_RES_URL = os.getenv("BKPAAS_SHARED_RES_URL", "")

BKFLOW_LOGIN_URL = os.getenv("BKAPP_LOGIN_URL", "") or os.getenv("BKPAAS_LOGIN_URL", "")

# 报错联系助手链接
MESSAGE_HELPER_URL = os.getenv("BKAPP_MESSAGE_HELPER_URL", "")

# 获取 PaaS 注入的蓝鲸域名
BKPAAS_BK_DOMAIN = os.getenv("BKPAAS_BK_DOMAIN", "") or os.getenv("BK_DOMAIN", "")

# 文档中心链接
BK_DOC_CENTER_HOST = os.getenv("BK_DOC_CENTER_HOST", os.getenv("BK_DOCS_URL_PREFIX", "")).rstrip("/")

# APP 白名单
APP_WHITE_LIST_STR = os.getenv("BKAPP_APP_WHITE_LIST", "")  # 逗号分隔的字符串

# 系统空间插件列表
SPACE_PLUGIN_LIST_STR = os.getenv("SPACE_PLUGIN_LIST_STR", "")  # 逗号分隔的字符串

# 是否支持API插件使用 BKFLOW 凭证
USE_BKFLOW_CREDENTIAL = os.getenv("USE_BKFLOW_CREDENTIAL", False)  # 默认关闭使用

# 是否开启使用pyinstrument
USE_PYINSTRUMENT = os.getenv("USE_PYINSTRUMENT", False)

# 清理任务批量数目
CLEAN_TASK_BATCH_NUM = os.getenv("CLEAN_TASK_BATCH_NUM", 200)

# 清理节点批量数目
CLEAN_TASK_NODE_BATCH_NUM = os.getenv("CLEAN_TASK_NODE_BATCH_NUM", 5000)

# 是否开启清理任务 默认关闭
ENABLE_CLEAN_TASK = os.getenv("ENABLE_CLEAN_TASK", False)

# 清理任务保存周期 默认 30 天
CLEAN_TASK_EXPIRED_DAYS = int(os.getenv("CLEAN_TASK_EXPIRED_DAYS", 180))

# 清理任务周期 默认 5 分钟一次
CLEAN_TASK_CRONTAB = os.getenv("CLEAN_TASK_CRONTAB", "*/5 * * * *")

# 是否开启蓝鲸插件二次授权检查
ENABLE_BK_PLUGIN_AUTHORIZATION = _env_bool("ENABLE_BK_PLUGIN_AUTHORIZATION", False)  # 暂时关闭使用
# 蓝鲸插件同步频率，默认 10 分钟一次
SYNC_BK_PLUGINS_CRONTAB = os.getenv("SYNC_BK_PLUGINS_INTERVAL", "*/10 * * * *")

# 允许的HTTP插件域名
ENABLE_HTTP_PLUGIN_DOMAINS_CHECK = _env_bool("ENABLE_HTTP_PLUGIN_DOMAINS_CHECK", True)
ALLOWED_HTTP_PLUGIN_DOMAINS = os.getenv("ALLOWED_HTTP_PLUGIN_DOMAINS", "")
ALLOW_HTTP_PLUGIN_PRIVATE_IP = _env_bool("ALLOW_HTTP_PLUGIN_PRIVATE_IP", False)

# 出站请求 TLS 证书校验开关：默认关闭跳过（即默认 verify=True）；自签证书环境可按需设为 1
SKIP_OUTBOUND_SSL_VERIFY = _env_bool("BKAPP_SKIP_OUTBOUND_SSL_VERIFY", False)

# 服务端出站回调/Webhook 地址校验
ENABLE_OUTBOUND_CALLBACK_DOMAINS_CHECK = _env_bool("ENABLE_OUTBOUND_CALLBACK_DOMAINS_CHECK", True)
ALLOWED_OUTBOUND_CALLBACK_DOMAINS = os.getenv("ALLOWED_OUTBOUND_CALLBACK_DOMAINS", "")
ALLOW_OUTBOUND_CALLBACK_PRIVATE_IP = _env_bool("ALLOW_OUTBOUND_CALLBACK_PRIVATE_IP", False)
WEBHOOK_VERIFY_SSL = _env_bool("BKAPP_WEBHOOK_VERIFY_SSL", not SKIP_OUTBOUND_SSL_VERIFY)

# bamboo engine 配置
PIPELINE_RERUN_MAX_TIMES = int(os.getenv("PIPELINE_RERUN_MAX_TIMES", 100))
PIPELINE_LOOP_OUTPUTS_INNER_KEY = os.getenv("PIPELINE_LOOP_OUTPUTS_INNER_KEY", "outputs")
BAMBOO_DJANGO_ERI_NODE_RERUN_LIMIT = int(os.getenv("BAMBOO_DJANGO_ERI_NODE_RERUN_LIMIT", 100))

# 流程卡住治理开关：统一入口未设置时沿用旧环境变量，冲突在启动时报错。
# 说明见 docs/guide/stuck_governance_switches.md。
_diagnostics_switches = resolve_switches(os.environ)
DIAGNOSTICS_DETECTION_ENABLED = _diagnostics_switches["DIAGNOSTICS_DETECTION_ENABLED"]
DIAGNOSTICS_SCANNERS = _diagnostics_switches["DIAGNOSTICS_SCANNERS"]
PIPELINE_FENCE_MODE = _diagnostics_switches["PIPELINE_FENCE_MODE"]
DIAGNOSTICS_RECOVERY_POLICY = _diagnostics_switches["DIAGNOSTICS_RECOVERY_POLICY"]
DIAGNOSTICS_MANUAL_APPLY_ENABLED = _diagnostics_switches["DIAGNOSTICS_MANUAL_APPLY_ENABLED"]
DIAGNOSTICS_OBSERVABILITY_MODE = _diagnostics_switches["DIAGNOSTICS_OBSERVABILITY_MODE"]

# 流程卡住诊断默认全部关闭，按“发现 -> 防重复 -> 人工恢复 -> 自动恢复”顺序逐步开启。
DIAGNOSTICS_EVENT_ENABLED = _diagnostics_switches["DIAGNOSTICS_EVENT_ENABLED"]
DIAGNOSTICS_SCAN_ENABLED = _diagnostics_switches["DIAGNOSTICS_SCAN_ENABLED"]
DIAGNOSTICS_ALERT_ENABLED = _diagnostics_switches["DIAGNOSTICS_ALERT_ENABLED"]
DIAGNOSTICS_APPLY_ENABLED = _diagnostics_switches["DIAGNOSTICS_APPLY_ENABLED"]
DIAGNOSTICS_STALL_THRESHOLD_SECONDS = int(os.getenv("BKAPP_DIAGNOSTICS_STALL_THRESHOLD_SECONDS", 3600))
DIAGNOSTICS_SCAN_BATCH = int(os.getenv("BKAPP_DIAGNOSTICS_SCAN_BATCH", 200))
DIAGNOSTICS_SCAN_MAX_SILENT_SECONDS = int(os.getenv("BKAPP_DIAGNOSTICS_SCAN_MAX_SILENT_SECONDS", 7 * 24 * 3600))
DIAGNOSTICS_SECOND_CONFIRM_SECONDS = int(os.getenv("BKAPP_DIAGNOSTICS_SECOND_CONFIRM_SECONDS", 3))
DIAGNOSTICS_SCAN_CRON = os.getenv("BKAPP_DIAGNOSTICS_SCAN_CRON", "*/10 * * * *")
DIAGNOSTICS_CLEANUP_ENABLED = _env_bool("BKAPP_DIAGNOSTICS_CLEANUP_ENABLED")
DIAGNOSTICS_CLEANUP_CRON = os.getenv("BKAPP_DIAGNOSTICS_CLEANUP_CRON", "30 3 * * *")
DIAGNOSTICS_EVENT_RETENTION_DAYS = int(os.getenv("BKAPP_DIAGNOSTICS_EVENT_RETENTION_DAYS", 30))
DIAGNOSTICS_CASE_RETENTION_DAYS = int(os.getenv("BKAPP_DIAGNOSTICS_CASE_RETENTION_DAYS", 365))
DIAGNOSTICS_AUDIT_RETENTION_DAYS = int(os.getenv("BKAPP_DIAGNOSTICS_AUDIT_RETENTION_DAYS", 365))

DIAGNOSTICS_WINDOW_SCAN_ENABLED = _diagnostics_switches["DIAGNOSTICS_WINDOW_SCAN_ENABLED"]
DIAGNOSTICS_WINDOW_TIERS = tuple(int(item) for item in _diagnostics_csv("BKAPP_DIAGNOSTICS_WINDOW_TIERS", "3600,86400"))
DIAGNOSTICS_WINDOW_MAX_ROOTS = int(os.getenv("BKAPP_DIAGNOSTICS_WINDOW_MAX_ROOTS", 1000))
DIAGNOSTICS_SIGNATURE_SCAN_ENABLED = _diagnostics_switches["DIAGNOSTICS_SIGNATURE_SCAN_ENABLED"]
DIAGNOSTICS_SIGNATURE_FAST_THRESHOLD_SECONDS = int(os.getenv("BKAPP_DIAGNOSTICS_SIGNATURE_FAST_THRESHOLD_SECONDS", 300))
DIAGNOSTICS_SIGNATURE_SLOW_THRESHOLD_SECONDS = int(
    os.getenv("BKAPP_DIAGNOSTICS_SIGNATURE_SLOW_THRESHOLD_SECONDS", 1800)
)
DIAGNOSTICS_POLL_EXCLUDE_CODES = _diagnostics_csv("BKAPP_DIAGNOSTICS_POLL_EXCLUDE_CODES", "sleep_timer")
DIAGNOSTICS_CALLBACK_SCAN_ENABLED = _diagnostics_switches["DIAGNOSTICS_CALLBACK_SCAN_ENABLED"]
DIAGNOSTICS_CALLBACK_CONFIRM_SECONDS = int(os.getenv("BKAPP_DIAGNOSTICS_CALLBACK_CONFIRM_SECONDS", 120))
DIAGNOSTICS_SIGNATURE_SCAN_CRON = os.getenv("BKAPP_DIAGNOSTICS_SIGNATURE_SCAN_CRON", "* * * * *")
DIAGNOSTICS_CALLBACK_SCAN_INTERVAL = int(os.getenv("BKAPP_DIAGNOSTICS_CALLBACK_SCAN_INTERVAL", 30))

PIPELINE_FENCE_EMIT_ENABLED = _diagnostics_switches["PIPELINE_FENCE_EMIT_ENABLED"]
PIPELINE_FENCE_ENFORCE = _diagnostics_switches["PIPELINE_FENCE_ENFORCE"]

DIAGNOSTICS_RECOVERY_ENABLED = _diagnostics_switches["DIAGNOSTICS_RECOVERY_ENABLED"]
DIAGNOSTICS_RECOVERY_SETTLE_SECONDS = int(os.getenv("BKAPP_DIAGNOSTICS_RECOVERY_SETTLE_SECONDS", 180))
DIAGNOSTICS_RECOVERY_BATCH = int(os.getenv("BKAPP_DIAGNOSTICS_RECOVERY_BATCH", 200))
DIAGNOSTICS_RECOVERY_CRON = os.getenv("BKAPP_DIAGNOSTICS_RECOVERY_CRON", "* * * * *")
DIAGNOSTICS_RECOVERY_MODE = _diagnostics_switches["DIAGNOSTICS_RECOVERY_MODE"]
if DIAGNOSTICS_RECOVERY_MODE not in {"preview", "apply"}:
    raise ValueError("BKAPP_DIAGNOSTICS_RECOVERY_MODE must be preview or apply")
DIAGNOSTICS_AUTO_REPLAY_TYPES = _diagnostics_csv("BKAPP_DIAGNOSTICS_AUTO_REPLAY_TYPES")
# 单租户填 space_id，多租户填 tenant_id:space_id；空白名单拒绝所有自动重放。
DIAGNOSTICS_RECOVERY_SCOPES = _diagnostics_csv("BKAPP_DIAGNOSTICS_RECOVERY_SCOPES")
DIAGNOSTICS_RECOVERY_MAX_ATTEMPTS = int(os.getenv("BKAPP_DIAGNOSTICS_RECOVERY_MAX_ATTEMPTS", 3))
DIAGNOSTICS_RECOVERY_MAX_PER_ROUND = int(os.getenv("BKAPP_DIAGNOSTICS_RECOVERY_MAX_PER_ROUND", 20))
DIAGNOSTICS_RECOVERY_BREAKER_WINDOW_SECONDS = int(os.getenv("BKAPP_DIAGNOSTICS_RECOVERY_BREAKER_WINDOW_SECONDS", 300))
DIAGNOSTICS_RECOVERY_BREAKER_THRESHOLD = int(os.getenv("BKAPP_DIAGNOSTICS_RECOVERY_BREAKER_THRESHOLD", 50))

# Mako 模板根标识符白名单：
#   - "off"     -> 兼容历史行为（仅依赖 deny-list / shield words）
#   - "warn"    -> 仅记录违规日志，不阻断渲染（线上灰度用）
#   - "enforce" -> 命中即拦截，渲染结果保持原样回显
# 通过 ``BKFLOW_MAKO_WHITELIST_MODE`` 环境变量覆盖，默认 ``enforce``。
BKFLOW_MAKO_WHITELIST_MODE = os.getenv("BKFLOW_MAKO_WHITELIST_MODE", "enforce")

# 模板最大递归次数
TEMPLATE_MAX_RECURSIVE_NUMBER = int(os.getenv("TEMPLATE_MAX_RECURSIVE_NUMBER", 10))
REQUEST_RETRY_NUMBER = int(os.getenv("REQUEST_RETRY_NUMBER", 3))

# 加密字段配置
PRIVATE_SECRET = os.getenv("PRIVATE_SECRET", "")
ITSM_SYSTEM_TOKEN = os.getenv("BKAPP_ITSM_SYSTEM_TOKEN", "")

# 运营统计配置
STATISTICS_ENABLED = os.getenv("STATISTICS_ENABLED", "true").lower() not in ("false", "0")
STATISTICS_INCLUDE_MOCK = os.getenv("STATISTICS_INCLUDE_MOCK", "false").lower() not in ("false", "0")
STATISTICS_DETAIL_RETENTION_DAYS = int(os.getenv("STATISTICS_DETAIL_RETENTION_DAYS", 90))
STATISTICS_SUMMARY_RETENTION_DAYS = int(os.getenv("STATISTICS_SUMMARY_RETENTION_DAYS", 365))
STATISTICS_DAILY_SUMMARY_CRONTAB = os.getenv("STATISTICS_DAILY_SUMMARY_CRONTAB", "0 2 * * *")
STATISTICS_PLUGIN_SUMMARY_DAY_CRONTAB = os.getenv("STATISTICS_PLUGIN_SUMMARY_DAY_CRONTAB", "30 2 * * *")
STATISTICS_PLUGIN_SUMMARY_WEEK_CRONTAB = os.getenv("STATISTICS_PLUGIN_SUMMARY_WEEK_CRONTAB", "0 3 * * 1")
STATISTICS_CLEAN_CRONTAB = os.getenv("STATISTICS_CLEAN_CRONTAB", "0 4 * * *")
STATISTICS_DB_HOST = os.getenv("STATISTICS_DB_HOST", "")
STATISTICS_DB_PORT = os.getenv("STATISTICS_DB_PORT", "3306")
STATISTICS_DB_NAME = os.getenv("STATISTICS_DB_NAME", "")
STATISTICS_DB_USER = os.getenv("STATISTICS_DB_USER", "")
STATISTICS_DB_PASSWORD = os.getenv("STATISTICS_DB_PASSWORD", "")

# BK-Vision 仪表盘对接配置
BKAPP_BKVISION_APIGW_URL = os.getenv("BKAPP_BKVISION_APIGW_URL", "")
BKAPP_BKVISION_BASE_URL = os.getenv("BKAPP_BKVISION_BASE_URL", "")
BKAPP_BKVISION_SYSTEM_DASHBOARD_UID = os.getenv("BKAPP_BKVISION_SYSTEM_DASHBOARD_UID", "")
BKAPP_BKVISION_SPACE_DASHBOARD_UID = os.getenv("BKAPP_BKVISION_SPACE_DASHBOARD_UID", "")
BKAPP_BKVISION_MAIN_JS_SRC_URL = os.getenv("BKAPP_BKVISION_MAIN_JS_SRC_URL", "")

MAX_LOOP_TIMES = int(os.getenv("MAX_LOOP_TIMES", 100))

# webhook配置
MAX_WEBHOOK_RETRY_TIMES = int(os.getenv("MAX_WEBHOOK_RETRY_TIMES", 5))
MAX_WEBHOOK_RETRY_INTERVAL = int(os.getenv("MAX_WEBHOOK_RETRY_INTERVAL", 600))
MAX_WEBHOOK_TIMEOUT = int(os.getenv("MAX_WEBHOOK_TIMEOUT", 10))

PLUGIN_LOOP_OUTPUTS_KEY = os.getenv("PLUGIN_LOOP_OUTPUTS_KEY", "outputs")

BKPAAS_USER_URL = os.getenv("BKPAAS_USER_URL")
BKPAAS_IAM_URL = os.getenv("BKPAAS_IAM_URL")

ENABLE_MULTI_TENANT_MODE = (
    os.getenv("BKPAAS_MULTI_TENANT_MODE", os.getenv("ENABLE_MULTI_TENANT_MODE", "false")).lower() == "true"
)

# 允许新建全租户空间：默认关闭，只限制新建，与旧 single 票据迁移兼容窗口相互独立
ENABLE_GLOBAL_TENANT_SPACE_CREATE = _env_bool("BKAPP_ENABLE_GLOBAL_TENANT_SPACE_CREATE", False)
# 旧 single 票据迁移兼容窗口：仅升级已有 single 数据的部署显式开启，全新安装默认关闭
ENABLE_LEGACY_SINGLE_TOKEN_COMPAT = _env_bool("BKAPP_ENABLE_LEGACY_SINGLE_TOKEN_COMPAT", False)

# 系统默认管理员用户名（支持随机化）
BK_ADMIN_USERNAME = os.getenv("BKPAAS_ADMIN_USERNAME", "bk_admin")

# 网关管理员（使用系统管理员作为默认值）
BK_APIGW_MANAGER_MAINTAINERS = os.getenv("BK_APIGW_MANAGER_MAINTAINERS", BK_ADMIN_USERNAME).split(",")

BK_PLUGIN_SYNC_TENANTS = list(
    dict.fromkeys(
        tenant.strip() for tenant in os.getenv("BK_PLUGIN_SYNC_TENANTS", "system").split(",") if tenant.strip()
    )
) or ["system"]

# 草稿记录最大数量
MAX_TEMPLATE_DRAFT_COUNT = int(os.getenv("MAX_TEMPLATE_DRAFT_COUNT", 20))
# 自动保存最大数量
MAX_AUTO_SAVE_SNAPSHOT_COUNT = int(os.getenv("MAX_AUTO_SAVE_SNAPSHOT_COUNT", 20))
AUTO_SAVE_SNAPSHOT_RETENTION_DAYS = int(os.getenv("AUTO_SAVE_SNAPSHOT_RETENTION_DAYS", 1))
AUTO_SAVE_SNAPSHOT_CLEAN_INTERVAL = tuple(os.getenv("AUTO_SAVE_SNAPSHOT_CLEAN_INTERVAL", "30 0 * * *").split())

AUTO_SAVE_SNAPSHOT_CLEAN_ENABLED = _env_bool("AUTO_SAVE_SNAPSHOT_CLEAN_ENABLED", False)

# 插件目录 AI 智能体（aidev）接入配置。
# 智能体是固定配置的（不随空间变化），用户侧不暴露、也不允许配置，
# 因此应用凭证与调用身份统一走环境变量；网关地址复用系统已有的 BK_API_URL_TMPL。
PLUGIN_CATALOG_AI_APP_CODE = os.getenv("PLUGIN_CATALOG_AI_APP_CODE", "")
PLUGIN_CATALOG_AI_APP_SECRET = os.getenv("PLUGIN_CATALOG_AI_APP_SECRET", "")
PLUGIN_CATALOG_AI_USERNAME = os.getenv("PLUGIN_CATALOG_AI_USERNAME", "")
PLUGIN_CATALOG_AI_APIGW_URL_TMPL = os.getenv("PLUGIN_CATALOG_AI_APIGW_URL_TMPL", "")
# 智能体同步调用超时（秒），略小于网关的 300s，避免客户端先于网关触发超时
PLUGIN_CATALOG_AI_AGENT_TIMEOUT = int(os.getenv("BKAPP_PLUGIN_CATALOG_AI_AGENT_TIMEOUT", 290))
# 插件目录同步：单个来源按分类拉取时的并发线程数
PLUGIN_CATALOG_SYNC_CATEGORY_MAX_WORKERS = int(os.getenv("BKAPP_PLUGIN_CATALOG_SYNC_CATEGORY_MAX_WORKERS", 10))
