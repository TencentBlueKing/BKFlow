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
import json
import logging
import random

from django.db import transaction
from django.utils import timezone

from bkflow.exceptions import APIRequestError, APIResponseError
from bkflow.plugin.models import SpaceOpenPluginAvailability
from bkflow.plugin_catalog.cache import FILTER_OPTIONS_CACHE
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
    SourceSyncState,
)
from bkflow.plugin_catalog.services.api_source_collector import ApiSourceCollector
from bkflow.plugin_catalog.services.change_record_service import ChangeRecordService
from bkflow.plugin_catalog.services.source_group_service import SourceGroupService
from bkflow.plugin_catalog.services.strategy_service import AdmissionStrategyService
from bkflow.space.configs import PluginCatalogMigrationConfig, UniformApiConfig
from bkflow.space.models import SpaceConfig
from bkflow.utils.admin import get_admin_username

logger = logging.getLogger(__name__)
state_logger = logging.getLogger("root")


class PluginSyncService:
    """
    来源 -> SpacePluginCatalogEntry 的发现/同步/失效识别服务。

    只负责"发现新插件、标记来源消失的插件为失效、来源重新出现时唤醒"，
    """

    # 单次 AI 分类请求里最多带多少个插件（prompt 长度保护，超出分批）
    AI_CLASSIFY_BATCH_SIZE = 50

    # 快速重试参数：1/2/4 分钟退避，最多 3 次，抖动不超过 20%
    MAX_RETRY = 3
    RETRY_DELAYS = (60, 120, 240)  # 秒
    RETRY_JITTER_RATIO = 0.2  # 抖动不超过 20%
    MAX_RETRY_WINDOW = 600  # 一轮不超过 10 分钟（最长 240s + 20% 抖动）

    # 错误类型（仅用于记录 last_error_type 便于排障，不再区分是否失效）
    ERROR_TYPE_TIMEOUT = "timeout"  # 超时/网络异常
    ERROR_TYPE_AUTH = "auth"  # 鉴权失败（401/403）
    ERROR_TYPE_OTHER = "other"  # 其它（HTTP 4xx/5xx、配置错误等）

    @classmethod
    def sync_space_catalog(cls, space_id, username=None, source_keys=None):
        """对一个空间做一次全量三类来源同步，返回各类型的同步统计。

        1.`source_keys` 只对 API 插件生效：
        2.快速重试**时只重试指定来源，
        3.本次同步新发现、且策略判定为「AI 自动决定分类」的插件，在这里**按 AI 范围分组
          后统一投递**自动分类任务——不再逐个插件投递，避免"N 个新插件 = N 次 AI 调用"。
        """
        # 需要 AI 分类的插件（按 AI 范围分组）：由三类来源同步共同收集，
        ai_scoped_keys = {}
        stats = {
            PluginType.BUILTIN: cls.sync_builtin(space_id, ai_collector=ai_scoped_keys),
            PluginType.BK_PLUGIN: cls.sync_bk_plugin(space_id, ai_collector=ai_scoped_keys),
            PluginType.API: cls.sync_api(
                space_id, username=username, source_keys=source_keys, ai_collector=ai_scoped_keys
            ),
        }
        cls._dispatch_auto_classify(space_id, ai_scoped_keys)
        # 同步会新增/失效目录条目，列表页的筛选项候选（来源、插件类型）要跟着变
        FILTER_OPTIONS_CACHE.invalidate()
        return stats

    @classmethod
    def sync_builtin(cls, space_id, ai_collector=None):
        plugins = SourceGroupService.collect_visible_builtin_metadata(space_id)
        return cls._sync_plugin_type(
            space_id=space_id,
            plugin_type=PluginType.BUILTIN,
            source_key="",
            plugins=plugins,
            ai_collector=ai_collector,
        )

    @classmethod
    def sync_bk_plugin(cls, space_id, ai_collector=None):
        """同步蓝鲸插件
        - 二次授权关闭（默认）：`for_space` 内插件全部可用
        - 二次授权开启：仅授权表内的插件可用；取消授权按来源失效处理
          （EXPIRED + 记 pre_invalid_status），重新授权时按已有唤醒机制恢复
        """
        visible_codes = SourceGroupService.get_space_visible_bk_plugin_codes(space_id)
        # 获取蓝鲸插件的元数据信息，比如name等
        metadata = SourceGroupService.collect_bk_plugin_metadata(space_id)

        plugins = {code: metadata.get(code, (code, "")) for code in visible_codes}
        result = cls._sync_bk_plugin_entries(
            space_id=space_id,
            plugins=plugins,
            revoked_codes=set(metadata) - visible_codes,
            ai_collector=ai_collector,
        )
        # 授权变更会新增/失效目录条目，列表页的筛选项候选要跟着变
        FILTER_OPTIONS_CACHE.invalidate()
        return result

    @classmethod
    def _sync_bk_plugin_entries(cls, space_id, plugins, revoked_codes, ai_collector=None):
        """蓝鲸插件专用同步：处理"授权/取消授权"的两态流转
        取消授权按来源失效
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
    def _collect_api_sources(cls, space_id, source_key=None, username=None):
        """采集空间各来源当前的 api 插件清单（**插件目录管理专用**）。

        - 本方法负责插件目录管理需要的「按分类聚合拉取 + 按来源隔离失败 + 登记采集代次 +
          返回插件元信息」，供统一插件目录（`SpacePluginCatalogEntry`）写入；
        - 来源枚举 / 拉取 / 刷新缓存表都走插件目录自己的 `ApiSourceCollector`，不依赖
          开放插件目录老链路（`OpenPluginCatalogService`）的实现，两边互不影响。

        :return: {
            "sources": {source_key: {plugin_id: (name, description, version_info)}},
            "failures": {source_key: (error_type, error_message)},
            "generations": {source_key: collect_generation},
        }
        """
        if username is None:
            username = get_admin_username()

        collector = ApiSourceCollector(space_id=space_id, username=username)
        source_plugins = {}
        failures = {}
        generations = {}
        for api_key, api_entry in collector.list_sources(source_key=source_key).items():
            # 插件目录管理统一以 api_key 作为来源标识（不再使用配置里的 source_key）
            current_source_key = api_key
            generation = cls.begin_collect(space_id, current_source_key)
            generations[current_source_key] = generation
            try:
                api_list = collector.fetch_api_list(api_entry)
            except Exception as exc:  # noqa: BLE001 按来源隔离，一个来源失败不影响其它来源
                error_type = cls.classify_error(exc)
                cls.mark_failure(space_id, current_source_key, str(exc), error_type=error_type)
                logger.exception(
                    "[插件目录] API 插件来源采集失败: space_id=%s, source_key=%s, error_type=%s",
                    space_id,
                    current_source_key,
                    error_type,
                )
                failures[current_source_key] = (error_type, str(exc))
                continue
            plugins_by_id = source_plugins.setdefault(current_source_key, {})
            plugins_by_id.update({api_item["id"]: api_item for api_item in api_list})

        return {
            "sources": {
                src: {
                    plugin_id: (
                        api_item.get("name") or "",
                        api_item.get("description") or "",
                        cls._extract_version_info(api_item),
                    )
                    for plugin_id, api_item in plugins_by_id.items()
                }
                for src, plugins_by_id in source_plugins.items()
            },
            "failures": failures,
            "generations": generations,
        }

    @staticmethod
    def _extract_version_info(api_item):
        """从来源侧列表项里抽取版本信息。

        V4 协议给出完整版本集合（`versions` / `default_version` / `latest_version`）；
        V2/V3 协议没有版本集合，只给单个 `version`——归一成「仅当前版本」（单元素数组），
        让目录条目对两类协议都有统一的版本口径。

        来源侧完全没给版本信息时返回 None，表示"本次没有版本信息"，由调用方决定是否刷新。
        """
        versions = list(api_item.get("versions") or [])
        default_version = api_item.get("default_version") or ""
        latest_version = api_item.get("latest_version") or ""
        single_version = api_item.get("version") or ""
        if not versions and single_version:
            versions = [single_version]
            default_version = default_version or single_version
            latest_version = latest_version or single_version
        if not versions:
            return None
        return {
            "versions": versions,
            "default_version": default_version,
            "latest_version": latest_version,
        }

    @classmethod
    def sync_api(cls, space_id, username=None, source_keys=None, ai_collector=None):
        """
        API 插件同步，覆盖 V2/V3/V4 全部协议版本，统一写入 SpacePluginCatalogEntry：

        `source_keys` 只处理指定来源（**快速重试**时用）

        1. 调用本类的 `_collect_api_sources`
            同时返回每个已配置来源的**完整**插件元信息（name + description，V2/V3/V4 都有）。

        2. 若某来源的配置已被整体删除（不再出现在返回结果里），但本空间此前已经为该来源
           生成过 `SpacePluginCatalogEntry` 记录，强制按"空集合"处理，级联将其下全部插件
           标记为失效
        """
        try:
            collect_result = cls._collect_api_sources(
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
        # 本轮配置里的全部来源（含采集失败、以及代次过期被丢弃的来源）
        configured_current_all_sources = set(plugins_by_source.keys()) | set(failures.keys()) | set(generations.keys())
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
            if source_key in generations and PluginSyncService.is_collect_stale(
                space_id, source_key, generations[source_key]
            ):
                continue

            # ---- 采集失败：统一重试，耗尽后按覆盖范围失效 ----
            if source_key in failures:
                error_type, error_message = failures[source_key]
                if PluginSyncService.is_retry_exhausted(space_id, source_key):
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
            # 首次按 api_key 同步的适配分支：老链路多个 api_key 共用老 source_key（如 "sops"），
            # 初始化按老 source_key 落库，首轮按 api_key 同步时身份对不上会走待审核。
            # 仅该来源首轮（SourceSyncState 尚无成功同步时间）查一次存量开关表做状态继承，
            # 其余轮次与其它来源不查、不改原有逻辑。
            legacy_enabled_map = (
                cls._load_legacy_api_enabled_map(space_id)
                if cls._is_first_api_sync(space_id, source_key)
                else None
            )
            stat = cls._sync_plugin_type(
                space_id=space_id,
                plugin_type=PluginType.API,
                source_key=source_key,
                plugins=plugins,
                ai_collector=ai_collector,
                legacy_enabled_map=legacy_enabled_map,
            )
            total_created += stat["created"]
            total_invalidated += stat["invalidated"]
            if source_key in configured_current_all_sources:
                # 采集成功：清零故障状态（只有新的成功证据才能让快速重试重新开启）
                PluginSyncService.mark_success(space_id, source_key)
            else:
                # 来源配置已被删除：不要刷新 last_synced_at，只留标记
                PluginSyncService.mark_source_removed(space_id, source_key)

        # 仅有状态行、已无目录条目的已删除来源：同样标记，避免残留"最近成功同步时间"
        if source_keys is None:
            processed = set(sources) | configured_current_all_sources
            orphan_state_sources = (
                SourceSyncState.objects.filter(space_id=space_id)
                .exclude(source_key__in=processed)
                .values_list("source_key", flat=True)
            )
            for source_key in orphan_state_sources:
                PluginSyncService.mark_source_removed(space_id, source_key)
        return {"created": total_created, "invalidated": total_invalidated, "skipped": False}

    @classmethod
    def _invalidate_source_entries(cls, space_id, source_key):
        """把该来源下的全部插件标记为失效（鉴权失败时按覆盖范围失效）。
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
    def _is_first_api_sync(cls, space_id, source_key):
        """判断某 API 来源是否首次同步（尚无成功同步记录）。

        `_collect_api_sources` 在拉取前已通过 `begin_collect` 建好 `SourceSyncState`
        并把 `collect_generation` +1，因此首轮到此处时记录已存在、代次为 1，
        而 `last_synced_at` 仍为 None（仅采集成功后 `mark_success` 会写入）。
        用 `last_synced_at is None` 判定，可覆盖首轮采集失败后快速重试的场景。
        """
        state = SourceSyncState.objects.filter(space_id=space_id, source_key=source_key).first()
        return state is None or state.last_synced_at is None

    @classmethod
    def _load_legacy_api_enabled_map(cls, space_id):
        """读取存量开关表 `SpaceOpenPluginAvailability` 的 `{plugin_id: enabled}`。

        仅在 API 来源首轮同步时调用一次，用于把迁移前的启用状态继承到按 api_key
        """
        return {
            item.plugin_id: item.enabled
            for item in SpaceOpenPluginAvailability.objects.filter(space_id=space_id).only(
                "plugin_id", "enabled"
            )
        }

    @classmethod
    def _sync_plugin_type(cls, space_id, plugin_type, source_key, plugins, ai_collector=None, legacy_enabled_map=None):
        """
        同步单一来源类型的插件目录条目。

        :param plugins: `{plugin_code: (name, desc)}` 或 `{plugin_code: (name, desc, version_info)}`
        :param ai_collector: 可选的收集器（`{scope: [plugin_key, ...]}`），用于把本次新发现、
            且策略判定为「AI 自动决定分类」的插件收集起来，由调用方统一投递 AI 分类任务。
        :param legacy_enabled_map: `{plugin_id: enabled}`，仅 API 类型使用；新建条目命中时
            继承存量启用状态，不走准入策略的待审核。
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
                legacy_enabled=legacy_enabled_map.get(code) if legacy_enabled_map else None,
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
            before_value = ChangeRecordService.entry_snapshot(entry) if method else None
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
    def _create_entry(
        cls, space_id, plugin_type, source_key, plugin_code, now, metadata=("", ""), ai_collector=None,
        legacy_enabled=None,
    ):
        """新建一条目录条目。
        1.需要ai判定目录，先落待审核，后面统一让ai进行分类
        2.`metadata` 为 `(name, desc)` 或 `(name, desc, version_info)`；版本信息对 API 来源
          （V4 给完整版本集合，V2/V3 归一成"仅当前版本"）与内置组件（全部版本）有意义，
          蓝鲸标准插件没有本地版本模型，保持留空。
        3.`legacy_enabled` 不为 None 时（仅 API 存量继承场景），直接沿用旧开关的启用状态，
          跳过准入策略，避免迁移前已启用插件首轮同步变成待审核。
        """
        deciding = legacy_enabled is None
        decision = (
            AdmissionStrategyService.decide(space_id=space_id, plugin_type=plugin_type, source_key=source_key)
            if deciding
            else None
        )
        status = (
            decision.status
            if deciding
            else (PluginCatalogStatus.ENABLE if legacy_enabled else PluginCatalogStatus.DISABLED)
        )
        directory_id = decision.directory_id if deciding else None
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
            status=status,
            directory_id=directory_id,
            ever_enabled=status == PluginCatalogStatus.ENABLE,
            last_synced_at=now,
            updated_by=SYSTEM_OPERATOR,
        )
        if deciding and decision.need_ai and ai_collector is not None:
            plugin_key = f"{entry.plugin_type}:{entry.source_key}:{entry.plugin_code}"
            ai_collector.setdefault(decision.ai_scope or "increment", []).append(plugin_key)
        return entry

    @classmethod
    def _dispatch_auto_classify(cls, space_id, ai_scoped_keys):
        """按 AI 范围分组投递自动分类任务。

        - `increment`：只处理**本次同步新发现**的一批插件（不触碰历史数据）
        - `free`：除本次增量外，还要把**空间里全部未分类的存量插件**一起纳入整理

        每个范围一次同步只投递一个任务（插件过多时按批拆分），不再"每个新插件调一次 AI"。
        """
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
        """自由范围：把空间里**已启用且未分类**的存量插件与本次增量合并（增量一定保留）。
        """
        unclassified = [
            f"{entry.plugin_type}:{entry.source_key}:{entry.plugin_code}"
            for entry in SpacePluginCatalogEntry.objects.filter(
                space_id=space_id,
                status=PluginCatalogStatus.ENABLE,
                directory__isnull=True,
                is_deleted=False,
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
        ChangeRecordService.record_entry_change(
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
        :param method: 触发同步的方法名，传入时写一条插件同步变更记录
        :param reason: 变更记录原因文案
        """
        before_value = ChangeRecordService.entry_snapshot(entry) if method else None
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
        :param method: 触发同步的方法名，传入时写一条插件同步变更记录
        :param reason: 变更记录原因文案
        """
        before_value = ChangeRecordService.entry_snapshot(entry) if method else None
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
        """
        queryset = SpaceConfig.objects.filter(name=PluginCatalogMigrationConfig.name).only("space_id", "json_value")
        for space_config in queryset.iterator():
            if isinstance(space_config.json_value, dict) and space_config.json_value.get("ready"):
                yield space_config.space_id

    @classmethod
    def current_config_generation(cls, space_id):
        """
        当前来源配置的内容哈希，作为「配置代次」标识。
        """
        config = SpaceConfig.get_config(space_id=space_id, config_name=UniformApiConfig.name)
        if not config:
            return ""
        try:
            raw = json.dumps(config, sort_keys=True, ensure_ascii=False)
        except (TypeError, ValueError):
            raw = str(config)
        return hashlib.md5(raw.encode("utf-8")).hexdigest()[:32]

    @classmethod
    def begin_collect(cls, space_id, source_key, config_generation=None):
        """
        发起一次采集：登记采集代次（+1），返回本次的采集代次。
        采集代次用于识别「同一来源的并发/重复采集」——只有最新一次采集的结果
        才允许提交，旧的结果（晚到的）会被丢弃。
        """
        if config_generation is None:
            config_generation = cls.current_config_generation(space_id)
        with transaction.atomic():
            state, _ = SourceSyncState.objects.select_for_update().get_or_create(
                space_id=space_id, source_key=source_key or ""
            )
            state.collect_generation += 1
            state.config_generation = config_generation
            state.save(update_fields=["collect_generation", "config_generation"])
            return state.collect_generation

    @classmethod
    def is_collect_stale(cls, space_id, source_key, collect_generation):
        """
        本次采集结果是否已过期（期间又发起了新的采集，或配置变了）。
        过期结果**直接丢弃**：既不提交、也不判定任何插件失效。
        """
        state = SourceSyncState.objects.filter(space_id=space_id, source_key=source_key or "").first()
        if state is None:
            return False
        if collect_generation and state.collect_generation > collect_generation:
            state_logger.warning(
                "[来源同步] 采集结果已过期，丢弃: space_id=%s, source_key=%s, collect_generation=%s, latest=%s",
                space_id,
                source_key,
                collect_generation,
                state.collect_generation,
            )
            return True
        if state.config_generation and state.config_generation != cls.current_config_generation(space_id):
            state_logger.warning(
                "[来源同步] 配置代次已变化，结果过期，丢弃: space_id=%s, source_key=%s",
                space_id,
                source_key,
            )
            return True
        return False

    @classmethod
    def mark_success(cls, space_id, source_key):
        """采集成功：清零故障状态，只有新的成功证据才能让快速重试重新开启。
        代次字段（`config_generation` / `collect_generation`）**不清空**——
        它们要留给 `is_collect_stale` 判定晚到的旧采集结果，清空会破坏并发保护。
        """
        SourceSyncState.objects.filter(space_id=space_id, source_key=source_key or "").update(
            retry_count=0,
            next_retry_at=None,
            exhausted=False,
            last_error="",
            last_error_type="",
            last_synced_at=timezone.now(),
        )

    @classmethod
    def mark_source_removed(cls, space_id, source_key):
        """来源配置已被删除：保留历史行，但清空“最近成功同步时间”并写标记，
        避免已删除来源在状态表里看起来仍在正常同步。
        """
        SourceSyncState.objects.filter(space_id=space_id, source_key=source_key or "").update(
            retry_count=0,
            next_retry_at=None,
            exhausted=False,
            last_error="来源配置已删除",
            last_error_type="",
            last_synced_at=None,
        )

    @classmethod
    def reset_for_new_round(cls, space_id, source_keys=None):
        """新一轮同步开始：把故障状态重置成"成功后的干净状态"，计数从 0 开始。
        代次字段（config_generation/collect_generation）**不动**，留给 is_collect_stale 判定。
        """
        queryset = SourceSyncState.objects.filter(space_id=space_id)
        if source_keys is not None:
            queryset = queryset.filter(source_key__in=source_keys)
        queryset.update(
            retry_count=0,
            next_retry_at=None,
            exhausted=False,
            last_error="",
            last_error_type="",
        )

    @classmethod
    def mark_failure(cls, space_id, source_key, error_message, error_type=ERROR_TYPE_OTHER):
        """采集失败：记录重试次数与下次快速重试时间；耗尽后不再重开快速重试。"""
        with transaction.atomic():
            state, _ = SourceSyncState.objects.select_for_update().get_or_create(
                space_id=space_id, source_key=source_key or ""
            )
            state.retry_count += 1
            state.last_error = (error_message or "")[:2000]
            state.last_error_type = error_type
            if state.retry_count >= cls.MAX_RETRY:
                # 耗尽：同一故障不再开启快速重试，回到低频检查
                state.exhausted = True
                state.next_retry_at = None
            else:
                state.exhausted = False
                state.next_retry_at = timezone.now() + timezone.timedelta(
                    seconds=cls.retry_delay_seconds(state.retry_count)
                )
            state.save(
                update_fields=[
                    "retry_count",
                    "next_retry_at",
                    "exhausted",
                    "last_error",
                    "last_error_type",
                ]
            )
            return state

    @classmethod
    def retry_delay_seconds(cls, retry_count):
        """第 n 次重试的等待秒数：60/120/240 秒（1/2/4 分钟）+ 不超过 20% 的抖动。"""
        index = max(0, min(retry_count - 1, len(cls.RETRY_DELAYS) - 1))
        base = cls.RETRY_DELAYS[index]
        jitter = base * cls.RETRY_JITTER_RATIO
        delay = base + random.uniform(-jitter, jitter)
        return max(1, min(int(delay), cls.MAX_RETRY_WINDOW))

    @classmethod
    def pending_retry_sources(cls, space_id):
        """该空间里「失败且未耗尽、需要快速重试」的来源及其下次重试时间。
        """
        return list(
            SourceSyncState.objects.filter(space_id=space_id, exhausted=False)
            .exclude(next_retry_at=None)
            .values_list("source_key", "next_retry_at")
        )

    @classmethod
    def classify_error(cls, exc):
        """把采集异常归类，仅用于 `last_error_type` 记录便于排障，不参与失效判定。
        - `APIRequestError`：网络异常/超时 -> timeout
        - `APIResponseError` 且响应码 401/403 -> auth；其它响应码 -> other
        - 其它异常 -> other
        """
        if isinstance(exc, APIRequestError):
            message = str(exc).lower()
            # requests 的超时异常文案含 timed out / timeout
            if "timed out" in message or "timeout" in message:
                return cls.ERROR_TYPE_TIMEOUT
            return cls.ERROR_TYPE_TIMEOUT
        if isinstance(exc, APIResponseError):
            message = str(exc)
            if "status_code: 401" in message or "status_code: 403" in message:
                return cls.ERROR_TYPE_AUTH
            return cls.ERROR_TYPE_OTHER
        return cls.ERROR_TYPE_OTHER

    @classmethod
    def is_retry_exhausted(cls, space_id, source_key):
        """重试是否已耗尽（3 次全失败）——耗尽后按覆盖范围失效。
        任何采集错误类型一视同仁：统一重试 3 次，耗尽即失效，不再按错误类型区分。
        """
        state = SourceSyncState.objects.filter(space_id=space_id, source_key=source_key or "").first()
        return bool(state and state.exhausted)
