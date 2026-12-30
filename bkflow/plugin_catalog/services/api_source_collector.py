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
import time

from django.conf import settings

from bkflow.exceptions import APIRequestError, APIResponseError, ValidationError
from bkflow.pipeline_plugins.query.uniform_api.utils import UniformAPIClient
from bkflow.plugin.models import (
    OPEN_PLUGIN_WRAPPER_VERSION,
    OpenPluginCatalogIndex,
    SpaceOpenPluginAvailability,
)
from bkflow.space.configs import ApiGatewayCredentialConfig, UniformApiConfig, UniformAPIConfigHandler
from bkflow.space.models import Credential, SpaceConfig

logger = logging.getLogger(__name__)


class ApiSourceCollector:
    """**插件目录管理专用**的 api 插件来源采集器。
    插件目录管理需要自己的一套采集行为（按分类聚合拉取、一次采集复用凭证/client 等），
    """

    # 单个来源按分类拉取的保护上限：防止异常来源返回过多分类拖垮整次同步
    API_SYNC_MAX_CATEGORIES = 50
    # 来源列表接口单次请求的条数上限（与开放插件目录老链路保持一致）
    API_SYNC_LIST_LIMIT = 200
    # 单个分类请求失败后的重试退避间隔（秒）：失败后依次等待 2/5/8s 再重试，共最多重试 3 次
    API_SYNC_CATEGORY_RETRY_DELAYS = (2, 5, 8)

    def __init__(self, space_id, username):
        self.space_id = space_id
        self.username = username
        self._credential = None
        self._client = None

    def list_sources(self, source_key=None):
        """列出空间已配置的 api 插件来源：{api_key: api_entry}。"""
        uniform_api_config = SpaceConfig.get_config(space_id=self.space_id, config_name=UniformApiConfig.name)
        if not uniform_api_config:
            return {}

        config = UniformAPIConfigHandler(uniform_api_config).handle()
        sources = config.api
        if not source_key:
            return sources
        return {
            api_key: api_entry
            for api_key, api_entry in sources.items()
            if api_key == source_key
        }

    def fetch_api_list(self, api_entry):
        """按分类聚合拉取某个来源的完整插件清单。

        有些来源的列表接口会按 category 过滤，一次请求只能拿到某一个分类下的插件
        （画布侧是「先查分类、再按分类请求」，所以能拿全），只请求一次会漏掉其它分类。
        这里的做法：

        1. 先请求分类接口拿到来源的全部分类；
        2. 按分类逐个请求列表接口（带 `category` 参数），按插件 id 合并去重；
        3. 来源未配置分类接口或分类接口不可用时，降级为不带分类请求一次，
           行为与开放插件目录老链路一致。

        单个分类请求失败时按固定退避重试 3 次（2/5/8s），仍失败才跳过该分类并告警；
        若所有分类请求都失败（没有任何插件结果），抛出首个异常交由来源级重试处理，
        """
        category_ids = self._fetch_category_ids(api_entry)
        if not category_ids:
            return self._request_api_list_with_retry(api_entry)

        if len(category_ids) > self.API_SYNC_MAX_CATEGORIES:
            logger.warning(
                "[插件目录] 来源分类数(%s)超过上限(%s)，已截断: space_id=%s",
                len(category_ids),
                self.API_SYNC_MAX_CATEGORIES,
                self.space_id,
            )
            category_ids = category_ids[: self.API_SYNC_MAX_CATEGORIES]

        # 凭证 / client 先在主线程准备好（会查库），线程里只发 HTTP 请求，避免线程内查库产生游离连接
        try:
            self._build_request_context(api_entry)
        except Exception as exc:  # noqa: BLE001 预构建失败留给下面逐个分类请求时按原有逻辑处理
            logger.warning(
                "[插件目录] 预构建请求上下文失败，交由分类请求处理: space_id=%s, error=%s",
                self.space_id,
                exc,
            )

        max_workers = max(1, min(len(category_ids), getattr(settings, "PLUGIN_CATALOG_SYNC_CATEGORY_MAX_WORKERS")))
        errors = {}
        results = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_category = {
                executor.submit(self._request_api_list_with_retry, api_entry, category=category_id): category_id
                for category_id in category_ids
            }
            for future in concurrent.futures.as_completed(future_to_category):
                category_id = future_to_category[future]
                try:
                    results[category_id] = future.result()
                except Exception as exc:  # noqa: BLE001 单个分类失败不影响其它分类
                    errors[category_id] = exc

        plugins_by_id = {}
        first_error = None
        # 按分类原始顺序合并，保证结果与串行拉取一致
        for category_id in category_ids:
            if category_id in errors:
                exc = errors[category_id]
                logger.warning(
                    "[插件目录] 分类拉取失败，跳过该分类: space_id=%s, category=%s, error=%s",
                    self.space_id,
                    category_id,
                    exc,
                )
                if first_error is None:
                    first_error = exc
                continue
            for api_item in results.get(category_id, []):
                plugins_by_id.setdefault(api_item["id"], api_item)

        if first_error is not None and not plugins_by_id:
            raise first_error
        return list(plugins_by_id.values())

    def refresh_catalog_index(self, source_key, api_list):
        """刷新开放插件目录缓存表（只收录 V4 协议插件）。
        """
        current_ids = set()
        for api_item in api_list:
            if api_item.get("wrapper_version") != OPEN_PLUGIN_WRAPPER_VERSION:
                continue
            current_ids.add(api_item["id"])
            OpenPluginCatalogIndex.objects.update_or_create(
                space_id=self.space_id,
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
                space_id=self.space_id,
                source_key=source_key,
                plugin_id=api_item["id"],
                defaults={"enabled": True},
            )

        OpenPluginCatalogIndex.objects.filter(space_id=self.space_id, source_key=source_key).exclude(
            plugin_id__in=current_ids
        ).update(status=OpenPluginCatalogIndex.Status.UNAVAILABLE)

    def _request_api_list_with_retry(self, api_entry, category=None):
        """网络/超时类失败时按固定退避重试 3 次，仍失败则抛出最后一次异常。
        """
        last_exc = None
        for attempt in range(len(self.API_SYNC_CATEGORY_RETRY_DELAYS) + 1):
            try:
                return self._request_api_list(api_entry, category=category)
            except APIRequestError as exc:
                last_exc = exc
                if attempt < len(self.API_SYNC_CATEGORY_RETRY_DELAYS):
                    delay = self.API_SYNC_CATEGORY_RETRY_DELAYS[attempt]
                    logger.warning(
                        "[插件目录] 分类请求失败，%ss 后第 %s 次重试: space_id=%s, category=%s, error=%s",
                        delay,
                        attempt + 1,
                        self.space_id,
                        category,
                        exc,
                    )
                    time.sleep(delay)
        raise last_exc

    def _request_api_list(self, api_entry, category=None):
        """分页请求来源列表接口，返回该来源（或该分类）的完整 `apis` 数组。

        按 `total` 翻页直到取全，避免单次 limit 截断导致后续按差集误判插件失效；
        """
        client, headers = self._build_request_context(api_entry)
        all_apis = []
        offset = 0
        while True:
            request_data = {"limit": self.API_SYNC_LIST_LIMIT, "offset": offset}
            if category:
                request_data["category"] = category
            list_result = client.request(
                url=api_entry.get("meta_apis"),
                method="GET",
                data=request_data,
                headers=headers,
                username=self.username,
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
            apis = response_data["apis"]
            total = response_data["total"]
            all_apis.extend(apis)
            offset += len(apis)
            if not apis or offset >= total or len(apis) < self.API_SYNC_LIST_LIMIT:
                break
        return all_apis

    def _fetch_category_ids(self, api_entry):
        """请求来源分类接口，返回该来源的全部分类 id。

        来源未配置分类接口、分类接口请求失败或响应不合规时返回空列表（调用方降级为不带分类请求一次）。
        """
        category_url = api_entry.get("api_categories")
        if not category_url:
            return []

        try:
            client, headers = self._build_request_context(api_entry)
            cat_result = client.request(
                url=category_url,
                method="GET",
                data={},
                headers=headers,
                username=self.username,
                timeout=settings.OPEN_PLUGIN_CATALOG_SYNC_REQUEST_TIMEOUT,
            )
            if not cat_result.result:
                raise APIRequestError("请求分类接口失败: {}".format(cat_result.message))
            json_resp = cat_result.json_resp if isinstance(cat_result.json_resp, dict) else {}
            categories = json_resp.get("data") or []
            client.validate_response_data(categories, client.UNIFORM_API_CATEGORY_LIST_RESPONSE_DATA_SCHEMA)
        except Exception as exc:  # noqa: BLE001 分类接口失败不影响本次同步，降级为单次请求结果
            logger.warning("[插件目录] 获取来源分类失败，降级为单次请求结果: space_id=%s, error=%s", self.space_id, exc)
            return []

        category_ids = []
        for category in categories:
            category_id = category.get("id")
            # "all" 是画布侧表示「全部分类」的伪分类，不作为真实分类请求
            if not category_id or category_id == "all" or category_id in category_ids:
                continue
            category_ids.append(category_id)
        return category_ids

    def _build_request_context(self, api_entry):
        """返回请求来源接口用的 (client, headers)，凭证/client 在对象上复用。"""
        credential = self._get_credential()
        if not credential:
            raise ValidationError("空间 {} 未配置 API Gateway 凭证".format(self.space_id))

        if self._client is None:
            self._client = UniformAPIClient()
        headers = self._client.gen_default_apigw_header(
            app_code=credential.content["bk_app_code"],
            app_secret=credential.content["bk_app_secret"],
            username=self.username,
            headers=api_entry.get("headers") or {},
        )
        return self._client, headers

    def _get_credential(self):
        if self._credential is None:
            credential_name = SpaceConfig.get_config(
                space_id=self.space_id, config_name=ApiGatewayCredentialConfig.name
            )
            if isinstance(credential_name, dict):
                credential_name = credential_name.get("default")
            if credential_name:
                self._credential = Credential.objects.filter(space_id=self.space_id, name=credential_name).first()
        return self._credential
