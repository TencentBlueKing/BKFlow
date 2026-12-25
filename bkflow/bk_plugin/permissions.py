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

from rest_framework import permissions

from bkflow.bk_plugin.models import BKPlugin


# 是否有插件的管理员权限
class BKPluginManagerPermission(permissions.BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False
        if getattr(view, "action", None) == "list":
            return True
        queryset = view.get_queryset() if hasattr(view, "get_queryset") else BKPlugin.objects.all()
        return BKPlugin.objects.filter_by_manager(queryset, user.username).exists()

    def has_object_permission(self, request, view, obj):
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False
        queryset = view.get_queryset() if hasattr(view, "get_queryset") else BKPlugin.objects.all()
        plugin = queryset.filter(code=obj.code).first()
        if not plugin or not isinstance(plugin.managers, list) or user.username not in plugin.managers:
            return False
        return True
