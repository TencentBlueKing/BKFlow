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
from django.contrib import admin

from bkflow.plugin_catalog.constants import DEFAULT_ORDERING_FIELD
from bkflow.plugin_catalog.models import (
    PluginChangeRecord,
    PluginDirectory,
    SourceSyncState,
    SpacePluginCatalogEntry,
    TemplatePluginReference,
)


class PluginDirectoryAdmin(admin.ModelAdmin):
    list_display = ("id", "space_id", "name", "parent", "order", "update_time")
    list_filter = ("space_id",)
    search_fields = ("space_id", "name")
    ordering = ("-update_time",)


class SpacePluginCatalogEntryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "space_id",
        "plugin_type",
        "source_key",
        "plugin_code",
        "status",
        "directory",
        "recommended",
        "is_deleted",
        "update_at",
    )
    list_filter = ("status", "plugin_type", "recommended", "is_deleted")
    search_fields = ("space_id", "plugin_code", "source_key")
    ordering = (f"-{DEFAULT_ORDERING_FIELD}",)


class TemplatePluginReferenceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "space_id",
        "template_id",
        "role",
        "plugin_type",
        "source_key",
        "plugin_code",
        "node_id",
        "node_name",
        "resolved",
    )
    list_filter = ("role", "plugin_type", "resolved")
    search_fields = ("space_id", "template_id", "plugin_code", "node_id")
    ordering = ("-update_time",)


class PluginChangeRecordAdmin(admin.ModelAdmin):
    """变更记录只提供只读查询（设计文档"不新增审计页面"），便于运维直接排查
    "这个插件为什么用不了了、是谁改的"。"""

    list_display = (
        "id",
        "space_id",
        "plugin_type",
        "source_key",
        "plugin_code",
        "operate_type",
        "operate_source",
        "operator",
        "instance_id",
        "method",
        "reason",
        "request_id",
        "operate_date",
    )
    list_filter = ("space_id", "plugin_type", "operate_type", "operate_source")
    search_fields = ("space_id", "operator", "plugin_code", "source_key", "instance_id", "request_id", "method")
    ordering = ("-operate_date",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class SourceSyncStateAdmin(admin.ModelAdmin):
    """来源同步状态只读查询：排障用（上次成功时间 / 最近错误 / 重试状态 / 代次）。

    这张表是同步机制的状态机（有限重试 + 代次判断），人工改动会破坏机制，
    所以和变更记录一样只提供只读查询。
    """

    list_display = (
        "id",
        "space_id",
        "source_key",
        "last_synced_at",
        "last_error_type",
        "last_error",
        "retry_count",
        "next_retry_at",
        "exhausted",
        "config_generation",
        "collect_generation",
    )
    list_filter = ("space_id", "last_error_type", "exhausted")
    search_fields = ("space_id", "source_key")
    ordering = ("-last_synced_at",)
    readonly_fields = (
        "space_id",
        "source_key",
        "config_generation",
        "collect_generation",
        "retry_count",
        "next_retry_at",
        "exhausted",
        "last_error",
        "last_error_type",
        "last_synced_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(PluginDirectory, PluginDirectoryAdmin)
admin.site.register(SpacePluginCatalogEntry, SpacePluginCatalogEntryAdmin)
admin.site.register(TemplatePluginReference, TemplatePluginReferenceAdmin)
admin.site.register(PluginChangeRecord, PluginChangeRecordAdmin)
admin.site.register(SourceSyncState, SourceSyncStateAdmin)
