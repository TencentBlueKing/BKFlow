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

按主键批次回填租户归属，独立全表核验，不输出原始票据。
"""

import hashlib
import json
import logging
from collections import Counter, defaultdict
from contextlib import nullcontext

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from bkflow.contrib.init_tenant.attribution import export_mapping, load_mapping, valid_tenant
from bkflow.statistics.conf import StatisticsSettings

logger = logging.getLogger(__name__)
EMPTY = Q(tenant_id__isnull=True) | Q(tenant_id="")


def batches(queryset, size, cursor=None):
    """从头核验时包括空字符串、零及负数主键，游标只供回填续跑。"""
    while True:
        qs = queryset if cursor is None else queryset.filter(pk__gt=cursor)
        rows = list(qs.order_by("pk")[:size])
        if not rows:
            return
        cursor = rows[-1].pk
        yield rows


def config_space(config):
    """兼容历史周期配置中的数字字符串，拒绝布尔值与非法空间。"""
    if not isinstance(config, dict):
        return None
    value = config.get("space_id")
    if isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    return value if type(value) is int and value > 0 else None


def space_owners(ids):
    """有效 single 有固定归属，global 仅标明可容纳已归属资源。"""
    from bkflow.space.models import Space

    single, shared = {}, set()
    for pk, mode, tenant in Space.objects.filter(pk__in=ids, is_deleted=False).values_list(
        "pk", "tenant_mode", "tenant_id"
    ):
        if mode == "single" and valid_tenant(tenant):
            single[pk] = tenant
        elif mode == "global" and tenant == "system":
            shared.add(pk)
    return single, shared


def attributed(space_id, value, owners):
    """global 的归属永远取资源自身。"""
    single, shared = owners
    return valid_tenant(value) and (space_id in shared or single.get(space_id) == value)


class Command(BaseCommand):
    help = "预览或回填已核实的租户归属，默认不写入。"

    def add_arguments(self, parser):
        parser.add_argument("--module", required=True, choices=("interface", "engine"))
        parser.add_argument("--apply", action="store_true", help="实际写入，执行前先停写")
        parser.add_argument("--batch-size", type=int, default=500)
        parser.add_argument("--start-id", type=int, default=0)
        parser.add_argument("--start-token-id", default="")
        parser.add_argument("--mapping", help="引擎映射文件路径")
        parser.add_argument("--export-engine", help="在 Interface 上按引擎 code 导出已核实的映射到 --mapping")
        parser.add_argument(
            "--reset-unattributed-summaries", action="store_true", help="先重算和对账，成功后清理空汇总"
        )
        parser.add_argument("--verify-ready", action="store_true", help="独立全量核验，禁止部分游标和写入")

    def handle(self, *args, **options):
        self.module = options["module"]
        if settings.BKFLOW_MODULE.type != self.module:
            raise CommandError("--module 与当前进程模块不一致")
        self.apply = options["apply"]
        self.size = options["batch_size"]
        self.start = options["start_id"] or None
        self.token_start = options["start_token_id"] or None
        self.db = StatisticsSettings.get_db_alias()
        self.engine = StatisticsSettings.get_engine_id()
        self.counts = Counter()
        verify = options["verify_ready"]
        reset = options["reset_unattributed_summaries"]
        if self.size <= 0 or options["start_id"] < 0:
            raise CommandError("批次应为正整数，游标不得为负")
        if verify and (self.apply or reset or self.start or self.token_start or options["export_engine"]):
            raise CommandError("--verify-ready 必须独立进行全量只读核验")
        if verify and settings.ENABLE_LEGACY_SINGLE_TOKEN_COMPAT:
            raise CommandError("收紧前必须关闭 ENABLE_LEGACY_SINGLE_TOKEN_COMPAT")
        if options["export_engine"]:
            if self.module != "interface" or self.apply or reset or not options["mapping"]:
                raise CommandError("导出仅允许 Interface 使用 --export-engine 和 --mapping")
            self.stdout.write(json.dumps(export_mapping(options["export_engine"], options["mapping"])))
            return
        if self.module == "engine":
            if not options["mapping"] or reset or self.token_start:
                raise CommandError("Engine 需要 --mapping 且不能操作票据或重置汇总")
            self.owners = load_mapping(options["mapping"], require_verified=self.apply or verify)
        elif options["mapping"]:
            raise CommandError("Interface 回填从空间表核实归属，不接受外部映射")
        if verify:
            self._verify_ready()
            return
        if self.module == "interface":
            self._templates()
            self._tokens()
        else:
            self._tasks()
            self._periodic()
        self._statistics()
        if reset:
            from bkflow.statistics.rebuild import rebuild_unattributed

            self.counts.update(rebuild_unattributed(self.apply))
        self.stdout.write(json.dumps({"module": self.module, "applied": self.apply, **self.counts}, ensure_ascii=False))
        if not self.apply:
            self.stdout.write("DRY RUN: 未修改数据")

    def _write(self, model, groups, key, *, db="default", empty=EMPTY):
        """已核实的空值才写入，按实际更新行数计数。"""
        self.counts[key] += 0
        for tenant, ids in groups.items():
            if not self.apply:
                self.counts[key] += len(ids)
                continue
            with transaction.atomic(using=db):
                qs = model._base_manager.using(db).filter(empty, pk__in=ids)
                self.counts[key] += qs.update(tenant_id=tenant)

    def _templates(self):
        from bkflow.template.models import Template

        self.counts["templates_updated"] = 0
        qs = Template._base_manager.only("pk", "space_id", "tenant_id")
        for rows in batches(qs, self.size, self.start):
            owners = space_owners({row.space_id for row in rows})
            self.counts["templates_scanned"] += len(rows)
            groups = defaultdict(list)
            for row in rows:
                if row.tenant_id in (None, ""):
                    owner = owners[0].get(row.space_id)
                    if owner:
                        groups[owner].append(row.pk)
                    else:
                        self.counts["global_or_unknown_skipped"] += 1
                elif not attributed(row.space_id, row.tenant_id, owners):
                    self.counts["conflicts"] += 1
            self._write(Template, groups, "templates_updated")

    def _tokens(self):
        """在同一事务内锁定并复核票据，保留脱敏授权快照后再移除失效票据。"""
        from bkflow.permission.models import InvalidatedTokenRecord, Token

        self.counts.update(tokens_updated=0, tokens_invalidated=0, tokens_would_invalidate=0)
        for batch in batches(Token.objects.only("token"), self.size, self.token_start):
            with transaction.atomic() if self.apply else nullcontext():
                qs = Token.objects.filter(pk__in=[item.pk for item in batch]).order_by("pk")
                if self.apply:
                    qs = qs.select_for_update()
                tokens = list(qs.prefetch_related("grants"))
                owners = space_owners({item.space_id for item in tokens})
                groups, invalid, archive = defaultdict(list), [], []
                self.counts["tokens_scanned"] += len(tokens)
                for token in tokens:
                    if attributed(token.space_id, token.tenant_id, owners):
                        continue
                    owner = owners[0].get(token.space_id)
                    if token.tenant_id is None and owner and not token.has_expired() and token.get_grants():
                        groups[owner].append(token.pk)
                        continue
                    invalid.append(token.pk)
                    if not self.apply:
                        continue
                    reason = "invalid_legacy_token" if token.tenant_id is None else "unverified_attribution"
                    archive.append(
                        InvalidatedTokenRecord(
                            token_hash=hashlib.sha256(token.pk.encode()).hexdigest(),
                            space_id=token.space_id,
                            user=token.user,
                            original_tenant=token.tenant_id,
                            expired_time=token.expired_time,
                            reason=reason,
                            grants=[
                                {
                                    "resource_type": g.resource_type,
                                    "resource_id": g.resource_id,
                                    "permission_type": g.permission_type,
                                }
                                for g in token.grants.all()
                            ],
                        )
                    )
                self._write(Token, groups, "tokens_updated", empty=Q(tenant_id__isnull=True))
                if not self.apply:
                    self.counts["tokens_would_invalidate"] += len(invalid)
                elif invalid:
                    InvalidatedTokenRecord.objects.bulk_create(archive)
                    _, deleted = Token.objects.filter(pk__in=invalid).delete()
                    self.counts["tokens_invalidated"] += deleted.get(Token._meta.label, 0)
                    logger.warning("Archived invalid tenant tokens: count=%s", len(archive))

    def _tasks(self):
        from bkflow.task.models import TaskInstance

        self.counts["tasks_updated"] = 0
        qs = TaskInstance._base_manager.only("pk", "space_id", "tenant_id")
        for rows in batches(qs, self.size, self.start):
            self.counts["tasks_scanned"] += len(rows)
            groups = defaultdict(list)
            for row in rows:
                if attributed(row.space_id, row.tenant_id, self.owners):
                    continue
                owner = self.owners[0].get(row.space_id)
                if owner and row.tenant_id in (None, "", "default"):
                    groups[owner].append(row.pk)
                else:
                    self.counts["conflicts"] += 1
            self._write(TaskInstance, groups, "tasks_updated", empty=EMPTY | Q(tenant_id="default"))

    def _periodic(self):
        from bkflow.task.models import PeriodicTask

        self.counts["periodic_configs_updated"] = 0
        qs = PeriodicTask._base_manager.only("pk", "config")
        for batch in batches(qs, self.size, self.start):
            with transaction.atomic() if self.apply else nullcontext():
                if self.apply:
                    batch = qs.select_for_update().filter(pk__in=[row.pk for row in batch]).order_by("pk")
                for row in batch:
                    self.counts["periodic_scanned"] += 1
                    config = row.config if isinstance(row.config, dict) else {}
                    space_id = config_space(config)
                    value = config.get("tenant_id")
                    if attributed(space_id, value, self.owners):
                        continue
                    tenant = self.owners[0].get(space_id)
                    if not tenant or value not in (None, "", "default"):
                        self.counts["periodic_conflicts"] += 1
                        continue
                    state = {None: "null", "": "empty", "default": "default"}[value]
                    if self.apply:
                        row.config = {**config, "tenant_id": tenant}
                        row.save(update_fields=["config"])
                    self.counts["periodic_configs_updated"] += 1
                    self.counts["periodic_" + (state if "tenant_id" in config else "missing_key")] += 1

    def _sources(self, rows, *, preview=False):
        """按来源 ID 批量加载真实空间及租户，预演仅推算本次游标覆盖的更新。"""
        if self.module == "interface":
            from bkflow.template.models import Template as Source

            ids = {r.template_id for r in rows}
            missing = (None, "")
        else:
            from bkflow.task.models import TaskInstance as Source

            ids = {r.task_id for r in rows}
            missing = (None, "", "default")
        sources = list(Source._base_manager.filter(pk__in=ids).values_list("pk", "space_id", "tenant_id"))
        owners = space_owners({r[1] for r in sources}) if self.module == "interface" else self.owners
        result = {}
        for pk, space_id, tenant in sources:
            if not attributed(space_id, tenant, owners) and preview and (self.start is None or pk > self.start):
                if tenant in missing:
                    tenant = owners[0].get(space_id)
            if attributed(space_id, tenant, owners):
                result[pk] = (space_id, tenant)
        return result

    def _statistics(self):
        from bkflow.statistics.models import (
            TaskflowExecutedNodeStatistics,
            TaskflowStatistics,
            TemplateNodeStatistics,
            TemplateStatistics,
        )

        self.counts["statistics_conflicts"] = 0
        if self.module == "interface":
            specs = [
                (TemplateStatistics, "template_stats_updated"),
                (TemplateNodeStatistics, "template_node_stats_updated"),
            ]
            field = "template_id"
        else:
            specs = [
                (TaskflowStatistics, "task_stats_updated"),
                (TaskflowExecutedNodeStatistics, "task_node_stats_updated"),
            ]
            field = "task_id"
        for model, key in specs:
            self.counts[key] = 0
            qs = model.objects.using(self.db).only("pk", field, "space_id", "tenant_id")
            if self.module == "engine":
                qs = qs.filter(engine_id=self.engine)
            for rows in batches(qs, self.size, self.start):
                sources = self._sources(rows, preview=not self.apply)
                groups = defaultdict(list)
                for row in rows:
                    source = sources.get(getattr(row, field))
                    if not source or source[0] != row.space_id:
                        self.counts["statistics_conflicts"] += 1
                    elif row.tenant_id in (None, ""):
                        groups[source[1]].append(row.pk)
                    elif row.tenant_id != source[1]:
                        self.counts["statistics_conflicts"] += 1
                self._write(model, groups, key, db=self.db)

    def _verify_ready(self):
        """独立扫描全部行，不使用回填计数、映射筛选或断点游标。"""
        from bkflow.statistics.models import (
            DailyStatisticsSummary,
            PluginExecutionSummary,
            TaskflowExecutedNodeStatistics,
            TaskflowStatistics,
            TemplateNodeStatistics,
            TemplateStatistics,
        )

        errors = Counter()
        if self.module == "interface":
            from bkflow.admin.models import ModuleInfo, ModuleType
            from bkflow.permission.models import Token
            from bkflow.template.models import Template

            local = (Template, Token)
            routes = dict(ModuleInfo.objects.filter(type=ModuleType.TASK.value).values_list("space_id", "code"))
        else:
            from bkflow.task.models import PeriodicTask, TaskInstance

            local = (TaskInstance,)
            for config in PeriodicTask._base_manager.values_list("config", flat=True).iterator(chunk_size=self.size):
                space_id = config_space(config)
                if not space_id or not attributed(space_id, config.get("tenant_id"), self.owners):
                    errors["PeriodicTask"] += 1
        template_stats = (TemplateStatistics, TemplateNodeStatistics)
        task_stats = (TaskflowStatistics, TaskflowExecutedNodeStatistics)
        stats = template_stats + task_stats + (DailyStatisticsSummary, PluginExecutionSummary)
        for model in local + stats:
            qs = model._base_manager.all()
            if model in stats:
                qs = qs.using(self.db)
            fields = ["pk", "tenant_id", "space_id"]
            if model in task_stats:
                fields.extend(["task_id", "engine_id"])
            if model in template_stats:
                fields.append("template_id")
            for rows in batches(qs.only(*fields), self.size):
                interface = self.module == "interface"
                owners = space_owners({r.space_id for r in rows}) if interface else self.owners
                sources = {}
                if interface and model in template_stats:
                    sources = self._sources(rows)
                if not interface and model in task_stats:
                    sources = self._sources([r for r in rows if r.engine_id == self.engine])
                for row in rows:
                    valid = valid_tenant(row.tenant_id) and row.space_id > 0
                    if interface or model in local:
                        valid = valid and attributed(row.space_id, row.tenant_id, owners)
                    if model in task_stats:
                        valid = valid and bool(row.engine_id) and row.engine_id.strip() == row.engine_id
                        if interface:
                            valid = valid and row.engine_id == routes.get(row.space_id, routes.get(0))
                        elif row.engine_id == self.engine:
                            valid = valid and sources.get(row.task_id) == (row.space_id, row.tenant_id)
                    if interface and model in template_stats:
                        valid = valid and sources.get(row.template_id) == (row.space_id, row.tenant_id)
                    if not valid:
                        errors[model.__name__] += 1
        if errors:
            raise CommandError(f"归属核验未通过: {json.dumps(errors)}")
        self.stdout.write(f"READY: {self.module} 全量核验通过，其他模块及引擎仍需分别核验")
