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

import datetime
import logging
from copy import deepcopy

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from pipeline.core.constants import PE
from pipeline.parser.utils import replace_all_id

from bkflow.constants import (
    TEMPLATE_MD5SUM_LENGTH,
    TemplateOperationSource,
    TemplateOperationType,
    ValidateType,
)
from bkflow.contrib.api.collections.task import TaskComponentClient
from bkflow.contrib.operation_record.models import BaseOperateRecord
from bkflow.exceptions import APIResponseError, NotFoundError, ValidationError
from bkflow.pipeline_validate.handler import ValidatorHandler
from bkflow.space.configs import FlowVersioning, GatewayExpressionConfig
from bkflow.space.models import Space, SpaceConfig
from bkflow.template.utils import validate_pipeline_tree_gateway_expression
from bkflow.utils.canvas import OperateType
from bkflow.utils.md5 import compute_pipeline_md5
from bkflow.utils.models import CommonModel, CommonSnapshot
from bkflow.utils.pipeline import replace_pipeline_tree_node_ids

logger = logging.getLogger("root")


class TemplateManager(models.Manager):
    def copy_template(
        self,
        template_id,
        space_id,
        operator,
        name=None,
        desc=None,
        copy_subprocess=False,
        version=None,
        is_draft=True,
        tenant_id=None,
        created_template_ids=None,
    ):
        """
        复制流程模版 snapshot 深拷贝复制 其他浅拷贝复制 其他关联资源如 mock 数据、决策表数据等暂不拷贝
        暂不支持拷贝带决策表插件的流程

        :param created_template_ids: 可选list，用于收集本次复制过程中**新建**的模板 id
            （含递归复制的子流程）。调用方据此补做"插件引用重算"等派生数据的初始化——
            本模块不依赖 bkflow.plugin_catalog，保持依赖方向单一（plugin_catalog -> template），
            避免 template <-> plugin_catalog 的循环导入。
        """
        from bkflow.template.tenant import (
            get_template_read_pipeline_tree,
            is_template_readable,
        )

        template = self.get(id=template_id, space_id=space_id)
        if tenant_id and settings.ENABLE_MULTI_TENANT_MODE and not is_template_readable(template, tenant_id):
            raise ValidationError("源模板不存在或不属于当前可达范围")
        # 复制逻辑 snapshot 需要深拷贝
        if tenant_id and settings.ENABLE_MULTI_TENANT_MODE:
            template_pipeline_tree = get_template_read_pipeline_tree(template, tenant_id, version)
        else:
            template_pipeline_tree = template.get_pipeline_tree_by_version(version)
        if not template_pipeline_tree or "activities" not in template_pipeline_tree:
            raise ValidationError("该模板暂无流程数据，无法复制")
        if tenant_id and settings.ENABLE_MULTI_TENANT_MODE:
            from bkflow.template.tenant import validate_template_references

            validate_template_references(space_id, template_pipeline_tree, tenant_id=tenant_id)

        # 校验流程树中的网关表达式语言是否与空间配置一致
        space_gateway_expression = SpaceConfig.get_config(space_id, GatewayExpressionConfig.name)
        validate_pipeline_tree_gateway_expression(template_pipeline_tree, space_gateway_expression)
        for node in template_pipeline_tree["activities"].values():
            if node["type"] == "SubProcess":
                if copy_subprocess:
                    new_sub_template = self.copy_template(
                        node["template_id"],
                        space_id,
                        operator,
                        copy_subprocess=True,
                        version=node["version"],
                        is_draft=False,
                        tenant_id=tenant_id,
                        created_template_ids=created_template_ids,
                    )
                    node["template_id"] = new_sub_template.id
                    node["version"] = new_sub_template.version
                else:
                    continue
            elif node["type"] == "SubCanvas":
                pipeline = node.get("pipeline", {})
                for sub_node in pipeline["activities"].values():
                    if sub_node.get("component", {}).get("code") == "dmn_plugin":
                        raise ValidationError("流程中存在决策节点 暂不支持拷贝")
            elif node["component"]["code"] == "dmn_plugin":
                raise ValidationError("流程中存在决策节点 暂不支持拷贝")
        template.pk = None
        template.name = name or f"Copy {template.name}"
        template.desc = desc or template.desc

        copyed_pipeline_tree = deepcopy(template_pipeline_tree)
        pe_maps = replace_all_id(copyed_pipeline_tree)
        replace_pipeline_tree_node_ids(copyed_pipeline_tree, OperateType.CREATE_TEMPLATE.value, pe_maps[PE.activities])

        # 拷贝流程并替换节点 避免 id 重叠
        with transaction.atomic():
            # 开启事务 确保都创建成功
            if is_draft and SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true":
                copyed_snapshot = TemplateSnapshot.create_unpublished_snapshot(
                    copyed_pipeline_tree, operator, draft=True
                )
            else:
                copyed_snapshot = TemplateSnapshot.create_snapshot(copyed_pipeline_tree, operator, "1.0.0")
            template.snapshot_id = copyed_snapshot.id
            template.updated_by = operator
            template.creator = operator
            if tenant_id is not None:
                template.tenant_id = tenant_id
            template.save()
            copyed_snapshot.template_id = template.id
            copyed_snapshot.save(update_fields=["template_id"])
        # 注意：复制出来的流程的"插件引用记录"由调用方（TemplateViewSet.copy_template）负责重算，
        # 不在本模块做——template.models 不依赖 bkflow.plugin_catalog，保持依赖方向单一
        # （plugin_catalog -> template），避免 template <-> plugin_catalog 的循环导入。
        if created_template_ids is not None:
            created_template_ids.append(template.id)
        return template


class Template(CommonModel):
    """
    字段说明:
    notify_type : 通知类型存储的是一个列表
    notify_receivers : {'receiver_group': ['Maintainers'], 'more_receiver': 'username1,username2'}
    snapshot_id : 因为在新的流程中，一个版本对应一个流程，对应修改都是原地修改
    """

    id = models.BigAutoField(_("模版ID"), primary_key=True)
    space_id = models.IntegerField(_("空间ID"))
    tenant_id = models.CharField(_("租户ID"), max_length=32, null=True, blank=False)
    snapshot_id = models.BigIntegerField(_("模板对应的数据ID"))
    name = models.CharField(_("模版名称"), max_length=128)
    desc = models.CharField(_("描述"), max_length=256, null=True, blank=True)
    notify_config = models.JSONField(_("流程事件通知配置"), default=dict)
    scope_type = models.CharField(_("流程范围类型"), max_length=128, null=True, blank=True)
    scope_value = models.CharField(_("流程范围"), max_length=128, null=True, blank=True)
    source = models.CharField(_("来源"), max_length=32, null=True, blank=True, help_text=_("第三方系统对应的资源ID"))
    is_enabled = models.BooleanField(_("是否启用"), default=True)
    bk_app_code = models.CharField(_("应用编码"), max_length=128, null=True, blank=True)
    extra_info = models.JSONField(_("额外的扩展信息"), default=dict)

    objects = TemplateManager()

    class Meta:
        verbose_name = _("流程模板")
        verbose_name_plural = _("流程模板信息表")
        index_together = ["space_id", "scope_type", "scope_value"]
        indexes = [
            models.Index(fields=["space_id", "tenant_id", "is_deleted", "id"], name="tmpl_sp_tid_del_id_idx"),
        ]

    def to_json(self, with_pipeline_tree=True):
        result = {
            "id": self.id,
            "space_id": self.space_id,
            "name": self.name,
            "desc": self.desc,
            "notify_config": self.notify_config,
            "scope_type": self.scope_type,
            "scope_value": self.scope_value,
            "source": self.source,
            "version": self.version,
            "is_enabled": self.is_enabled,
            "bk_app_code": self.bk_app_code,
            "extra_info": self.extra_info,
            "creator": self.creator,
            "create_at": self.create_at,
            "update_at": self.update_at,
            "updated_by": self.updated_by,
        }
        if settings.ENABLE_MULTI_TENANT_MODE:
            result["tenant_id"] = self.tenant_id
        if with_pipeline_tree:
            result["pipeline_tree"] = self.pipeline_tree
        return result

    @classmethod
    def exists(cls, template_id, space_id):
        return cls.objects.filter(id=template_id, space_id=space_id).exists()

    @property
    def snapshot(self):
        """获取模板当前快照；快照缺失时返回未落库的空快照，保证上层读取接口不报错。"""
        try:
            return TemplateSnapshot.objects.get(id=self.snapshot_id)
        except TemplateSnapshot.DoesNotExist:
            logger.warning(
                "[Template->snapshot] snapshot does not exist, template_id=%s, snapshot_id=%s",
                self.id,
                self.snapshot_id,
            )
            return TemplateSnapshot(data={}, md5sum="", version=None)

    @property
    def pipeline_tree(self):
        return self._get_pipeline_tree(allow_deleted=False)

    def get_detail_pipeline_tree(self):
        """保留父快照中的同空间软删除引用，供详情展示和修复旧流程使用。"""
        return self._get_pipeline_tree(allow_deleted=True)

    def _get_pipeline_tree(self, *, allow_deleted):
        from bkflow.template.tenant import validate_template_references

        pipeline_tree = self.snapshot.data
        validate_template_references(
            self.space_id, pipeline_tree, tenant_id=self.tenant_id, allow_deleted=allow_deleted
        )
        return pipeline_tree

    def build_callback_data(self, operate_type):
        return {"type": "template", "data": {"id": self.id, "operate_type": operate_type}}

    def update_snapshot(self, pipeline_tree):
        if self.snapshot.has_change(pipeline_tree):
            try:
                TemplateSnapshot.objects.filter(id=self.snapshot_id).update(
                    data=pipeline_tree, md5sum=compute_pipeline_md5(pipeline_tree), create_time=datetime.datetime.now()
                )
            except Exception as e:
                logger.exception("[Template->update_snapshot] update snapshot error, error = {}".format(e))

    def create_flow(self, username) -> int:
        """
        根据模板创建flow
        """
        return

    def get_pipeline_tree_by_version(self, version=None):
        if not version:
            return self.pipeline_tree
        if self.validate_space("true"):
            data = {"version": version}
        else:
            data = {"md5sum": version}
        # 旧数据可能未填反向归属，只兼容本模板明确指向的当前快照，不能按版本全局回退。
        ownership = models.Q(template_id=self.id) | models.Q(id=self.snapshot_id, template_id__isnull=True)
        snapshot = TemplateSnapshot.objects.filter(ownership, **data).order_by("-id").first()
        if snapshot is None:
            raise ValidationError(f"Template snapshot with version {version} not found for template {self.id}")
        from bkflow.template.tenant import validate_template_references

        validate_template_references(self.space_id, snapshot.data, tenant_id=self.tenant_id)
        return snapshot.data

    @property
    def version(self):
        if self.validate_space("true"):
            return self.snapshot.version
        return self.snapshot.md5sum

    @property
    def snapshot_version(self):
        return self.snapshot.version

    def validate_space(self, target):
        return SpaceConfig.get_config(space_id=self.space_id, config_name=FlowVersioning.name) == target

    def has_published_version(self):
        """是否存在已发布的正式版本（非草稿、非自动保存和未删除的快照）"""
        return TemplateSnapshot.objects.filter(
            template_id=self.id, draft=False, auto_save=False, is_deleted=False
        ).exists()

    def get_baseline_pipeline_tree(self):
        """
        取本流程当前的基线流程树（用于"本次保存相对基线新增了哪些节点"的判定）：

        - 优先取当前草稿快照（更新草稿场景：基线=保存前的旧草稿）
        - 其次取当前已发布版本（从已发布版本再次编辑的场景）
        - 都没有则返回 None（新建流程，此时所有节点都算新增）

        该方法由插件目录的"新增已下架插件拦截"使用，
        实现放在模板侧，使 plugin_catalog 不需要反向依赖 template.models，避免循环导入。
        """
        draft = TemplateSnapshot.objects.filter(template_id=self.id, draft=True).order_by("-id").first()
        if draft is not None:
            return draft.data

        snapshot_id = getattr(self, "snapshot_id", None)
        if snapshot_id:
            snapshot = (
                TemplateSnapshot.objects.filter(id=snapshot_id, draft=False, is_deleted=False).order_by("-id").first()
            )
            if snapshot is not None:
                return snapshot.data
        return None

    @property
    def subprocess_info(self):
        """展示仍属于本空间的子流程，忽略历史索引中的失效引用。"""
        references = TemplateReference.objects.filter(root_template_id=self.id).values(
            "subprocess_template_id", "subprocess_node_id", "version", "always_use_latest"
        )
        valid_ids = {}
        for item in references:
            raw_id = item["subprocess_template_id"]
            if raw_id.isdecimal() and 0 < int(raw_id) <= 2**63 - 1:
                valid_ids[raw_id] = int(raw_id)
        if not valid_ids or not self.space_id:
            return []

        versioning = self.validate_space("true")
        version_field = "version" if versioning else "md5sum"
        # 兼容未回填归属的当前快照，排除误指向其他模板的快照。
        current_snapshot = TemplateSnapshot.objects.filter(
            models.Q(template_id=models.OuterRef("id")) | models.Q(template_id__isnull=True),
            id=models.OuterRef("snapshot_id"),
            is_deleted=False,
        )
        templates = (
            Template.objects.filter(id__in=valid_ids.values(), space_id=self.space_id, is_deleted=False)
            .annotate(current_version=models.Subquery(current_snapshot.values(version_field)[:1]))
            .in_bulk()
        )

        info = []
        versions = set()
        for item in references:
            template = templates.get(valid_ids.get(item["subprocess_template_id"]))
            if template is None:
                continue
            info.append((item, template))
            # 版本管理开关切换后，仅转换与当前模式不一致的历史引用。
            is_md5 = len(item["version"]) == TEMPLATE_MD5SUM_LENGTH
            if versioning == is_md5:
                versions.add(item["version"])

        source_field = "md5sum" if versioning else "version"
        snapshots = TemplateSnapshot.objects.filter(
            template_id__in=templates, draft=False, is_deleted=False, **{f"{source_field}__in": versions}
        ).order_by("id")
        version_map = {
            (template_id, source): target
            for template_id, source, target in snapshots.values_list("template_id", source_field, version_field)
        }

        result = []
        for item, template in info:
            version = item["version"]
            if version in versions:
                version = version_map.get((template.id, version), version if versioning else None)
            item["version"] = version
            item["expired"] = (
                version is not None and not item["always_use_latest"] and version != template.current_version
            )
            item["subprocess_template_name"] = template.name
            result.append(item)
        return result

    def outputs(self, version=None):
        data = self.get_pipeline_tree_by_version(version)

        if "constants" not in data:
            return {}

        outputs_key = data["outputs"]
        outputs = {}
        for key in outputs_key:
            if key in data["constants"]:
                outputs[key] = data["constants"][key]
        return outputs

    def update_draft_snapshot(self, pipeline_tree, username, version=None):
        try:
            template = TemplateSnapshot.objects.filter(template_id=self.id, draft=True).first()

            if template is None:
                template = TemplateSnapshot.objects.create(
                    template_id=self.id,
                    draft=True,
                    data=pipeline_tree,
                    md5sum=compute_pipeline_md5(pipeline_tree),
                    creator=username,
                    operator=username,
                )
            else:
                template.data = pipeline_tree
                template.md5sum = compute_pipeline_md5(pipeline_tree)
                template.operator = username

            if version:
                template.desc = f"基于 {version} 版本的草稿"

            template.save()
            return template

        except Exception as e:
            logger.error("[Template->update_draft_snapshot] 更新草稿快照失败，错误: %s", e)
            raise ValidationError("更新草稿版本失败")

    def release_template(self, data):
        version = data.get("version")
        if not version:
            raise ValidationError("版本号不能为空")
        try:
            draft_snapshot = TemplateSnapshot.objects.filter(template_id=self.id, draft=True).order_by("-id").first()
            if draft_snapshot is None:
                if not data.get("force", False):
                    logger.warning(f"未找到模板（ID: {self.id}）的草稿快照（draft=True）")
                    raise ValidationError(f"该模板{self.id}没有草稿版本")
                # 强制发布仅以当前已落库的快照兜底；快照缺失时 pipeline_tree 为 {}，不得固化为正式版本
                pipeline_tree = self.pipeline_tree
            else:
                pipeline_tree = draft_snapshot.data

            if not pipeline_tree:
                raise ValidationError(f"该模板{self.id}缺少可发布的流程数据")

            if data.get("is_validate", True):
                ValidatorHandler.validate(pipeline_tree, validate_type=ValidateType.TEMPLATE)

            template_snapshot = TemplateSnapshot.create_snapshot(
                pipeline_tree, data["username"], version, data.get("desc")
            )
            template_snapshot.template_id = self.id
            template_snapshot.save()

        except Exception as e:
            logger.error(f"发布模板草稿时发生错误（template_id={self.id}）: {e}", exc_info=True)
            raise ValidationError(f"发布模板失败: {e}")
        return template_snapshot


class TemplateSnapshot(CommonSnapshot):
    """
    默认模板快照
    """

    template_id = models.BigIntegerField(help_text=_("模板ID"), null=True, db_index=True)
    version = models.CharField(_("版本号"), max_length=32, null=True, blank=True, db_index=True)
    desc = models.CharField(_("描述"), max_length=255, null=True, blank=True)
    draft = models.BooleanField(_("是否草稿"), default=False)
    auto_save = models.BooleanField(_("是否自动保存"), default=False)
    creator = models.CharField(_("创建人"), max_length=64, null=True, blank=True)
    operator = models.CharField(_("操作人"), max_length=64, null=True, blank=True)
    update_time = models.DateTimeField(_("更新时间"), auto_now=True)
    is_deleted = models.BooleanField(_("是否删除"), default=False)

    class Meta:
        verbose_name = _("模板快照")
        verbose_name_plural = _("模板快照表")
        ordering = ["-id"]

    @classmethod
    def create_snapshot(cls, pipeline_tree, username, version, desc=None):
        data = {
            "data": pipeline_tree,
            "md5sum": compute_pipeline_md5(pipeline_tree),
            "creator": username,
            "operator": username,
            "version": version,
        }
        if desc:
            data["desc"] = desc
        return cls.objects.create(**data)

    @classmethod
    def create_unpublished_snapshot(cls, pipeline_tree, username, desc=None, draft=False, auto_save=False, **kwargs):
        data = {
            "data": pipeline_tree,
            "md5sum": compute_pipeline_md5(pipeline_tree),
            "creator": username,
            "operator": username,
            "desc": desc,
        }
        if draft != auto_save:
            data["draft"] = draft
            data["auto_save"] = auto_save
        else:
            raise ValidationError("draft和auto_save不能一致")
        if kwargs:
            data.update(**kwargs)
        return cls.objects.create(**data)


class TemplateOperationRecord(BaseOperateRecord):
    """模版操作记录"""

    operate_type = models.CharField(
        _("操作类型"), choices=[(_type.name, _type.value) for _type in TemplateOperationType], max_length=64
    )
    operate_source = models.CharField(
        _("操作来源"), choices=[(_source.name, _source.value) for _source in TemplateOperationSource], max_length=64
    )

    class Meta:
        verbose_name = _("模版操作记录")
        verbose_name_plural = _("模版操作记录")
        indexes = [models.Index(fields=["instance_id"])]
        ordering = ["-id"]


class TemplateMockDataManager(models.Manager):
    def batch_create(self, operator: str, space_id: int, template_id: int, mock_data: dict, *args, **kwargs):
        objs = [
            TemplateMockData(
                space_id=space_id,
                template_id=template_id,
                node_id=node_id,
                data=data["data"],
                is_default=data["is_default"],
                operator=operator,
                name=data["name"],
            )
            for node_id, mock_data_list in mock_data.items()
            for data in mock_data_list
        ]
        self.bulk_create(objs)
        return self.filter(space_id=space_id, template_id=template_id)

    def batch_update(self, operator: str, space_id: int, template_id: int, mock_data: dict, *args, **kwargs):
        existing_ones = self.filter(space_id=space_id, template_id=template_id)
        mock_data_mappings = {data.id: data for data in existing_ones}

        flatten_mock_data = (
            (node_id, data) for node_id, mock_data_list in mock_data.items() for data in mock_data_list
        )

        # 根据是否有 id 来判断是新增数据还是更新数据
        update_ones = []
        update_ids = []
        new_ones = []

        for node_id, data in flatten_mock_data:
            if "id" in data:
                data_id = data.pop("id")
                update_ids.append(data_id)
                mock_data_obj = mock_data_mappings[data_id]
                mock_data_obj.name = data["name"]
                mock_data_obj.data = data["data"]
                mock_data_obj.is_default = data["is_default"]
                mock_data_obj.operator = operator
                mock_data_obj.node_id = node_id
                update_ones.append(mock_data_obj)
            else:
                new_ones.append(
                    TemplateMockData(
                        space_id=space_id,
                        template_id=template_id,
                        node_id=node_id,
                        data=data["data"],
                        is_default=data["is_default"],
                        operator=operator,
                        name=data["name"],
                    )
                )

        remove_ids = set(mock_data_mappings.keys()) - set(update_ids)
        try:
            with transaction.atomic():
                self.bulk_update(update_ones, ["name", "data", "is_default", "operator", "update_at", "node_id"])
                self.bulk_create(new_ones)
                self.filter(id__in=remove_ids).delete()
        except Exception as e:
            logger.exception(f"[TemplateMockDataManager] mock data batch update failed: {e}")
            raise e
        return self.filter(space_id=space_id, template_id=template_id)


class TemplateMockData(models.Model):
    name = models.CharField("Mock Data Name", max_length=128)
    space_id = models.IntegerField("Space ID")
    template_id = models.BigIntegerField("Template ID")
    node_id = models.CharField("Node ID", max_length=33)
    data = models.JSONField("Mock Data")
    is_default = models.BooleanField("Is Default", default=False)
    extra_info = models.JSONField("Extra Info", null=True, blank=True)
    operator = models.CharField("operator", max_length=32, null=True, blank=True)
    create_at = models.DateTimeField(_("创建时间"), auto_now_add=True, db_index=True)
    update_at = models.DateTimeField(_("更新时间"), auto_now=True)

    objects = TemplateMockDataManager()

    class Meta:
        verbose_name = "Template Mock Data"
        verbose_name_plural = "Template Mock Data"
        ordering = ["-id"]
        index_together = ["space_id", "template_id", "node_id"]


class TemplateMockScheme(models.Model):
    space_id = models.IntegerField("Space ID")
    template_id = models.BigIntegerField("Template ID")
    data = models.JSONField("Mock Scheme Data")
    operator = models.CharField("operator", max_length=32, null=True, blank=True)
    create_at = models.DateTimeField(_("创建时间"), auto_now_add=True, db_index=True)
    update_at = models.DateTimeField(_("更新时间"), auto_now=True)

    class Meta:
        verbose_name = "Template Mock Scheme"
        verbose_name_plural = "Template Mock Scheme"
        ordering = ["-id"]
        index_together = ["space_id", "template_id"]


def _template_tenant_id(template):
    """周期配置沿用模板固化的归属，禁止从空间重新推导。"""
    tenant_id = getattr(template, "tenant_id", None)
    if settings.ENABLE_MULTI_TENANT_MODE:
        if not tenant_id:
            raise ValidationError("模板缺少租户归属，请先完成存量数据回填")
        return tenant_id
    return tenant_id or "default"


def _space_or_template_tenant_id(space_id, template_id=None):
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return None
    if template_id is not None:
        template = Template.objects.filter(id=template_id).only("tenant_id").first()
        if template and template.tenant_id:
            return template.tenant_id
    space = Space.objects.filter(id=space_id).first()
    return space.tenant_id if space else None


class BaseTriggerHandler:
    """触发器操作基类"""

    def create(self, trigger, template):
        raise NotImplementedError

    def update(self, trigger, data, template):
        raise NotImplementedError


class PeriodicTriggerHandler(BaseTriggerHandler):
    """定时触发器处理器"""

    @staticmethod
    def _timezone_config(config):
        return {"timezone": config["timezone"]} if config.get("timezone") else {}

    def create(self, trigger, template):
        client = TaskComponentClient(space_id=trigger.space_id, tenant_id=_template_tenant_id(template))
        data = {
            "name": template.name,
            "trigger_id": trigger.id,
            "template_id": trigger.template_id,
            "cron": {**trigger.config.get("cron", {}), **self._timezone_config(trigger.config)},
            "config": {
                "space_id": trigger.space_id,
                "constants": trigger.config.get("constants"),
                "scope_type": template.scope_type,
                "scope_value": template.scope_value,
                "tenant_id": _template_tenant_id(template),
            },
            "creator": template.creator,
            "extra_info": {"notify_config": template.notify_config},
        }
        result = client.create_periodic_task(data=data)
        if not result.get("result"):
            raise APIResponseError(f"create periodic_task error: {result.get('message')}")

    def update(self, trigger, data, template):
        client = TaskComponentClient(space_id=trigger.space_id, tenant_id=_template_tenant_id(template))
        update_data = {
            "name": template.name,
            "trigger_id": trigger.id,
            "cron": {**data["config"].get("cron", {}), **self._timezone_config(data["config"])},
            "config": {
                "space_id": trigger.space_id,
                "constants": data["config"].get("constants"),
                "scope_type": template.scope_type,
                "scope_value": template.scope_value,
                "tenant_id": _template_tenant_id(template),
            },
            "extra_info": {"notify_config": template.notify_config},
            "is_enabled": trigger.is_enabled,
        }
        result = client.update_periodic_task(data=update_data)
        if not result.get("result"):
            raise APIResponseError(f"update periodic_task error: {result.get('message')}")


class TriggerManager(models.Manager):
    def create_trigger(self, data, template, username):
        config = {
            "space_id": template.space_id,
            "pipeline_tree": template.pipeline_tree,
            "scope_type": template.scope_type,
            "scope_value": template.scope_value,
        }
        data["config"] = {**data["config"], **config}
        if data.get("type", Trigger.TYPE_PERIODIC) == Trigger.TYPE_PERIODIC:
            data["config"].setdefault("timezone", timezone.get_current_timezone_name())
        data["creator"] = username
        data["space_id"] = template.space_id
        data["template_id"] = template.id
        with transaction.atomic():
            trigger = Trigger.objects.create(**data)
            handler = self._get_handler(trigger.type)
            handler.create(trigger, template)
        return trigger

    def update_trigger(self, trigger, data, template, username):
        config = {
            "pipeline_tree": template.pipeline_tree,
            "scope_type": template.scope_type,
            "scope_value": template.scope_value,
        }
        data["config"] = {**data["config"], **config}
        # 编辑者切换时区不应隐式改变既有计划；未标时区的旧计划由 Engine 保留原 crontab 时区。
        if trigger.config.get("timezone"):
            data["config"].setdefault("timezone", trigger.config["timezone"])
        data["updated_by"] = username
        data["space_id"] = template.space_id
        data["template_id"] = template.id
        with transaction.atomic():
            for field, value in data.items():
                setattr(trigger, field, value)
            trigger.save()
            handler = self._get_handler(trigger.type)
            handler.update(trigger, data, template)
        return trigger

    def batch_delete_by_ids(self, space_id, trigger_ids, is_full=False, tenant_id=None):
        queryset = self.filter(space_id=space_id)
        if not is_full:
            queryset = queryset.filter(id__in=trigger_ids)
        if settings.ENABLE_MULTI_TENANT_MODE:
            if not tenant_id:
                raise ValidationError("批量删除触发器需要明确租户")
            # 模板可能已在同一事务中软删除，仍须核实空间与归属。
            templates = Template._base_manager.filter(space_id=space_id)
            space = Space.objects.get(pk=space_id, is_deleted=False)
            owned = models.Q(tenant_id=tenant_id)
            if space.tenant_mode != "global" and space.tenant_id == tenant_id:
                owned |= models.Q(tenant_id__isnull=True)
            queryset = queryset.filter(template_id__in=templates.filter(owned).values("id"))
        trigger_ids = list(queryset.values_list("id", flat=True))
        if not trigger_ids:
            return
        client = TaskComponentClient(space_id=space_id, tenant_id=tenant_id)
        result = client.batch_delete_periodic_task(data={"trigger_ids": trigger_ids})
        if not result.get("result"):
            raise APIResponseError(f"delete periodic_task error: {result.get('message')}")
        queryset.filter(id__in=trigger_ids).delete()

    def _get_handler(self, trigger_type):
        handlers = {
            Trigger.TYPE_PERIODIC: PeriodicTriggerHandler(),
        }
        handler = handlers.get(trigger_type)
        if not handler:
            raise NotFoundError(f"TriggerHandler with trigger type {trigger_type} not found")
        return handler

    def compare_constants(self, pre_constants_dict, input_constants_dict, triggers):
        """比较模板的新增常量和传入的常量，返回差异"""

        if not triggers:
            return
        pre_constants = {
            constant for constant in pre_constants_dict if pre_constants_dict[constant].get("show_type") == "show"
        }
        input_constants = {
            constant for constant in input_constants_dict if input_constants_dict[constant].get("show_type") == "show"
        }
        new_constants = input_constants - pre_constants
        for index, trigger in enumerate(triggers):
            trigger_constants = {constant for constant in trigger.get("config", {}).get("constants", {})}
            if new_constants - trigger_constants:
                cron_config = " ".join([value for time, value in trigger.get("config", {}).get("cron").items()])
                raise ValidationError(
                    f"该流程下的触发器 #{index}:{cron_config} 有以下新增参数未填写：{', '.join(new_constants - trigger_constants)}"
                )

    def batch_modify_triggers(self, template, triggers, username):
        """批量更新、创建和删除单个流程下的多个触发器"""

        input_trigger_ids = [trigger.get("id") for trigger in triggers if trigger.get("id")]
        exist_triggers = self.filter(template_id=template.id, is_deleted=False)

        # 根据入参中触发器的id集合和数据库中存在的触发器id集合，筛选出待更新、待创建和待删除的触发器id列表
        exist_triggers_dict = {trigger.id: trigger for trigger in exist_triggers}
        exist_trigger_ids = exist_triggers_dict.keys()

        invalid_ids = set(input_trigger_ids) - exist_trigger_ids
        if invalid_ids:
            raise ValidationError(f"触发器 id {sorted(invalid_ids)} 不属于当前模板(template_id={template.id})或已删除，不允许更新")

        to_update_trigger_ids = list(set(input_trigger_ids) & set(exist_trigger_ids))
        to_delete_trigger_ids = list(set(exist_trigger_ids) - set(input_trigger_ids))
        to_update_triggers = [
            trigger for trigger in triggers if trigger.get("id") and trigger.get("id") in to_update_trigger_ids
        ]
        # 没有携带id或为空则视为创建
        to_create_triggers = [trigger for trigger in triggers if not trigger.get("id")]

        for update_instance in to_update_triggers:
            trigger = exist_triggers_dict[update_instance.get("id")]
            self.update_trigger(trigger, update_instance, template, username)

        for create_instance in to_create_triggers:
            self.create_trigger(create_instance, template, username)

        # 批量删除触发器以及其对应的周期任务
        if to_delete_trigger_ids:
            self.batch_delete_by_ids(
                template.space_id, to_delete_trigger_ids, tenant_id=_template_tenant_id(template)
            )


class Trigger(CommonModel):
    # 定义触发器类型选项
    TYPE_PERIODIC = "periodic"
    TYPE_MANUAL = "manual"
    TYPE_REMOTE = "remote"

    TYPE_CHOICES = [
        (TYPE_PERIODIC, "定时"),  # 定时
        (TYPE_REMOTE, "远程"),  # 远程
    ]

    space_id = models.IntegerField(help_text="Space ID")
    template_id = models.IntegerField(help_text="Related template ID", db_index=True)
    is_enabled = models.BooleanField(default=True, help_text="Indicates whether the trigger is enabled")
    name = models.CharField(max_length=100)
    config = models.JSONField(help_text="Configuration for the trigger")
    type = models.CharField(
        max_length=20, choices=TYPE_CHOICES, default=TYPE_PERIODIC, help_text="Type of the trigger"  # 设置默认触发类型
    )

    objects = TriggerManager()

    class Meta:
        indexes = [
            models.Index(fields=["space_id", "template_id"]),
        ]


class TemplateReference(models.Model):
    """
    流程模板引用关系：直接引用
    """

    root_template_id = models.CharField(_("主流程模板ID"), max_length=32, db_index=True)
    subprocess_template_id = models.CharField(_("子流程模板ID"), max_length=32, null=False, db_index=True)
    subprocess_node_id = models.CharField(_("子流程节点 ID"), max_length=32, null=False)
    version = models.CharField(_("快照字符串的md5"), max_length=32, null=False)
    always_use_latest = models.BooleanField(_("是否永远使用最新版本"), default=False)


class DebugContext(CommonModel):
    """每模板唯一的调试上下文，跨用户共享。

    生命周期约定：按模板维度 get_or_create，**不软删除**；reset 只清空 global_vars/节点态、
    不删除该行（故 template_id 的 unique 与 CommonModel 软删除不冲突）。
    """

    STATUS_CHOICES = (("idle", "idle"), ("running", "running"), ("terminating", "terminating"))
    RUN_TYPE_CHOICES = (("global", "global"), ("step", "step"))
    RUN_STATUS_CHOICES = (
        ("not_run", "not_run"),
        ("running", "running"),
        ("waiting", "waiting"),
        ("paused", "paused"),
        ("finished", "finished"),
        ("failed", "failed"),
        ("revoked", "revoked"),
    )

    template_id = models.BigIntegerField(_("模板ID"), unique=True)
    space_id = models.IntegerField(_("空间ID"), db_index=True)
    global_vars = models.JSONField(_("调试全局变量"), default=dict, blank=True)
    tree_fingerprint = models.JSONField(_("树指纹"), default=dict, blank=True)
    # 滚动发布期间，旧实例创建记录时不会填写新增字段。
    active_config_hashes = models.JSONField(_("本次调试采用的节点配置指纹"), default=dict, blank=True, null=True)
    debug_snapshot = models.JSONField(_("最近调试结果快照"), default=None, blank=True, null=True)
    active_debug_snapshot = models.JSONField(_("运行中的调试流程快照"), default=None, blank=True, null=True)
    status = models.CharField(_("调试状态"), max_length=16, choices=STATUS_CHOICES, default="idle")
    active_task_id = models.BigIntegerField(_("当前DEBUG任务ID"), null=True, blank=True)
    active_run_type = models.CharField(_("当前调试类型"), max_length=16, choices=RUN_TYPE_CHOICES, blank=True, default="")
    active_node_id = models.CharField(_("当前单步节点ID"), max_length=33, blank=True, default="")
    last_task_id = models.BigIntegerField(_("最近DEBUG任务ID"), null=True, blank=True)
    last_run_type = models.CharField(_("最近调试类型"), max_length=16, choices=RUN_TYPE_CHOICES, blank=True, default="")
    last_run_status = models.CharField(_("最近调试状态"), max_length=16, choices=RUN_STATUS_CHOICES, default="not_run")
    last_error_detail = models.JSONField(_("最近调试错误详情"), default=dict, blank=True)
    last_inputs = models.JSONField(_("最近一次输入"), default=dict, blank=True)
    locked_by = models.CharField(_("持锁用户"), max_length=32, blank=True, default="")
    locked_at = models.DateTimeField(_("持锁时间"), null=True, blank=True)

    class Meta:
        verbose_name = _("调试上下文 DebugContext")
        verbose_name_plural = _("调试上下文 DebugContext")


class DebugNodeState(models.Model):
    """每模板每节点一份的调试态"""

    EXECUTION_MODE_CHOICES = (("real", "real"), ("mock", "mock"))
    MOCK_RESULT_CHOICES = (("success", "success"), ("fail", "fail"))
    STATUS_CHOICES = (
        ("not_run", "not_run"),
        ("running", "running"),
        ("waiting", "waiting"),
        ("paused", "paused"),
        ("finished", "finished"),
        ("failed", "failed"),
        ("revoked", "revoked"),
    )

    debug_context = models.ForeignKey(
        DebugContext, related_name="node_states", on_delete=models.CASCADE, verbose_name=_("所属上下文")
    )
    node_id = models.CharField(_("节点ID"), max_length=33)
    node_type = models.CharField(_("节点类型"), max_length=32, default="ServiceActivity")
    execution_mode = models.CharField(_("执行模式"), max_length=8, choices=EXECUTION_MODE_CHOICES, default="real")
    mock_result = models.CharField(_("Mock结果"), max_length=8, choices=MOCK_RESULT_CHOICES, default="success")
    mock_outputs = models.JSONField(_("Mock预设输出"), default=dict, blank=True)
    mock_error = models.CharField(_("Mock错误信息"), max_length=1024, blank=True, default="")
    status = models.CharField(_("运行状态"), max_length=16, choices=STATUS_CHOICES, default="not_run")
    waiting_reason = models.CharField(_("等待原因"), max_length=32, blank=True, default="")
    inputs = models.JSONField(_("最近输入快照"), default=dict, blank=True)
    outputs = models.JSONField(_("最近输出快照"), default=dict, blank=True)
    duration_ms = models.IntegerField(_("耗时(ms)"), null=True, blank=True)
    error_detail = models.JSONField(_("错误详情"), default=dict, blank=True)
    log_ref = models.JSONField(_("引擎引用"), default=dict, blank=True)
    config_hash = models.CharField(_("配置指纹"), max_length=64, blank=True, default="")
    # 允许旧实例省略该字段；空值表示尚未建立可靠的调试配置基准。
    debug_config_hash = models.CharField(_("最近调试配置指纹"), max_length=64, blank=True, null=True, default="")
    debug_node_name = models.TextField(_("最近调试节点名称"), blank=True, null=True, default=None)
    last_run_at = models.DateTimeField(_("最近运行时间"), null=True, blank=True)

    class Meta:
        verbose_name = _("调试节点态 DebugNodeState")
        verbose_name_plural = _("调试节点态 DebugNodeState")
        unique_together = (("debug_context", "node_id"),)
