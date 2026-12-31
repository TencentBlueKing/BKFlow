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

import calendar
import logging
from datetime import date, timedelta

from bamboo_engine import states as bamboo_states
from celery import shared_task
from django.db.models import Avg, Count, Max, Q

from bkflow.statistics.conf import StatisticsSettings, date_to_datetime_range
from bkflow.statistics.models import (
    DailyStatisticsSummary,
    PluginExecutionSummary,
    TaskflowExecutedNodeStatistics,
    TaskflowStatistics,
    TemplateStatistics,
)

logger = logging.getLogger("celery")


@shared_task(bind=True, ignore_result=True)
def generate_daily_summary_task(self, target_date: str = None):
    """按天汇总各空间的任务和节点执行统计，默认汇总前一天的数据"""
    if not StatisticsSettings.is_enabled():
        return

    if target_date:
        summary_date = date.fromisoformat(target_date)
    else:
        summary_date = date.today() - timedelta(days=1)

    try:
        _generate_daily_summary(summary_date)
        logger.info(f"[daily_summary] date={summary_date} generated successfully")
    except Exception as e:
        logger.exception(f"[daily_summary] date={summary_date} error: {e}")


def _generate_daily_summary(summary_date: date):
    summaries = DailyStatisticsSummary.objects.using(StatisticsSettings.get_db_alias())
    for key, values in daily_rows(summary_date):
        if values:
            summaries.update_or_create(**key, defaults=values)
        else:
            summaries.get_or_create(**key)


def daily_rows(summary_date: date):
    """按确定性范围顺序分配节点数，供日常汇总及历史重建共用。"""
    db_alias = StatisticsSettings.get_db_alias()
    day_start, day_end = date_to_datetime_range(summary_date)

    task_stats = (
        TaskflowStatistics.objects.using(db_alias)
        .filter(create_time__gte=day_start, create_time__lt=day_end)
        .values("space_id", "tenant_id", "scope_type", "scope_value")
        .annotate(
            task_created=Count("id"),
            task_finished=Count("id", filter=Q(is_finished=True)),
            task_success=Count("id", filter=Q(final_state=bamboo_states.FINISHED)),
            task_failed=Count("id", filter=Q(is_finished=True) & ~Q(final_state=bamboo_states.FINISHED)),
            task_revoked=Count("id", filter=Q(final_state=bamboo_states.REVOKED)),
            avg_elapsed=Avg("elapsed_time", filter=Q(elapsed_time__isnull=False)),
            max_elapsed=Max("elapsed_time"),
        )
        .order_by("space_id", "tenant_id", "scope_type", "scope_value")
    )

    node_stats_by_space = {}
    for ns in (
        TaskflowExecutedNodeStatistics.objects.using(db_alias)
        .filter(started_time__gte=day_start, started_time__lt=day_end, is_retry=False)
        .values("space_id", "tenant_id")
        .annotate(
            node_executed=Count("id"),
            node_success=Count("id", filter=Q(status=True)),
            node_failed=Count("id", filter=Q(status=False)),
        )
    ):
        node_stats_by_space[(ns["space_id"], ns["tenant_id"])] = ns

    def key(space, tenant, scope_type="", scope_value=""):
        return dict(date=summary_date, space_id=space, tenant_id=tenant, scope_type=scope_type, scope_value=scope_value)

    def nodes(counts):
        return {
            "node_executed_count": counts.get("node_executed", 0),
            "node_success_count": counts.get("node_success", 0),
            "node_failed_count": counts.get("node_failed", 0),
        }

    processed = set()
    for stat in task_stats:
        pair = (stat["space_id"], stat["tenant_id"])
        scope = (*pair, stat["scope_type"] or "", stat["scope_value"] or "")
        processed.add(scope)
        yield key(*scope), {
            "task_created_count": stat["task_created"],
            "task_finished_count": stat["task_finished"],
            "task_success_count": stat["task_success"],
            "task_failed_count": stat["task_failed"],
            "task_revoked_count": stat["task_revoked"],
            "avg_task_elapsed_time": stat["avg_elapsed"] or 0,
            "max_task_elapsed_time": stat["max_elapsed"] or 0,
            **nodes(node_stats_by_space.pop(pair, {})),
        }

    # 跨日运行时，即使当天没有创建任务也要统计节点。
    for pair, counts in node_stats_by_space.items():
        processed.add((*pair, "", ""))
        yield key(*pair), nodes(counts)

    active_spaces = (
        TemplateStatistics.objects.using(db_alias)
        .values_list("space_id", "tenant_id", "scope_type", "scope_value")
        .distinct()
    )
    for scope in active_spaces:
        if scope not in processed:
            yield key(*scope), {}


@shared_task(bind=True, ignore_result=True)
def generate_plugin_summary_task(self, period_type: str = "day", target_date: str = None):
    """按指定周期（day/week/month）汇总各插件的执行次数、成功率和耗时"""
    if not StatisticsSettings.is_enabled():
        return

    if target_date:
        period_start = date.fromisoformat(target_date)
    else:
        period_start = date.today() - timedelta(days=1)

    try:
        period_start = period_boundary(period_type, period_start)
        _generate_plugin_summary(period_type, period_start)
        logger.info(f"[plugin_summary] {period_type}={period_start} generated successfully")
    except Exception as e:
        logger.exception(f"[plugin_summary] {period_type}={period_start} error: {e}")


def period_boundary(period_type, day):
    """自然周从星期一开始。"""
    if period_type == "week":
        return day - timedelta(days=day.weekday())
    if period_type == "month":
        return day.replace(day=1)
    if period_type == "day":
        return day
    raise ValueError(f"未知插件周期 {period_type}")


def _generate_plugin_summary(period_type: str, period_start: date):
    summaries = PluginExecutionSummary.objects.using(StatisticsSettings.get_db_alias())
    for key, values in plugin_rows(period_type, period_start):
        summaries.update_or_create(**key, defaults=values)


def plugin_rows(period_type, period_start):
    """按自然月天数汇总，包含闰日。"""
    db_alias = StatisticsSettings.get_db_alias()
    days = {"day": 1, "week": 7, "month": calendar.monthrange(period_start.year, period_start.month)[1]}
    period_end_date = period_start + timedelta(days=days[period_type])
    range_start, _ = date_to_datetime_range(period_start)
    _, range_end = date_to_datetime_range(period_end_date - timedelta(days=1))

    node_stats = (
        TaskflowExecutedNodeStatistics.objects.using(db_alias)
        .filter(started_time__gte=range_start, started_time__lt=range_end, is_retry=False)
        .values("space_id", "tenant_id", "plugin_source", "component_code", "version", "plugin_type")
        .annotate(
            execution=Count("id"),
            success=Count("id", filter=Q(status=True)),
            failed=Count("id", filter=Q(status=False)),
            avg_elapsed=Avg("elapsed_time", filter=Q(elapsed_time__isnull=False)),
            max_elapsed=Max("elapsed_time"),
        )
    )

    for stat in node_stats:
        yield {
            "period_type": period_type,
            "period_start": period_start,
            "space_id": stat["space_id"],
            "tenant_id": stat["tenant_id"],
            "plugin_source": stat["plugin_source"],
            "component_code": stat["component_code"],
            "version": stat["version"],
        }, {
            "plugin_type": stat["plugin_type"],
            "execution_count": stat["execution"],
            "success_count": stat["success"],
            "failed_count": stat["failed"],
            "avg_elapsed_time": stat["avg_elapsed"] or 0,
            "max_elapsed_time": stat["max_elapsed"] or 0,
        }


@shared_task(bind=True, ignore_result=True)
def clean_expired_statistics_task(self):
    """清理过期统计数据，明细和汇总分别按各自的保留天数清理"""
    if not StatisticsSettings.is_enabled():
        return

    detail_days = StatisticsSettings.get_detail_retention_days()
    summary_days = StatisticsSettings.get_summary_retention_days()
    db_alias = StatisticsSettings.get_db_alias()

    try:
        if detail_days > 0:
            detail_cutoff = date.today() - timedelta(days=detail_days)
            cutoff_start, _ = date_to_datetime_range(detail_cutoff)
            d1, _ = (
                TaskflowExecutedNodeStatistics.objects.using(db_alias).filter(started_time__lt=cutoff_start).delete()
            )
            d2, _ = TaskflowStatistics.objects.using(db_alias).filter(create_time__lt=cutoff_start).delete()
            logger.info(f"[clean_statistics] Detail cleaned: nodes={d1}, tasks={d2}")

        if summary_days > 0:
            summary_cutoff = date.today() - timedelta(days=summary_days)
            d3, _ = DailyStatisticsSummary.objects.using(db_alias).filter(date__lt=summary_cutoff).delete()
            d4, _ = PluginExecutionSummary.objects.using(db_alias).filter(period_start__lt=summary_cutoff).delete()
            logger.info(f"[clean_statistics] Summary cleaned: daily={d3}, plugin={d4}")
    except Exception as e:
        logger.exception(f"[clean_statistics] error: {e}")
