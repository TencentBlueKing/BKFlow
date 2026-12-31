"""空间创建服务的租户写入、配额回滚与同应用并发串行测试。"""

import threading

import pytest
from django.db import connections
from django.test import override_settings
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from bkflow.space.configs import FlowVersioning, SuperusersConfig
from bkflow.space.models import Space, SpaceConfig, SpaceManager
from bkflow.space.services import create_space


def build_space_data(name: str, app_code: str, tenant_id: str = "default", tenant_mode: str = "single") -> dict:
    return {
        "name": name,
        "app_code": app_code,
        "platform_url": "https://example.com",
        "tenant_id": tenant_id,
        "tenant_mode": tenant_mode,
    }


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_create_space_writes_mode_creator_and_default_config():
    """创建服务显式写入模式、租户、创建人与初始管理员配置。"""
    space = create_space(
        build_space_data("service-single-space", "service_app", tenant_id="test", tenant_mode="single"),
        create_type="API",
        operator="alice",
    )
    space.refresh_from_db()
    assert space.tenant_mode == "single"
    assert space.tenant_id == "test"
    assert space.creator == "alice"
    assert space.updated_by == "alice"
    assert space.create_type == "API"
    assert SpaceConfig.get_config(space.id, SuperusersConfig.name) == ["alice"]
    assert SpaceConfig.get_config(space.id, FlowVersioning.name) == "true"


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True, ENABLE_GLOBAL_TENANT_SPACE_CREATE=False)
def test_create_global_space_rejected_when_switch_disabled():
    """默认关闭全租户空间创建开关，拒绝且不写入空间或配置。"""
    space_count = Space.objects.count()
    config_count = SpaceConfig.objects.count()
    with pytest.raises(PermissionDenied):
        create_space(
            build_space_data("global-switch-off", "global_app", tenant_id="system", tenant_mode="global"),
            create_type="API",
            operator="admin",
        )
    assert not Space.objects.filter(name="global-switch-off").exists()
    assert Space.objects.count() == space_count
    assert SpaceConfig.objects.count() == config_count


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True, ENABLE_GLOBAL_TENANT_SPACE_CREATE=True)
def test_create_global_space_rejected_without_identity_verification():
    """开关打开但未完成可信应用与用户核验时仍拒绝创建。"""
    with pytest.raises(PermissionDenied):
        create_space(
            build_space_data("global-unverified", "global_app", tenant_id="system", tenant_mode="global"),
            create_type="API",
            operator="admin",
            global_identity_verified=False,
        )
    assert not Space.objects.filter(name="global-unverified").exists()


@pytest.mark.django_db
def test_create_space_quota_failure_leaves_no_residue(monkeypatch):
    """服务层复核配额失败时不写入空间与初始配置。"""
    monkeypatch.setattr(SpaceManager, "MAX_SPACE_NUM_PER_APP", 1)
    app_code = "service_quota_app"
    create_space(
        build_space_data("service-quota-first", app_code),
        create_type="WEB",
        operator="alice",
    )
    space_count = Space.objects.count()
    config_count = SpaceConfig.objects.count()
    with pytest.raises(serializers.ValidationError):
        create_space(
            build_space_data("service-quota-second", app_code),
            create_type="WEB",
            operator="alice",
        )
    assert Space.objects.count() == space_count
    assert SpaceConfig.objects.count() == config_count
    assert not Space.objects.filter(name="service-quota-second").exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_create_space_only_one_succeeds_for_last_quota(monkeypatch):
    """同应用并发争最后一个名额时仅一次创建成功。"""
    monkeypatch.setattr(SpaceManager, "MAX_SPACE_NUM_PER_APP", 1)
    app_code = "service_concurrent_app"
    results = []
    barrier = threading.Barrier(2)
    result_lock = threading.Lock()

    def worker(index: int) -> None:
        try:
            barrier.wait(timeout=10)
            create_space(
                build_space_data(f"service-concurrent-{index}", app_code),
                create_type="API",
                operator="alice",
            )
            outcome = "ok"
        except serializers.ValidationError:
            outcome = "quota"
        except Exception as exc:  # noqa: BLE001 记录线程内非预期异常便于诊断
            outcome = f"error:{type(exc).__name__}:{exc}"
        finally:
            connections.close_all()
        with result_lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(results) == ["ok", "quota"], results
    assert Space.objects.filter(app_code=app_code).count() == 1
