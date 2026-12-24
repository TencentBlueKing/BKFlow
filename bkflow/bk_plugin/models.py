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

import logging
from enum import Enum

from django.conf import settings
from django.db import connections, models, transaction
from django.utils.timezone import localtime
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import ValidationError

from bkflow.constants import ALL_SPACE, WHITE_LIST
from bkflow.exceptions import PluginUnAuthorization

logger = logging.getLogger("root")


def extract_remote_plugin_codes(pipeline_tree):
    """递归提取流程树（含嵌套子流程）中所有蓝鲸远程插件（remote_plugin）的 plugin_code。"""
    if not isinstance(pipeline_tree, dict):
        return []
    codes = []
    seen = set()
    trees = [pipeline_tree]
    while trees:
        tree = trees.pop()
        if not isinstance(tree, dict):
            continue
        activities = tree.get("activities")
        if not isinstance(activities, dict):
            continue
        for node in activities.values():
            if not isinstance(node, dict):
                continue
            if node.get("type") == "ServiceActivity":
                component = node.get("component")
                if isinstance(component, dict) and component.get("code") == "remote_plugin":
                    plugin_code_field = None
                    data = component.get("data")
                    if isinstance(data, dict) and "plugin_code" in data:
                        plugin_code_field = data.get("plugin_code")
                    else:
                        inputs = component.get("inputs")
                        if isinstance(inputs, dict) and "plugin_code" in inputs:
                            plugin_code_field = inputs.get("plugin_code")
                    code = plugin_code_field.get("value") if isinstance(plugin_code_field, dict) else plugin_code_field
                    if isinstance(code, str) and code and code not in seen:
                        seen.add(code)
                        codes.append(code)
            nested_pipeline = node.get("pipeline")
            if isinstance(nested_pipeline, dict):
                trees.append(nested_pipeline)
    return codes


class BKPluginManager(models.Manager):
    def for_space(self, space_id):
        """统一目录和详情入口的租户范围，system 插件可共享。"""
        if not settings.ENABLE_MULTI_TENANT_MODE:
            return self.all()
        from bkflow.bk_plugin.tenant import get_plugin_tenant_id

        return self.filter(tenant_id__in=[get_plugin_tenant_id(space_id), "system"])

    def filter_by_manager(self, queryset, username):
        """按负责人列表精确匹配插件，兼容不同数据库的 JSON 查询语义。"""
        if not isinstance(username, str) or not username:
            return queryset.none()
        candidates = queryset
        connection = connections[queryset.db]
        if connection.features.supports_json_field_contains:
            candidates = candidates.filter(managers__contains=[username])
        matched_codes = [
            plugin.code
            for plugin in candidates.only("code", "managers")
            if isinstance(plugin.managers, list) and username in plugin.managers
        ]
        return queryset.filter(code__in=matched_codes)

    def fill_plugin_info(self, remote_plugin):
        """
        将最新插件信息封装为本地蓝鲸插件
        """
        managers = (
            remote_plugin["profile"]["contact"].replace(";", ",").split(",")
            if remote_plugin["profile"]["contact"]
            else [remote_plugin["plugin"]["creator"]]
        )

        return BKPlugin(
            code=remote_plugin["plugin"]["code"],
            name=remote_plugin["plugin"]["name"],
            logo_url=remote_plugin["plugin"]["logo_url"],
            tag=remote_plugin["profile"]["tag"] or 0,
            created_time=remote_plugin["plugin"]["created"],
            updated_time=remote_plugin["plugin"]["updated"],
            introduction=remote_plugin["profile"]["introduction"],
            managers=managers,
        )

    def is_same_plugin(self, plugin_a, plugin_b, fields_to_compare):
        for field in fields_to_compare:
            if getattr(plugin_a, field) != getattr(plugin_b, field):
                return False
        return True

    def sync_bk_plugins(self, remote_plugins_dict, tenant_id=None):
        """
        批量更新插件信息
        """
        if settings.ENABLE_MULTI_TENANT_MODE:
            return self._sync_tenant_plugins(remote_plugins_dict, tenant_id)
        if not remote_plugins_dict:
            return
        # 比较插件code和更新时间
        local_plugins = {plugin.code: plugin for plugin in self.all()}
        local_plugin_codes = set(local_plugins.keys())
        remote_plugin_codes = set(remote_plugins_dict.keys())
        codes_to_add = set(remote_plugin_codes - local_plugin_codes)
        codes_to_delete = set(local_plugin_codes - remote_plugin_codes)
        codes_to_compare = set(local_plugin_codes & remote_plugin_codes)
        plugins_to_update = set()
        # 单租户同步不改变已记录的租户归属，也不依赖远端新字段。
        fields_to_compare = [f.name for f in BKPlugin._meta.fields if not f.primary_key and f.name != "tenant_id"]
        for code in codes_to_compare:
            remote_plugin = self.fill_plugin_info(remote_plugins_dict[code])
            local_plugin = local_plugins[code]
            if not self.is_same_plugin(remote_plugin, local_plugin, fields_to_compare):
                plugins_to_update.add(remote_plugin)
                continue
        plugins_to_add = [self.fill_plugin_info(remote_plugins_dict[code]) for code in codes_to_add]
        # 开启事务进行批量操作
        with transaction.atomic():
            if codes_to_delete:
                self.filter(code__in=codes_to_delete).delete()
            if codes_to_add:
                self.bulk_create(plugins_to_add)
            if plugins_to_update:
                self.bulk_update(plugins_to_update, fields=fields_to_compare)
        logger.info("本次蓝鲸插件同步，删除{}个".format(len(codes_to_delete)))
        logger.info("本次蓝鲸插件同步，新增{}个".format(len(codes_to_add)))
        logger.info("本次蓝鲸插件同步，更新{}个".format(len(plugins_to_update)))

    @transaction.atomic
    def _sync_tenant_plugins(self, remote_plugins_dict, tenant_id):
        """完整拉取成功后更新一个租户；空结果也只清理该租户，未知归属留待重同步。"""
        if not isinstance(tenant_id, str) or not tenant_id.strip() or len(tenant_id) > 64:
            raise ValidationError("插件同步缺少有效租户")
        remote_plugins = {}
        for info in remote_plugins_dict.values():
            # 当前 PaaS 目录 API 按 Application.tenant_id 精确过滤，返回体不含租户字段。
            declared_tenant = info["plugin"].get("tenant_id")
            if declared_tenant is not None and declared_tenant != tenant_id:
                raise ValidationError("插件目录返回的租户与同步范围不一致")
            plugin = self.fill_plugin_info(info)
            plugin.tenant_id = tenant_id
            remote_plugins[plugin.code] = plugin
        local_plugins = {
            plugin.code: plugin
            for plugin in self.select_for_update().filter(
                models.Q(tenant_id=tenant_id) | models.Q(code__in=remote_plugins)
            )
        }
        for code in remote_plugins:
            if code in local_plugins and local_plugins[code].tenant_id not in ("", tenant_id):
                raise ValidationError("同一插件 code 出现在不同租户，拒绝覆盖已有归属")
        to_delete = set(local_plugins) - set(remote_plugins)
        if to_delete:
            self.filter(tenant_id=tenant_id, code__in=to_delete).delete()
        to_create = [plugin for code, plugin in remote_plugins.items() if code not in local_plugins]
        to_update = [plugin for code, plugin in remote_plugins.items() if code in local_plugins]
        if to_create:
            self.bulk_create(to_create)
        if to_update:
            self.bulk_update(to_update, fields=[f.name for f in BKPlugin._meta.fields if not f.primary_key])
        logger.info("租户插件同步完成 tenant_id=%s count=%s", tenant_id, len(remote_plugins))


class BKPlugin(models.Model):
    """
    蓝鲸插件数据
    """

    code = models.CharField(_("插件code"), primary_key=True, max_length=100)
    name = models.CharField(_("插件名称"), max_length=255)
    tag = models.IntegerField(_("插件隶属分类"), db_index=True, null=False)
    logo_url = models.CharField(_("插件图片url"), max_length=255)
    created_time = models.CharField(_("插件创建时间"), null=True, blank=True, max_length=255)
    updated_time = models.CharField(_("插件更新时间"), null=True, blank=True, max_length=255)
    introduction = models.CharField(_("插件简介"), max_length=255)
    managers = models.JSONField(_("插件管理员列表"), default=list)
    extra_info = models.JSONField(_("额外信息"), default=dict)
    tenant_id = models.CharField(_("插件所属租户"), max_length=64, default="", blank=True, db_index=True)

    objects = BKPluginManager()

    class Meta:
        verbose_name = "蓝鲸插件"
        verbose_name_plural = "蓝鲸插件"


class AuthStatus(int, Enum):
    authorized = 1
    unauthorized = 0


def get_default_config():
    return {WHITE_LIST: [ALL_SPACE]}


def get_default_list_config():
    return {WHITE_LIST: [{"id": ALL_SPACE, "name": ALL_SPACE}]}


class BKPluginAuthorizationManager(models.Manager):
    @staticmethod
    def is_authorization_enabled():
        """统一读取蓝鲸插件二次授权开关，支持 settings 覆盖。"""
        return bool(getattr(settings, "ENABLE_BK_PLUGIN_AUTHORIZATION", False))

    def get_codes_by_space_id(self, space_id):
        """
        根据空间ID获取已被授权的插件code
        """
        space_id_str = str(space_id)
        authorized_dict = self.filter(status=AuthStatus.authorized.value)
        result_codes = []
        for obj in authorized_dict:
            white_list = obj.white_list
            if ALL_SPACE in white_list or space_id_str in white_list:
                result_codes.append(obj.code)
        return result_codes

    def get_authorized_codes_for_space(self, space_id, candidate_codes=None):
        """
        获取指定空间下已授权的插件 code 集合。
        :param space_id: 空间 ID
        :param candidate_codes: 可选候选插件 code 集合，传入时仅过滤候选集以减少全表扫描
        :return: 开启授权时返回已授权 code 集合；关闭授权时，若传入 candidate_codes 返回其集合，否则返回 None
        """
        if not self.is_authorization_enabled():
            return set(candidate_codes) if candidate_codes is not None else None
        space_id_str = str(space_id)
        queryset = self.filter(status=AuthStatus.authorized.value)
        if candidate_codes is not None:
            if not candidate_codes:
                return set()
            queryset = queryset.filter(code__in=candidate_codes)
        return {obj.code for obj in queryset if ALL_SPACE in obj.white_list or space_id_str in obj.white_list}

    def is_authorized_for_space(self, code: str, space_id) -> bool:
        """检查单个蓝鲸插件是否已授权给指定空间。"""
        if not self.is_authorization_enabled():
            return True
        auth = self.filter(code=code, status=AuthStatus.authorized.value).first()
        if not auth:
            return False
        white_list = auth.white_list
        return ALL_SPACE in white_list or str(space_id) in white_list

    # 批量检查插件授权状态
    def batch_check_authorization(self, exist_code_list, space_id):
        if not self.is_authorization_enabled() or not exist_code_list:
            return
        unique_codes = list(dict.fromkeys(exist_code_list))
        authorized_codes = self.get_authorized_codes_for_space(space_id, candidate_codes=unique_codes)

        unauthorized_plugins = [code for code in unique_codes if code not in authorized_codes]
        if unauthorized_plugins:
            logger.warning(f"流程中存在未授权插件：{unauthorized_plugins}")
            raise PluginUnAuthorization(f"流程中存在未授权插件：{unauthorized_plugins}")

    def check_pipeline_tree_authorization(self, pipeline_tree, space_id):
        """校验流程树（含嵌套子流程）中引用的蓝鲸插件是否已授权给指定空间。"""
        if not self.is_authorization_enabled() or not pipeline_tree:
            return
        from bkflow.template.tenant import iter_referenced_pipeline_trees

        codes = extract_remote_plugin_codes(pipeline_tree)
        for child in iter_referenced_pipeline_trees(space_id, pipeline_tree):
            codes.extend(extract_remote_plugin_codes(child))
        self.batch_check_authorization(codes, space_id)


class BKPluginAuthorization(models.Model):
    """
    蓝鲸插件的授权记录
    """

    AUTH_STATUS_CHOICES = (
        (AuthStatus.authorized, _("已授权")),
        (AuthStatus.unauthorized, _("未授权")),
    )

    code = models.CharField(_("插件code"), unique=True, max_length=100)
    status = models.IntegerField(_("授权状态"), choices=AUTH_STATUS_CHOICES, default=AuthStatus.unauthorized.value)
    status_update_time = models.DateTimeField(_("最近一次授权操作时间"), null=True, blank=True)
    config = models.JSONField(_("授权配置，如使用范围等"), default=get_default_config)
    status_updator = models.CharField(_("最近一次授权操作的人员名称"), max_length=100, blank=True, default="")

    objects = BKPluginAuthorizationManager()

    class Meta:
        verbose_name = "蓝鲸插件授权记录"
        verbose_name_plural = "蓝鲸插件授权记录"

    @property
    def white_list(self):
        if not isinstance(self.config, dict):
            return []
        raw_white_list = self.config.get(WHITE_LIST, [])
        if not isinstance(raw_white_list, list):
            return []
        result = []
        for item in raw_white_list:
            value = item.get("id") if isinstance(item, dict) else item
            if value is None or value == "":
                continue
            result.append(str(value))
        return result

    def to_json(self):
        return {
            "code": self.code,
            "status": self.status,
            "status_update_time": (
                localtime(self.status_update_time).strftime("%Y-%m-%d %H:%M:%S") if self.status_update_time else ""
            ),
            "config": self.config,
            "status_updator": self.status_updator,
        }
