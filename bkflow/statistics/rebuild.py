# -*- coding: utf-8 -*-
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

from collections import Counter, defaultdict
from datetime import datetime

from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import Max, Min, Q
from django.utils import timezone

from bkflow.contrib.init_tenant.attribution import valid_tenant
from bkflow.statistics.conf import StatisticsSettings
from bkflow.statistics.models import (
    DailyStatisticsSummary,
    PluginExecutionSummary,
    TaskflowExecutedNodeStatistics,
    TaskflowStatistics,
)
from bkflow.statistics.tasks.summary_tasks import daily_rows, plugin_rows

UNATTRIBUTED = Q(tenant_id__isnull=True) | Q(tenant_id="")


def history_bounds():
    """使用实际明细和历史汇总的首尾日期，不依赖数据库时区函数。"""
    db = StatisticsSettings.get_db_alias()
    dates = []
    for model, column in (
        (TaskflowStatistics, "create_time"),
        (TaskflowExecutedNodeStatistics, "started_time"),
        (DailyStatisticsSummary, "date"),
        (PluginExecutionSummary, "period_start"),
    ):
        bounds = model.objects.using(db).aggregate(first=Min(column), last=Max(column))
        for value in bounds.values():
            if isinstance(value, datetime):
                value = timezone.localdate(value) if timezone.is_aware(value) else value.date()
            if value:
                dates.append(value)
    return (min(dates), max(dates)) if dates else (None, None)


def _totals(rows):
    """历史日报的节点只按空间归集，任务按范围，插件按来源、编码和版本。"""
    totals = defaultdict(Counter)
    for row in rows:
        space = row["space_id"]
        if "component_code" in row:
            group = (space, row["plugin_source"], row["component_code"], row["version"])
        else:
            group = (space, row["scope_type"], row["scope_value"])
        totals.setdefault(group, Counter())  # 也保留零值记录的归属核验
        for name, value in row.items():
            if name.endswith("_count"):
                totals[(space,) if name.startswith("node_") else group][name] += value
    return totals


def _check_coverage(original, proposed, label):
    """要求重建覆盖旧统计量。已有归属行也要逐租户核对，避免部分明细覆盖完整汇总。"""
    totals = _totals(proposed)
    for group, counts in _totals(original).items():
        if group not in totals or any(totals[group][field] < value for field, value in counts.items()):
            raise CommandError(f"{label} 空间 {group[0]} 缺少完整明细，已停止清理")
        for field in ("execution_count", "task_created_count", "node_executed_count"):
            if counts[field] and totals[group][field] != counts[field]:
                raise CommandError(f"{label} 空间 {group[0]} 的 {field} 对账不一致")


def _rebuild_period(qs, rows, apply, label):
    """只替换受影响空间的空归属行，写入后再次按租户、范围、插件逐项核对。"""
    current = qs.select_for_update() if apply else qs
    old = list(current.filter(UNATTRIBUTED).values())
    spaces = {item["space_id"] for item in old}
    proposed = [(key, values) for key, values in rows if key["space_id"] in spaces]
    if any(not valid_tenant(key["tenant_id"]) for key, _ in proposed):
        raise CommandError(f"{label} 存在未归属明细，先回填并核对来源")
    result = [dict(key, **values) for key, values in proposed]
    _check_coverage(old, result, label)
    existing = current.filter(space_id__in=spaces).exclude(UNATTRIBUTED)
    by_tenant = defaultdict(list)
    for item in existing.values():
        by_tenant[item["tenant_id"]].append(item)
    for tenant, items in by_tenant.items():
        _check_coverage(items, [item for item in result if item["tenant_id"] == tenant], label)
    if apply:
        for key, values in proposed:
            qs.update_or_create(**key, defaults=values)
        for key, values in proposed:
            row = qs.get(**key)
            if any(getattr(row, field) != value for field, value in values.items() if field.endswith("_count")):
                raise CommandError(f"{label} 租户汇总写入对账失败")
        deleted, _ = qs.filter(UNATTRIBUTED, pk__in=[item["id"] for item in old]).delete()
        if deleted != len(old):
            raise CommandError(f"{label} 旧汇总数量变化，已回滚")
    return len(old)


def rebuild_unattributed(apply):
    """所有受影响的历史日、周、月在统计库同一事务内重建，任一失败则保留原记录。"""
    db = StatisticsSettings.get_db_alias()
    daily = DailyStatisticsSummary.objects.using(db)
    plugins = PluginExecutionSummary.objects.using(db)
    count = 0
    with transaction.atomic(using=db):
        dates = list(daily.filter(UNATTRIBUTED).order_by("date").values_list("date", flat=True).distinct())
        periods = list(
            plugins.filter(UNATTRIBUTED)
            .order_by("period_type", "period_start")
            .values_list("period_type", "period_start")
            .distinct()
        )
        for day in dates:
            count += _rebuild_period(daily.filter(date=day), daily_rows(day), apply, f"daily {day}")
        for kind, day in periods:
            if kind not in ("day", "week", "month"):
                raise CommandError(f"无法重建未知周期 {kind}")
            qs = plugins.filter(period_type=kind, period_start=day)
            count += _rebuild_period(qs, plugin_rows(kind, day), apply, f"{kind} {day}")
    return {
        "summary_periods": len(dates) + len(periods),
        "summaries_deleted" if apply else "summaries_would_delete": count,
    }
