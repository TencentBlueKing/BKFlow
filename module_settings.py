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

import hmac
import json
import os
from base64 import urlsafe_b64encode
from datetime import timedelta
from enum import Enum
from hashlib import sha256
from urllib.parse import urlparse

from bamboo_engine.config import Settings as BambooSettings
from blueapps.core.celery.celery import app
from celery.schedules import crontab
from django.core.serializers.json import DjangoJSONEncoder
from pydantic import BaseModel

import env
from bkflow.task.celery.settings import get_task_queues
from bkflow.utils.dates import json_encoder_default
from config import APP_CODE
from config.default import (  # noqa; noqa、
    AUTHENTICATION_BACKENDS,
    BASE_DIR,
    BK_SAAS_HOSTS,
    BKSAAS_DEFAULT_MODULE_NAME,
    INSTALLED_APPS,
    MIDDLEWARE,
    SECRET_KEY,
    TEMPLATES,
)

# 仓库历史默认值；生产/预发布拒绝直接使用。
_KNOWN_CALLBACK_KEYS = {
    b"jbSH1_3PFsM8WRZZpUXJPhlJuvuA44A7Ov0nPhFk5ZY=",
}


def _is_prod_or_stag():
    environment = os.getenv("BKPAAS_ENVIRONMENT")
    if environment:
        return environment.lower() in ("prod", "stag", "production", "testing")
    return os.getenv("BK_ENV", "development").lower() in ("production", "testing")


def _resolve_callback_key():
    """生产/预发布必须显式配置回调密钥；开发和测试从 SECRET_KEY 派生。"""
    key = env.CALLBACK_KEY
    if key:
        if _is_prod_or_stag() and key in _KNOWN_CALLBACK_KEYS and not env.ALLOW_LEGACY_DEPLOY_SECRETS:
            raise RuntimeError("BKFLOW_DEFAULT_CALLBACK_KEY must be rotated outside local development")
        return key
    if _is_prod_or_stag():
        raise RuntimeError("BKFLOW_DEFAULT_CALLBACK_KEY is required in production/staging")
    return urlsafe_b64encode(sha256(SECRET_KEY.encode("utf-8")).digest())


def _parse_crontab(cron_expr: str) -> crontab:
    """将标准 cron 表达式（minute hour day_of_month month_of_year day_of_week）解析为 celery crontab 对象"""
    parts = cron_expr.strip().split()
    return crontab(
        minute=parts[0] if len(parts) > 0 else "*",
        hour=parts[1] if len(parts) > 1 else "*",
        day_of_month=parts[2] if len(parts) > 2 else "*",
        month_of_year=parts[3] if len(parts) > 3 else "*",
        day_of_week=parts[4] if len(parts) > 4 else "*",
    )


class BKFLOWModuleType(str, Enum):
    """模块类型"""

    interface = "interface"
    engine = "engine"


class BKFLOWResourceIsolationLevel(str, Enum):
    """模块资源隔离级别"""

    only_calculation = "only_calculation"
    all_resource = "all_resource"


class BKFLOWDatabaseConfig(BaseModel):
    """模块数据库配置"""

    engine: str = "django.db.backends.mysql"
    name: str
    user: str
    password: str = ""
    host: str
    port: str

    @classmethod
    def get_database_config(cls):
        return cls(
            engine=env.BKFLOW_DATABASE_ENGINE,
            name=env.BKFLOW_DATABASE_NAME,
            user=env.BKFLOW_DATABASE_USER,
            password=env.BKFLOW_DATABASE_PASSWORD,
            host=env.BKFLOW_DATABASE_HOST,
            port=env.BKFLOW_DATABASE_PORT,
        )


class BKFLOWModule(BaseModel):
    """模块配置"""

    broker_url: str = ""
    code: str = None
    type: BKFLOWModuleType
    isolation_level: BKFLOWResourceIsolationLevel = None

    @classmethod
    def get_module(cls):
        return cls(
            type=env.BKFLOW_MODULE_TYPE,
            code=env.BKFLOW_MODULE_CODE,
            isolation_level=env.BKFLOW_RESOURCE_ISOLATION_LEVEL,
            broker_url=env.BKFLOW_CELERY_BROKER_URL,
        )


def check_engine_admin_permission(request, *args, **kwargs):
    from django.conf import settings  # noqa

    token = getattr(request, "app_internal_token", None)
    expected_token = getattr(settings, "APP_INTERNAL_TOKEN", "")
    token_valid = bool(token and expected_token and hmac.compare_digest(str(token), str(expected_token)))

    if settings.ENABLE_MULTI_TENANT_MODE:
        if not token_valid:
            return False
        space_id = request.headers.get(settings.APP_INTERNAL_SPACE_ID_HEADER_KEY)
        if not space_id or space_id == "0":
            return False
        from bkflow.task.models import TaskInstance

        return TaskInstance.objects.filter(instance_id=kwargs.get("instance_id"), space_id=space_id).exists()

    if request.user.is_superuser or token_valid or settings.APP_INTERNAL_VALIDATION_SKIP:
        return True
    return False


BKFLOW_MODULE = BKFLOWModule.get_module()

# 系统管理员用户名
BK_ADMIN_USERNAME = env.BK_ADMIN_USERNAME

# 系统 API 调用账号（使用系统管理员）
SYSTEM_USE_API_ACCOUNT = env.BK_ADMIN_USERNAME

if env.BKFLOW_MODULE_TYPE == BKFLOWModuleType.engine.value:

    if BKFLOW_MODULE.broker_url:
        BROKER_URL = env.BKFLOW_CELERY_BROKER_URL

    if BKFLOW_MODULE.isolation_level == BKFLOWResourceIsolationLevel.all_resource.value:
        db_config = BKFLOWDatabaseConfig.get_database_config()
        DATABASES = {
            "default": {
                "ENGINE": db_config.engine,
                "NAME": db_config.name,
                "USER": db_config.user,
                "PASSWORD": db_config.password,
                "HOST": db_config.host,
                "PORT": db_config.port,
            },
        }

    DATABASE_ROUTERS = ["bkflow.statistics.db_router.StatisticsDBRouter"]

    from pipeline.celery.settings import CELERY_QUEUES, CELERY_ROUTES  # noqa
    from pipeline.eri.celery import queues as eri_queues  # noqa

    CELERY_QUEUES.extend(eri_queues.QueueResolver(BKFLOW_MODULE.code).queues())
    CELERY_QUEUES.extend(get_task_queues(BKFLOW_MODULE.code))

    PIPELINE_ENGINE_ADMIN_API_PERMISSION = "module_settings.check_engine_admin_permission"

    BKAPP_API_PLUGIN_REQUEST_TIMEOUT = env.BKAPP_API_PLUGIN_REQUEST_TIMEOUT

    # 统一开关入口（未配置时为 None，运行时仍消费下面派生的 PIPELINE_DIAGNOSTICS_* 值）。
    DIAGNOSTICS_DETECTION_ENABLED = env.DIAGNOSTICS_DETECTION_ENABLED
    DIAGNOSTICS_SCANNERS = env.DIAGNOSTICS_SCANNERS
    PIPELINE_FENCE_MODE = env.PIPELINE_FENCE_MODE
    DIAGNOSTICS_RECOVERY_POLICY = env.DIAGNOSTICS_RECOVERY_POLICY
    DIAGNOSTICS_MANUAL_APPLY_ENABLED = env.DIAGNOSTICS_MANUAL_APPLY_ENABLED
    DIAGNOSTICS_OBSERVABILITY_MODE = env.DIAGNOSTICS_OBSERVABILITY_MODE

    PIPELINE_DIAGNOSTICS_EVENT_ENABLED = env.DIAGNOSTICS_EVENT_ENABLED
    PIPELINE_DIAGNOSTICS_SCAN_ENABLED = env.DIAGNOSTICS_SCAN_ENABLED
    PIPELINE_DIAGNOSTICS_ALERT_ENABLED = env.DIAGNOSTICS_ALERT_ENABLED
    PIPELINE_DIAGNOSTICS_APPLY_ENABLED = env.DIAGNOSTICS_APPLY_ENABLED
    PIPELINE_DIAGNOSTICS_STALL_THRESHOLD_SECONDS = env.DIAGNOSTICS_STALL_THRESHOLD_SECONDS
    PIPELINE_DIAGNOSTICS_SCAN_BATCH = env.DIAGNOSTICS_SCAN_BATCH
    PIPELINE_DIAGNOSTICS_SCAN_MAX_SILENT_SECONDS = env.DIAGNOSTICS_SCAN_MAX_SILENT_SECONDS
    PIPELINE_DIAGNOSTICS_SECOND_CONFIRM_SECONDS = env.DIAGNOSTICS_SECOND_CONFIRM_SECONDS
    PIPELINE_DIAGNOSTICS_EVENT_RETENTION_DAYS = env.DIAGNOSTICS_EVENT_RETENTION_DAYS
    PIPELINE_DIAGNOSTICS_CASE_RETENTION_DAYS = env.DIAGNOSTICS_CASE_RETENTION_DAYS
    PIPELINE_DIAGNOSTICS_AUDIT_RETENTION_DAYS = env.DIAGNOSTICS_AUDIT_RETENTION_DAYS

    PIPELINE_DIAGNOSTICS_WINDOW_SCAN_ENABLED = env.DIAGNOSTICS_WINDOW_SCAN_ENABLED
    PIPELINE_DIAGNOSTICS_WINDOW_TIERS = env.DIAGNOSTICS_WINDOW_TIERS
    PIPELINE_DIAGNOSTICS_WINDOW_MAX_ROOTS = env.DIAGNOSTICS_WINDOW_MAX_ROOTS
    PIPELINE_DIAGNOSTICS_SIGNATURE_SCAN_ENABLED = env.DIAGNOSTICS_SIGNATURE_SCAN_ENABLED
    PIPELINE_DIAGNOSTICS_SIGNATURE_FAST_THRESHOLD_SECONDS = env.DIAGNOSTICS_SIGNATURE_FAST_THRESHOLD_SECONDS
    PIPELINE_DIAGNOSTICS_SIGNATURE_SLOW_THRESHOLD_SECONDS = env.DIAGNOSTICS_SIGNATURE_SLOW_THRESHOLD_SECONDS
    PIPELINE_DIAGNOSTICS_POLL_EXCLUDE_CODES = env.DIAGNOSTICS_POLL_EXCLUDE_CODES
    PIPELINE_DIAGNOSTICS_CALLBACK_SCAN_ENABLED = env.DIAGNOSTICS_CALLBACK_SCAN_ENABLED
    PIPELINE_DIAGNOSTICS_CALLBACK_CONFIRM_SECONDS = env.DIAGNOSTICS_CALLBACK_CONFIRM_SECONDS

    PIPELINE_FENCE_EMIT_ENABLED = env.PIPELINE_FENCE_EMIT_ENABLED
    PIPELINE_FENCE_ENFORCE = env.PIPELINE_FENCE_ENFORCE
    BambooSettings.FENCE_EMIT_ENABLED = PIPELINE_FENCE_EMIT_ENABLED
    BambooSettings.FENCE_ENFORCE = PIPELINE_FENCE_ENFORCE

    PIPELINE_DIAGNOSTICS_RECOVERY_ENABLED = env.DIAGNOSTICS_RECOVERY_ENABLED
    PIPELINE_DIAGNOSTICS_RECOVERY_SETTLE_SECONDS = env.DIAGNOSTICS_RECOVERY_SETTLE_SECONDS
    PIPELINE_DIAGNOSTICS_RECOVERY_BATCH = env.DIAGNOSTICS_RECOVERY_BATCH
    PIPELINE_DIAGNOSTICS_RECOVERY_MODE = env.DIAGNOSTICS_RECOVERY_MODE
    # 异步 S1 尚缺本轮完成证据。保留预览，其余恢复类型按原配置执行。
    PIPELINE_DIAGNOSTICS_AUTO_REPLAY_TYPES = [
        kind for kind in env.DIAGNOSTICS_AUTO_REPLAY_TYPES if kind != "execute_dispatch_lost"
    ]
    PIPELINE_DIAGNOSTICS_RECOVERY_SCOPE_RESOLVER = "bkflow.contrib.diagnostics.recovery_scope.in_recovery_scope"
    PIPELINE_DIAGNOSTICS_RECOVERY_MAX_ATTEMPTS = env.DIAGNOSTICS_RECOVERY_MAX_ATTEMPTS
    PIPELINE_DIAGNOSTICS_RECOVERY_MAX_PER_ROUND = env.DIAGNOSTICS_RECOVERY_MAX_PER_ROUND
    PIPELINE_DIAGNOSTICS_RECOVERY_BREAKER_WINDOW_SECONDS = env.DIAGNOSTICS_RECOVERY_BREAKER_WINDOW_SECONDS
    PIPELINE_DIAGNOSTICS_RECOVERY_BREAKER_THRESHOLD = env.DIAGNOSTICS_RECOVERY_BREAKER_THRESHOLD

    DIAGNOSTICS_SCAN_CRON = env.DIAGNOSTICS_SCAN_CRON
    DIAGNOSTICS_SIGNATURE_SCAN_CRON = env.DIAGNOSTICS_SIGNATURE_SCAN_CRON
    DIAGNOSTICS_CALLBACK_SCAN_INTERVAL = env.DIAGNOSTICS_CALLBACK_SCAN_INTERVAL
    DIAGNOSTICS_RECOVERY_CRON = env.DIAGNOSTICS_RECOVERY_CRON
    DIAGNOSTICS_CLEANUP_ENABLED = env.DIAGNOSTICS_CLEANUP_ENABLED
    DIAGNOSTICS_CLEANUP_CRON = env.DIAGNOSTICS_CLEANUP_CRON
    DIAGNOSTICS_RECOVERY_SCOPES = env.DIAGNOSTICS_RECOVERY_SCOPES

    INSTALLED_APPS += (
        "rest_framework",
        "drf_yasg",
        "pipeline",
        "pipeline.component_framework",
        "pipeline.variable_framework",
        "pipeline.engine",
        "pipeline.eri",
        "pipeline.log",
        "pipeline.contrib.engine_admin",
        "pipeline.contrib.periodic_task",
        "pipeline.contrib.diagnostics",
        "pipeline.django_signal_valve",
        "bkflow.task",
        "django_extensions",
        "bkflow.pipeline_plugins",
        "plugin_service",
        "bkflow.contrib.operation_record",
        "django_dbconn_retry",
        "bkflow.contrib.expired_cleaner",
        "bkflow.contrib.diagnostics",
        "bkflow.contrib.itsm_workflow",
        "bkflow.contrib.init_tenant",
        "bkflow.statistics",
        "bkflow.pipeline_validate",
    )

    clean_task_queue = f"clean_task_{BKFLOW_MODULE.code}"
    BKFLOW_CELERY_ROUTES = {
        task_path: {
            "queue": clean_task_queue,
            "routing_key": clean_task_queue,
        }
        for task_path in (
            "bkflow.contrib.expired_cleaner.tasks.clean_task",
            "bkflow.contrib.diagnostics.tasks.scan_stuck_diagnostics",
            "bkflow.contrib.diagnostics.tasks.scan_stuck_signatures",
            "bkflow.contrib.diagnostics.tasks.scan_stuck_callbacks",
            "bkflow.contrib.diagnostics.tasks.run_stuck_recovery",
            "bkflow.contrib.diagnostics.tasks.cleanup_diagnostics",
        )
    }
    CELERY_ROUTES.update(BKFLOW_CELERY_ROUTES)

    app.conf.beat_schedule = {
        "reconcile_task_events": {
            "task": "bkflow.task.celery.tasks.reconcile_task_events",
            "schedule": timedelta(seconds=30),
            "options": {
                "queue": f"task_callback_{BKFLOW_MODULE.code}",
                "routing_key": f"task_callback_{BKFLOW_MODULE.code}",
            },
        },
        "expired_task_cleaning": {
            "task": "bkflow.contrib.expired_cleaner.tasks.clean_task",
            "schedule": crontab(env.CLEAN_TASK_CRONTAB),
        },
        "clean_expired_open_plugin_callback_refs": {
            "task": "bkflow.task.celery.tasks.clean_expired_open_plugin_callback_refs",
            "schedule": _parse_crontab(env.OPEN_PLUGIN_CALLBACK_REF_CLEAN_CRONTAB),
        },
        "generate_daily_summary": {
            "task": "bkflow.statistics.tasks.summary_tasks.generate_daily_summary_task",
            "schedule": _parse_crontab(env.STATISTICS_DAILY_SUMMARY_CRONTAB),
        },
        "generate_plugin_summary_day": {
            "task": "bkflow.statistics.tasks.summary_tasks.generate_plugin_summary_task",
            "args": ["day"],
            "schedule": _parse_crontab(env.STATISTICS_PLUGIN_SUMMARY_DAY_CRONTAB),
        },
        "generate_plugin_summary_week": {
            "task": "bkflow.statistics.tasks.summary_tasks.generate_plugin_summary_task",
            "args": ["week"],
            "schedule": _parse_crontab(env.STATISTICS_PLUGIN_SUMMARY_WEEK_CRONTAB),
        },
        "clean_expired_statistics": {
            "task": "bkflow.statistics.tasks.summary_tasks.clean_expired_statistics_task",
            "schedule": _parse_crontab(env.STATISTICS_CLEAN_CRONTAB),
        },
        "scan_stuck_diagnostics": {
            "task": "bkflow.contrib.diagnostics.tasks.scan_stuck_diagnostics",
            "schedule": _parse_crontab(env.DIAGNOSTICS_SCAN_CRON),
        },
        "scan_stuck_signatures": {
            "task": "bkflow.contrib.diagnostics.tasks.scan_stuck_signatures",
            "schedule": _parse_crontab(env.DIAGNOSTICS_SIGNATURE_SCAN_CRON),
        },
        "scan_stuck_callbacks": {
            "task": "bkflow.contrib.diagnostics.tasks.scan_stuck_callbacks",
            "schedule": timedelta(seconds=env.DIAGNOSTICS_CALLBACK_SCAN_INTERVAL),
        },
        "run_stuck_recovery": {
            "task": "bkflow.contrib.diagnostics.tasks.run_stuck_recovery",
            "schedule": _parse_crontab(env.DIAGNOSTICS_RECOVERY_CRON),
        },
        "cleanup_diagnostics": {
            "task": "bkflow.contrib.diagnostics.tasks.cleanup_diagnostics",
            "schedule": _parse_crontab(env.DIAGNOSTICS_CLEANUP_CRON),
        },
    }

    MIDDLEWARE += ("bkflow.permission.middleware.TokenMiddleware",)

    REST_FRAMEWORK = {
        "DEFAULT_RENDERER_CLASSES": ("rest_framework.renderers.JSONRenderer",),
    }

    DjangoJSONEncoder.default = json_encoder_default
    json.JSONEncoder = DjangoJSONEncoder

    # Redis 过期时间节点池 KEY
    EXECUTING_NODE_POOL = f"bkflow_engine_executing_node_pool_{BKFLOW_MODULE.code}"

    if env.BKAPP_REDIS_HOST:
        REDIS = {
            "host": env.BKAPP_REDIS_HOST,
            "port": env.BKAPP_REDIS_PORT,
            "password": env.BKAPP_REDIS_PASSWORD,
            "service_name": env.BKAPP_REDIS_SERVICE_NAME,
            "mode": env.BKAPP_REDIS_MODE,
            "db": env.BKAPP_REDIS_DB,
            "sentinel_password": env.BKAPP_REDIS_SENTINEL_PASSWORD,
        }

    INTERFACE_APP_INTERNAL_TOKEN = env.INTERFACE_APP_INTERNAL_TOKEN
    INTERFACE_APP_URL = (
        env.INTERFACE_APP_URL or BK_SAAS_HOSTS.get(APP_CODE, {}).get(BKSAAS_DEFAULT_MODULE_NAME, "")
    ).rstrip("/")
    NODE_LOG_DATA_SOURCE = env.NODE_LOG_DATA_SOURCE
    NODE_LOG_DATA_SOURCE_CONFIG = env.NODE_LOG_DATA_SOURCE_CONFIG
    PAASV3_APIGW_API_TOKEN = env.PAASV3_APIGW_API_TOKEN
    LOG_PERSISTENT_DAYS = env.LOG_PERSISTENT_DAYS
    USE_BKFLOW_CREDENTIAL = env.USE_BKFLOW_CREDENTIAL
    CLEAN_TASK_BATCH_NUM = env.CLEAN_TASK_BATCH_NUM
    CLEAN_TASK_NODE_BATCH_NUM = env.CLEAN_TASK_NODE_BATCH_NUM
    CLEAN_TASK_EXPIRED_DAYS = env.CLEAN_TASK_EXPIRED_DAYS
    ENABLE_CLEAN_TASK = env.ENABLE_CLEAN_TASK
    CLEAN_TASK_CRONTAB = env.CLEAN_TASK_CRONTAB

elif env.BKFLOW_MODULE_TYPE == BKFLOWModuleType.interface.value:

    INSTALLED_APPS += (
        "rest_framework",
        "drf_yasg",
        "pipeline",
        "pipeline.component_framework",
        "pipeline.variable_framework",
        "pipeline.engine",
        "pipeline.eri",
        "pipeline.log",
        "pipeline.contrib.periodic_task",
        "pipeline.django_signal_valve",
        "bkflow.template",
        "bkflow.permission",
        "bkflow.space",
        "bkflow.apigw",
        "bkflow.plugin",
        "bkflow.interface",
        "bkflow.decision_table",
        "apigw_manager.apigw",
        "bkflow.pipeline_plugins",
        "bkflow.admin",
        "bkflow.api_plugin_demo",
        "plugin_service",
        "bkflow.contrib.operation_record",
        "bkflow.contrib.itsm_workflow",
        "bkflow.contrib.init_tenant",
        "django_dbconn_retry",
        "webhook",
        "version_log",
        "bk_notice_sdk",
        "bkflow.bk_plugin",
        "bkflow.pipeline_web",
        "bkflow.statistics",
        "bkflow.variable_manager",
        "bkflow.label",
        "bkflow.pipeline_validate",
    )

    TEMPLATES[0]["OPTIONS"]["context_processors"] += ("bkflow.interface.context_processors.bkflow_settings",)

    VARIABLE_KEY_BLACKLIST = (
        env.VARIABLE_KEY_BLACKLIST.strip().strip(",").split(",") if env.VARIABLE_KEY_BLACKLIST else []
    )
    MIDDLEWARE += (
        "whitenoise.middleware.WhiteNoiseMiddleware",  # Here
        "bkflow.permission.middleware.TokenMiddleware",
        "apigw_manager.apigw.authentication.ApiGatewayJWTGenericMiddleware",  # JWT 认证
        "apigw_manager.apigw.authentication.ApiGatewayJWTAppMiddleware",  # JWT 透传的应用信息
        "apigw_manager.apigw.authentication.ApiGatewayJWTUserMiddleware",  # JWT 透传的用户信息
    )  # noqa

    # 添加自定义的
    AUTHENTICATION_BACKENDS += ("bkflow.interface.utils.APIGWUserModelBackend",)
    BK_APIGW_NAME = env.BK_APIGW_NAME
    BK_API_URL_TMPL = env.BK_APIGW_URL_TMPL
    CALLBACK_KEY = _resolve_callback_key()
    # Fernet 自带签发时间；等待类节点可能跨天，默认 30 天。
    NODE_CALLBACK_TOKEN_TTL = int(os.getenv("BKFLOW_NODE_CALLBACK_TOKEN_TTL", 30 * 24 * 60 * 60))
    STATICFILES_DIRS = [os.path.join(BASE_DIR, "static")]
    BK_APIGW_REQUIRE_EXEMPT = env.BK_APIGW_REQUIRE_EXEMPT

    BK_APIGW_MANAGER_MAINTAINERS = env.BK_APIGW_MANAGER_MAINTAINERS
    api_host = urlparse(env.BKAPP_APIGW_API_HOST or BK_SAAS_HOSTS.get(APP_CODE, {}).get(BKSAAS_DEFAULT_MODULE_NAME, ""))
    BK_APIGW_API_SERVER_HOST = api_host.netloc
    BK_APIGW_API_SERVER_SUB_PATH = api_host.path.lstrip("/")
    BK_APIGW_RESOURCE_DOCS_ARCHIVE_FILE = os.path.join(BASE_DIR, "bkflow", "apigw", "docs", "apigw-docs.zip")
    BK_APIGW_GRANT_APPS = env.BK_APIGW_GRANT_APPS

    # version log config
    VERSION_LOG = {"FILE_TIME_FORMAT": "%Y-%m-%d", "LANGUAGE_MAPPINGS": {"en": "en"}}

    # bk notice config
    DISABLE_REGISTER_BKFLOW_TO_BKNOTICE = env.DISABLE_REGISTER_BKFLOW_TO_BKNOTICE

    # ban 掉 admin 权限
    BLOCK_ADMIN_PERMISSION = env.BLOCK_ADMIN_PERMISSION

    DATABASE_ROUTERS = ["bkflow.statistics.db_router.StatisticsDBRouter"]

    # 添加定时任务
    app.conf.beat_schedule = {
        "dispatch_open_plugin_catalog_sync": {
            "task": "bkflow.plugin.tasks.dispatch_open_plugin_catalog_sync",
            "schedule": _parse_crontab(env.OPEN_PLUGIN_CATALOG_SYNC_CRONTAB),
        },
        # 同步蓝鲸插件任务
        "sync_bk_plugins": {
            "task": "bkflow.bk_plugin.tasks.sync_bk_plugins",
            "schedule": crontab(env.SYNC_BK_PLUGINS_CRONTAB),
        },
        "generate_daily_summary": {
            "task": "bkflow.statistics.tasks.summary_tasks.generate_daily_summary_task",
            "schedule": _parse_crontab(env.STATISTICS_DAILY_SUMMARY_CRONTAB),
        },
        "generate_plugin_summary_day": {
            "task": "bkflow.statistics.tasks.summary_tasks.generate_plugin_summary_task",
            "args": ["day"],
            "schedule": _parse_crontab(env.STATISTICS_PLUGIN_SUMMARY_DAY_CRONTAB),
        },
        "generate_plugin_summary_week": {
            "task": "bkflow.statistics.tasks.summary_tasks.generate_plugin_summary_task",
            "args": ["week"],
            "schedule": _parse_crontab(env.STATISTICS_PLUGIN_SUMMARY_WEEK_CRONTAB),
        },
        "clean_expired_statistics": {
            "task": "bkflow.statistics.tasks.summary_tasks.clean_expired_statistics_task",
            "schedule": _parse_crontab(env.STATISTICS_CLEAN_CRONTAB),
        },
    }
