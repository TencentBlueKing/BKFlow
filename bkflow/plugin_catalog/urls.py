"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an
"AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND,
either express or implied. See the License for the specific language
governing permissions and limitations under the License.

We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from django.urls import include, re_path
from rest_framework.routers import DefaultRouter

from bkflow.plugin_catalog.views.canvas import (
    PluginCatalogMigrationViewSet,
    PluginNodeViewSet,
    PluginPickerViewSet,
)
from bkflow.plugin_catalog.views.directory import DirectoryManageViewSet
from bkflow.plugin_catalog.views.plugins import PluginAdminViewSet
from bkflow.plugin_catalog.views.strategy import StrategyViewSet

router = DefaultRouter()

# ---------------------------------------------------------------------------
# 管理后台：`plugins/` 前缀（插件条目管理）
# ---------------------------------------------------------------------------
router.register(r"plugins", PluginAdminViewSet, basename="plugin_catalog_plugin")
router.register(r"directories", DirectoryManageViewSet, basename="plugin_catalog_directory")
router.register(r"strategy", StrategyViewSet, basename="plugin_catalog_strategy")

# ---------------------------------------------------------------------------
# 画布侧只读接口：`canvas/` 前缀
# ---------------------------------------------------------------------------
router.register(r"canvas/picker", PluginPickerViewSet, basename="plugin_catalog_picker")
router.register(r"canvas", PluginCatalogMigrationViewSet, basename="plugin_catalog_migration")
router.register(r"canvas", PluginNodeViewSet, basename="plugin_catalog_node")

urlpatterns = [
    re_path(r"^", include(router.urls)),
]
