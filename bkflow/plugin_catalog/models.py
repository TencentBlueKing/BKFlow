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

from django.db import models
from django.utils.translation import gettext_lazy as _

from bkflow.contrib.operation_record.models import BaseOperateRecord
from bkflow.utils.models import CommonModel


class PluginType:
    """
    统一插件类型口径：builtin/bk_plugin/api 三类
    SpacePluginCatalogEntry 记录。
    """

    BUILTIN = "builtin"
    BK_PLUGIN = "bk_plugin"
    API = "api"

    CHOICES = (
        (BUILTIN, _("内置插件")),
        (BK_PLUGIN, _("蓝鲸插件")),
        (API, _("API 插件")),
    )


class PluginCatalogStatus:
    """
    插件目录状态机（四值）：待审核 / 启用 / 已停用 / 已失效。

    对外是三大类，「不启用」是一类、内部含两个状态值：
      - `DISABLED` 已停用：管理员停用，或审核不通过。两者只体现在 `disable_reason`
        的文案上——用户停用由用户填写；审核不通过写固定文案「审核不通过」。
      - `EXPIRED`  已失效：来源里已经找不到该插件，由来源同步判定，原因固定，
        **不写入** `disable_reason`（失效属于来源事实，不得占用人工填写的原因字段，
        也不得覆盖人工填写的停用原因）。

    """

    PENDING_REVIEW = "pending_review"
    ENABLE = "enable"
    DISABLED = "disabled"
    EXPIRED = "expired"

    CHOICES = (
        (PENDING_REVIEW, _("待审核")),
        (ENABLE, _("启用")),
        (DISABLED, _("已停用")),
        (EXPIRED, _("已失效")),
    )

    # 「不启用」聚合分组：对外是一个 Tab，内部含已停用与已失效两个状态值
    NOT_ENABLE_GROUP = (DISABLED, EXPIRED)


class TemplatePluginReferenceRole:
    PUBLISHED = "published"
    DRAFT = "draft"

    CHOICES = (
        (PUBLISHED, _("线上版")),
        (DRAFT, _("草稿")),
    )


class PluginDirectory(models.Model):
    """
    空间插件目录（分类树），空间内最多两级。
    一级目录 parent 为空；二级目录的 parent 指向所属一级目录，且不可再有子级。
    排序语义：`order` 是**目录之间**的排序（同一父目录下的同级目录），不是目录内插件的排序。
    """

    space_id = models.IntegerField(_("空间ID"), db_index=True)
    parent = models.ForeignKey(
        "self",
        verbose_name=_("父级目录"),
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="children",
    )
    name = models.CharField(_("目录名称"), max_length=64)
    desc = models.CharField(_("目录描述"), max_length=256, blank=True, default="")
    order = models.IntegerField(
        _("同级目录排序号"),
        default=0,
        help_text=_(
            "目录之间的排序号：同一个父目录下的同级目录按本字段升序排列，越小越靠前。"
            "只影响目录本身的先后，与目录内插件的排列顺序无关——"
            "插件在目录内的展示顺序不由本字段决定。"
        ),
    )
    create_time = models.DateTimeField(_("创建时间"), auto_now_add=True)
    update_time = models.DateTimeField(_("更新时间"), auto_now=True)

    class Meta:
        verbose_name = _("空间插件目录")
        verbose_name_plural = _("空间插件目录")
        app_label = "plugin_catalog"
        unique_together = ("space_id", "parent", "name")
        # 同级目录先按 order 升序；order 相同时按 id 兜底，保证顺序稳定
        ordering = ["space_id", "parent_id", "order", "id"]
        indexes = [
            models.Index(fields=["space_id", "parent"]),
        ]

    def __str__(self):
        return f"{self.space_id}:{self.name}"


class SpacePluginCatalogEntry(CommonModel):
    """
    空间插件目录条目：某个插件在某个空间内的统一管理身份卡片，
    覆盖 builtin/bk_plugin/api 三类 plugin_type；
    api 类型统一覆盖 Uniform API 的 V2/V3/V4 全部协议版本
    插件身份三元组 (space_id, plugin_type, source_key, plugin_code) 唯一。
    """

    space_id = models.IntegerField(_("空间ID"), db_index=True)
    plugin_type = models.CharField(_("插件类型"), max_length=32, choices=PluginType.CHOICES)
    source_key = models.CharField(_("来源标识"), max_length=64, blank=True, default="")
    plugin_code = models.CharField(_("插件标识"), max_length=128)

    plugin_name = models.CharField(
        _("插件名称"),
        max_length=255,
        blank=True,
        default="",
        help_text=_(
            "来源侧的插件展示名，由来源同步写入并在每次同步时刷新；"
            "为空时对外回退展示 plugin_code"
        ),
    )
    plugin_desc = models.TextField(
        _("插件描述"),
        blank=True,
        default="",
        help_text=_(
            "来源侧的插件描述（用途说明），由来源同步写入并在每次同步时刷新；"
            "内置插件取自 pipeline 组件的 desc，蓝鲸插件取 introduction，API 插件取 description"
        ),
    )

    versions = models.JSONField(
        _("可选版本列表"),
        default=list,
        blank=True,
        help_text=_(
            "可选版本列表，由来源同步写入并在每次同步时刷新；"
            "API 来源 V4 协议为完整版本集合、V2/V3 协议只有唯一版本（单元素数组），"
            "内置插件为该组件的全部版本；蓝鲸标准插件没有本地版本模型，保持空数组"
        ),
    )
    default_version = models.CharField(
        _("默认版本"),
        max_length=64,
        blank=True,
        default="",
        help_text=_(
            "默认版本，由来源同步写入并在每次同步时刷新；"
            "API 来源 V2/V3 协议没有版本集合，此处存唯一版本"
        ),
    )
    latest_version = models.CharField(
        _("最新版本"),
        max_length=64,
        blank=True,
        default="",
        help_text=_(
            "最新版本，由来源同步写入并在每次同步时刷新；"
            "蓝鲸标准插件的版本由远程 meta 接口提供，不在本地维护，保持空串"
        ),
    )

    directory = models.ForeignKey(
        PluginDirectory,
        verbose_name=_("所属目录"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="entries",
        help_text=_("为空表示未分类"),
    )

    status = models.CharField(
        _("状态"),
        max_length=16,
        choices=PluginCatalogStatus.CHOICES,
        default=PluginCatalogStatus.PENDING_REVIEW,
        db_index=True,
    )

    recommended = models.BooleanField(_("是否空间推荐"), default=False)

    disable_reason = models.CharField(
        _("停用原因"),
        max_length=200,
        blank=True,
        default="",
        help_text=_(
            "停用原因：管理员停用时由用户填写；审核不通过时写固定文案「审核不通过」。"
            "展示在画布节点的「已停用」提示条与流程保存拦截提示中。"
            "选填，不填时前端统一显示「该插件已被空间管理停用」。"
            "注意：失效（来源里已找不到该插件）不写入本字段"
        ),
    )

    replace_plugin = models.ForeignKey(
        "self",
        verbose_name=_("建议替换插件"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="replaced_by_set",
    )

    found_time = models.DateTimeField(_("失效发现时间"), null=True, blank=True)

    last_synced_at = models.DateTimeField(_("最近一次来源同步时间"), null=True, blank=True)
    ever_enabled = models.BooleanField(_("是否曾经进入过可用状态"), default=False)

    pre_invalid_status = models.CharField(
        _("失效前状态"),
        max_length=16,
        blank=True,
        default="",
        help_text=_(
            "来源同步标记失效时记下的原状态（enable/pending_review/not_enable），"
            "来源重新出现后唤醒回该状态，避免恢复时被打回待审核。"
            "一次性使用：唤醒后即清空。取值为 PluginCatalogStatus 枚举，空串表示无记忆"
        ),
    )

    class Meta:
        verbose_name = _("空间插件目录条目")
        verbose_name_plural = _("空间插件目录条目")
        app_label = "plugin_catalog"
        unique_together = ("space_id", "plugin_type", "source_key", "plugin_code")
        indexes = [
            models.Index(fields=["space_id", "status"]),
            models.Index(fields=["space_id", "directory"]),
            models.Index(fields=["space_id", "recommended"]),
        ]

    def __str__(self):
        return f"{self.space_id}:{self.plugin_type}:{self.source_key}:{self.plugin_code}"


class TemplatePluginReference(models.Model):
    """
    流程当前引用插件记录：某个流程的某个节点，在线上版/草稿版里引用了哪个插件身份。
    随流程保存/发布/回滚/删除，在 Interface 同一数据库事务内按 (space_id, template_id, role)
    全量重算（先删后插），不走异步统计任务，避免「流程保存成功但引用没更新」。

    resolved=False 即"无法识别的 API 节点"（旧版 API 插件、身份解析失败），独立展示，
    不计入插件引用计数。
    """

    space_id = models.IntegerField(_("空间ID"), db_index=True)
    template_id = models.BigIntegerField(_("流程模板ID"), db_index=True)
    role = models.CharField(_("版本角色"), max_length=16, choices=TemplatePluginReferenceRole.CHOICES)

    plugin_type = models.CharField(_("插件类型"), max_length=32, choices=PluginType.CHOICES, blank=True, default="")
    source_key = models.CharField(_("来源标识"), max_length=64, blank=True, default="")
    plugin_code = models.CharField(_("插件标识"), max_length=128, blank=True, default="")
    plugin_version = models.CharField(_("插件版本"), max_length=64, blank=True, default="")

    node_id = models.CharField(_("节点ID"), max_length=64)
    node_name = models.CharField(_("节点名称"), max_length=256, blank=True, default="")

    resolved = models.BooleanField(_("是否成功解析插件身份"), default=True)
    unresolved_reason = models.CharField(_("无法识别原因"), max_length=512, blank=True, default="")

    create_time = models.DateTimeField(_("创建时间"), auto_now_add=True)
    update_time = models.DateTimeField(_("更新时间"), auto_now=True)

    class Meta:
        verbose_name = _("流程插件当前引用")
        verbose_name_plural = _("流程插件当前引用")
        app_label = "plugin_catalog"
        unique_together = ("space_id", "template_id", "role", "node_id")
        indexes = [
            models.Index(fields=["space_id", "plugin_type", "source_key", "plugin_code"]),
            models.Index(fields=["space_id", "template_id"]),
        ]

    def __str__(self):
        return f"{self.template_id}:{self.role}:{self.node_id}"


class CatalogChangeType:
    """插件变更记录的操作类型：只记录针对插件条目本身的变更。"""

    INITIALIZE = "initialize"
    UPDATE_ENTRY = "update_entry"
    TRANSITION_STATUS = "transition_status"
    UPDATE_REASON = "update_reason"
    RECOMMEND = "recommend"
    CANCEL_RECOMMEND = "cancel_recommend"
    AI_CLASSIFY = "ai_classify"
    PLUGIN_SYNC = "plugin_sync"

    CHOICES = (
        (INITIALIZE, _("初始化插件条目")),
        (UPDATE_ENTRY, _("编辑插件条目/归类")),
        (TRANSITION_STATUS, _("插件状态流转")),
        (UPDATE_REASON, _("编辑停用/下架原因")),
        (RECOMMEND, _("设为空间推荐")),
        (CANCEL_RECOMMEND, _("取消空间推荐")),
        (AI_CLASSIFY, _("AI 自动分类")),
        (PLUGIN_SYNC, _("插件同步")),
    )


class CatalogChangeSource:
    """变更记录的操作来源：区分人工操作与系统命令，回退核对时便于区分责任。"""

    WEB = "web"
    APIGW = "apigw"
    COMMAND = "command"
    AI = "ai"
    SYNC = "sync"

    CHOICES = (
        (WEB, _("管理前端")),
        (APIGW, _("对外网关")),
        (COMMAND, _("初始化命令")),
        (AI, _("AI 自动分类")),
        (SYNC, _("系统同步")),
    )


class PluginChangeRecord(BaseOperateRecord):
    """
    插件变更记录：谁在什么时候把某个插件条目改成了什么。
    """

    operate_type = models.CharField(_("操作类型"), max_length=64, choices=CatalogChangeType.CHOICES)
    operate_source = models.CharField(_("操作来源"), max_length=64, choices=CatalogChangeSource.CHOICES)

    space_id = models.IntegerField(_("空间ID"), db_index=True)

    plugin_type = models.CharField(_("插件类型"), max_length=32, blank=True, default="")
    source_key = models.CharField(_("来源标识"), max_length=64, blank=True, default="")
    plugin_code = models.CharField(_("插件标识"), max_length=128, blank=True, default="")

    before_value = models.JSONField(_("变更前值"), default=dict, blank=True, null=True)
    after_value = models.JSONField(_("变更后值"), default=dict, blank=True, null=True)

    method = models.CharField(_("操作方法"), max_length=128, blank=True, default="")
    reason = models.CharField(_("变更原因"), max_length=512, blank=True, default="")
    request_id = models.CharField(_("请求ID"), max_length=128, blank=True, default="")

    class Meta:
        verbose_name = _("插件变更记录")
        verbose_name_plural = _("插件变更记录")
        app_label = "plugin_catalog"
        indexes = [
            models.Index(fields=["space_id", "plugin_type", "source_key", "plugin_code", "operate_date"]),
        ]

    def __str__(self):
        return f"{self.space_id}:{self.plugin_type}:{self.source_key}:{self.plugin_code}:{self.operate_type}"


class SourceSyncState(models.Model):
    """
    来源同步状态：承载**有限重试**与**代次判断**两个机制。

    - **代次**：`config_generation` 是来源配置的代次标识（配置内容哈希），
      `collect_generation` 是采集代次（每次发起采集 +1）。采集期间配置被改/删时，
      旧结果晚到会因代次不一致被丢弃，不会被当成当前结果使用（避免误判插件失效）。
    """

    space_id = models.IntegerField(_("空间ID"), db_index=True)
    source_key = models.CharField(_("来源标识"), max_length=64, blank=True, default="")

    # ------------------------------------------------------------------ 代次 ----
    config_generation = models.CharField(_("配置代次"), max_length=64, blank=True, default="")
    collect_generation = models.BigIntegerField(_("采集代次"), default=0)

    # -------------------------------------------------------------- 故障与重试 ----
    retry_count = models.IntegerField(_("已重试次数"), default=0)
    next_retry_at = models.DateTimeField(_("下次快速重试时间"), null=True, blank=True)
    exhausted = models.BooleanField(_("快速重试是否已耗尽"), default=False)
    last_error = models.TextField(_("最近一次错误"), blank=True, default="")
    last_error_type = models.CharField(_("最近一次错误类型"), max_length=32, blank=True, default="")
    last_synced_at = models.DateTimeField(_("最近一次成功同步时间"), null=True, blank=True)

    class Meta:
        verbose_name = _("来源同步状态")
        verbose_name_plural = _("来源同步状态")
        app_label = "plugin_catalog"
        unique_together = ("space_id", "source_key")
        indexes = [
            models.Index(fields=["space_id", "source_key"]),
        ]

    def __str__(self):
        return f"{self.space_id}:{self.source_key or '(builtin)'}"
