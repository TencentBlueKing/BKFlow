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

import concurrent.futures
import logging
import re

from django.conf import settings
from django.core.cache import cache
from pipeline.component_framework.library import ComponentLibrary
from pipeline.component_framework.models import ComponentModel

from bkflow.bk_plugin.models import AuthStatus, BKPlugin, BKPluginAuthorization
from bkflow.bk_plugin.tenant import get_plugin_tenant_id
from bkflow.constants import ALL_SPACE
from bkflow.pipeline_plugins.query.uniform_api.utils import UniformAPIClient
from bkflow.plugin.models import (
    OPEN_PLUGIN_WRAPPER_VERSION,
    OpenPluginCatalogIndex,
    SpaceOpenPluginAvailability,
)
from bkflow.plugin.models import SpacePluginConfig as SpacePluginConfigModel
from bkflow.plugin.services.uniform_api_headers import get_source_headers
from bkflow.plugin.services.uniform_api_meta import (
    UniformAPIMetaError,
    extract_uniform_api_meta_data,
)
from bkflow.plugin.space_plugin_config_parser import SpacePluginConfigParser
from bkflow.plugin_catalog.constants import WRAPPER_CODES
from bkflow.plugin_catalog.models import PluginCatalogStatus, PluginType, SpacePluginCatalogEntry
from bkflow.plugin_catalog.services.migration_service import PluginMigrationService
from bkflow.plugin_catalog.services.source_group_service import SourceGroupService
from bkflow.space.configs import (
    ApiGatewayCredentialConfig,
    SpacePluginConfig,
    UniformApiConfig,
    UniformAPIConfigHandler,
)
from bkflow.space.models import Credential, SpaceConfig
from bkflow.utils.admin import get_admin_username
from plugin_service.plugin_client import PluginServiceApiClient

logger = logging.getLogger("root")

PLUGIN_SCHEMA_CACHE_TTL = 300

EXTERNAL_PLUGIN_TYPE_MAP = {
    "component": "component",
    "remote_plugin": "blueking",
    "uniform_api": "uniform_api",
}

INTERNAL_TO_EXTERNAL_MAP = {v: k for k, v in EXTERNAL_PLUGIN_TYPE_MAP.items()}


class PluginSchemaService:
    """统一查询三种插件类型的信息和参数 schema"""

    def __init__(self, space_id, username=None, scope_type=None, scope_id=None):
        self.space_id = space_id
        self.username = username
        self.scope_type = scope_type
        self.scope_id = scope_id
        self._catalog_managed = None
        self._default_legacy_source_key = None

    @property
    def catalog_managed(self):
        """该空间是否已完成「插件目录」迁移（ready=True）。

        已迁移空间的插件可见性判定权威收敛到 `SpacePluginCatalogEntry.status`，
        未迁移空间沿用原有的黑白名单/授权/开放插件开关逻辑。
        """
        if self._catalog_managed is None:
            self._catalog_managed = PluginMigrationService.is_ready(self.space_id)
        return self._catalog_managed

    def _get_catalog_visible_identities(self):
        """已迁移空间里处于"可用"状态的插件身份集合（统一到老口径 source_key）。

        插件目录以 `api_key` 作为 API 来源标识，而本服务的插件列表仍使用老口径
        `api_entry.source_key or api_key`，这里把目录侧翻译成老口径，才能与
        `_plugin_identity` 正确匹配（见 `SourceGroupService.to_legacy_source_key`）。
        """
        legacy_key_map = {}
        identities = set()
        entries = SpacePluginCatalogEntry.objects.filter(
            space_id=self.space_id, status=PluginCatalogStatus.ENABLE, is_deleted=False
        ).values_list("plugin_type", "source_key", "plugin_code")
        for plugin_type, source_key, plugin_code in entries:
            if plugin_type == PluginType.API and source_key:
                if source_key not in legacy_key_map:
                    legacy_key_map[source_key] = SourceGroupService.to_legacy_source_key(
                        self.space_id, source_key
                    )
                source_key = legacy_key_map[source_key]
            identities.add((plugin_type, source_key, plugin_code))
        return identities

    def _get_default_legacy_source_key(self):
        """V2/V3 远端列表只走 default 来源，返回其老口径 source_key。"""
        if self._default_legacy_source_key is None:
            self._default_legacy_source_key = SourceGroupService.to_legacy_source_key(
                self.space_id, UniformApiConfig.Keys.DEFAULT_API_KEY.value
            )
        return self._default_legacy_source_key

    def _plugin_identity(self, plugin_info):
        """把三种来源的插件信息统一映射到插件目录的身份三元组 (plugin_type, source_key, plugin_code)。

        PluginSchemaService 内部用 component/remote_plugin/uniform_api 三种命名，
        插件目录用 builtin/bk_plugin/api；两侧 source_key 均使用老口径。
        """
        ptype = plugin_info.get("plugin_type")
        code = plugin_info.get("code") or plugin_info.get("plugin_id") or ""
        if ptype == "component":
            return ("builtin", "", code)
        if ptype == "remote_plugin":
            return ("bk_plugin", "", code)
        source_key = plugin_info.get("source_key")
        if not source_key and plugin_info.get("wrapper_version") != OPEN_PLUGIN_WRAPPER_VERSION:
            # V2/V3 远端列表不带 source_key，且只来自 default 来源，补上其老口径来源
            source_key = self._get_default_legacy_source_key()
        return ("api", source_key or "", code)

    def list_plugins(self, keyword=None, plugin_type=None, with_detail=False, limit=100, offset=0, plugin_source=None):
        """
        查询空间可用插件列表，聚合三种来源。

        :param keyword: 模糊搜索 code 或 name
        :param plugin_type: 按类型过滤
        :param with_detail: True 返回完整 schema，False 只返回摘要
        :param limit: 分页大小
        :param offset: 分页偏移
        :param plugin_source: 开放插件来源类型，仅过滤 V4 目录项
        :return: (plugins_list, total_count)
        """
        all_plugins = []

        type_handlers = {
            "component": self._list_component_plugins,
            "remote_plugin": self._list_remote_plugins,
            "uniform_api": self._list_uniform_api_plugins,
        }

        if plugin_type:
            handlers = {plugin_type: type_handlers[plugin_type]}
        else:
            handlers = type_handlers

        # 已迁移空间：内置插件不再套用旧的黑白名单配置（旧配置迁移后已降级为只读历史配置），
        # 可见性统一由插件目录的 status 决定，避免出现"两套权威"长期并存。
        catalog_managed = self.catalog_managed
        visible_identities = self._get_catalog_visible_identities() if catalog_managed else None

        for ptype, handler in handlers.items():
            try:
                if ptype == "uniform_api":
                    plugins = handler(keyword=keyword, plugin_source=plugin_source)
                elif ptype == "component":
                    plugins = handler(keyword=keyword, use_space_plugin_config=not catalog_managed)
                else:
                    plugins = handler(keyword=keyword)
                all_plugins.extend(plugins)
            except Exception:
                logger.exception("查询 %s 类型插件列表失败", ptype)

        if visible_identities is not None:
            all_plugins = [
                plugin
                for plugin in all_plugins
                if self._plugin_identity(plugin) in visible_identities
            ]

        if with_detail:
            self._fill_schema_batch(all_plugins)
        else:
            for p in all_plugins:
                p.pop("_component_version", None)
                p.pop("_meta_url", None)
                p.pop("_meta_url_template", None)

        total_count = len(all_plugins)
        limit = min(limit, 200)
        paginated = all_plugins[offset : offset + limit]
        return paginated, total_count

    def get_plugin_schema(self, code, version=None, plugin_type=None, plugin_source=None, source_key=None):
        """
        查询单个插件的完整 schema。

        :param code: 插件 code
        :param version: 指定版本（仅 component 生效）
        :param plugin_type: 消歧用
        :param plugin_source: 开放插件来源类型
        :param source_key: 开放插件来源，同 plugin_id 多来源时消歧
        :return: 统一格式的插件信息 dict
        :raises: ValueError
        """
        if plugin_type:
            plugin_info = self._get_single_by_type(
                code, plugin_type, version=version, source_key=source_key, plugin_source=plugin_source
            )
        else:
            plugin_info = self._get_single_auto_resolve(
                code, version=version, plugin_source=plugin_source, source_key=source_key
            )

        self._fill_schema_single(plugin_info, strict=True)
        return plugin_info

    # === 列表查询 ===

    def _list_component_plugins(self, keyword=None, use_space_plugin_config=True):
        """
        :param use_space_plugin_config: 是否套用旧的空间插件黑白名单配置。
            已完成插件目录迁移的空间传 False（可见性改由目录 status 决定）；
            未迁移空间保持 True，沿用原有行为。
        """
        qs = ComponentModel.objects.filter(status=True).exclude(code__in=WRAPPER_CODES)

        system_allow_list = SpacePluginConfigModel.objects.get_space_allow_list(self.space_id)
        space_plugins = set(settings.SPACE_PLUGIN_LIST) - set(system_allow_list)
        if space_plugins:
            qs = qs.exclude(code__in=list(space_plugins))

        if use_space_plugin_config:
            scope_code = "{}_{}".format(self.scope_type, self.scope_id) if self.scope_type and self.scope_id else None
            space_plugin_config = SpaceConfig.get_config(space_id=self.space_id, config_name=SpacePluginConfig.name)
            if space_plugin_config and scope_code:
                parser = SpacePluginConfigParser(space_plugin_config)
                qs = parser.get_filtered_plugin_qs(scope_code, qs)

        results = []
        seen_codes = {}
        for obj in qs:
            if obj.code in seen_codes:
                continue
            parts = obj.name.split("-", 1) if "-" in obj.name else ["", obj.name]
            group_name = parts[0].strip() if len(parts) > 1 else ""
            plugin_name = parts[1].strip() if len(parts) > 1 else parts[0].strip()

            info = {
                "code": obj.code,
                "name": plugin_name,
                "plugin_type": "component",
                "version": obj.version,
                "description": "",
                "group_name": group_name,
            }

            if keyword and not self._match_keyword(info, keyword):
                continue

            seen_codes[obj.code] = True
            info["_component_version"] = obj.version
            results.append(info)
        return results

    def _get_component_schema(self, code, version=None):
        """从 ComponentLibrary 提取 inputs_format / outputs_format"""
        versions = list(ComponentModel.objects.filter(code=code, status=True).values_list("version", flat=True))
        if not versions:
            raise ValueError("未找到内置插件 code '{}'".format(code))

        if version and version in versions:
            target_version = version
        else:
            target_version = self._pick_latest_version(versions)

        try:
            component_cls = ComponentLibrary.get_component_class(code, target_version)
        except Exception as e:
            raise ValueError("获取内置插件 '{}' v{} 的组件类失败: {}".format(code, target_version, e))

        inputs = self._normalize_io_fields(component_cls.inputs_format())
        outputs = self._normalize_io_fields(component_cls.outputs_format(), is_output=True)

        return {
            "inputs": inputs,
            "outputs": outputs,
            "description": getattr(component_cls, "desc", "") or "",
        }

    @staticmethod
    def _normalize_io_fields(fields, is_output=False):
        """将各类型的 IO 字段列表标准化为统一格式"""
        result = []
        for f in fields:
            item = {
                "key": f.get("key", ""),
                "name": f.get("name", ""),
                "type": f.get("type", "string"),
                "description": f.get("description", f.get("desc", "")),
            }
            if not is_output:
                item["required"] = f.get("required", False)
            if "default" in f:
                item["default"] = f["default"]
            if f.get("schema"):
                item["schema"] = f["schema"]
            result.append(item)
        return result

    def _list_remote_plugins(self, keyword=None):
        plugins = BKPlugin.objects.for_space(self.space_id)
        authorized = BKPluginAuthorization.objects.filter(status=AuthStatus.authorized.value)
        auth_map = {a.code: a.white_list for a in authorized}

        results = []
        for plugin in plugins:
            white_list = auth_map.get(plugin.code)
            if white_list is None:
                continue
            if ALL_SPACE not in white_list and str(self.space_id) not in white_list:
                continue

            info = {
                "code": plugin.code,
                "name": plugin.name,
                "plugin_type": "remote_plugin",
                "version": "",
                "description": plugin.introduction or "",
                "group_name": "",
            }

            if keyword and not self._match_keyword(info, keyword):
                continue

            results.append(info)
        return results

    def _get_remote_plugin_schema(self, code):
        """从 PluginServiceApiClient.get_meta() 提取 schema，带缓存"""
        tenant_id = get_plugin_tenant_id(self.space_id)
        if tenant_id and not BKPlugin.objects.for_space(self.space_id).filter(code=code).exists():
            raise ValueError("插件不存在或不属于当前租户")
        cache_key = "plugin_schema:remote_plugin:{}".format(code)
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        client = PluginServiceApiClient(code, **({"tenant_id": tenant_id} if tenant_id else {}))
        result = client.get_meta()
        if not result.get("result"):
            raise ValueError("查询蓝鲸标准插件 '{}' meta 失败: {}".format(code, result.get("message")))

        data = result.get("data", {})
        versions = data.get("versions") or []
        latest_version = versions[-1] if versions else ""

        inputs = self._normalize_io_fields(data.get("inputs", []))
        outputs = self._normalize_io_fields(data.get("outputs", []), is_output=True)

        schema_result = {
            "version": latest_version,
            "inputs": inputs,
            "outputs": outputs,
        }
        cache.set(cache_key, schema_result, PLUGIN_SCHEMA_CACHE_TTL)
        return schema_result

    def _list_uniform_api_plugins(self, keyword=None, plugin_source=None):
        """V4 走本地目录（可用+开启），V2/V3 始终回落远端列表后合并。"""
        v4_plugins = self._list_uniform_api_plugins_from_catalog(keyword=keyword, plugin_source=plugin_source)
        if plugin_source:
            return v4_plugins

        try:
            remote_plugins = self._list_remote_uniform_api_plugins(keyword=keyword)
        except Exception:
            logger.exception("查询远端 uniform_api 列表失败: space_id=%s", self.space_id)
            remote_plugins = []
        v4_codes = {item["code"] for item in v4_plugins}
        legacy_plugins = [
            item
            for item in remote_plugins
            if item.get("wrapper_version") != OPEN_PLUGIN_WRAPPER_VERSION and item["code"] not in v4_codes
        ]
        return v4_plugins + legacy_plugins

    def _list_remote_uniform_api_plugins(self, keyword=None):
        cache_key = "plugin_list:uniform_api:{}".format(self.space_id)
        cached = cache.get(cache_key)
        if cached is not None:
            api_list = cached
        else:
            uniform_api_config = SpaceConfig.get_config(space_id=self.space_id, config_name=UniformApiConfig.name)
            if not uniform_api_config:
                return []

            config = UniformAPIConfigHandler(uniform_api_config).handle()
            api_key = UniformApiConfig.Keys.DEFAULT_API_KEY.value
            api_entry = config.api.get(api_key)
            if not api_entry:
                return []
            meta_apis_url = api_entry.meta_apis if hasattr(api_entry, "meta_apis") else api_entry.get("meta_apis")
            if not meta_apis_url:
                return []

            credential = self._get_apigw_credential()
            if not credential:
                return []

            client = UniformAPIClient()
            headers = client.gen_default_apigw_header(
                app_code=credential.content["bk_app_code"],
                app_secret=credential.content["bk_app_secret"],
                username=self.username or get_admin_username(),
                headers=api_entry.headers or {},
            )
            list_result = client.request(
                url=meta_apis_url,
                method="GET",
                data={"limit": 200, "offset": 0},
                headers=headers,
                username=self.username or get_admin_username(),
            )
            api_list = list_result.json_resp.get("data", {}).get("apis", [])
            cache.set(cache_key, api_list, PLUGIN_SCHEMA_CACHE_TTL)

        results = []
        for api_item in api_list:
            info = {
                "code": api_item["id"],
                "name": api_item["name"],
                "plugin_type": "uniform_api",
                "version": "",
                "description": api_item.get("description", ""),
                "group_name": api_item.get("category", ""),
                "wrapper_version": api_item.get("wrapper_version", ""),
                "_meta_url": api_item.get("meta_url", ""),
            }
            if keyword and not self._match_keyword(info, keyword):
                continue
            results.append(info)
        return results

    def _list_uniform_api_plugins_from_catalog(self, keyword=None, plugin_source=None):
        catalog_qs = OpenPluginCatalogIndex.objects.filter(
            space_id=self.space_id,
            wrapper_version=OPEN_PLUGIN_WRAPPER_VERSION,
            status=OpenPluginCatalogIndex.Status.AVAILABLE,
        )
        if plugin_source:
            catalog_qs = catalog_qs.filter(plugin_source=plugin_source)

        enabled_pairs = set(
            SpaceOpenPluginAvailability.objects.filter(space_id=self.space_id, enabled=True).values_list(
                "source_key", "plugin_id"
            )
        )
        results = []
        for item in catalog_qs:
            if (item.source_key, item.plugin_id) not in enabled_pairs:
                continue

            version = item.latest_version or item.default_version or ""
            info = {
                "code": item.plugin_id,
                "plugin_id": item.plugin_id,
                "name": item.plugin_name,
                "plugin_type": "uniform_api",
                "version": version,
                "plugin_version": version,
                "description": item.description,
                "group_name": item.group_name,
                "plugin_source": item.plugin_source,
                "plugin_code": item.plugin_code,
                "wrapper_version": item.wrapper_version,
                "default_version": item.default_version,
                "latest_version": item.latest_version,
                "versions": item.versions,
                "source_key": item.source_key,
                "_meta_url_template": item.meta_url_template,
                "_meta_url": (
                    item.meta_url_template.format(version=version) if version and item.meta_url_template else ""
                ),
            }
            if keyword and not self._match_keyword(info, keyword):
                continue
            results.append(info)
        return results

    def _get_uniform_api_schema(self, code, version=None, api_item=None, source_key=None):
        """从 meta_url 提取 schema，带缓存"""
        resolved_source_key = source_key or (api_item or {}).get("source_key") or ""
        cache_key = "plugin_schema:uniform_api:{}:{}:{}:{}".format(
            self.space_id, resolved_source_key or "-", code, version or "latest"
        )
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        if api_item is None:
            api_list = self._list_uniform_api_plugins()
            api_item = next(
                (
                    item
                    for item in api_list
                    if item["code"] == code
                    and (not resolved_source_key or item.get("source_key") == resolved_source_key)
                ),
                None,
            )
        else:
            api_item = dict(api_item)

        if api_item and version:
            self._validate_uniform_api_plugin_version(api_item, version)
            api_item["version"] = version
            api_item["plugin_version"] = version
            api_item["_meta_url"] = self._build_uniform_api_meta_url(api_item, version)

        if not api_item or not api_item.get("_meta_url"):
            self._raise_uniform_api_catalog_access_error(code, source_key=resolved_source_key or None)
            raise ValueError("未找到 API 插件 '{}'".format(code))

        credential = self._get_apigw_credential()
        if not credential:
            raise ValueError("空间缺少 API Gateway 凭证，无法查询 API 插件 '{}'".format(code))

        client = UniformAPIClient()
        headers = client.gen_default_apigw_header(
            app_code=credential.content["bk_app_code"],
            app_secret=credential.content["bk_app_secret"],
            username=self.username or get_admin_username(),
            headers=get_source_headers(self.space_id, api_item.get("source_key") or resolved_source_key),
        )
        meta_result = client.request(
            url=api_item["_meta_url"],
            method="GET",
            data={},
            headers=headers,
            username=self.username or get_admin_username(),
        )
        try:
            meta = extract_uniform_api_meta_data(
                meta_result,
                requested_version=version or api_item.get("plugin_version") or api_item.get("version"),
                catalog_wrapper_version=api_item.get("wrapper_version"),
            )
        except UniformAPIMetaError as exc:
            raise ValueError(str(exc)) from exc

        inputs = self._normalize_io_fields(meta.get("inputs", []))
        outputs = self._normalize_io_fields(meta.get("outputs", []), is_output=True)

        schema_result = {
            "version": meta.get("plugin_version") or meta.get("version") or api_item.get("version") or version or "",
            "description": meta.get("desc", "") or meta.get("description", ""),
            "plugin_source": api_item.get("plugin_source", ""),
            "plugin_code": api_item.get("plugin_code", ""),
            "wrapper_version": api_item.get("wrapper_version", ""),
            "inputs": inputs,
            "outputs": outputs,
        }
        cache.set(cache_key, schema_result, PLUGIN_SCHEMA_CACHE_TTL)
        return schema_result

    def _get_apigw_credential(self):
        """获取空间的 API Gateway 凭证"""
        scope = "{}_{}".format(self.scope_type, self.scope_id) if self.scope_type and self.scope_id else None
        credential_name = SpaceConfig.get_config(
            space_id=self.space_id, config_name=ApiGatewayCredentialConfig.name, scope=scope
        )
        if not credential_name:
            return None
        return Credential.objects.filter(space_id=self.space_id, name=credential_name).first()

    def _get_single_by_type(self, code, plugin_type, version=None, source_key=None, plugin_source=None):
        if plugin_type == "component":
            obj = ComponentModel.objects.filter(code=code, status=True).first()
            if not obj:
                raise ValueError("未找到内置插件 '{}'".format(code))
            parts = obj.name.split("-", 1) if "-" in obj.name else ["", obj.name]
            return {
                "code": obj.code,
                "name": (parts[1].strip() if len(parts) > 1 else parts[0].strip()),
                "plugin_type": "component",
                "version": obj.version,
                "description": "",
                "group_name": (parts[0].strip() if len(parts) > 1 else ""),
                "_component_version": version or obj.version,
            }
        elif plugin_type == "remote_plugin":
            obj = BKPlugin.objects.for_space(self.space_id).filter(code=code).first()
            if not obj:
                raise ValueError("未找到蓝鲸标准插件 '{}'".format(code))
            return {
                "code": obj.code,
                "name": obj.name,
                "plugin_type": "remote_plugin",
                "version": "",
                "description": obj.introduction or "",
                "group_name": "",
            }
        elif plugin_type == "uniform_api":
            api_list = self._list_uniform_api_plugins(plugin_source=plugin_source)
            api_item = next(
                (
                    item
                    for item in api_list
                    if item["code"] == code and (source_key is None or item.get("source_key") == source_key)
                ),
                None,
            )
            if not api_item:
                self._raise_uniform_api_catalog_access_error(code, source_key=source_key)
                raise ValueError("未找到 API 插件 '{}'".format(code))
            if version:
                self._validate_uniform_api_plugin_version(api_item, version)
                api_item = dict(api_item)
                api_item["version"] = version
                api_item["plugin_version"] = version
                if api_item.get("default_version") or api_item.get("latest_version"):
                    api_item["_meta_url"] = self._build_uniform_api_meta_url(api_item, version)
            return api_item
        else:
            raise ValueError("不支持的 plugin_type: {}".format(plugin_type))

    def _get_single_auto_resolve(self, code, version=None, plugin_source=None, source_key=None):
        is_component = ComponentModel.objects.filter(code=code, status=True).exists()
        is_bk_plugin = BKPlugin.objects.for_space(self.space_id).filter(code=code).exists()

        is_uniform_api = False
        api_item = None
        try:
            api_list = self._list_uniform_api_plugins(plugin_source=plugin_source)
            api_item = next(
                (
                    item
                    for item in api_list
                    if item["code"] == code and (source_key is None or item.get("source_key") == source_key)
                ),
                None,
            )
            is_uniform_api = api_item is not None
        except Exception:
            pass

        hits = []
        if is_component:
            hits.append("component")
        if is_bk_plugin:
            hits.append("remote_plugin")
        if is_uniform_api:
            hits.append("uniform_api")

        if len(hits) > 1:
            raise ValueError("插件 code '{}' 在多个注册表中同时存在，请指定 plugin_type 参数消歧。可选值: {}".format(code, hits))
        if not hits:
            raise ValueError("未找到插件 code '{}'".format(code))

        resolved_type = hits[0]
        if resolved_type == "uniform_api":
            return api_item
        return self._get_single_by_type(code, resolved_type, version=version)

    def _raise_uniform_api_catalog_access_error(self, code, source_key=None):
        filters = {"space_id": self.space_id, "plugin_id": code}
        if source_key is not None:
            filters["source_key"] = source_key
        catalog = OpenPluginCatalogIndex.objects.filter(**filters).order_by("-update_time", "-id").first()
        if not catalog or catalog.wrapper_version != OPEN_PLUGIN_WRAPPER_VERSION:
            return
        if catalog.status != OpenPluginCatalogIndex.Status.AVAILABLE:
            raise ValueError("开放插件 [{}] 当前不可用".format(code))
        if not SpaceOpenPluginAvailability.objects.filter(
            space_id=self.space_id,
            source_key=catalog.source_key,
            plugin_id=catalog.plugin_id,
            enabled=True,
        ).exists():
            raise ValueError("开放插件 [{}] 在当前空间未开放".format(code))

    def _fill_schema_batch(self, plugins):
        component_plugins = [p for p in plugins if p["plugin_type"] == "component"]
        for p in component_plugins:
            self._fill_schema_single(p)

        remote_plugins = [p for p in plugins if p["plugin_type"] in ("remote_plugin", "uniform_api")]
        if not remote_plugins:
            return

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(self._fill_schema_single, p): p for p in remote_plugins}
            for future in concurrent.futures.as_completed(futures):
                try:
                    future.result()
                except Exception:
                    plugin = futures[future]
                    logger.exception("并发获取插件 '%s' schema 失败", plugin.get("code"))

    def _fill_schema_single(self, plugin_info, strict=False):
        """填充单个插件的 schema"""
        ptype = plugin_info["plugin_type"]
        try:
            if ptype == "component":
                schema = self._get_component_schema(
                    plugin_info["code"],
                    version=plugin_info.get("_component_version"),
                )
            elif ptype == "remote_plugin":
                schema = self._get_remote_plugin_schema(plugin_info["code"])
            elif ptype == "uniform_api":
                schema = self._get_uniform_api_schema(
                    plugin_info["code"], version=plugin_info.get("version"), api_item=plugin_info
                )
            else:
                schema = {"inputs": [], "outputs": []}

            plugin_info["inputs"] = schema.get("inputs", [])
            plugin_info["outputs"] = schema.get("outputs", [])
            if schema.get("description") and not plugin_info.get("description"):
                plugin_info["description"] = schema["description"]
            if schema.get("version") and not plugin_info.get("version"):
                plugin_info["version"] = schema["version"]
            if schema.get("version") and not plugin_info.get("plugin_version"):
                plugin_info["plugin_version"] = schema["version"]
            if schema.get("plugin_source") and not plugin_info.get("plugin_source"):
                plugin_info["plugin_source"] = schema["plugin_source"]
            if schema.get("plugin_code") and not plugin_info.get("plugin_code"):
                plugin_info["plugin_code"] = schema["plugin_code"]
            if schema.get("wrapper_version") and not plugin_info.get("wrapper_version"):
                plugin_info["wrapper_version"] = schema["wrapper_version"]
        except Exception:
            if strict:
                raise
            logger.exception("获取插件 '%s' schema 失败", plugin_info["code"])
            plugin_info["inputs"] = []
            plugin_info["outputs"] = []

        plugin_info.pop("_component_version", None)
        plugin_info.pop("_meta_url", None)
        plugin_info.pop("_meta_url_template", None)

    @staticmethod
    def _build_uniform_api_meta_url(api_item, version):
        if api_item.get("_meta_url_template"):
            return api_item["_meta_url_template"].format(version=version)
        if api_item.get("meta_url_template"):
            return api_item["meta_url_template"].format(version=version)
        return api_item.get("_meta_url", "")

    @staticmethod
    def _validate_uniform_api_plugin_version(api_item, version):
        versions = api_item.get("versions") or []
        if versions and version not in versions:
            raise ValueError(
                "开放插件 [{}] 版本 [{}] 当前不可用".format(
                    api_item.get("code") or api_item.get("plugin_id") or "",
                    version,
                )
            )

    @staticmethod
    def _match_keyword(info, keyword):
        kw = keyword.lower()
        return kw in info["code"].lower() or kw in info["name"].lower()

    @staticmethod
    def _pick_latest_version(versions):
        """选择最新版本号（语义化排序）"""

        def parse(v):
            v = v.lstrip("vV")
            m = re.match(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", v)
            return (int(m.group(1) or 0), int(m.group(2) or 0), int(m.group(3) or 0)) if m else (0, 0, 0)

        return max(versions, key=parse) if versions else "legacy"
