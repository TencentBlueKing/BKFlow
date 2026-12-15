"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import inspect
import threading

import pytest
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from bkflow.plugin_catalog.cache import (
    FILTER_OPTIONS_CACHE,
    CacheGroup,
    LocalTTLCache,
    catalog_cache,
    catalog_cached,
)
from bkflow.plugin_catalog.models import PluginDirectory
from bkflow.plugin_catalog.services.plugin_service import PluginService, _filter_options_key
from bkflow.plugin_catalog.services.sync_service import PluginSyncService

SPACE_ID = 1
DIRECTORY_TABLE = "plugin_catalog_plugindirectory"


class TestLocalTTLCache:
    """进程内 TTL 缓存。"""

    def test_value_is_readable_before_expiry(self):
        """未过期时能读到写入的值。"""
        cache = LocalTTLCache()
        cache.set("k", {"a": 1}, timeout=30)

        assert cache.get("k") == {"a": 1}

    def test_value_expires_after_ttl(self):
        """过期后视为未命中。"""
        cache = LocalTTLCache()
        cache.set("k", "v", timeout=0)

        assert cache.get("k") is None
        assert cache.get("k", "default") == "default"

    def test_delete_removes_value(self):
        """主动失效后读不到旧值。"""
        cache = LocalTTLCache()
        cache.set("k", "v", timeout=30)
        cache.delete("k")

        assert cache.get("k") is None

    def test_capacity_limit_evicts_oldest(self):
        """超过容量上限时淘汰最早的条目，避免无限增长。"""
        cache = LocalTTLCache()
        cache.MAX_ENTRIES = 3
        for index in range(5):
            cache.set(f"k{index}", index, timeout=30)

        assert cache.get("k0") is None
        assert cache.get("k4") == 4

    def test_clear_removes_all_values(self):
        """清空后所有值都读不到。"""
        cache = LocalTTLCache()
        cache.set("k1", "v1", timeout=30)
        cache.set("k2", "v2", timeout=30)
        cache.clear()

        assert cache.get("k1") is None
        assert cache.get("k2") is None

    def test_concurrent_read_write_is_safe(self):
        """多线程并发读写不出错（缓存是进程内共享的）。"""
        cache = LocalTTLCache()
        errors = []

        def worker(index):
            try:
                for round_index in range(50):
                    cache.set(f"k{index}", round_index, timeout=30)
                    cache.get(f"k{index}")
                    cache.delete(f"k{index}")
            except Exception as exc:  # pragma: no cover - 仅在出问题时才会走到
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert errors == []


class TestCatalogCacheBackend:
    """插件目录缓存不依赖 Django 的 CACHES 配置。"""

    def test_cache_works_when_django_cache_is_dummy(self):
        """Django 的 default 别名是 DummyCache 时，插件目录缓存依然生效。

        框架默认的 default 别名是 DummyCache（get 恒返回 None、set 直接丢弃），
        插件目录的缓存不能建立在它之上，否则等于没有缓存。
        """
        with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}):
            catalog_cache.set("k", "v", timeout=30)

            assert catalog_cache.get("k") == "v"

    def test_cache_is_not_cleared_by_caches_config_change(self):
        """改 Django 的 CACHES 配置不会影响插件目录缓存。"""
        with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}):
            catalog_cache.set("k", "v", timeout=30)

        with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}):
            assert catalog_cache.get("k") == "v"

    def test_delete_removes_value(self):
        """主动失效能删掉缓存值。"""
        catalog_cache.set("k", "v", timeout=30)
        catalog_cache.delete("k")

        assert catalog_cache.get("k") is None

    def test_delete_prefix_removes_matching_keys_only(self):
        """按前缀失效只清掉匹配的那一类缓存。"""
        catalog_cache.set("plugin_catalog:directory_paths:1", "a", timeout=30)
        catalog_cache.set("plugin_catalog:source_display_names:1", "b", timeout=30)
        catalog_cache.delete_prefix("plugin_catalog:directory_paths")

        assert catalog_cache.get("plugin_catalog:directory_paths:1") is None
        assert catalog_cache.get("plugin_catalog:source_display_names:1") == "b"

    def test_get_with_hit_distinguishes_none_value(self):
        """缓存值为 None 时也要能区分「命中」和「没缓存」。"""
        cache = LocalTTLCache()
        cache.set("k", None, timeout=30)

        hit, value = cache.get_with_hit("k")
        assert hit is True
        assert value is None

        hit, _ = cache.get_with_hit("missing")
        assert hit is False


class TestCacheGroup:
    """缓存分组：key 前缀与失效入口绑定在一起。"""

    def test_group_prefix_is_namespaced(self):
        """分组 key 前缀带统一命名空间，便于按前缀清理。"""
        group = CacheGroup("unit_test")

        assert group.prefix == "plugin_catalog:unit_test"

    def test_group_invalidate_only_clears_its_own_keys(self):
        """失效一个分组不影响其它分组。"""
        group = CacheGroup("unit_test_a")
        other = CacheGroup("unit_test_b")
        catalog_cache.set(f"{group.prefix}:1", "a", timeout=30)
        catalog_cache.set(f"{other.prefix}:1", "b", timeout=30)

        group.invalidate()

        assert catalog_cache.get(f"{group.prefix}:1") is None
        assert catalog_cache.get(f"{other.prefix}:1") == "b"

    def test_group_invalidate_invalidates_decorated_function(self):
        """装饰器声明的分组失效后，缓存也失效。"""
        group = CacheGroup("unit_test_c")
        calls = []

        @catalog_cached(group=group)
        def func(value):
            calls.append(value)
            return value

        func(1)
        group.invalidate()
        func(1)

        assert calls == [1, 1]


@pytest.mark.django_db
class TestFilterOptionsCacheKey:
    """筛选项缓存 key 的完整性。

    `get_filter_options` 的缓存 key 由独立的 `_filter_options_key` 生成，
    两处分开写就有一个隐患：以后给 `get_filter_options` 加了新的过滤参数，
    却忘了同步到 key 函数 → 不同条件共用同一份缓存 → 筛选项**静默错误**
    （不报错，只是结果是错的）。这里的用例把这个约定锁住。
    """

    # 只允许这些内部参数不进 key（view 层预解析出来的目录范围，不影响筛选项语义）
    INTERNAL_PARAMS = {"directory_scope"}

    def test_key_func_covers_all_filter_arguments(self):
        """key 函数必须覆盖函数上除内部参数外的全部入参。"""
        func_params = set(inspect.signature(PluginService.get_filter_options).parameters)
        key_params = set(inspect.signature(_filter_options_key).parameters)

        assert func_params - key_params == self.INTERNAL_PARAMS

    @pytest.mark.parametrize(
        "kwargs_a,kwargs_b",
        [
            ({"directory_id": ["1"]}, {"directory_id": ["2"]}),
            ({"status": ["enable"]}, {"status": ["disable"]}),
            ({"plugin_type": ["builtin"]}, {"plugin_type": ["api"]}),
            ({"source_key": ["s1"]}, {"source_key": ["s2"]}),
            ({"recommended": True}, {"recommended": False}),
            ({"keyword": ["a"]}, {"keyword": ["b"]}),
        ],
    )
    def test_each_filter_argument_produces_its_own_cache_entry(self, kwargs_a, kwargs_b):
        """每个过滤条件都要产生独立的缓存，否则筛选项会串味。"""
        PluginService.get_filter_options(space_id=SPACE_ID, **kwargs_a)
        PluginService.get_filter_options(space_id=SPACE_ID, **kwargs_b)

        keys = [key for key in catalog_cache.keys() if key.startswith(FILTER_OPTIONS_CACHE.prefix)]
        assert len(keys) == 2

    def test_cache_is_isolated_by_space(self):
        """不同空间的筛选项不能共用一份缓存。"""
        PluginService.get_filter_options(space_id=SPACE_ID)
        PluginService.get_filter_options(space_id=SPACE_ID + 1)

        keys = [key for key in catalog_cache.keys() if key.startswith(FILTER_OPTIONS_CACHE.prefix)]
        assert len(keys) == 2


class TestCatalogCached:
    """缓存装饰器。"""

    def test_second_call_hits_cache(self):
        """第二次调用不再执行原函数。"""
        calls = []

        @catalog_cached(group="unit_test")
        def func(value):
            calls.append(value)
            return {"value": value}

        assert func(1) == {"value": 1}
        assert func(1) == {"value": 1}
        assert calls == [1]

    def test_different_arguments_use_different_keys(self):
        """不同入参不能共用同一份缓存。"""
        calls = []

        @catalog_cached(group="unit_test")
        def func(value):
            calls.append(value)
            return value

        assert func(1) == 1
        assert func(2) == 2
        assert calls == [1, 2]

    def test_none_result_is_cached(self):
        """原函数返回 None 时也能命中缓存。"""
        calls = []

        @catalog_cached(group="unit_test")
        def func():
            calls.append(1)
            return None

        assert func() is None
        assert func() is None
        assert calls == [1]

    def test_exception_is_not_cached(self):
        """抛异常时不写缓存，下次调用仍会重新执行。"""
        calls = []

        @catalog_cached(group="unit_test")
        def func():
            calls.append(1)
            raise ValueError("boom")

        for _ in range(2):
            with pytest.raises(ValueError):
                func()

        assert calls == [1, 1]

    def test_key_func_only_receives_declared_params(self):
        """key_func 只接收它声明的参数，未声明的参数不进 key。"""
        calls = []

        def key_func(space_id, plugin_type=None):
            return f"{space_id}:{plugin_type}"

        @catalog_cached(group="unit_test", key_func=key_func)
        def func(space_id, plugin_type=None, extra=None):
            calls.append((space_id, plugin_type, extra))
            return (space_id, plugin_type, extra)

        func(1, plugin_type="api", extra="ignored")
        result = func(1, plugin_type="api", extra="changed")

        # extra 没进 key，第二次命中缓存：原函数没有再执行，返回的是第一次的结果
        assert calls == [(1, "api", "ignored")]
        assert result == (1, "api", "ignored")

    def test_classmethod_cls_is_excluded_from_key(self):
        """classmethod 的 cls 不进 key，否则每次调用都是新 key。"""
        calls = []

        class Demo:
            @classmethod
            @catalog_cached(group="unit_test")
            def query(cls, space_id):
                calls.append(space_id)
                return space_id

        assert Demo.query(1) == 1
        assert Demo.query(1) == 1
        assert calls == [1]

    def test_delete_prefix_invalidates_group(self):
        """按分组前缀失效后，装饰器缓存失效。"""
        calls = []

        @catalog_cached(group="unit_test_group")
        def func(value):
            calls.append(value)
            return value

        func(1)
        catalog_cache.delete_prefix("plugin_catalog:unit_test_group")
        func(1)

        assert calls == [1, 1]


@pytest.mark.django_db
class TestFilterOptionsInvalidation:
    """筛选项缓存在「条目增减」后必须失效。

    来源同步会新增/失效目录条目，列表页筛选项里的「插件类型 / 来源」候选跟着变，
    缓存不失效就会出现「选了已消失的来源 → 列表空」。

    目录迁移初始化（`PluginMigrationService.initialize_space`）**不纳入**失效范围：
    它只发生在新空间创建时，新空间的缓存 key 从来不存在过，没有可失效的东西；
    存量空间用管理命令补做初始化时，最多滞后一个 TTL（30s），影响可忽略。
    """

    @staticmethod
    def _filter_option_keys():
        return [key for key in catalog_cache.keys() if key.startswith(FILTER_OPTIONS_CACHE.prefix)]

    def test_sync_bk_plugin_invalidates_filter_options(self):
        """蓝鲸插件授权变更同步后，筛选项缓存失效。"""
        PluginService.get_filter_options(space_id=SPACE_ID)
        assert self._filter_option_keys()

        PluginSyncService.sync_bk_plugin(SPACE_ID)

        assert self._filter_option_keys() == []


@pytest.mark.django_db
class TestCatalogCacheIntegration:
    """插件目录的缓存与 service 的配合。"""

    def test_directory_paths_is_cached_without_django_caches(self):
        """不配置任何 Django 缓存后端时，目录路径依然走缓存（第二次不查库）。"""
        PluginDirectory.objects.create(space_id=SPACE_ID, name="top", order=1)

        with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}):
            PluginService.directory_paths(SPACE_ID)

            with CaptureQueriesContext(connection) as ctx:
                paths = PluginService.directory_paths(SPACE_ID)

        directory_queries = [q for q in ctx.captured_queries if DIRECTORY_TABLE in q["sql"]]
        assert directory_queries == []
        assert paths

    def test_source_display_names_is_cached(self):
        """来源展示名是低频变化数据，第二次取不再查库。"""
        from bkflow.plugin_catalog.services.source_group_service import SourceGroupService

        first = SourceGroupService.source_display_names(SPACE_ID)
        second = SourceGroupService.source_display_names(SPACE_ID)

        assert first == second
        assert first["builtin"] == "BKFlow"
