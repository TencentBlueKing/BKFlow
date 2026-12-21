"""Interface 的租户边界，独立于管理员、空间权限和 token 的 OR 组合。"""

from django.conf import settings
from django.db.models import Exists, OuterRef, Q
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import PermissionDenied

from bkflow.utils.tenant import GLOBAL_TENANT_ID, get_request_tenant_id


def is_effective_system_user(username) -> bool:
    """判断用户名是否为有效（存在且启用）的 system 租户用户。"""
    if not isinstance(username, str) or not username.strip() or username != username.strip():
        return False
    from django.apps import apps

    try:
        User = apps.get_model("account", "User")
    except LookupError:
        return False
    return User.objects.filter(username=username, is_active=True, tenant_id=GLOBAL_TENANT_ID).exists()


def validate_global_space_superusers(superusers) -> list:
    """全租户空间管理员仅允许有效 system 用户，且至少保留一位。"""
    from bkflow.exceptions import ValidationError

    if not isinstance(superusers, list) or not superusers:
        raise ValidationError("全租户空间管理员必须是非空的用户列表")
    normalized = []
    for username in superusers:
        if not isinstance(username, str) or not username.strip():
            raise ValidationError("全租户空间管理员必须是有效用户")
        normalized.append(username)
    if len(set(normalized)) != len(normalized):
        raise ValidationError("全租户空间管理员不能重复")
    invalid = [username for username in normalized if not is_effective_system_user(username)]
    if invalid:
        raise ValidationError("全租户空间管理员必须是有效的 system 租户用户")
    return normalized


def is_effective_space_admin(request, space_id) -> bool:
    """有效空间管理员：名单成员；多租户全租户空间还要求 system 身份与有效用户。"""
    from bkflow.space.configs import SuperusersConfig
    from bkflow.space.models import Space, SpaceConfig

    username = getattr(getattr(request, "user", None), "username", None)
    if not username:
        return False
    superusers = SpaceConfig.get_config(space_id, SuperusersConfig.name) or []
    if username not in superusers:
        return False
    if settings.ENABLE_MULTI_TENANT_MODE:
        space = Space.objects.filter(id=space_id, is_deleted=False).only("id", "tenant_mode").first()
        if space is None:
            return False
        if space.tenant_mode == "global":
            if getattr(request.user, "tenant_id", None) != GLOBAL_TENANT_ID:
                return False
            if getattr(request.user, "is_active", True) is False:
                return False
            return is_effective_system_user(username)
    return True


def ensure_space_management_permission(request, space_id) -> None:
    """多租户下全租户空间的管理入口仅允许有效 system 空间管理员访问。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return
    from bkflow.space.models import Space

    space = Space.objects.filter(id=space_id, is_deleted=False).only("id", "tenant_mode", "tenant_id").first()
    if space is None:
        raise PermissionDenied(_("空间不存在或不属于当前租户"))
    if space.tenant_mode == "global":
        if get_request_tenant_id(request) != GLOBAL_TENANT_ID or not is_effective_space_admin(request, space.id):
            raise PermissionDenied(_("全租户空间仅允许有效的 system 空间管理员维护"))


def _space_querysets(request, tenant_id=None):
    """返回 (请求租户 R, 当前租户自有空间, 已核实归属的 global 空间)。"""
    from bkflow.space.models import Space

    tenant_id = tenant_id or get_request_tenant_id(request)
    spaces = Space.objects.filter(is_deleted=False)
    owned_spaces = spaces.filter(tenant_id=tenant_id)
    single_spaces = owned_spaces.exclude(tenant_mode="global")
    global_spaces = spaces.filter(tenant_mode="global", tenant_id=GLOBAL_TENANT_ID)
    return tenant_id, single_spaces, global_spaces


def tenant_space_ids(request):
    """返回当前用户租户的空间，平台管理员同样受此范围限制。"""
    from bkflow.space.models import Space

    spaces = Space.objects.filter(is_deleted=False)
    if settings.ENABLE_MULTI_TENANT_MODE:
        spaces = spaces.filter(tenant_id=get_request_tenant_id(request))
    return spaces.values_list("id", flat=True)


def ensure_space_tenant(request, space_id):
    """校验入口空间归属并返回本次业务租户 R。

    global 空间允许任意已认证请求租户进入，但不改变资源归属；single 空间
    仍要求请求租户与空间所有者一致。无法证明归属时拒绝，不回退 system。
    """
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return "default"
    from bkflow.space.models import Space

    tenant_id = get_request_tenant_id(request)
    try:
        space_id = int(space_id)
    except (TypeError, ValueError):
        raise PermissionDenied(_("空间不存在或不属于当前租户"))
    space = Space.objects.filter(id=space_id, is_deleted=False).first()
    if space is None:
        raise PermissionDenied(_("空间不存在或不属于当前租户"))
    if space.tenant_mode == "global":
        if space.tenant_id != GLOBAL_TENANT_ID:
            raise PermissionDenied(_("空间归属异常"))
        return tenant_id
    if space.tenant_id != tenant_id:
        raise PermissionDenied(_("空间不存在或不属于当前租户"))
    return tenant_id


def scope_queryset(request, queryset, allow_global_labels=False, *, tenant_id=None):
    """按资源的空间与租户归属过滤；统计库通过已求值的空间 ID 避免跨库子查询。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return queryset
    from bkflow.space.models import Space
    from bkflow.template.models import Template, TemplateSnapshot

    model = queryset.model
    fields = {field.name for field in model._meta.fields}
    tenant_id, single_spaces, global_spaces = _space_querysets(request, tenant_id)
    single_ids = list(single_spaces.values_list("id", flat=True))
    global_ids = list(global_spaces.values_list("id", flat=True))
    owned_ids = single_ids + global_ids

    if model is Space:
        return queryset.filter(tenant_id=tenant_id)
    if model is TemplateSnapshot:
        owned_templates = Template.objects.filter(tenant_id=tenant_id, space_id__in=owned_ids)
        if tenant_id == GLOBAL_TENANT_ID:
            return queryset.filter(template_id__in=owned_templates.values("id"))
        shared_templates = Template.objects.filter(
            tenant_id=GLOBAL_TENANT_ID, space_id__in=global_ids, is_deleted=False
        )
        owned_snapshot_q = Q(template_id__in=owned_templates.values("id"))
        shared_snapshot_q = Q(
            template_id__in=shared_templates.values("id"), draft=False, auto_save=False, is_deleted=False
        )
        return queryset.filter(owned_snapshot_q | shared_snapshot_q)
    if model is Template:
        owned_q = Q(tenant_id=tenant_id, space_id__in=owned_ids)
        # 单租户兼容：升级窗口内尚未回填租户的存量模板仍按空间所有者可见。
        owned_q |= Q(tenant_id__isnull=True, space_id__in=single_ids)
        if tenant_id == GLOBAL_TENANT_ID:
            return queryset.filter(owned_q)
        published = TemplateSnapshot.objects.filter(
            pk=OuterRef("snapshot_id"), template_id=OuterRef("pk"), draft=False, auto_save=False, is_deleted=False
        )
        shared_q = Q(tenant_id=GLOBAL_TENANT_ID, space_id__in=global_ids, is_deleted=False)
        return queryset.annotate(_has_shared_snapshot=Exists(published)).filter(
            owned_q | (shared_q & Q(_has_shared_snapshot=True))
        )
    if model.__name__ == "TaskInstance":
        return queryset.filter(space_id__in=owned_ids, tenant_id=tenant_id)
    if model.__name__ == "PeriodicTask":
        return queryset.filter(config__space_id__in=owned_ids, config__tenant_id=tenant_id)
    if model.__name__ == "Token":
        return queryset.filter(space_id__in=owned_ids, tenant_id=tenant_id)
    if model.__name__ == "BKPlugin":
        return queryset.filter(tenant_id__in=[tenant_id, GLOBAL_TENANT_ID])
    if model.__name__ == "Trigger":
        owned = Q(tenant_id=tenant_id, space_id__in=owned_ids) | Q(tenant_id__isnull=True, space_id__in=single_ids)
        return queryset.filter(template_id__in=Template.objects.filter(owned, is_deleted=False).values("id"))
    if "tenant_id" in fields and "space_id" in fields:
        # 统计等租户维度明细：仅返回本租户在可访问空间内的数据。
        return queryset.filter(space_id__in=owned_ids, tenant_id=tenant_id)
    if "space_id" in fields:
        condition = Q(space_id__in=single_ids)
        if tenant_id == GLOBAL_TENANT_ID or allow_global_labels:
            condition |= Q(space_id__in=global_ids)
        if allow_global_labels:
            condition |= Q(space_id=-1)
        return queryset.filter(condition)
    if "template_id" in fields:
        readable_templates = scope_queryset(request, Template.objects.filter(is_deleted=False))
        return queryset.filter(template_id__in=readable_templates.values("id"))
    return queryset


class TenantScopeMixin:
    """在读取请求参数及对象时强制租户检查，随后继续执行原有权限。"""

    tenant_internal_api = False
    tenant_allow_global_labels = False
    # 统计实际是 space_id，而非 queryset 模型主键的 action 的 URL lookup
    tenant_lookup_as_space_id_actions = ()

    def _tenant_internal_request(self):
        # 仅标记为内部接口的视图可以使用模块凭证；普通用户接口不接受此绕过。
        token = getattr(self.request, "app_internal_token", None)
        return self.tenant_internal_api and bool(token) and token == settings.APP_INTERNAL_TOKEN

    def _tenant_enabled(self):
        return settings.ENABLE_MULTI_TENANT_MODE and not self._tenant_internal_request()

    def check_permissions(self, request):
        if self._tenant_enabled():
            get_request_tenant_id(request)
            self._check_tenant_parameters(request)
            queryset = getattr(self, "queryset", None)
            lookup_field = getattr(self, "lookup_field", "pk")
            lookup_kwarg = getattr(self, "lookup_url_kwarg", None) or lookup_field
            lookup = self.kwargs.get(lookup_kwarg)
            if queryset is not None and lookup is not None:
                # 部分 action 的 URL lookup 实际是 space_id，需按空间归属校验
                if getattr(self, "action", None) in self.tenant_lookup_as_space_id_actions:
                    ensure_space_tenant(request, lookup)
                else:
                    targets = queryset.filter(**{lookup_field: lookup})
                    if targets.exists() and not self._tenant_queryset(targets).exists():
                        raise PermissionDenied(_("资源不属于当前租户"))
        super().check_permissions(request)

    def _check_tenant_parameters(self, request):
        from bkflow.template.models import Template, TemplateSnapshot

        sources = [self.kwargs, request.query_params, request.data]
        space_ids = {str(data["space_id"]) for data in sources if data.get("space_id") is not None}
        if len(space_ids) > 1:
            raise PermissionDenied(_("请求中的空间 ID 不一致"))
        for space_id in space_ids:
            ensure_space_tenant(request, space_id)
        for field, model in (("template_id", Template), ("snapshot_id", TemplateSnapshot)):
            for data in sources:
                values = data.get(field + "s", [])
                if isinstance(values, str):
                    values = values.split(",")
                values = list(values)
                if data.get(field) is not None:
                    values.append(data[field])
                if not values:
                    continue
                targets = scope_queryset(request, model.objects.filter(pk__in=values))
                if space_ids:
                    if model is Template:
                        targets = targets.filter(space_id__in=space_ids)
                    else:
                        targets = targets.filter(
                            template_id__in=Template.objects.filter(space_id__in=space_ids).values("id")
                        )
                if targets.count() != len({str(value) for value in values}):
                    raise PermissionDenied(_("资源不存在或不属于当前租户"))

    def _tenant_queryset(self, queryset):
        if not self._tenant_enabled():
            return queryset
        allow_global = self.tenant_allow_global_labels and self.request.method in ("GET", "HEAD", "OPTIONS")
        return scope_queryset(self.request, queryset, allow_global_labels=allow_global)

    def get_queryset(self):
        return self._tenant_queryset(super().get_queryset())

    def filter_queryset(self, queryset):
        return self._tenant_queryset(super().filter_queryset(queryset))

    def check_object_permissions(self, request, obj):
        if self._tenant_enabled() and not self._tenant_queryset(type(obj).objects.filter(pk=obj.pk)).exists():
            raise PermissionDenied(_("资源不属于当前租户"))
        super().check_object_permissions(request, obj)
