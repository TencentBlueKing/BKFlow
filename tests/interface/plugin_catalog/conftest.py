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

import pytest

from bkflow.plugin_catalog.cache import catalog_cache


@pytest.fixture(autouse=True)
def clear_catalog_cache():
    """插件目录用了短时缓存（目录路径、来源名、筛选项）。

    缓存是进程内共享的，会跨用例残留，每个用例前后清一次。
    """
    catalog_cache.clear()
    yield
    catalog_cache.clear()
