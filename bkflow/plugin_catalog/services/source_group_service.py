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
from pipeline.component_framework.library import ComponentLibrary
from pipeline.component_framework.models import ComponentModel

from bkflow.bk_plugin.models import BKPlugin, BKPluginAuthorization
from bkflow.plugin.models import SpacePluginConfig as SpacePluginConfigModel
from bkflow.plugin_catalog.cache import SOURCE_DISPLAY_NAMES_CACHE, catalog_cached
from bkflow.plugin_catalog.constants import (
    CATALOG_EXCLUDED_BUILTIN_CODES,
    WRAPPER_CODES,
)
from bkflow.plugin_catalog.models import PluginType
from bkflow.space.configs import UniformApiConfig, UniformAPIConfigHandler
from bkflow.space.models import SpaceConfig

logger = logging.getLogger(__name__)


class SourceGroupService:
    """
    新插件策略需要的来源分组,分组层级固定两级：
    第一级 = plugin_type（builtin/bk_plugin/api），
    第二级（仅 api 分组有）= 具体来源 source_key。builtin/bk_plugin 分组本身就是最小可选单元（它们没有"来源"细分概念，
      source_key 恒为空）
    """

    @classmethod
    def list_groups(cls, space_id):
        groups = [
            cls._builtin_group(),
            cls._bk_plugin_group(),
            cls._api_group(space_id),
        ]
        return groups

    @classmethod
    def _builtin_group(cls):
        return {
            "id": PluginType.BUILTIN,
            "name": "内置插件",
            "plugin_type": PluginType.BUILTIN,
            "whole": True,
            "children": [],
        }

    @classmethod
    def _bk_plugin_group(cls):
        return {
            "id": PluginType.BK_PLUGIN,
            "name": "蓝鲸插件",
            "plugin_type": PluginType.BK_PLUGIN,
            "whole": True,
            "children": [],
        }

    @classmethod
    def _load_api_entries(cls, space_id):
        """读取空间统一 API 配置，返回 {api_key: api_entry}；无配置或解析失败返回空字典。"""
        uniform_api_config = SpaceConfig.get_config(space_id=space_id, config_name=UniformApiConfig.name)
        if not uniform_api_config:
            return {}
        try:
            config = UniformAPIConfigHandler(uniform_api_config).handle()
        except Exception:
            logger.exception("跳过无法解析的统一 API 配置: space_id=%s", space_id)
            return {}
        return dict(config.api.items())

    @classmethod
    def to_legacy_source_key(cls, space_id, api_key):
        """插件管理里的来源标识 `api_key` -> 老口径 `source_key`（`api_entry.source_key or api_key`）。

        插件管理的数据、接口统一用 `api_key`；只有调用老逻辑（如 `PluginSchemaService.get_plugin_schema`，
        只认老口径 `source_key`）前才需要转换。`api_key` 在空间内唯一，找不到配置时原样返回。
        """
        if not api_key:
            return api_key
        api_entry = cls._load_api_entries(space_id).get(api_key)
        if api_entry is None:
            return api_key
        return getattr(api_entry, "source_key", None) or api_key

    @classmethod
    def _api_group(cls, space_id):
        children = []
        for api_key, api_entry in cls._load_api_entries(space_id).items():
            # 插件目录管理统一以 api_key 作为来源标识（不再使用配置里的 source_key）
            display_name = getattr(api_entry, "display_name", None) or api_key
            children.append(
                {
                    "id": api_key,
                    "name": display_name,
                    "whole": False,
                }
            )
        return {
            "id": PluginType.API,
            "name": "API 插件",
            "plugin_type": PluginType.API,
            "whole": False,
            "children": children,
        }

    @staticmethod
    def display_source_key(plugin_type, source_key):
        """对外的「来源」标识：与本服务返回的来源分组 id 同口径。

        库里 `builtin` / `bk_plugin` 的 `source_key` 恒为空串（这两类本身没有来源细分），
        直接对外给空串，前端无法渲染「来源」列、也无法做来源筛选。这里统一成
        「来源匹配键」口径：

        - `builtin`   -> `"builtin"`
        - `bk_plugin` -> `"bk_plugin"`
        - `api`       -> 该来源的 `source_key`（如 `"api_job"`）
        """
        if plugin_type == PluginType.API and source_key:
            return source_key
        return plugin_type

    @staticmethod
    def normalize_source_key(plugin_type, source_key):
        """把对外口径的「来源 id」翻译回库里的 `source_key`。
        对外 id 是「来源匹配键」，
        1.库里 `builtin` / `bk_plugin` 的 `source_key` 恒为空串，；
        2.api 的来源 id 就是库里的 `source_key`，原样返回。
        前端传 `"builtin"` 或 `""` 都能查到同一条记录。
        """
        if plugin_type in (PluginType.BUILTIN, PluginType.BK_PLUGIN):
            return ""
        return source_key or ""

    @classmethod
    def builtin_display_names(cls):
        """内置插件 code -> 展示名称，供目录管理/插件列表等后续步骤复用"""
        names = {}
        for code, name in (
            ComponentModel.objects.filter(status=True).exclude(code__in=WRAPPER_CODES).values_list("code", "name")
        ):
            names.setdefault(code, name)
        return names

    @classmethod
    def restricted_builtin_codes(cls, space_id):
        """当前空间**不可见**的系统级受限内置插件 code 集合。
        系统级受限内置插件（`settings.SPACE_PLUGIN_LIST`）默认对所有空间都不可见，
        只有在 `plugin_spacepluginconfig.allow_list` 里被单独授权的空间才可见。
        """
        if not space_id:
            return set()
        system_allow_list = SpacePluginConfigModel.objects.get_space_allow_list(space_id) or []
        return set(settings.SPACE_PLUGIN_LIST) - set(system_allow_list)

    @classmethod
    def collect_visible_builtin_metadata(cls, space_id):
        """采集**当前空间可见**的内置插件元信息。

        在全量采集（`collect_builtin_metadata`）的基础上，去掉系统级受限且本空间
        """
        metadata = cls.collect_builtin_metadata()
        restricted_codes = cls.restricted_builtin_codes(space_id)
        if not restricted_codes:
            return metadata
        return {code: meta for code, meta in metadata.items() if code not in restricted_codes}

    @classmethod
    def collect_builtin_metadata(cls):
        """
        采集内置插件的 `(name, desc, version_info)`，返回 `{plugin_code: (name, desc, version_info)}`。
        """
        result = {}
        versions_by_code = {}
        for code, name, version in (
            ComponentModel.objects.filter(status=True)
            .exclude(code__in=WRAPPER_CODES | CATALOG_EXCLUDED_BUILTIN_CODES)
            .values_list("code", "name", "version")
        ):
            result[code] = (name, cls._builtin_component_desc(code, version))
            if version:
                versions_by_code.setdefault(code, []).append(version)

        return {
            code: (name, desc, cls._builtin_version_info(versions_by_code.get(code) or []))
            for code, (name, desc) in result.items()
        }

    @staticmethod
    def _builtin_version_info(versions):
        """内置组件的版本信息
        `default_version` 与 `latest_version` 都取最后一个版本——与画布侧原先实时查组件表
        时（`versions[-1]`）的口径保持一致。
        """
        if not versions:
            return None
        return {
            "versions": list(versions),
            "default_version": versions[-1],
            "latest_version": versions[-1],
        }

    @classmethod
    def collect_bk_plugin_metadata(cls, space_id):
        """采集蓝鲸插件的 `(name, desc)`，返回 `{plugin_code: (name, desc)}`（一次查询）。"""
        return {
            code: (name, introduction or "")
            for code, name, introduction in BKPlugin.objects.for_space(space_id).values_list(
                "code", "name", "introduction"
            )
        }

    @classmethod
    def get_space_visible_bk_plugin_codes(cls, space_id):
        """空间可用的蓝鲸插件 code 集合，与二次授权开关口径一致。

        二次授权关闭时（默认），`for_space` 内的蓝鲸插件全部可用；
        仅当 `ENABLE_BK_PLUGIN_AUTHORIZATION` 开启时，才按授权表收窄。
        """
        visible_codes = set(
            BKPlugin.objects.for_space(space_id).values_list("code", flat=True)
        )
        if settings.ENABLE_BK_PLUGIN_AUTHORIZATION:
            authorized_codes = set(BKPluginAuthorization.objects.get_codes_by_space_id(str(space_id)))
            return visible_codes & authorized_codes
        return visible_codes

    @staticmethod
    def _builtin_component_desc(code, version):
        """内置插件的描述（pipeline 组件类的 desc 属性）；组件类没注册或取不到时返回空串。"""
        if not code or not version:
            return ""
        try:
            component_cls = ComponentLibrary.get_component_class(code, version)
        except Exception:
            logger.warning("获取内置插件 %s v%s 的组件类失败，描述留空", code, version)
            return ""
        return getattr(component_cls, "desc", "") or ""

    @classmethod
    def bk_plugin_display_names(cls, space_id):
        return dict(BKPlugin.objects.for_space(space_id).values_list("code", "name"))

    @classmethod
    @catalog_cached(group=SOURCE_DISPLAY_NAMES_CACHE, key_func=lambda space_id: str(space_id))
    def source_display_names(cls, space_id):
        """对外「来源 id」-> 来源展示名，供列表页渲染「来源」列。
        - builtin   → `builtin`   -> "BKFlow"
        - bk_plugin → `bk_plugin` -> "PaaS"
        - api       → 该来源的 source_key -> 用户在统一 API 配置里起的来源名（display_name）
        """
        names = {
            PluginType.BUILTIN: "BKFlow",
            PluginType.BK_PLUGIN: "PaaS",
        }
        for child in cls._api_group(space_id)["children"]:
            names[child["id"]] = child["name"]
        return names
