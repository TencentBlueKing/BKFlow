"""0003 的数据迁移逻辑，使用历史模型，避免依赖运行时授权实现。"""

from django.db.models import Count, F


def deduplicate_bk_plugin_authorization(apps, schema_editor):
    """仅合并授权状态和配置一致的记录，发现冲突时保留全部数据。"""
    model = apps.get_model("bk_plugin", "BKPluginAuthorization")
    records = model.objects.using(schema_editor.connection.alias)
    codes = (
        records.values("code")
        .annotate(record_count=Count("id"))
        .filter(record_count__gt=1)
        .values_list("code", flat=True)
        .order_by("code")
    )
    duplicate_ids = []
    conflicts = []
    for code in codes:
        rows = list(
            records.select_for_update().filter(code=code).order_by(F("status_update_time").desc(nulls_last=True), "-id")
        )
        if len(rows) < 2:
            continue
        keep = rows[0]
        if any((row.code, row.status, row.config) != (keep.code, keep.status, keep.config) for row in rows[1:]):
            conflicts.append(f"{code} (ids={[row.pk for row in rows]})")
        else:
            duplicate_ids.extend(row.pk for row in rows[1:])

    if conflicts:
        raise RuntimeError(
            f"发现 {len(conflicts)} 组蓝鲸插件授权冲突，未删除任何记录。请核对并统一授权状态和配置后重试迁移。" f"冲突插件（最多列出 20 组）: {', '.join(conflicts[:20])}"
        )
    if duplicate_ids:
        records.filter(pk__in=duplicate_ids).delete()
