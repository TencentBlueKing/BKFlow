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

import functools
import hashlib
import inspect
import json
import threading
import time

from bkflow.plugin_catalog.constants import CATALOG_CACHE_PREFIX, CATALOG_CACHE_TTL

# 缓存里「不存在」与「值为 None」的区分标记
_MISSING = object()


class LocalTTLCache:
    """进程内 TTL 缓存。

    插件目录的短时缓存（目录路径、来源列表、筛选项）用进程内缓存实现，
    """

    MAX_ENTRIES = 2000

    def __init__(self):
        self._lock = threading.Lock()
        self._data = {}

    def get(self, key, default=None):
        """读取缓存值，过期或不存在时返回 default。"""
        hit, value = self.get_with_hit(key)
        return value if hit else default

    def get_with_hit(self, key):
        """返回 `(是否命中, 值)`。

        值本身可能是 None（如查询不到任何目录），所以用命中标记区分「没缓存」
        和「缓存了 None」。
        """
        with self._lock:
            item = self._data.get(key, _MISSING)
            if item is _MISSING:
                return False, None
            expire_at, value = item
            if expire_at is not None and expire_at <= time.monotonic():
                self._data.pop(key, None)
                return False, None
            return True, value

    def set(self, key, value, timeout=None):
        """写入缓存值，timeout 为过期秒数，None 表示不过期。"""
        expire_at = None if timeout is None else time.monotonic() + timeout
        with self._lock:
            self._data[key] = (expire_at, value)
            self._purge()

    def delete(self, key):
        """删除缓存值。"""
        with self._lock:
            self._data.pop(key, None)

    def delete_prefix(self, prefix):
        """按前缀批量删除，用于某一类缓存变更后的主动失效。"""
        with self._lock:
            for key in [key for key in self._data if key.startswith(prefix)]:
                self._data.pop(key, None)

    def keys(self):
        """当前缓存的 key 列表（排查用）。"""
        with self._lock:
            return list(self._data)

    def clear(self):
        """清空全部缓存值。"""
        with self._lock:
            self._data.clear()

    def _purge(self):
        """清理已过期条目；仍然超量时按过期时间淘汰最早的一批。"""
        now = time.monotonic()
        expired = [key for key, (expire_at, _) in self._data.items() if expire_at is not None and expire_at <= now]
        for key in expired:
            self._data.pop(key, None)

        if len(self._data) <= self.MAX_ENTRIES:
            return
        overflow = len(self._data) - self.MAX_ENTRIES
        ordered = sorted(self._data.items(), key=lambda item: item[1][0] or float("inf"))
        for key, _ in ordered[:overflow]:
            self._data.pop(key, None)


# 插件目录短时缓存实例（进程内，跨请求复用）
catalog_cache = LocalTTLCache()


class CacheGroup:
    """一个缓存分组：统一管理 key 前缀与失效入口。

    插件目录的缓存 key 形如 `plugin_catalog:{分组}:{后缀}`。把分组做成对象后，
    「缓存叫什么名字」和「怎么让它失效」绑在一起，不会出现两处拼字符串拼错：

    - service 侧声明：`@catalog_cached(group=DIRECTORY_PATHS_CACHE, ...)`
    - 数据变更时失效：`DIRECTORY_PATHS_CACHE.invalidate()`
    """

    def __init__(self, name, ttl=CATALOG_CACHE_TTL):
        self.name = name
        self.ttl = ttl
        self.prefix = f"{CATALOG_CACHE_PREFIX}:{name}"

    def invalidate(self):
        """失效该分组下的所有缓存。"""
        catalog_cache.delete_prefix(self.prefix)

    def __repr__(self):
        return f"<CacheGroup {self.name}>"


def _bind_params(func, args, kwargs):
    """把调用参数绑定成稳定的字典，并剔除 self/cls。"""
    bound = inspect.signature(func).bind(*args, **kwargs)
    bound.apply_defaults()
    params = dict(bound.arguments)
    params.pop("self", None)
    params.pop("cls", None)
    return params


def _digest(params):
    """参数摘要，用于生成默认缓存 key。"""
    payload = json.dumps(params, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def catalog_cached(group=None, key_func=None, ttl=None):
    """给「输入决定输出」的只读查询函数加短时缓存。

    用法::

        @staticmethod
        @catalog_cached(group=DIRECTORY_PATHS_CACHE, key_func=lambda space_id: str(space_id))
        def directory_paths(space_id):
            ...

    - 缓存 key 形如 `plugin_catalog:{分组}:{后缀}`，按分组可整体失效；
    - `key_func` 只接收它显式声明的参数，没声明的参数（如 view 层预解析出来的
      `directory_scope`）不进 key；它每次调用都会执行（用于生成 key），要轻量；
    - 不传 `key_func` 时用全部业务参数（剔除 self/cls）的摘要做 key；
    - 函数抛异常时不会写缓存；
    - 命中时返回的是缓存里的同一个对象，**调用方应视为只读**。
    """

    def decorator(func):
        cache_group = group if isinstance(group, CacheGroup) else CacheGroup(group or func.__name__)
        cache_ttl = cache_group.ttl if ttl is None else ttl
        key_params = set(inspect.signature(key_func).parameters) if key_func else set()
        key_accepts_kwargs = bool(key_func) and any(
            param.kind == param.VAR_KEYWORD for param in inspect.signature(key_func).parameters.values()
        )

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            params = _bind_params(func, args, kwargs)
            if key_func is None:
                suffix = _digest(params)
            else:
                wanted = params if key_accepts_kwargs else {k: v for k, v in params.items() if k in key_params}
                suffix = str(key_func(**wanted))
            key = f"{cache_group.prefix}:{suffix}"

            hit, value = catalog_cache.get_with_hit(key)
            if hit:
                return value

            value = func(*args, **kwargs)
            catalog_cache.set(key, value, cache_ttl)
            return value

        wrapper.cache_group = cache_group
        return wrapper

    return decorator


# 插件目录的缓存分组登记处：
# 新增需要主动失效的缓存时，在这里登记一个分组，再在对应 service 上声明使用。
DIRECTORY_PATHS_CACHE = CacheGroup("directory_paths")
SOURCE_DISPLAY_NAMES_CACHE = CacheGroup("source_display_names")
FILTER_OPTIONS_CACHE = CacheGroup("filter_options")
