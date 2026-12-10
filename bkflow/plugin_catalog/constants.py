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

# 插件目录内系统自动操作（来源同步、初始化、AI 分类等）的统一操作人
SYSTEM_OPERATOR = "system"

# 审核不通过时写入「未启用原因」的固定文案
REJECTED_REASON = "审核不通过"

# 来源事实：插件已从来源中消失，不占用人工填写的原因字段
EXPIRED_REASON = "来源中已不存在该插件"

# API 插件身份无法解析时写入引用记录的固定原因
UNRESOLVED_API_PLUGIN_REASON = "无法解析 API 插件身份"

# 初始化插件目录时保存的配置快照说明
SNAPSHOT_NOTE = "初始化插件目录时保存；如有改动，再次初始化插件分类目录时可以恢复此配置"

# AI 自动分类写入变更记录的固定原因模板
AI_CLASSIFY_REASON_TEMPLATE = "AI 自动分类（{}）"


class SyncReason:
    """来源同步变更记录的固定原因文案。"""

    BK_PLUGIN_REVOKED = "蓝鲸插件开发人员下架"
    BK_PLUGIN_REVIVED = "蓝鲸插件开发人员重新授权，恢复到失效前状态"
    SOURCE_RETRY_EXHAUSTED = "api插件来源采集失败，重试耗尽后来源失效"
    PLUGIN_DISAPPEARED = "api插件来源中已不存在该插件"
    PLUGIN_REAPPEARED = "api插件来源重新出现，恢复到失效前状态"
    METADATA_CHANGED_TEMPLATE = "来源同步更新：{}"


# 同步元信息变更记录里的字段中文名
SYNC_METADATA_FIELD_LABELS = {
    "plugin_name": "插件名称",
    "plugin_desc": "插件描述",
    "versions": "可选版本列表",
    "default_version": "默认版本",
    "latest_version": "最新版本",
}
