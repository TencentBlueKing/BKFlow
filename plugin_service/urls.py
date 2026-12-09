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


from django.urls import re_path

from . import api

urlpatterns = [
    re_path(r"^list/$", api.get_plugin_list),
    re_path(r"^detail_list/$", api.get_plugin_detail_list),
    re_path(r"^tags/$", api.get_plugin_tags),
    re_path(r"^meta/$", api.get_meta),
    re_path(r"^detail/$", api.get_plugin_detail),
    re_path(r"^logs/$", api.get_logs),
    re_path(r"^app_detail/$", api.get_plugin_app_detail),
    # 空间必须进入路径，插件表单数据接口才能按空间校验插件授权。
    re_path(
        r"^data_api/(?P<space_id>\d+)/(?P<plugin_code>[^/]+)/(?P<data_api_path>.+)$",
        api.get_plugin_api_data,
    ),
    # 旧路径兼容：优先从查询参数读取 space_id；仅授权到唯一空间的插件可自动推断。
    re_path(
        r"^data_api/(?P<plugin_code>[^/]+)/(?P<data_api_path>.+)$",
        api.get_plugin_api_data_legacy,
    ),
]
