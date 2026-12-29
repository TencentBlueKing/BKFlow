"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from bkflow.exceptions import APIRequestError, APIResponseError, ValidationError
from bkflow.pipeline_plugins.query.uniform_api.utils import UniformAPIClient
from bkflow.plugin_catalog.services.api_source_collector import ApiSourceCollector
from bkflow.utils.api_client import HttpRequestResult

META_URL = "https://bkapi.example.com/api/meta/?format=json"
CATEGORY_URL = "https://bkapi.example.com/api/category/?format=json"


def make_result(data=None, ok=True, message=""):
    json_resp = {"data": data} if data is not None else {}
    return HttpRequestResult(result=ok, message=message, json_resp=json_resp)


def make_api(api_id, name=None):
    return {"id": api_id, "name": name or api_id, "meta_url": "https://bkapi.example.com/api/meta/{}/".format(api_id)}


def make_credential():
    return SimpleNamespace(content={"bk_app_code": "app", "bk_app_secret": "secret"})


@pytest.fixture
def collector():
    with patch.object(ApiSourceCollector, "_get_credential", return_value=make_credential()), patch(
        "bkflow.plugin_catalog.services.api_source_collector.time.sleep"
    ) as mock_sleep:
        instance = ApiSourceCollector(space_id=1, username="admin")
        instance.sleep_mock = mock_sleep
        yield instance


class TestFetchApiList:
    """覆盖 ApiSourceCollector.fetch_api_list 的按分类聚合拉取行为。"""

    def test_fetch_by_category_and_merge_by_id(self, collector):
        """分类可用时：先查分类，再按分类逐个请求（不带分类的全量请求一次都不发），按插件 id 合并去重。"""
        requests = []

        def fake_request(self, url, method, data=None, **kwargs):
            requests.append((url, dict(data or {})))
            if url == CATEGORY_URL:
                return make_result([{"id": "c1", "name": "分类1"}, {"id": "c2", "name": "分类2"}])
            category = data.get("category")
            if category == "c1":
                return make_result({"total": 2, "apis": [make_api("p1"), make_api("shared", "from-c1")]})
            if category == "c2":
                return make_result({"total": 2, "apis": [make_api("shared", "from-c2"), make_api("p2")]})
            raise AssertionError("不应发起不带分类的列表请求")

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert {item["id"] for item in api_list} == {"p1", "shared", "p2"}
        assert len(api_list) == 3
        assert next(item for item in api_list if item["id"] == "shared")["name"] == "from-c1"

        list_requests = [data for url, data in requests if url == META_URL]
        # 分类并发拉取，完成顺序不保证，只校验集合
        assert {data["category"] for data in list_requests} == {"c1", "c2"}
        category_requests = [url for url, _ in requests if url == CATEGORY_URL]
        assert len(category_requests) == 1

    def test_fallback_without_category_request_when_api_categories_not_configured(self, collector):
        """来源未配置 api_categories：降级为不带分类请求一次。"""
        requests = []

        def fake_request(self, url, method, data=None, **kwargs):
            requests.append((url, dict(data or {})))
            return make_result({"total": 1, "apis": [make_api("p1")]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL})

        assert [item["id"] for item in api_list] == ["p1"]
        assert len(requests) == 1
        assert requests[0][0] == META_URL
        assert "category" not in requests[0][1]

    def test_fallback_when_category_api_fails(self, collector):
        """分类接口请求失败：忽略分类接口错误，降级为不带分类请求一次。"""
        list_requests = []

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result(ok=False, message="category api error")
            list_requests.append(dict(data or {}))
            return make_result({"total": 1, "apis": [make_api("p1")]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert [item["id"] for item in api_list] == ["p1"]
        assert len(list_requests) == 1
        assert "category" not in list_requests[0]

    def test_ignores_all_pseudo_category_and_dedupes(self, collector):
        """分类里的 "all" 是画布伪分类，不能作为真实分类请求；重复分类只请求一次。"""
        list_requests = []

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result(
                    [
                        {"id": "all", "name": "全部"},
                        {"id": "c1", "name": "分类1"},
                        {"id": "c1", "name": "分类1"},
                    ]
                )
            list_requests.append(dict(data or {}))
            return make_result({"total": 1, "apis": [make_api("p1")]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert [item["id"] for item in api_list] == ["p1"]
        assert [data["category"] for data in list_requests] == ["c1"]

    def test_only_all_pseudo_category_falls_back_to_plain_request(self, collector):
        """分类接口只返回 "all" 伪分类时等同于没有可用分类：降级为不带分类请求一次。"""
        list_requests = []

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result([{"id": "all", "name": "全部"}])
            list_requests.append(dict(data or {}))
            return make_result({"total": 1, "apis": [make_api("p1")]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert len(list_requests) == 1
        assert "category" not in list_requests[0]

    def test_truncates_categories_over_limit(self, collector):
        """来源返回的分类数超过上限时截断，避免拖垮整次同步。"""
        limit = ApiSourceCollector.API_SYNC_MAX_CATEGORIES
        list_requests = []

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result([{"id": "c{}".format(i), "name": "分类{}".format(i)} for i in range(limit + 5)])
            list_requests.append(dict(data or {}))
            return make_result({"total": 1, "apis": [make_api("p-{}".format(data["category"]))]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert len(list_requests) == limit
        assert len(api_list) == limit

    def test_skips_failed_category_and_keeps_others(self, collector):
        """单个分类请求失败：跳过该分类，其余分类结果正常合并。"""

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result(
                    [{"id": "c1", "name": "分类1"}, {"id": "c2", "name": "分类2"}, {"id": "c3", "name": "分类3"}]
                )
            category = data.get("category")
            if category == "c2":
                raise APIRequestError("Read timed out")
            return make_result({"total": 1, "apis": [make_api("p-" + category)]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert {item["id"] for item in api_list} == {"p-c1", "p-c3"}

    def test_raises_when_all_categories_fail(self, collector):
        """所有分类请求都失败时抛出异常，避免返回空清单导致目录误判插件全部失效。"""

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result([{"id": "c1", "name": "分类1"}, {"id": "c2", "name": "分类2"}])
            raise APIRequestError("Read timed out")

        with patch.object(UniformAPIClient, "request", new=fake_request):
            with pytest.raises(APIRequestError):
                collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

    def test_raises_when_credential_missing(self):
        """空间未配置 API Gateway 凭证时抛出 ValidationError。"""
        collector = ApiSourceCollector(space_id=1, username="admin")
        with patch.object(ApiSourceCollector, "_get_credential", return_value=None):
            with pytest.raises(ValidationError):
                collector.fetch_api_list({"meta_apis": META_URL})

    def test_concurrent_fetch_respects_worker_limit(self, collector, settings):
        """分类并发拉取受 PLUGIN_CATALOG_SYNC_CATEGORY_MAX_WORKERS 限制，结果顺序与串行一致。"""
        settings.PLUGIN_CATALOG_SYNC_CATEGORY_MAX_WORKERS = 2
        categories = [{"id": "c{}".format(i), "name": "分类{}".format(i)} for i in range(6)]
        active = {"count": 0, "peak": 0}

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result(categories)
            active["count"] += 1
            active["peak"] = max(active["peak"], active["count"])
            try:
                return make_result({"total": 1, "apis": [make_api("p-" + data["category"])]})
            finally:
                active["count"] -= 1

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert active["peak"] <= 2
        assert [item["id"] for item in api_list] == ["p-c0", "p-c1", "p-c2", "p-c3", "p-c4", "p-c5"]

    def test_paginates_until_total_reached(self, collector, settings):
        """单页 limit 截断时按 total 翻页取全，避免漏采导致下游按差集误判失效。"""
        settings.PLUGIN_CATALOG_SYNC_CATEGORY_MAX_WORKERS = 1
        limit = collector.API_SYNC_LIST_LIMIT
        all_apis = [make_api("p-{}".format(i)) for i in range(limit + 5)]
        offsets = []

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result([{"id": "c1", "name": "分类1"}])
            offset = data["offset"]
            assert data["limit"] == limit
            offsets.append(offset)
            return make_result({"total": len(all_apis), "apis": all_apis[offset : offset + limit]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert {item["id"] for item in api_list} == {"p-{}".format(i) for i in range(limit + 5)}
        assert len(offsets) == 2
        assert offsets == [0, limit]

    def test_retries_timeout_category_then_succeeds(self, collector):
        """某个分类超时后按固定退避重试，重试成功则该分类插件完整保留。"""
        attempts = {"c2": 0}

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result(
                    [{"id": "c1", "name": "分类1"}, {"id": "c2", "name": "分类2"}]
                )
            category = data["category"]
            if category == "c2":
                attempts["c2"] += 1
                if attempts["c2"] <= 2:
                    raise APIRequestError("Read timed out")
            return make_result({"total": 1, "apis": [make_api("p-" + category)]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert {item["id"] for item in api_list} == {"p-c1", "p-c2"}
        assert attempts["c2"] == 3
        assert [call.args[0] for call in collector.sleep_mock.call_args_list] == list(
            collector.API_SYNC_CATEGORY_RETRY_DELAYS[:2]
        )

    def test_retries_three_times_then_skips_category(self, collector):
        """分类超时重试 3 次仍失败时，按原逻辑跳过该分类，其余分类结果保留。"""
        attempts = {"c2": 0}

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result(
                    [{"id": "c1", "name": "分类1"}, {"id": "c2", "name": "分类2"}]
                )
            category = data["category"]
            if category == "c2":
                attempts["c2"] += 1
                raise APIRequestError("Read timed out")
            return make_result({"total": 1, "apis": [make_api("p-" + category)]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert {item["id"] for item in api_list} == {"p-c1"}
        assert attempts["c2"] == 1 + len(collector.API_SYNC_CATEGORY_RETRY_DELAYS)
        assert [call.args[0] for call in collector.sleep_mock.call_args_list] == list(
            collector.API_SYNC_CATEGORY_RETRY_DELAYS
        )

    def test_auth_error_is_not_retried(self, collector):
        """鉴权类错误重试不会成功，直接跳过该分类，不执行退避等待。"""
        attempts = {"c2": 0}

        def fake_request(self, url, method, data=None, **kwargs):
            if url == CATEGORY_URL:
                return make_result(
                    [{"id": "c1", "name": "分类1"}, {"id": "c2", "name": "分类2"}]
                )
            category = data["category"]
            if category == "c2":
                attempts["c2"] += 1
                raise APIResponseError("status_code: 403")
            return make_result({"total": 1, "apis": [make_api("p-" + category)]})

        with patch.object(UniformAPIClient, "request", new=fake_request):
            api_list = collector.fetch_api_list({"meta_apis": META_URL, "api_categories": CATEGORY_URL})

        assert {item["id"] for item in api_list} == {"p-c1"}
        assert attempts["c2"] == 1
        collector.sleep_mock.assert_not_called()


class TestListSourcesUsesApiKey:
    """list_sources 按 api_key 过滤，不再按配置里的 source_key 匹配。"""

    def test_filter_by_api_key_not_source_key(self, collector):
        """传入 api_key 命中对应来源；传入配置里的 source_key 不命中。"""
        config = {
            "api": {
                "sops_builtin": {
                    "meta_apis": META_URL,
                    "api_categories": CATEGORY_URL,
                    "display_name": "标准运维内置插件",
                    "source_key": "bkfara",
                }
            }
        }
        with patch("bkflow.plugin_catalog.services.api_source_collector.SpaceConfig.get_config", return_value=config):
            assert "sops_builtin" in collector.list_sources(source_key="sops_builtin")
            assert collector.list_sources(source_key="bkfara") == {}
            assert "sops_builtin" in collector.list_sources()
