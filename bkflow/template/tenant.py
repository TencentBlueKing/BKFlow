"""Interface 内的流程租户归属、共享读取与引用校验。"""

from django.conf import settings
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import PermissionDenied, ValidationError

from bkflow.utils.tenant import GLOBAL_TENANT_ID


def is_global_space(space) -> bool:
    """仅以 tenant_mode 判断全租户空间，禁止由 tenant_id 反推。"""
    return bool(space and space.tenant_mode == "global")


def resolve_template_tenant_id(request, space_id):
    """确定新建模板或复制的归属租户。

    多租户取本次已核实请求租户 R；关闭多租户时沿用空间归属以兼容旧协议。
    """
    from bkflow.space.models import Space

    if settings.ENABLE_MULTI_TENANT_MODE:
        from bkflow.utils.tenant import resolve_internal_tenant_id

        tenant_id = resolve_internal_tenant_id(request)
        if not tenant_id:
            raise PermissionDenied(_("当前请求缺少可信租户身份"))
        return tenant_id
    space = Space.objects.filter(id=space_id).first()
    return space.tenant_id if space else "default"


def get_space_or_none(space_id):
    from bkflow.space.models import Space

    return Space.objects.filter(id=space_id, is_deleted=False).first()


def get_valid_published_snapshot(template, version=None):
    """返回模板已发布且校验通过的快照。

    正式快照必须属于该模板、未删除、非草稿且非自动保存。指定 version 时
    按版本号或 md5 定位，否则读取模板当前生效的 snapshot_id。
    """
    from bkflow.template.models import TemplateSnapshot

    published = TemplateSnapshot.objects.filter(template_id=template.id, draft=False, auto_save=False, is_deleted=False)
    if version is not None:
        version_field = "version" if _space_uses_versioning(template.space_id) else "md5sum"
        snapshot = published.filter(**{version_field: version}).order_by("-id").first()
    else:
        snapshot = published.filter(id=template.snapshot_id).first()
    if snapshot is None or snapshot.draft or snapshot.auto_save or snapshot.is_deleted:
        return None
    if snapshot.template_id != template.id:
        return None
    return snapshot


def _space_uses_versioning(space_id):
    from bkflow.space.configs import FlowVersioning
    from bkflow.space.models import SpaceConfig

    return SpaceConfig.get_config(space_id=space_id, config_name=FlowVersioning.name) == "true"


def has_readable_published_snapshot(template):
    """共享读取前验证实际读取的正式快照合法，只有草稿时不对外共享。"""
    return get_valid_published_snapshot(template) is not None


def is_shared_system_template(template):
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return False
    if template.is_deleted or template.tenant_id != GLOBAL_TENANT_ID:
        return False
    space = get_space_or_none(template.space_id)
    if not is_global_space(space) or space.tenant_id != GLOBAL_TENANT_ID:
        return False
    return True


def is_template_readable(template, tenant_id):
    """判断模板是否属于请求租户的可读集合。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return True
    if template.is_deleted:
        return False
    space = get_space_or_none(template.space_id)
    if space is None:
        return False
    if template.tenant_id == tenant_id:
        return True
    if template.tenant_id is None and space.tenant_mode != "global" and space.tenant_id == tenant_id:
        # 升级窗口内尚未回填租户的存量单租户模板保持可读。
        return True
    if (
        tenant_id != GLOBAL_TENANT_ID
        and template.tenant_id == GLOBAL_TENANT_ID
        and is_global_space(space)
        and space.tenant_id == GLOBAL_TENANT_ID
    ):
        return has_readable_published_snapshot(template)
    return False


def writable_templates(space_id, tenant_id):
    """批量操作与单条写入保持相同的 single 历史 NULL 兼容范围。"""
    from bkflow.template.models import Template

    qs = Template.objects.filter(space_id=space_id, is_deleted=False)
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return qs
    space = get_space_or_none(space_id)
    if not space or not tenant_id:
        return qs.none()
    if is_global_space(space):
        return qs.filter(tenant_id=tenant_id) if space.tenant_id == GLOBAL_TENANT_ID else qs.none()
    if space.tenant_id != tenant_id:
        return qs.none()
    return qs.filter(Q(tenant_id=tenant_id) | Q(tenant_id__isnull=True))


def public_template_fields(data):
    """共享列表仅返回公开元数据。"""
    fields = ("id", "name", "desc", "tenant_id", "space_id", "version", "scope_type", "scope_value", "is_enabled")
    return {field: data[field] for field in fields if field in data}


def is_template_writable(template, tenant_id):
    """写操作、标签、发布、回滚、自动保存、删除、触发器和调试只能由归属租户执行。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return True
    if template.is_deleted:
        return False
    space = get_space_or_none(template.space_id)
    if space is None:
        return False
    if template.tenant_id == tenant_id:
        return True
    if template.tenant_id is None and space.tenant_mode != "global" and space.tenant_id == tenant_id:
        return True
    return False


def ensure_template_writable(template, tenant_id):
    if not is_template_writable(template, tenant_id):
        raise PermissionDenied(_("模板不存在或不属于当前租户"))


def get_readable_template(space_id, template_id, tenant_id, check_snapshot=True):
    """按空间、租户可读集合读取单个模板；不可见时返回 None。"""
    from bkflow.template.models import Template

    try:
        template = Template.objects.get(id=template_id, space_id=space_id, is_deleted=False)
    except Template.DoesNotExist:
        return None
    if not is_template_readable(template, tenant_id):
        return None
    if check_snapshot and is_shared_system_template(template) and template.tenant_id != tenant_id:
        if not has_readable_published_snapshot(template):
            return None
    return template


def get_template_read_pipeline_tree(template, tenant_id, version=None):
    """读取复制/详情/建任务使用的流程树。

    共享模板必须读取校验通过的正式快照，不能读取草稿或私有调试数据。
    """
    if is_shared_system_template(template) and template.tenant_id != tenant_id:
        snapshot = get_valid_published_snapshot(template, version)
        if snapshot is None:
            raise ValidationError(_("模板没有可读取的正式版本"))
        return snapshot.data
    return template.get_pipeline_tree_by_version(version)


def _iter_references(pipeline_tree):
    if not isinstance(pipeline_tree, dict):
        return
    trees = [pipeline_tree]
    while trees:
        tree = trees.pop()
        for activity in tree.get("activities", {}).values():
            if activity.get("type") == "SubProcess":
                yield activity
            elif activity.get("component", {}).get("code") == "subprocess_plugin":
                yield activity["component"].get("data", {}).get("subprocess", {}).get("value")
            if isinstance(activity.get("pipeline"), dict):
                trees.append(activity["pipeline"])


def get_deleted_subprocess_ids(space_id, pipeline_tree):
    """仅返回本空间快照中引用的软删除模板 ID，不依赖可能缺失的引用索引。"""
    from bkflow.template.models import Template

    if not space_id:
        return []
    # 草稿可能包含尚未选择模板的节点，读取状态时跳过，保存时仍严格校验。
    template_ids = set()
    for reference in _iter_references(pipeline_tree):
        if isinstance(reference, dict):
            raw_id = str(reference.get("template_id"))
            if raw_id.isdecimal() and len(raw_id) <= 19 and 0 < int(raw_id) <= 2**63 - 1:
                template_ids.add(int(raw_id))
    return list(
        Template.objects.filter(id__in=template_ids, space_id=space_id, is_deleted=True)
        .order_by("id")
        .values_list("id", flat=True)
    )


def validate_template_references(space_id, pipeline_tree, tenant_id=None, *, allow_deleted=False):
    """校验嵌套子流程模板均属于当前空间，且归属满足引用方租户的可读范围。"""
    from bkflow.template.models import Template

    template_ids = set()
    for reference in _iter_references(pipeline_tree):
        if not isinstance(reference, dict):
            raise ValidationError(_("子流程必须指定固定的模板引用"))
        template_id = reference.get("template_id")
        if isinstance(template_id, bool) or not str(template_id).isdigit() or int(template_id) <= 0:
            raise ValidationError(_("子流程模板 ID 无效"))
        template_ids.add(int(template_id))
    if not template_ids:
        return
    templates = Template.objects.filter(id__in=template_ids, space_id=space_id)
    if not allow_deleted:
        templates = templates.filter(is_deleted=False)
    if not space_id or templates.count() != len(template_ids):
        raise ValidationError(_("子流程模板不存在或不属于当前空间"))
    references = list(templates)
    if not settings.ENABLE_MULTI_TENANT_MODE or not tenant_id:
        return
    space = get_space_or_none(space_id)
    if space is None:
        raise ValidationError(_("子流程模板不存在或不属于当前空间"))
    for template in references:
        if template.tenant_id == tenant_id:
            continue
        if template.tenant_id is None and not is_global_space(space) and space.tenant_id == tenant_id:
            # 升级窗口内尚未回填租户的存量单租户模板保持可引用。
            continue
        shared_system = (
            template.tenant_id == GLOBAL_TENANT_ID
            and is_global_space(space)
            and space.tenant_id == GLOBAL_TENANT_ID
        )
        if shared_system and has_readable_published_snapshot(template):
            continue
        raise ValidationError(_("子流程模板不存在或不属于当前可引用的范围"))


def get_task_notify_config(template, task_tenant_id):
    """任务通知配置跟随模板归属；共享的 system 模板不把订阅与接收人带到其他租户任务。"""
    default_config = {
        "notify_type": {"fail": [], "success": []},
        "notify_receivers": {"more_receiver": "", "receiver_group": []},
    }
    if template is None:
        return default_config
    if settings.ENABLE_MULTI_TENANT_MODE:
        template_tenant = getattr(template, "tenant_id", None)
        if template_tenant is None:
            space = get_space_or_none(getattr(template, "space_id", None))
            if space is not None and not is_global_space(space) and space.tenant_id == task_tenant_id:
                template_tenant = task_tenant_id
        if template_tenant != task_tenant_id:
            return default_config
    return getattr(template, "notify_config", None) or default_config


def filter_readable_templates(queryset, tenant_id):
    """在查询集上应用模板可读集合（供列表/网关/内部接口复用）。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return queryset
    from bkflow.space.models import Space
    from bkflow.template.models import TemplateSnapshot

    spaces = Space.objects.filter(is_deleted=False)
    owned_space_ids = list(
        spaces.filter(tenant_id=tenant_id).values_list("id", flat=True)
    )
    global_space_ids = list(
        spaces.filter(tenant_mode="global", tenant_id=GLOBAL_TENANT_ID).values_list("id", flat=True)
    )
    owned_q = Q(tenant_id=tenant_id, space_id__in=owned_space_ids) | Q(
        tenant_id__isnull=True, space_id__in=owned_space_ids
    )
    if tenant_id == GLOBAL_TENANT_ID:
        return queryset.filter(owned_q)
    published = TemplateSnapshot.objects.filter(
        template_id__in=queryset.values("id"), draft=False, auto_save=False, is_deleted=False
    )
    shared_ids = queryset.filter(
        tenant_id=GLOBAL_TENANT_ID,
        space_id__in=global_space_ids,
        is_deleted=False,
        id__in=published.values("template_id"),
    ).values("id")
    return queryset.filter(owned_q | Q(id__in=shared_ids))
