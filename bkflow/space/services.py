"""空间创建服务：统一 Web 与网关入口的配额校验、跨进程串行和初始化写入。"""

import logging
import threading
from contextlib import contextmanager
from typing import Optional

from django.conf import settings
from django.db import connection, transaction
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from bkflow.space.configs import FlowVersioning, SuperusersConfig
from bkflow.space.models import GLOBAL_SPACE_TENANT_ID, Space, SpaceConfig

logger = logging.getLogger(__name__)

_APP_SPACE_CREATE_LOCK_PREFIX = "bkflow:space:create:"
_APP_SPACE_CREATE_LOCK_TIMEOUT_SECONDS = 30
_THREAD_LOCKS = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _get_thread_lock(app_code: str) -> threading.Lock:
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(app_code, threading.Lock())


@contextmanager
def app_space_create_lock(app_code: str):
    """同一应用的空间创建串行执行；锁覆盖重新计数、创建与提交全过程。"""
    if connection.vendor == "mysql":
        lock_name = f"{_APP_SPACE_CREATE_LOCK_PREFIX}{app_code}"[:64]
        with connection.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK(%s, %s)", [lock_name, _APP_SPACE_CREATE_LOCK_TIMEOUT_SECONDS])
            acquired = cursor.fetchone()[0]
        if acquired != 1:
            raise serializers.ValidationError({"app_code": "应用空间创建繁忙，请稍后重试"})
        try:
            yield
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SELECT RELEASE_LOCK(%s)", [lock_name])
        return

    thread_lock = _get_thread_lock(app_code)
    if not thread_lock.acquire(timeout=_APP_SPACE_CREATE_LOCK_TIMEOUT_SECONDS):
        raise serializers.ValidationError({"app_code": "应用空间创建繁忙，请稍后重试"})
    try:
        yield
    finally:
        thread_lock.release()


def _ensure_global_space_creation_allowed(data: dict, global_identity_verified: bool) -> None:
    if not settings.ENABLE_GLOBAL_TENANT_SPACE_CREATE:
        raise PermissionDenied("全租户空间创建未开启")
    if not global_identity_verified:
        raise PermissionDenied("全租户空间创建需要完成可信应用与用户身份核验")
    if data.get("tenant_id") != GLOBAL_SPACE_TENANT_ID:
        raise PermissionDenied("全租户空间归属不合法")


def create_space(
    data: dict,
    *,
    create_type: str,
    operator: str,
    extra_config: Optional[dict] = None,
    global_identity_verified: bool = False,
) -> Space:
    """在应用维度串行创建空间，并在同一事务写入创建人与默认配置。

    :param data: 已通过 ``CreateSpaceSerializer`` 校验的空间数据
    :param create_type: 服务端写入的创建来源
    :param operator: 已核验的操作人用户名
    :param extra_config: 入口允许覆盖的默认配置
    :param global_identity_verified: 调用方是否已完成全租户空间应用与用户核验
    :return: 新建的空间
    :raises PermissionDenied: 全租户空间创建未开启或身份核验未完成
    :raises serializers.ValidationError: 应用空间数达到上限或创建繁忙
    """
    tenant_mode = data.get("tenant_mode") or "single"
    if tenant_mode == "global":
        _ensure_global_space_creation_allowed(data, global_identity_verified)
        if extra_config and SuperusersConfig.name in extra_config:
            raise serializers.ValidationError({"config": "创建全租户空间时不能指定超级管理员"})

    app_code = data["app_code"]
    with app_space_create_lock(app_code):
        with transaction.atomic():
            if Space.objects.is_app_code_reach_limit(app_code):
                limit = Space.objects.MAX_SPACE_NUM_PER_APP
                raise serializers.ValidationError(
                    {"app_code": f"space number of app code {app_code} exceeds limit {limit}"}
                )
            space = Space.objects.create(
                name=data["name"],
                desc=data.get("desc"),
                platform_url=data["platform_url"],
                app_code=app_code,
                tenant_id=data["tenant_id"],
                tenant_mode=tenant_mode,
                create_type=create_type,
                creator=operator,
                updated_by=operator,
            )
            default_config = {SuperusersConfig.name: [operator], FlowVersioning.name: "true"}
            if extra_config:
                default_config.update(extra_config)
            SpaceConfig.objects.batch_update(space_id=space.id, configs=default_config)
            logger.info(
                "space created: space_id=%s app_code=%s tenant_id=%s tenant_mode=%s create_type=%s",
                space.id,
                space.app_code,
                space.tenant_id,
                space.tenant_mode,
                create_type,
            )
            return space
