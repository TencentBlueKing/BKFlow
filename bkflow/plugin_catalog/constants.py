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

# 插件目录的默认排序字段（列表默认按最后更新时间倒序，最新变更的排前面）
DEFAULT_ORDERING_FIELD = "update_at"

# 插件目录短时缓存时长（秒）：目录结构、来源列表、筛选项这类低频变化的数据，
# 列表页每次筛选/翻页都会重算，用短 TTL 缓存挡住重复查询
CATALOG_CACHE_TTL = 30

# 插件目录缓存 key 的统一前缀：key 形如 `plugin_catalog:{分组}:{后缀}`，
# 按前缀即可批量失效某一类缓存
CATALOG_CACHE_PREFIX = "plugin_catalog"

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

# 推荐位上限：空间内被标记为「推荐」的插件条数上限（写操作侧约束）
MAX_RECOMMEND = 10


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

# 包装器插件 code 集合：这些组件本身不是"可独立管理的插件"，而是代理/容器型节点
#   - remote_plugin：蓝鲸标准插件代理节点
#   - uniform_api：统一 API（开放插件）代理节点
#   - subprocess_plugin：子流程节点
#   - ai_decision：AI 决策节点在引擎侧展开的内部组件
WRAPPER_CODES = {"remote_plugin", "uniform_api", "subprocess_plugin", "ai_decision"}

# 不纳入「空间插件目录」的内置插件：这类是**功能入口**（子画布等），由画布自己的
# 入口单独选择，不需要作为业务插件参与目录管理（设计稿插件列表页不展示它们）。
# 与 WRAPPER_CODES 的区别：WRAPPER_CODES 是"代理/容器型节点"，在画布插件选择器里
# 也不出现、流程保存时也不校验；本集合里的插件画布侧**照常可用**（前端有专门的
# 选择入口），只是不进「空间插件目录」这张管理表。所以不能并进 WRAPPER_CODES，
# 否则画布选不到、流程保存还会被 guard_service 拦下。
CATALOG_EXCLUDED_BUILTIN_CODES = {"subcanvas_plugin"}
