"""Engine 回填命令的周期配置缺键、统计明细与幂等测试。"""

import io
import json

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone

from bkflow.statistics.conf import StatisticsSettings
from bkflow.statistics.models import TaskflowExecutedNodeStatistics, TaskflowStatistics
from bkflow.task.models import PeriodicTask, TaskInstance
from bkflow.utils.pipeline import build_default_pipeline_tree


def _run(**kwargs):
    out = io.StringIO()
    call_command("backfill_tenant_attribution", stdout=out, **kwargs)
    return json.loads(out.getvalue().splitlines()[0]), out.getvalue()


@pytest.mark.django_db
@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_engine_backfill_handles_missing_periodic_key_and_task_statistics(signed_mapping):
    """核对任务与周期回填，可重跑且不会碰其他引擎。"""
    mapping_file = signed_mapping({"100": "test"})
    engine = StatisticsSettings.get_engine_id()
    task = TaskInstance.objects.create_instance(
        space_id=100, tenant_id="default", pipeline_tree=build_default_pipeline_tree()
    )
    periodic = PeriodicTask.objects.create(
        name="p", template_id=1, trigger_id=1, config={"space_id": 100}, extra_info={}
    )
    now = timezone.now()
    task_stat = TaskflowStatistics.objects.create(task_id=task.id, engine_id=engine, space_id=100, create_time=now)
    node_stat = TaskflowExecutedNodeStatistics.objects.create(
        task_id=task.id, engine_id=engine, space_id=100, component_code="bk_http", node_id="n1", started_time=now
    )

    counts, _ = _run(module="engine", mapping=str(mapping_file))
    assert counts["tasks_updated"] == 1
    assert counts["periodic_configs_updated"] == 1
    assert counts["periodic_missing_key"] == 1
    assert counts["task_stats_updated"] == 1
    assert counts["task_node_stats_updated"] == 1

    counts, _ = _run(module="engine", apply=True, mapping=str(mapping_file))
    assert counts["tasks_updated"] == 1
    assert counts["periodic_configs_updated"] == 1
    periodic.refresh_from_db()
    assert periodic.config == {"space_id": 100, "tenant_id": "test"}
    task_stat.refresh_from_db()
    node_stat.refresh_from_db()
    assert task_stat.tenant_id == "test"
    assert node_stat.tenant_id == "test"

    counts, _ = _run(module="engine", apply=True, mapping=str(mapping_file))
    assert counts["tasks_updated"] == 0
    assert counts["periodic_configs_updated"] == 0


@pytest.mark.django_db
def test_refuse_unverified_and_foreign_mapping(tmp_path, signed_mapping):
    """两个入口都禁止用手写或其他引擎的清单写入。"""
    plain = tmp_path / "manual.json"
    plain.write_text('{"100":"test"}', encoding="utf-8")
    for path in (str(plain), signed_mapping({"100": "test"}, engine="other-engine")):
        for command in ("backfill_tenant_ids", "backfill_tenant_attribution"):
            with pytest.raises(CommandError):
                call_command(command, module="engine", mapping=path, apply=True)


@pytest.mark.django_db
@override_settings(ENABLE_LEGACY_SINGLE_TOKEN_COMPAT=False)
def test_engine_checks_all_tasks_and_periodic_config(signed_mapping):
    """未映射记录和遗漏租户的 global 任务都必须阻止收紧。"""
    mapping = signed_mapping({"100": "default"}, shared=[200])
    task = TaskInstance.objects.create_instance(space_id=200, tenant_id="", pipeline_tree=build_default_pipeline_tree())
    args = dict(module="engine", mapping=mapping)
    _run(apply=True, **args)
    task.refresh_from_db()
    assert not task.tenant_id
    with pytest.raises(CommandError, match="TaskInstance"):
        _run(verify_ready=True, **args)
    TaskInstance._base_manager.filter(pk=task.pk).update(tenant_id="test")
    call_command("backfill_tenant_attribution", verify_ready=True, **args)
    PeriodicTask.objects.create(name="p", template_id=1, trigger_id=1, config={"space_id": 300}, extra_info={})
    with pytest.raises(CommandError, match="PeriodicTask"):
        _run(verify_ready=True, **args)


@pytest.mark.django_db
def test_engine_statistics_with_same_task_id(signed_mapping):
    """同号任务的采集和回填均需保留另一引擎的任务及节点统计。"""
    from bkflow.statistics.collectors.task_collector import TaskStatisticsCollector

    task = TaskInstance.objects.create_instance(
        space_id=100, tenant_id="test", pipeline_tree=build_default_pipeline_tree()
    )
    foreign = dict(engine_id="foreign", space_id=200, task_id=task.pk)
    stat = TaskflowStatistics.objects.create(**foreign, create_time=timezone.now())
    node = TaskflowExecutedNodeStatistics.objects.create(
        **foreign, started_time=timezone.now(), component_code="x", node_id="n"
    )
    _run(module="engine", mapping=signed_mapping({"100": "test"}), apply=True)
    assert TaskStatisticsCollector(task_id=task.pk).collect_on_create()
    assert TaskflowStatistics.objects.filter(task_id=task.pk).count() == 2
    for row in (stat, node):
        row.refresh_from_db()
        assert (row.engine_id, row.space_id, row.tenant_id) == ("foreign", 200, None)
