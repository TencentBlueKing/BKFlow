"""真实旧表升级演练，确认加租户列不改变旧插件及授权。"""

import pytest
from django.db import IntegrityError, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import override_settings
from django.utils import timezone

from bkflow.bk_plugin.models import BKPlugin, BKPluginAuthorization
from bkflow.bk_plugin.serializer import BKPluginSerializer
from tests.interface.bk_plugin.test_tenant_catalog import remote


def migrate_to(target):
    executor = MigrationExecutor(connection)
    executor.migrate([target])
    return executor.loader.project_state([target]).apps


@pytest.mark.django_db(transaction=True)
def test_existing_catalog_survives_migration_and_single_mode():
    """旧记录完整保留，单租户直接可用；多租户重同步后才确定归属。"""
    latest = ("bk_plugin", "0004_alter_bkpluginauthorization_code")
    try:
        apps = migrate_to(("bk_plugin", "0001_initial"))
        old = apps.get_model("bk_plugin", "BKPlugin").objects.create(
            code="old-plugin", name="旧插件", tag=1, managers=["admin"], extra_info={"old": True}
        )
        apps.get_model("bk_plugin", "BKPluginAuthorization").objects.create(code=old.pk, status=1)
        migrate_to(latest)
        plugin = BKPlugin.objects.get(code=old.pk)
        assert plugin.name == "旧插件" and plugin.tenant_id == ""
        assert plugin.managers == ["admin"] and plugin.extra_info == {"old": True}
        assert BKPluginAuthorization.objects.get(code=old.pk).status == 1
        with override_settings(ENABLE_MULTI_TENANT_MODE=False):
            assert BKPlugin.objects.for_space(None).filter(code=old.pk).exists()
            assert "tenant_id" not in BKPluginSerializer(plugin).data
        with override_settings(ENABLE_MULTI_TENANT_MODE=True):
            BKPlugin.objects.sync_bk_plugins({old.pk: remote(old.pk)}, tenant_id="a")
        plugin.refresh_from_db()
        assert plugin.tenant_id == "a"
        assert BKPluginAuthorization.objects.get(code=old.pk).status == 1
    finally:
        migrate_to(latest)


@pytest.mark.django_db(transaction=True)
def test_deduplicate_and_unique_code_migration():
    """历史重复授权记录在加唯一约束前自动去重，保留最新有效记录并禁止再写重复 code。"""
    latest = ("bk_plugin", "0004_alter_bkpluginauthorization_code")
    try:
        apps = migrate_to(("bk_plugin", "0002_bkplugin_tenant_id"))
        auth_model = apps.get_model("bk_plugin", "BKPluginAuthorization")
        older_time = timezone.now() - timezone.timedelta(hours=1)
        newer_time = timezone.now()
        auth_model.objects.create(
            code="dup_plugin",
            status=0,
            status_update_time=older_time,
            config={"white_list": ["1"]},
            status_updator="old_user",
        )
        auth_model.objects.create(
            code="dup_plugin",
            status=1,
            status_update_time=newer_time,
            config={"white_list": ["2"]},
            status_updator="new_user",
        )
        auth_model.objects.create(code="null_time_dup", status=0, status_update_time=None, status_updator="u1")
        auth_model.objects.create(code="null_time_dup", status=1, status_update_time=None, status_updator="u2")

        migrate_to(latest)

        kept = BKPluginAuthorization.objects.get(code="dup_plugin")
        assert kept.status == 1
        assert kept.white_list == ["2"]
        assert kept.status_updator == "new_user"

        kept_null = BKPluginAuthorization.objects.get(code="null_time_dup")
        assert kept_null.status == 1
        assert kept_null.status_updator == "u2"

        with pytest.raises(IntegrityError):
            BKPluginAuthorization.objects.create(code="dup_plugin", status=0)
    finally:
        migrate_to(latest)
