"""回填命令的幂等、空值、票据失效、周期配置与统计明细测试。"""

import hashlib
import io
import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone

from bkflow.admin.models import ModuleInfo, ModuleType
from bkflow.contrib.init_tenant.attribution import load_mapping
from bkflow.permission.grants import Grant
from bkflow.permission.models import InvalidatedTokenRecord, Token
from bkflow.permission.services import issue_token
from bkflow.space.models import Space
from bkflow.statistics.conf import StatisticsSettings, date_to_datetime_range
from bkflow.statistics.models import (
    DailyStatisticsSummary,
    PluginExecutionSummary,
    TaskflowExecutedNodeStatistics,
    TaskflowStatistics,
    TemplateNodeStatistics,
    TemplateStatistics,
)
from bkflow.template.models import Template


def _run(**kwargs):
    out = io.StringIO()
    call_command("backfill_tenant_attribution", stdout=out, **kwargs)
    return json.loads(out.getvalue().splitlines()[0]), out.getvalue()


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_interface_backfill_is_idempotent_and_skips_unverified_spaces():
    single = Space.objects.create(name="single", tenant_id="test", tenant_mode="single")
    empty = Space.objects.create(name="empty", tenant_id="test", tenant_mode="")
    global_space = Space.objects.create(name="global", tenant_id="system", tenant_mode="global")
    template_single = Template.objects.create(name="t1", space_id=single.id, snapshot_id=1)
    template_empty = Template.objects.create(name="t2", space_id=single.id, snapshot_id=2, tenant_id="")
    template_unknown = Template.objects.create(name="t3", space_id=empty.id, snapshot_id=3)
    template_global = Template.objects.create(name="t4", space_id=global_space.id, snapshot_id=4)

    counts, _ = _run(module="interface")
    assert counts["templates_updated"] == 2
    assert counts["global_or_unknown_skipped"] == 2
    assert Template.objects.get(pk=template_single.pk).tenant_id is None
    assert Template.objects.get(pk=template_empty.pk).tenant_id == ""

    counts, _ = _run(module="interface", apply=True)
    assert counts["templates_updated"] == 2
    template_single.refresh_from_db()
    template_empty.refresh_from_db()
    template_unknown.refresh_from_db()
    template_global.refresh_from_db()
    assert template_single.tenant_id == "test"
    assert template_empty.tenant_id == "test"
    assert template_unknown.tenant_id is None
    assert template_global.tenant_id is None

    counts, _ = _run(module="interface", apply=True)
    assert counts["templates_updated"] == 0


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_interface_backfill_tokens_invalidates_conflicts_and_supports_cursor():
    single = Space.objects.create(name="single", tenant_id="test", tenant_mode="single")
    global_space = Space.objects.create(name="global", tenant_id="system", tenant_mode="global")
    future = timezone.now() + timedelta(days=365)
    empty_token = Token.objects.create(
        token="tok_a", space_id=single.id, user="alice", expired_time=future, grant_set_hash="h"
    )
    Token.objects.filter(pk=empty_token.pk).update(tenant_id="")
    conflict = Token.objects.create(
        token="tok_b",
        space_id=single.id,
        tenant_id="other",
        user="alice",
        expired_time=future,
        grant_set_hash="h",
    )
    unproven = Token.objects.create(
        token="tok_c",
        space_id=global_space.id,
        user="alice",
        expired_time=future,
        grant_set_hash="h",
    )

    counts, output = _run(module="interface")
    assert counts["tokens_updated"] == 0
    assert counts["tokens_would_invalidate"] == 3
    assert "tok_a" not in output and "tok_c" not in output

    counts, output = _run(module="interface", apply=True)
    assert counts["tokens_updated"] == 0
    assert counts["tokens_invalidated"] == 3
    assert not Token.objects.filter(pk=empty_token.pk).exists()
    assert InvalidatedTokenRecord.objects.count() == 3
    assert all(len(record.token_hash) == 64 for record in InvalidatedTokenRecord.objects.all())
    assert not Token.objects.filter(pk=conflict.pk).exists()
    assert not Token.objects.filter(pk=unproven.pk).exists()
    assert "tok_a" not in output

    counts, _ = _run(module="interface", apply=True)
    assert counts["tokens_updated"] == 0
    assert counts["tokens_invalidated"] == 0


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_interface_backfill_statistics_from_template_tenant():
    space = Space.objects.create(name="single", tenant_id="test", tenant_mode="single")
    template = Template.objects.create(name="t", space_id=space.id, snapshot_id=1, tenant_id="test")
    stat = TemplateStatistics.objects.create(template_id=template.id, space_id=space.id, template_name="t")
    node = TemplateNodeStatistics.objects.create(
        component_code="bk_http", template_id=template.id, space_id=space.id, node_id="n1"
    )

    counts, _ = _run(module="interface", apply=True)
    assert counts["template_stats_updated"] == 1
    assert counts["template_node_stats_updated"] == 1
    stat.refresh_from_db()
    node.refresh_from_db()
    assert stat.tenant_id == "test"
    assert node.tenant_id == "test"


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True, ENABLE_LEGACY_SINGLE_TOKEN_COMPAT=False)
def test_null_token_only_and_invalid_grants_archived():
    """仅合法 NULL 票据可恢复，空串和空白即使授权完整也不能重新生效。"""
    space = Space.objects.create(name="single", tenant_id="system", tenant_mode="single")
    template = Template.objects.create(name="t", space_id=space.id, tenant_id="system", snapshot_id=1)
    grant = Grant("TEMPLATE", str(template.pk), "VIEW")
    for index, value in enumerate([None, "", "  ", "other"]):
        user = f"user{index}"
        token = issue_token(space.pk, user, [grant], 3600, False, tenant_id="system")
        Token.objects.filter(pk=token.pk).update(tenant_id=value)
        counts, output = _run(module="interface", apply=True)
        assert token.pk not in output
        assert counts["tokens_updated"] == int(value is None)
        valid = Token.verify(space.pk, user, "TEMPLATE", str(template.pk), "VIEW", token.pk, tenant_id="system")
        assert bool(valid) == (value is None)
        if value is not None:
            archive = InvalidatedTokenRecord.objects.get(token_hash=hashlib.sha256(token.pk.encode()).hexdigest())
            assert archive.grants[0]["resource_id"] == str(template.pk)
            assert archive.original_tenant == value


@pytest.mark.django_db
@override_settings(ENABLE_LEGACY_SINGLE_TOKEN_COMPAT=False)
def test_verification_is_full_scan_and_dry_run_predicts_parent():
    """断点不能参与验收，预演的父子回填与实写一致，统计空间冲突阻止通过。"""
    space = Space.objects.create(name="single", tenant_id="test", tenant_mode="single")
    template = Template.objects.create(name="t", space_id=space.pk, snapshot_id=1)
    stat = TemplateStatistics.objects.create(template_id=template.pk, space_id=space.pk)
    with pytest.raises(CommandError):
        _run(module="interface", verify_ready=True, start_id=template.pk)
    with pytest.raises(CommandError, match="Template"):
        _run(module="interface", verify_ready=True)
    for apply in (False, True):
        counts, _ = _run(module="interface", apply=apply)
        assert counts["template_stats_updated"] == 1 and not counts["statistics_conflicts"]
    call_command("backfill_tenant_attribution", module="interface", verify_ready=True)
    TemplateStatistics.objects.filter(pk=stat.pk).update(tenant_id=None, space_id=space.pk + 100)
    assert _run(module="interface", apply=True)[0]["statistics_conflicts"] == 1
    stat.refresh_from_db()
    assert stat.tenant_id is None
    with pytest.raises(CommandError, match="TemplateStatistics"):
        _run(module="interface", verify_ready=True)


@pytest.mark.django_db
def test_export_only_routes_selected_engine(tmp_path, settings):
    """导出按空间路由覆盖默认路由，global 仅列出空间标识。"""
    engine = StatisticsSettings.get_engine_id()
    settings.APP_INTERNAL_TOKEN = "test-key"
    single = Space.objects.create(name="a", tenant_mode="single", tenant_id="test")
    shared = Space.objects.create(name="b", tenant_mode="global", tenant_id="system")
    other = Space.objects.create(name="c", tenant_mode="single", tenant_id="other")
    for space_id, code in [(0, engine), (other.pk, "other-engine")]:
        ModuleInfo.objects.create(space_id=space_id, code=code, type=ModuleType.TASK.value, token="test-key")
    target = tmp_path / "mapping.json"
    _run(module="interface", export_engine=engine, mapping=str(target))
    assert load_mapping(target, require_verified=True) == ({single.pk: "test"}, {shared.pk})
    settings.APP_INTERNAL_TOKEN = "mismatched-key"
    with pytest.raises(CommandError):
        load_mapping(target, require_verified=True)


@pytest.mark.django_db
@override_settings(ENABLE_LEGACY_SINGLE_TOKEN_COMPAT=False)
def test_rebuild_old_summaries_transactionally():
    """完整历史与自然周、月可重建，缺明细时回滚前面已处理的日报。"""
    day = date(2024, 2, 1)
    daily = DailyStatisticsSummary.objects.create(space_id=100, date=day, task_created_count=1)
    for kind, start in [("day", day), ("week", date(2024, 1, 29)), ("month", day)]:
        PluginExecutionSummary.objects.create(
            period_type=kind, period_start=start, space_id=100, component_code="x", execution_count=1
        )
    when = date_to_datetime_range(day)[0]
    source = dict(space_id=100, engine_id="A", task_id=42, tenant_id="test")
    TaskflowStatistics.objects.create(create_time=when, **source)
    reset = dict(module="interface", reset_unattributed_summaries=True)
    with pytest.raises(CommandError, match="Summary"):
        _run(module="interface", verify_ready=True)
    with pytest.raises(CommandError):
        _run(apply=True, **reset)
    assert DailyStatisticsSummary.objects.get().pk == daily.pk
    node = dict(component_code="x", node_id="n", **source)
    TaskflowExecutedNodeStatistics.objects.create(started_time=when, **node)
    assert _run(**reset)[0]["summaries_would_delete"] == 4
    assert DailyStatisticsSummary.objects.get().tenant_id is None
    assert _run(apply=True, **reset)[0]["summaries_deleted"] == 4
    assert _run(apply=True, **reset)[0]["summaries_deleted"] == 0
    assert DailyStatisticsSummary.objects.get().tenant_id == "test"
    assert set(PluginExecutionSummary.objects.filter(tenant_id="test").values_list("period_type", flat=True)) == {
        "day",
        "week",
        "month",
    }
    for date_value in (date(2024, 2, 29), date(2024, 3, 1)):
        TaskflowExecutedNodeStatistics.objects.create(started_time=date_to_datetime_range(date_value)[0], **node)
    call_command("backfill_statistics", type="summary", stdout=io.StringIO())
    assert PluginExecutionSummary.objects.get(period_type="month", period_start=day).execution_count == 2
    assert DailyStatisticsSummary.objects.get(date=date(2024, 2, 29)).node_executed_count == 1
    with patch("bkflow.statistics.tasks.summary_tasks._generate_daily_summary", side_effect=ValueError("error")):
        with pytest.raises(CommandError):
            call_command("backfill_statistics", type="summary", date_start=str(day), date_end=str(day))
