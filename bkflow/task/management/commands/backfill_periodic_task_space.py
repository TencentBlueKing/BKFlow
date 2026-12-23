"""
回填历史周期任务缺失的 config.space_id。

旧数据无法仅凭任务本地字段推断空间，必须通过 Interface 查询模板归属。
默认只打印差异，确认后加 --apply 写入。
"""

from django.core.management.base import BaseCommand

from bkflow.contrib.api.collections.interface import InterfaceModuleClient
from bkflow.task.models import PeriodicTask


class Command(BaseCommand):
    help = "回填历史周期任务缺失的 config.space_id（默认 dry-run）"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="实际写入回填结果")
        parser.add_argument("--limit", type=int, default=0, help="最多处理多少条，0 表示不限制")

    def handle(self, *args, **options):
        apply = options["apply"]
        limit = options["limit"]
        client = InterfaceModuleClient()
        queryset = PeriodicTask.objects.all().order_by("id")
        if limit > 0:
            queryset = queryset[:limit]

        scanned = 0
        resolved = 0
        failed = 0
        for periodic_task in queryset.iterator():
            scanned += 1
            config = periodic_task.config or {}
            if config.get("space_id") not in (None, ""):
                continue
            result = client.get_template_data(template_id=periodic_task.template_id, data={})
            template_data = result.get("data") if isinstance(result, dict) else None
            space_id = template_data.get("space_id") if isinstance(template_data, dict) else None
            if not result.get("result") or space_id in (None, ""):
                failed += 1
                self.stderr.write(
                    "[backfill_periodic_task_space] task={} template={} 无法解析空间: {}".format(
                        periodic_task.id, periodic_task.template_id, result.get("message", "")
                    )
                )
                continue
            resolved += 1
            self.stdout.write(
                "[backfill_periodic_task_space] task={} template={} space_id={}".format(
                    periodic_task.id, periodic_task.template_id, space_id
                )
            )
            if apply:
                config["space_id"] = int(space_id)
                periodic_task.config = config
                periodic_task.save(update_fields=["config"])

        self.stdout.write(
            "[backfill_periodic_task_space] scanned={} resolved={} failed={} applied={}".format(
                scanned, resolved, failed, apply
            )
        )
