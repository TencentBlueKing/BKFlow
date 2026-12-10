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

import hashlib
import logging

from django.db import transaction
from django.utils import timezone

from bkflow.bk_plugin.models import BKPluginAuthorization
from bkflow.plugin.services.open_plugin_catalog import OpenPluginCatalogService
from bkflow.plugin_catalog.constants import (
    SYNC_METADATA_FIELD_LABELS,
    SYSTEM_OPERATOR,
    SyncReason,
)
from bkflow.plugin_catalog.models import (
    CatalogChangeSource,
    CatalogChangeType,
    PluginCatalogStatus,
    PluginType,
    SpacePluginCatalogEntry,
)
from bkflow.plugin_catalog.services.change_record_service import CatalogChangeRecordService
from bkflow.plugin_catalog.services.source_group_service import SourceGroupService
from bkflow.plugin_catalog.services.source_sync_state_service import SourceSyncStateService
from bkflow.plugin_catalog.services.strategy_service import PluginAdmissionStrategyService
from bkflow.space.configs import PluginCatalogMigrationConfig
from bkflow.space.models import SpaceConfig

logger = logging.getLogger(__name__)


class PluginCatalogSyncService:
    """
    来源 -> SpacePluginCatalogEntry 的发现/同步/失效识别服务。

    只负责"发现新插件、标记来源消失的插件为失效、来源重新出现时唤醒"，
    不负责管理员的人工分类/状态流转（那部分见 `plugin_service`）。
    """

    @classmethod
    def sync_space_catalog(cls, space_id, username="admin", source_keys=None):
        """对一个空间做一次全量三类来源同步，返回各类型的同步统计。

        `source_keys` 只对 API 插件生效：**快速重试**时只重试指定来源，其它来源
        这一轮既不采集也**不判定失效**（否则会被误判成"来源里没有了"）。

        本次同步新发现、且策略判定为「AI 自动决定分类」的插件，在这里**按 AI 范围分组
        后统一投递**自动分类任务——不再逐个插件投递，避免"N 个新插件 = N 次 AI 调用"。
        """
        # 需要 AI 分类的插件（按 AI 范围分组）：由三类来源同步共同收集，
        # 最后统一投递——不再逐个插件投递，避免"N 个新插件 = N 次 AI 调用"
        ai_scoped_keys = {}
        stats = {
            PluginType.BUILTIN: cls.sync_builtin(space_id, ai_collector=ai_scoped_keys),
            PluginType.BK_PLUGIN: cls.sync_bk_plugin(space_id, ai_collector=ai_scoped_keys),
            PluginType.API: cls.sync_api(
                space_id, username=username, source_keys=source_keys, ai_collector=ai_scoped_keys
            ),
        }
        cls._dispatch_auto_classify(space_id, ai_scoped_keys)
        return stats

    @classmethod
    def sync_builtin(cls, space_id, ai_collector=None):
        # 元信息跟数据一次取回：code / name / version 一次查询，避免同一个来源查两遍表。
        # 功能性内置插件（子画布等）不参与目录管理，在采集阶段就排除，不会写进目录条目表。
        plugins = SourceGroupService.collect_builtin_metadata()
        return cls._sync_plugin_type(
            space_id=space_id,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugins=plugins,
            ai_collector=ai_collector,
        )

    @classmethod
    def sync_bk_plugin(cls, space_id, ai_collector=None):
        """同步蓝鲸插件（授权状态为准）。

        与内置/API 插件不同，蓝鲸插件的"来源事实"就是**授权状态**：
        - 已授权且空间可见 → 目录里必须有（新建 / 失效唤醒）
        - 取消授权 → 目录里已有的条目按来源失效处理（EXPIRED + 记 pre_invalid_status），
          重新授权时按已有的唤醒机制恢复；初始化口径仍是"未授权不入库"
        """
        authorized_codes = set(BKPluginAuthorization.objects.get_codes_by_space_id(str(space_id)))
        # 元信息跟数据一次取回：code / name / introduction 一次查询
        metadata = SourceGroupService.collect_bk_plugin_metadata(space_id)
        # 授权的插件：元信息取不到时用 code 兜底，与初始化 _seed_bk_plugin 口径一致
        plugins = {code: metadata.get(code, (code, "")) for code in authorized_codes}
        return cls._sync_bk_plugin_entries(
            space_id=space_id,
            plugins=plugins,
            revoked_codes=set(metadata) - authorized_codes,
            ai_collector=ai_collector,
        )

    @classmethod
    def _sync_bk_plugin_entries(cls, space_id, plugins, revoked_codes, ai_collector=None):
        """蓝鲸插件专用同步：处理"授权/取消授权"的两态流转，不共用通用 _sync_plugin_type。

        授权集合是本地授权表（无并发采集体），所以不走代次判断；取消授权按来源失效
        （EXPIRED + `pre_invalid_status`）处理，重新授权时唤醒——与 API 来源下架口径一致。
        """
        existing = {
            entry.plugin_code: entry
            for entry in SpacePluginCatalogEntry.objects.filter(
                space_id=space_id, plugin_type=PluginType.BK_PLUGIN, source_key=""
            )
        }
        now = timezone.now()
        current_codes = set(plugins.keys())
        created = 0
        invalidated = 0

        # 1. 新授权：建条目（走新插件策略）或唤醒此前失效的条目
        for code in current_codes:
            entry = existing.get(code)
            if entry is None:
                cls._create_entry(
                    space_id, PluginType.BK_PLUGIN, "", code, now, plugins[code], ai_collector=ai_collector
                )
                created += 1
            elif entry.status == PluginCatalogStatus.EXPIRED:
                cls._revive_entry(
                    entry,
                    now,
                    method="sync_bk_plugin",
                    reason=SyncReason.BK_PLUGIN_REVIVED,
                )

        # 2. 取消授权（空间可见但不在授权集合）：按来源失效处理（同 API 来源下架）
        for code in revoked_codes:
            entry = existing.get(code)
            if entry is None or entry.status == PluginCatalogStatus.EXPIRED:
                continue
            cls._mark_invalid(
                entry,
                now,
                method="sync_bk_plugin",
                reason=SyncReason.BK_PLUGIN_REVOKED,
            )
            invalidated += 1

        # 3. 仍授权且非失效的条目：刷新同步水位 + 元信息
        still_present = [
            existing[code] for code in current_codes & set(existing.keys())
            if existing[code].status != PluginCatalogStatus.EXPIRED
        ]
        if still_present:
            SpacePluginCatalogEntry.objects.filter(id__in=[e.id for e in still_present]).update(
                last_synced_at=now
            )
            cls._refresh_metadata(still_present, plugins, method="sync_bk_plugin")

        return {"created": created, "invalidated": invalidated}

    @classmethod
    def sync_api(cls, space_id, username="admin", source_keys=None, ai_collector=None):
        """
        API 插件同步，覆盖 V2/V3/V4 全部协议版本，统一写入 SpacePluginCatalogEntry：

        `source_keys` 只处理指定来源（**快速重试**时用）：其它来源这一轮既不采集、
        也不判定失效——否则没采到的来源会被误判成"来源里已经没有这些插件了"。

        1. 调用 `OpenPluginCatalogService.sync_space_plugins_with_meta` **一次**请求完成两件事：
           刷新 `OpenPluginCatalogIndex`（只服务画布"缓存优先"展示路径、只收录 V4 协议插件，
           与下面的统一目录同步逻辑完全独立，互不影响），同时返回每个已配置来源的**完整**
           插件元信息（name + description，V2/V3/V4 都有）——现场拉取已修复为真正的全量分页，
           不再受限于首页 200 条；不按协议版本过滤，直接作为统一目录的写入依据，不需要再为
           V2/V3 单独建缓存表——V2/V3 协议插件同样纳入目录管理，不再按协议版本过滤。
        2. 若某来源的配置已被整体删除（不再出现在返回结果里），但本空间此前已经为该来源
           生成过 `SpacePluginCatalogEntry` 记录，强制按"空集合"处理，级联将其下全部插件
           标记为失效——这里不能只依赖 `OpenPluginCatalogIndex` 里的陈旧数据来判断"当前是否
           还存在"，那张表在来源配置被整体删除后不会自动清理（现有代码行为，不是本次引入的
           问题，但会误导失效判定，所以必须以"当前是否仍在 UniformApiConfig 里配置着"为准，
           而不是看缓存表里还剩什么）。

        第 1 步本身请求失败（网络/凭证问题）时，直接跳过本次目录条目生成/失效判定，保留现状，
        避免把"这一轮没拉到"误判为"插件已被下架"。

        采集与提交之间做了三件事（见 `SourceSyncStateService`）：

        1. **代次判断**：采集期间来源配置被改/删时，旧结果会被丢弃（既不提交、
           也不判定失效），避免误判插件失效。
        2. **有限重试**：任何采集失败统一记进 `SourceSyncState`（失败次数 / 下次重试时间 /
           耗尽标记），按 1/2/4 分钟退避重试，最多 3 次。
        3. **按覆盖范围失效**：重试耗尽（3 次全失败）后，该来源下的插件统一按覆盖范围
           标记失效（带 `pre_invalid_status` 供来源恢复时唤醒）；任何错误类型一视同仁。
        """
        try:
            collect_result = OpenPluginCatalogService.sync_space_plugins_with_meta(
                space_id=space_id,
                source_key=source_keys[0] if source_keys and len(source_keys) == 1 else None,
                username=username,
            )
        except Exception:
            logger.exception("API 插件来源拉取失败，跳过本次目录条目生成: space_id=%s", space_id)
            return {"created": 0, "invalidated": 0, "skipped": True}

        plugins_by_source = collect_result["sources"]
        failures = collect_result.get("failures") or {}
        generations = collect_result.get("generations") or {}

        configured_sources = set(plugins_by_source.keys())
        existing_sources = set(
            SpacePluginCatalogEntry.objects.filter(space_id=space_id, plugin_type=PluginType.API)
            .values_list("source_key", flat=True)
            .distinct()
        )

        total_created, total_invalidated = 0, 0
        # 并集：当前仍配置的来源（可能有新增来源/新增插件）
        #     + 本空间已有记录的来源（可能对应的配置已被整体删除，需要级联失效）
        sources = configured_sources | existing_sources
        if source_keys is not None:
            # 快速重试只处理指定来源；其它来源这一轮既不提交也不判定失效
            sources = sources & set(source_keys)
        for source_key in sources:
            # ---- 代次判断：结果已过期就整来源丢弃（不提交、不判定失效）----
            if source_key in generations and SourceSyncStateService.is_stale(
                space_id, source_key, generations[source_key]
            ):
                continue

            # ---- 采集失败：统一重试，耗尽后按覆盖范围失效 ----
            if source_key in failures:
                error_type, error_message = failures[source_key]
                if SourceSyncStateService.is_retry_exhausted(space_id, source_key):
                    # 3 次重试全失败：该来源整体不可用 -> 按覆盖范围失效（记 pre_invalid_status 供恢复）
                    logger.warning(
                        "[来源同步] 来源重试耗尽，按覆盖范围失效: space_id=%s, source_key=%s, "
                        "error_type=%s, error=%s",
                        space_id,
                        source_key,
                        error_type,
                        error_message,
                    )
                    total_invalidated += cls._invalidate_source_entries(space_id, source_key)
                else:
                    logger.warning(
                        "[来源同步] 来源采集失败，等待重试: space_id=%s, source_key=%s, "
                        "error_type=%s, error=%s",
                        space_id,
                        source_key,
                        error_type,
                        error_message,
                    )
                continue

            plugins = plugins_by_source.get(source_key, {})
            stat = cls._sync_plugin_type(
                space_id=space_id,
                plugin_type=PluginType.API,
                source_key=source_key,
                plugins=plugins,
                ai_collector=ai_collector,
            )
            total_created += stat["created"]
            total_invalidated += stat["invalidated"]
            # 采集成功：清零故障状态（只有新的成功证据才能让快速重试重新开启）
            SourceSyncStateService.mark_success(space_id, source_key)
        return {"created": total_created, "invalidated": total_invalidated, "skipped": False}

    @classmethod
    def _invalidate_source_entries(cls, space_id, source_key):
        """把该来源下的全部插件标记为失效（鉴权失败时按覆盖范围失效）。

        与"某个插件从来源里消失"的处理一致：只改「来源事实」（状态置已失效），
        不动管理员的管理决定（目录、推荐、未启用原因）。
        """
        entries = list(
            SpacePluginCatalogEntry.objects.filter(
                space_id=space_id, plugin_type=PluginType.API, source_key=source_key
            )
        )
        invalidated = 0
        now = timezone.now()
        for entry in entries:
            if entry.status == PluginCatalogStatus.EXPIRED:
                continue
            cls._mark_invalid(
                entry,
                now,
                method="sync_api",
                reason=SyncReason.SOURCE_RETRY_EXHAUSTED,
            )
            invalidated += 1
        return invalidated

    @classmethod
    def _sync_plugin_type(cls, space_id, plugin_type, source_key, plugins, ai_collector=None):
        """
        同步单一来源类型的插件目录条目。

        :param plugins: `{plugin_code: (name, desc)}` 或 `{plugin_code: (name, desc, version_info)}`
            ——由调用方（各来源的采集逻辑）准备好。
            元信息跟着数据一次取回，本方法不再自己去外部只读表补查，避免同一份数据查两遍；
            API 插件的元信息直接来自现场响应（V2/V3/V4 都有），不依赖只收录 V4 的缓存表。
            版本信息（`version_info`）对 API 来源与内置组件有：API 来源 V4 给完整版本集合、
            V2/V3 归一成"仅当前版本"（单元素数组），内置组件给该组件的全部版本。
        :param ai_collector: 可选的收集器（`{scope: [plugin_key, ...]}`），用于把本次新发现、
            且策略判定为「AI 自动决定分类」的插件收集起来，由调用方统一投递 AI 分类任务。
        """
        existing = {
            entry.plugin_code: entry
            for entry in SpacePluginCatalogEntry.objects.filter(
                space_id=space_id, plugin_type=plugin_type, source_key=source_key
            )
        }
        now = timezone.now()
        current_codes = set(plugins.keys())
        sync_method = f"sync_{plugin_type}"

        # 来源元信息（插件名 + 描述）：创建时写入，已存在的条目每次同步都刷新，
        # 这样插件在来源侧改名/改描述后，下一次同步就能带过来。
        metadata = plugins

        created = 0
        for code in current_codes - set(existing.keys()):
            cls._create_entry(
                space_id,
                plugin_type,
                source_key,
                code,
                now,
                metadata.get(code, ("", "")),
                ai_collector=ai_collector,
            )
            created += 1

        # 之前失效、这一轮又重新出现的插件，唤醒回失效前的状态
        for code in current_codes & set(existing.keys()):
            entry = existing[code]
            if entry.status == PluginCatalogStatus.EXPIRED:
                cls._revive_entry(
                    entry,
                    now,
                    method=sync_method,
                    reason=SyncReason.PLUGIN_REAPPEARED,
                )

        # 之前存在、这一轮不存在、且当前不是失效态的插件，标记失效
        invalidated = 0
        for code in set(existing.keys()) - current_codes:
            entry = existing[code]
            if entry.status == PluginCatalogStatus.EXPIRED:
                continue
            cls._mark_invalid(
                entry,
                now,
                method=sync_method,
                reason=SyncReason.PLUGIN_DISAPPEARED,
            )
            invalidated += 1

        # 仍然存在、本来就不是失效态的条目，刷新同步水位 + 刷新来源元信息
        still_present = [
            existing[code] for code in current_codes & set(existing.keys())
            if existing[code].status != PluginCatalogStatus.EXPIRED
        ]
        if still_present:
            SpacePluginCatalogEntry.objects.filter(id__in=[entry.id for entry in still_present]).update(
                last_synced_at=now
            )
            cls._refresh_metadata(still_present, metadata, method=sync_method)

        return {"created": created, "invalidated": invalidated}

    @classmethod
    def _refresh_metadata(cls, entries, metadata, method=""):
        """刷新已存在条目的来源元信息（插件名 + 描述 + 版本信息）。

        只更新变化的行，避免每次同步都把所有条目重写一遍。
        实际发生字段变化且传入 `method` 时，写一条插件同步变更记录。
        """
        to_update = []
        for entry in entries:
            meta = metadata.get(entry.plugin_code, (None, None))
            name, desc = meta[0], meta[1]
            version_info = meta[2] if len(meta) > 2 else None
            if name is None and desc is None and version_info is None:
                continue
            changed = []
            if name is not None and entry.plugin_name != name:
                changed.append("plugin_name")
            if desc is not None and entry.plugin_desc != desc:
                changed.append("plugin_desc")
            if version_info is not None:
                if list(entry.versions or []) != list(version_info["versions"]):
                    changed.append("versions")
                if entry.default_version != version_info["default_version"]:
                    changed.append("default_version")
                if entry.latest_version != version_info["latest_version"]:
                    changed.append("latest_version")
            if not changed:
                continue
            before_value = CatalogChangeRecordService.entry_snapshot(entry) if method else None
            if "plugin_name" in changed:
                entry.plugin_name = name
            if "plugin_desc" in changed:
                entry.plugin_desc = desc
            if "versions" in changed:
                entry.versions = list(version_info["versions"])
            if "default_version" in changed:
                entry.default_version = version_info["default_version"]
            if "latest_version" in changed:
                entry.latest_version = version_info["latest_version"]
            to_update.append((entry, before_value, changed))
        if to_update:
            SpacePluginCatalogEntry.objects.bulk_update(
                [item[0] for item in to_update],
                ["plugin_name", "plugin_desc", "versions", "default_version", "latest_version"],
            )
            if method:
                for entry, before_value, changed in to_update:
                    labels = "、".join(SYNC_METADATA_FIELD_LABELS.get(field, field) for field in changed)
                    cls._record_sync_change(
                        entry, before_value, method, SyncReason.METADATA_CHANGED_TEMPLATE.format(labels)
                    )

    @classmethod
    def _create_entry(cls, space_id, plugin_type, source_key, plugin_code, now, metadata=("", ""), ai_collector=None):
        """新建一条目录条目。

        策略判定为「AI 自动决定分类」时（`decision.need_ai`），条目先落"待审核"占位，
        并把插件身份收集到 `ai_collector` 里（`{scope: [plugin_key, ...]}`），
        由 `sync_space_catalog` 统一投递自动分类任务——**不在这里逐个投递**。

        `metadata` 为 `(name, desc)` 或 `(name, desc, version_info)`；版本信息对 API 来源
        （V4 给完整版本集合，V2/V3 归一成"仅当前版本"）与内置组件（全部版本）有意义，
        蓝鲸标准插件没有本地版本模型，保持留空。
        """
        decision = PluginAdmissionStrategyService.decide(
            space_id=space_id, plugin_type=plugin_type, source_key=source_key
        )
        plugin_name, plugin_desc = metadata[0], metadata[1]
        version_info = metadata[2] if len(metadata) > 2 else None
        entry = SpacePluginCatalogEntry.objects.create(
            space_id=space_id,
            plugin_type=plugin_type,
            source_key=source_key,
            plugin_code=plugin_code,
            plugin_name=plugin_name or "",
            plugin_desc=plugin_desc or "",
            versions=list(version_info["versions"]) if version_info else [],
            default_version=version_info["default_version"] if version_info else "",
            latest_version=version_info["latest_version"] if version_info else "",
            status=decision.status,
            directory_id=decision.directory_id,
            ever_enabled=decision.status == PluginCatalogStatus.ENABLE,
            last_synced_at=now,
            updated_by=SYSTEM_OPERATOR,
        )
        if decision.need_ai and ai_collector is not None:
            plugin_key = f"{entry.plugin_type}:{entry.source_key}:{entry.plugin_code}"
            ai_collector.setdefault(decision.ai_scope or "increment", []).append(plugin_key)
        return entry

    # 单次 AI 分类请求里最多带多少个插件（prompt 长度保护，超出分批）
    AI_CLASSIFY_BATCH_SIZE = 50

    @classmethod
    def _dispatch_auto_classify(cls, space_id, ai_scoped_keys):
        """按 AI 范围分组投递自动分类任务。

        - `increment`：只处理**本次同步新发现**的一批插件（不触碰历史数据）
        - `free`：除本次增量外，还要把**空间里全部未分类的存量插件**一起纳入整理

        每个范围一次同步只投递一个任务（插件过多时按批拆分），不再"每个新插件调一次 AI"。
        """
        # 延迟 import：Celery 的任务模块由 worker 启动时的 autodiscovery 加载，
        # 这里保持"用时才导入"，避免应用加载阶段就把任务模块拉进来（与
        # bkflow/statistics/tasks/ 的写法保持一致）。这不是循环依赖导致的绕行。
        from bkflow.plugin_catalog.tasks import apply_automatic_classification_task

        for scope, plugin_keys in (ai_scoped_keys or {}).items():
            plugin_keys = list(dict.fromkeys(plugin_keys or []))
            if not plugin_keys:
                continue
            if scope == "free":
                plugin_keys = cls._merge_unclassified_keys(space_id, plugin_keys)
            for batch in cls._chunk(plugin_keys, cls.AI_CLASSIFY_BATCH_SIZE):
                request_id = cls._ai_request_id(space_id, scope, batch)
                transaction.on_commit(
                    lambda batch=batch, request_id=request_id, scope=scope: apply_automatic_classification_task.delay(
                        space_id=space_id,
                        plugin_keys=batch,
                        request_id=request_id,
                        ai_scope=scope,
                    )
                )

    @classmethod
    def _merge_unclassified_keys(cls, space_id, plugin_keys):
        """自由范围：把空间里**全部未分类**的存量插件与本次增量合并（增量一定保留）。"""
        unclassified = [
            f"{entry.plugin_type}:{entry.source_key}:{entry.plugin_code}"
            for entry in SpacePluginCatalogEntry.objects.filter(
                space_id=space_id, directory__isnull=True, is_deleted=False
            ).only("plugin_type", "source_key", "plugin_code")
        ]
        return list(dict.fromkeys(unclassified + list(plugin_keys)))

    @staticmethod
    def _chunk(items, size):
        for index in range(0, len(items), size):
            yield items[index : index + size]

    @staticmethod
    def _ai_request_id(space_id, scope, plugin_keys):
        """同一批插件 -> 同一个幂等标识：重复投递不会重复应用。"""
        token = hashlib.md5("|".join(sorted(plugin_keys)).encode("utf-8")).hexdigest()[:12]
        return f"auto-sync-{space_id}-{scope}-{token}"

    @classmethod
    def _record_sync_change(cls, entry, before_value, method, reason):
        """记录一次来源同步导致的插件条目变更。"""
        CatalogChangeRecordService.record_entry_change(
            space_id=entry.space_id,
            entry=entry,
            before_value=before_value,
            operate_type=CatalogChangeType.PLUGIN_SYNC,
            operator=SYSTEM_OPERATOR,
            method=method,
            reason=reason,
            operate_source=CatalogChangeSource.SYNC,
        )

    @classmethod
    def _mark_invalid(cls, entry, now, method="", reason=""):
        """标记失效：记下失效前的状态，供来源重新出现后唤醒回原状态。

        失效只改「来源事实」（状态置已失效 + 发现时间），
        **不动管理员的管理决定**（目录、推荐、未启用原因）——设计文档要求
        「失效不改管理决定」「来源同步不能覆盖人工决定」，所以失效原因不写入
        `disable_reason`，人工填写的停用原因必须原样保留。

        :param method: 触发同步的方法名，传入时写一条插件同步变更记录
        :param reason: 变更记录原因文案
        """
        before_value = CatalogChangeRecordService.entry_snapshot(entry) if method else None
        entry.pre_invalid_status = entry.status
        entry.status = PluginCatalogStatus.EXPIRED
        entry.found_time = now
        entry.last_synced_at = now
        entry.recommended = False
        entry.updated_by = SYSTEM_OPERATOR
        entry.save(
            update_fields=[
                "status",
                "found_time",
                "last_synced_at",
                "pre_invalid_status",
                "recommended",
                "updated_by",
                "update_at",
            ]
        )
        if method:
            cls._record_sync_change(entry, before_value, method, reason)

    @classmethod
    def _revive_entry(cls, entry, now, method="", reason=""):
        """唤醒回失效前的状态。

        `pre_invalid_status` 是**一次性**记忆：用完即清空，避免下一轮失效时读到上一次的旧值。
        没有记忆（空串）时保守回落到待审核，交给管理员处理。
        `disable_reason` 不动：人工填的停用原因在失效期间保留，唤醒后仍有效。

        :param method: 触发同步的方法名，传入时写一条插件同步变更记录
        :param reason: 变更记录原因文案
        """
        before_value = CatalogChangeRecordService.entry_snapshot(entry) if method else None
        pre_status = entry.pre_invalid_status or PluginCatalogStatus.PENDING_REVIEW
        entry.pre_invalid_status = ""
        entry.status = pre_status
        entry.found_time = None
        entry.last_synced_at = now
        entry.updated_by = SYSTEM_OPERATOR
        entry.save(
            update_fields=[
                "status",
                "found_time",
                "last_synced_at",
                "pre_invalid_status",
                "updated_by",
                "update_at",
            ]
        )
        if method:
            cls._record_sync_change(entry, before_value, method, reason)

    @classmethod
    def iter_ready_spaces(cls):
        """
        遍历已完成「插件目录」初始化迁移（PluginCatalogMigrationConfig.ready=True）的空间 id，
        供 Celery 调度按空间投递同步任务使用，见 bkflow/plugin/tasks.py::dispatch_open_plugin_catalog_sync。
        """
        queryset = SpaceConfig.objects.filter(name=PluginCatalogMigrationConfig.name).only("space_id", "json_value")
        for space_config in queryset.iterator():
            if isinstance(space_config.json_value, dict) and space_config.json_value.get("ready"):
                yield space_config.space_id
