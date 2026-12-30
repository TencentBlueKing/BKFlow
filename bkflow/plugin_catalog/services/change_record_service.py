"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited,
a Tencent company. All rights reserved.
Licensed under the MIT License (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the
specific language governing permissions and limitations under the License.
"""

import logging

from bkflow.plugin_catalog.models import CatalogChangeSource, PluginChangeRecord

logger = logging.getLogger(__name__)


class ChangeRecordService:
    """
    插件目录变更记录的写入入口（本期只写不读：无查询接口、无审计页面）。
    """

    @classmethod
    def record(
        cls,
        space_id,
        instance_id,
        operate_type,
        operator,
        before_value=None,
        after_value=None,
        method="",
        reason="",
        request_id="",
        operate_source=CatalogChangeSource.WEB,
        fail_silently=False,
        plugin_type="",
        source_key="",
        plugin_code="",
    ):
        """
        写一条变更记录。

        :param space_id: 空间 ID
        :param instance_id: 变更对象实例 ID（插件条目 id / 目录 id / 空间 id）
        :param plugin_type/source_key/plugin_code: 插件业务身份（插件变更时由 record_entry_change 自动填）；
            目录级/空间级操作没有插件身份时留空
        :param operate_type: CatalogChangeType 中的操作类型
        :param operator: 操作人
        :param before_value: 变更前值（JSON 可序列化）
        :param after_value: 变更后值（JSON 可序列化）
        :param method: 触发的操作方法名（如 plugins/status）
        :param reason: 变更原因（下架原因等）
        :param request_id: 请求链路 ID，便于与网关/前端日志对齐
        :param operate_source: CatalogChangeSource 中的操作来源
        :param fail_silently: True 时写入失败只记日志、不影响业务事务
        """
        try:
            return PluginChangeRecord.objects.create(
                space_id=space_id,
                instance_id=instance_id,
                operate_type=operate_type,
                operate_source=operate_source,
                operator=operator or "",
                plugin_type=plugin_type,
                source_key=source_key,
                plugin_code=plugin_code,
                before_value=before_value or {},
                after_value=after_value or {},
                method=method,
                reason=reason or "",
                request_id=request_id or "",
            )
        except Exception:
            logger.exception(
                "插件目录变更记录写入失败: space_id=%s, operate_type=%s, instance_id=%s",
                space_id,
                operate_type,
                instance_id,
            )
            if fail_silently:
                return None
            raise

    @classmethod
    def record_entry_change(cls, space_id, entry, before_value, operate_type, operator, **kwargs):
        """记录单个插件条目的变更：前后值统一由条目快照生成，避免各调用点口径不一。"""
        return cls.record(
            space_id=space_id,
            instance_id=entry.id,
            operate_type=operate_type,
            operator=operator,
            before_value=before_value,
            after_value=cls.entry_snapshot(entry),
            plugin_type=entry.plugin_type,
            source_key=entry.source_key,
            plugin_code=entry.plugin_code,
            **kwargs,
        )

    @staticmethod
    def entry_snapshot(entry):
        """插件条目关键字段快照，作为变更记录的前后值。"""
        return {
            "plugin_type": entry.plugin_type,
            "source_key": entry.source_key,
            "plugin_code": entry.plugin_code,
            "plugin_name": entry.plugin_name,
            "plugin_desc": entry.plugin_desc,
            "status": entry.status,
            "directory_id": entry.directory_id,
            "recommended": entry.recommended,
            "disable_reason": entry.disable_reason,
            "replace_plugin_id": entry.replace_plugin_id,
        }
