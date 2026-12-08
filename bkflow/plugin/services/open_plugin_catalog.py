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

import logging

from django.conf import settings

from bkflow.exceptions import APIResponseError, ValidationError
from bkflow.pipeline_plugins.query.uniform_api.utils import UniformAPIClient
from bkflow.plugin_catalog.services.source_sync_state_service import SourceSyncStateService
from bkflow.plugin.models import (
    OPEN_PLUGIN_WRAPPER_VERSION,
    OpenPluginCatalogIndex,
    SpaceOpenPluginAvailability,
)
from bkflow.utils.admin import get_admin_username
from bkflow.space.configs import (
    ApiGatewayCredentialConfig,
    UniformApiConfig,
    UniformAPIConfigHandler,
)
from bkflow.space.models import Credential, SpaceConfig

logger = logging.getLogger(__name__)


class OpenPluginCatalogService:
    # 单页请求条数；FETCH_MAX_PAGES 是安全上限（200*50=1万条），防止来源分页协议异常时死循环，
    # 不是业务容量承诺，纯粹是兜底保护。
    FETCH_PAGE_SIZE = 200

    @classmethod
    def is_catalog_initialized(cls, space_id, source_key, plugin_source=None):
        catalog_qs = OpenPluginCatalogIndex.objects.filter(space_id=space_id, source_key=source_key)
        if plugin_source:
            catalog_qs = catalog_qs.filter(plugin_source=plugin_source)
        return catalog_qs.exists()

    @classmethod
    def sync_space_plugins(cls, space_id, source_key=None, username=None):
        """
        同步开放插件目录（仅 V4 协议，`_refresh_catalog_index` 内部过滤），
        供画布"缓存优先"展示路径使用，详见 bkflow/pipeline_plugins/query/uniform_api/uniform_api.py。
        返回值契约（`list(来源 key)`）保持不变，被现有测试 `test_sync_space_plugins_aggregates_*`
        直接断言，不要改成返回原始数据，若需要原始数据请用 `sync_space_plugins_with_meta`。
        """
        if username is None:
            username = get_admin_username()
        source_plugins = cls._collect_source_plugins(space_id=space_id, source_key=source_key, username=username)

        for current_source_key, plugins_by_id in source_plugins.items():
            cls._refresh_catalog_index(
                space_id=space_id,
                source_key=current_source_key,
                api_list=list(plugins_by_id.values()),
            )
        return list(source_plugins.keys())

    @classmethod
    def sync_space_plugins_with_meta(cls, space_id, source_key=None, username="admin"):
        """
        一次请求同时完成两件事：

        1. 刷新开放插件目录缓存（`OpenPluginCatalogIndex`，仅 V4 协议），供画布"缓存优先"展示路径使用；
        2. 返回每个已配置来源**当前完整**的插件元信息（`name` / `description` / 版本信息），
           不按 `wrapper_version` 过滤（V2/V3/V4 一视同仁），供统一插件目录
           （`SpacePluginCatalogEntry`）直接写入元信息。

        两件事共用同一份现场拉取结果，避免同一个来源在一次同步周期里被重复请求两次；
        元信息直接来自来源响应，不再回查只收录 V4 的缓存表——否则 V2/V3 协议插件的
        名称与描述会永远取不到（响应 schema 里 `name` 是所有版本都有的必填字段）。

        按**来源**隔离失败：一个来源采集失败不影响其它来源，失败原因与采集代次
        一起返回，调用方据此决定"跳过"还是"按覆盖范围失效"，以及结果是否已过期。

        :return: {
            "sources": {source_key: {plugin_id: (name, description, version_info)}},
            "failures": {source_key: (error_type, error_message)},
            "generations": {source_key: collect_generation},
        }
        """
        source_plugins, failures, generations = cls._collect_source_plugins(
            space_id=space_id,
            source_key=source_key,
            username=username,
            for_plugin_catalog=True,
        )

        for current_source_key, plugins_by_id in source_plugins.items():
            cls._refresh_catalog_index(
                space_id=space_id,
                source_key=current_source_key,
                api_list=list(plugins_by_id.values()),
            )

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
    def _collect_source_plugins(cls, space_id, source_key=None, username="admin", for_plugin_catalog=False):
        """实际发请求拉取每个已配置来源的完整插件清单，按"执行来源"聚合去重。

        `sync_space_plugins`（只服务 V4 缓存）与 `sync_space_plugins_with_meta`（服务统一插件目录，
        全版本不过滤并直接带回元信息）共用这一个方法，避免同一个来源在一次同步周期里被重复请求两次。

        `for_plugin_catalog=True` 表示本次采集服务于**插件目录管理**，此时：
        - 按来源隔离失败（一个来源挂了不影响其它来源），失败信息返回给调用方决定
          "是否按覆盖范围失效"；
        - 登记 `SourceSyncState`（采集代次 +1、配置代次、失败原因），供目录同步判定
          "结果是否过期"与有限重试。

        老路径（只刷 V4 缓存表）不传这个参数：失败照旧直接抛、且**完全不碰
        `SourceSyncState`**——这张表只服务插件目录管理，避免老路径的采集代次抢跑、
        把目录同步的合法结果误判成过期而丢弃。
        """
        source_plugins = {}
        failures = {}
        generations = {}
        for api_key, api_entry in cls._get_sources(space_id=space_id, source_key=source_key).items():
            current_source_key = cls._effective_source_key(api_key=api_key, api_entry=api_entry)
            if for_plugin_catalog:
                generation = cls._begin_source_collect(space_id, current_source_key)
                generations[current_source_key] = generation
            try:
                api_list = cls._fetch_api_list(
                    space_id=space_id,
                    api_entry=api_entry,
                    username=username,
                )
            except Exception as exc:  # noqa: BLE001 按来源隔离，一个来源失败不影响其它来源
                if not for_plugin_catalog:
                    raise
                error_type = SourceSyncStateService.classify_error(exc)
                SourceSyncStateService.mark_failure(
                    space_id, current_source_key, str(exc), error_type=error_type
                )
                logger.exception(
                    "[开放插件目录] 来源采集失败: space_id=%s, source_key=%s, error_type=%s",
                    space_id,
                    current_source_key,
                    error_type,
                )
                failures[current_source_key] = (error_type, str(exc))
                continue
            plugins_by_id = source_plugins.setdefault(current_source_key, {})
            plugins_by_id.update({api_item["id"]: api_item for api_item in api_list})
        if for_plugin_catalog:
            return source_plugins, failures, generations
        return source_plugins

    @staticmethod
    def _begin_source_collect(space_id, source_key):
        """登记一次采集（采集代次 +1、记下当前配置代次）。

        `SourceSyncStateService` 只依赖 `plugin_catalog.models` 与 `space.*`，
        不反向依赖 `plugin.services`，因此可以安全地模块级导入（无循环依赖）。
        """
        return SourceSyncStateService.begin_collect(space_id, source_key)

    @classmethod
    def list_space_plugins(cls, space_id, source_key=None):
        catalog_qs = OpenPluginCatalogIndex.objects.filter(space_id=space_id).order_by("source_key", "plugin_name")
        availability_qs = SpaceOpenPluginAvailability.objects.filter(space_id=space_id)
        if source_key:
            catalog_qs = catalog_qs.filter(source_key=source_key)
            availability_qs = availability_qs.filter(source_key=source_key)

        enabled_map = {
            (item.source_key, item.plugin_id): item.enabled
            for item in availability_qs.only("source_key", "plugin_id", "enabled")
        }

        return [
            {
                "source_key": item.source_key,
                "plugin_id": item.plugin_id,
                "plugin_code": item.plugin_code,
                "plugin_name": item.plugin_name,
                "plugin_source": item.plugin_source,
                "group_name": item.group_name,
                "group_display_name": item.group_display_name,
                "wrapper_version": item.wrapper_version,
                "default_version": item.default_version,
                "latest_version": item.latest_version,
                "versions": item.versions,
                "meta_url_template": item.meta_url_template,
                "description": item.description,
                "status": item.status,
                "enabled": enabled_map.get((item.source_key, item.plugin_id), False),
            }
            for item in catalog_qs
        ]

    @classmethod
    def toggle_plugin(cls, space_id, source_key, plugin_id, enabled):
        availability, _ = SpaceOpenPluginAvailability.objects.update_or_create(
            space_id=space_id,
            source_key=source_key,
            plugin_id=plugin_id,
            defaults={"enabled": enabled},
        )
        return availability

    @classmethod
    def enable_all_visible_plugins(cls, space_id, source_key=None):
        catalog_qs = OpenPluginCatalogIndex.objects.filter(
            space_id=space_id,
            status=OpenPluginCatalogIndex.Status.AVAILABLE,
        )
        if source_key:
            catalog_qs = catalog_qs.filter(source_key=source_key)

        updated = []
        for item in catalog_qs.only("source_key", "plugin_id"):
            availability = cls.toggle_plugin(
                space_id=space_id,
                source_key=item.source_key,
                plugin_id=item.plugin_id,
                enabled=True,
            )
            updated.append(availability)
        return updated

    @classmethod
    def disable_source_plugins(cls, space_id, source_key):
        SpaceOpenPluginAvailability.objects.filter(space_id=space_id, source_key=source_key).update(enabled=False)

    @classmethod
    def _get_sources(cls, space_id, source_key=None):
        uniform_api_config = SpaceConfig.get_config(space_id=space_id, config_name=UniformApiConfig.name)
        if not uniform_api_config:
            return {}

        config = UniformAPIConfigHandler(uniform_api_config).handle()
        sources = config.api
        if source_key:
            return {
                api_key: api_entry
                for api_key, api_entry in sources.items()
                if cls._effective_source_key(api_key=api_key, api_entry=api_entry) == source_key
            }
        return sources

    @staticmethod
    def _effective_source_key(api_key, api_entry):
        if isinstance(api_entry, dict):
            source_key = api_entry.get("source_key")
        else:
            source_key = getattr(api_entry, "source_key", None)
        return source_key if isinstance(source_key, str) and source_key else api_key

    @classmethod
    def iter_configured_sources(cls):
        queryset = SpaceConfig.objects.filter(name=UniformApiConfig.name).only("space_id", "json_value")
        for space_config in queryset.iterator():
            if not space_config.json_value:
                continue

            try:
                config = UniformAPIConfigHandler(space_config.json_value).handle()
            except Exception:
                logger.exception("跳过无法解析的历史统一 API 配置: space_id=%s", space_config.space_id)
                continue
            source_keys = {
                cls._effective_source_key(api_key=api_key, api_entry=api_entry)
                for api_key, api_entry in config.api.items()
            }
            for source_key in sorted(source_keys):
                yield space_config.space_id, source_key

    @classmethod
    def _fetch_api_list(cls, space_id, api_entry, username):
        """请求某个来源的完整插件清单。

        单次请求拿全量：目标 APIGW（如 bk-sops）的列表接口**忽略 limit/offset**，无论传什么
        都返回全部插件（实测 limit=30/200、offset=0/200/3402 均返回同一份 208 条）。所以这里
        不能做分页循环——按 `len(apis) >= limit` 判断"还有下一页"会无限累加 offset 直到超时。
        """
        credential = cls._get_apigw_credential(space_id=space_id)
        if not credential:
            raise ValidationError("空间 {} 未配置 API Gateway 凭证".format(space_id))

        client = UniformAPIClient()
        headers = client.gen_default_apigw_header(
            app_code=credential.content["bk_app_code"],
            app_secret=credential.content["bk_app_secret"],
            username=username,
            headers=api_entry.get("headers") or {},
        )
        url = api_entry.meta_apis if hasattr(api_entry, "meta_apis") else api_entry.get("meta_apis")

        list_result = client.request(
            url=url,
            method="GET",
            data={"limit": cls.FETCH_PAGE_SIZE, "offset": 0},
            headers=headers,
            username=username,
            timeout=settings.OPEN_PLUGIN_CATALOG_SYNC_REQUEST_TIMEOUT,
        )
        if not list_result.result:
            raise APIResponseError("请求开放插件目录失败: {}".format(list_result.message))
        if not isinstance(list_result.json_resp, dict):
            raise APIResponseError("请求开放插件目录失败: 响应体不是 JSON 对象")

        response_data = list_result.json_resp.get("data")
        if not isinstance(response_data, dict):
            raise APIResponseError("请求开放插件目录失败: 响应体缺少 data 对象")
        client.validate_response_data(response_data, client.UNIFORM_API_LIST_RESPONSE_DATA_SCHEMA)
        return response_data["apis"]

    @classmethod
    def _refresh_catalog_index(cls, space_id, source_key, api_list):
        current_ids = set()
        for api_item in api_list:
            if api_item.get("wrapper_version") != OPEN_PLUGIN_WRAPPER_VERSION:
                continue
            current_ids.add(api_item["id"])
            OpenPluginCatalogIndex.objects.update_or_create(
                space_id=space_id,
                source_key=source_key,
                plugin_id=api_item["id"],
                defaults={
                    "plugin_code": api_item.get("plugin_code", ""),
                    "plugin_name": api_item.get("name", ""),
                    "plugin_source": api_item.get("plugin_source", ""),
                    "group_name": api_item.get("category", ""),
                    "group_display_name": api_item.get("category_name") or api_item.get("category", ""),
                    "wrapper_version": api_item.get("wrapper_version", ""),
                    "default_version": api_item.get("default_version", ""),
                    "latest_version": api_item.get("latest_version", ""),
                    "versions": api_item.get("versions", []),
                    "meta_url_template": api_item.get("meta_url_template", api_item.get("meta_url", "")),
                    "description": api_item.get("description", ""),
                    "status": OpenPluginCatalogIndex.Status.AVAILABLE,
                },
            )
            # 只对首次入目录的插件生效，管理员手动关闭过的记录不会被同步覆盖。
            SpaceOpenPluginAvailability.objects.get_or_create(
                space_id=space_id,
                source_key=source_key,
                plugin_id=api_item["id"],
                defaults={"enabled": True},
            )

        OpenPluginCatalogIndex.objects.filter(space_id=space_id, source_key=source_key).exclude(
            plugin_id__in=current_ids
        ).update(status=OpenPluginCatalogIndex.Status.UNAVAILABLE)

    @classmethod
    def _get_apigw_credential(cls, space_id):
        credential_name = SpaceConfig.get_config(space_id=space_id, config_name=ApiGatewayCredentialConfig.name)
        if not credential_name:
            return None

        # 凭证配置可能是字典，需要取默认值
        if isinstance(credential_name, dict):
            credential_name = credential_name.get("default")
        return Credential.objects.filter(space_id=space_id, name=credential_name).first()
