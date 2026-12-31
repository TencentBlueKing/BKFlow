"""租户身份解析、升级兼容与 Engine 的内部调用边界。"""

import logging

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

logger = logging.getLogger(__name__)

# 全租户空间固定所有者，也是 system 共享资源的归属租户。
GLOBAL_TENANT_ID = "system"


class TenantIDField(serializers.CharField):
    """单租户旧请求省略租户时使用历史默认值；多租户仍要求显式传入。"""

    def __init__(self, **kwargs):
        kwargs.setdefault("max_length", 32)
        super().__init__(**kwargs)

    def validate_empty_values(self, data):
        if data is serializers.empty and not settings.ENABLE_MULTI_TENANT_MODE and not self.root.partial:
            return True, "default"
        return super().validate_empty_values(data)

    def run_validation(self, data=serializers.empty):
        # 旧登录用户的 tenant_id 可能为空；仅在单租户模式兼容该输入。
        if not settings.ENABLE_MULTI_TENANT_MODE and isinstance(data, str) and not data.strip():
            data = "default"
        return super().run_validation(data)


def _get_jwt_user(request):
    """取网关已校验过的 JWT 用户信息；非网关请求返回空字典。"""
    payload = getattr(getattr(request, "jwt", None), "payload", None)
    jwt_user = payload.get("user") if isinstance(payload, dict) else None
    return jwt_user if isinstance(jwt_user, dict) else {}


def get_request_tenant_id(request):
    """取得用户当前身份的租户，禁止缺失身份时回退到 system 或单租户协议。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return "default"
    tenant_id = getattr(getattr(request, "user", None), "tenant_id", None)
    jwt_user = _get_jwt_user(request)
    # 库内用户尚未完成租户回填时，用网关校验后的 JWT 租户替代。
    if not tenant_id and jwt_user.get("verified"):
        tenant_id = jwt_user.get("tenant_id")
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise PermissionDenied(_("当前用户缺少租户身份"))
    if jwt_user:
        if jwt_user.get("verified") and jwt_user.get("tenant_id") != tenant_id:
            raise PermissionDenied(_("登录身份与网关用户租户不一致"))
        if getattr(getattr(request, "app", None), "verified", False):
            if get_apigw_request_tenant_id(request) != tenant_id:
                raise PermissionDenied(_("用户租户与应用本次请求租户不一致"))
    return tenant_id


def get_apigw_request_tenant_id(request):
    """应用态不依赖用户：已认证全租户应用选租户，单租户应用受 JWT 归属约束。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return "default"
    app = getattr(request, "app", None)
    if not app or app.verified is not True:
        raise PermissionDenied(_("缺少已认证的网关应用身份"))
    mode = getattr(app, "tenant_mode", None)
    app_tenant = getattr(app, "tenant_id", None)
    header_tenant = request.headers.get("X-Bk-Tenant-Id")
    if mode == "global":
        # 全租户应用有权选择任意租户；该请求头只选择范围，不授予应用身份或资源权限。
        tenant_id = header_tenant
    elif mode == "single":
        tenant_id = app_tenant
        if header_tenant is not None and header_tenant != app_tenant:
            raise PermissionDenied(_("请求租户与应用所属租户不一致"))
    else:
        raise PermissionDenied(_("应用缺少有效的租户模式"))
    if not isinstance(tenant_id, str) or not tenant_id or tenant_id.strip() != tenant_id or len(tenant_id) > 32:
        raise PermissionDenied(_("应用请求缺少有效的租户 ID"))
    jwt_user = _get_jwt_user(request)
    if jwt_user.get("verified") and jwt_user.get("tenant_id") != tenant_id:
        raise PermissionDenied(_("网关用户租户与应用本次请求租户不一致"))
    return tenant_id


def resolve_internal_tenant_id(request):
    """供服务端 Interface 构造内部调用头：返回此次请求已核实的业务租户 R。

    关闭多租户时返回 None，保持旧协议不新增必填字段。网关请求优先读取
    已认证应用与请求头解析出的范围；Web / iframe 请求读取登录身份租户。
    """
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return None
    app = getattr(request, "app", None)
    if app is not None and getattr(app, "verified", False):
        return get_apigw_request_tenant_id(request)
    return get_request_tenant_id(request)


def resolve_task_tenant_id(request, space):
    """确定新建任务的归属租户：多租户取已验证发起人 R，关闭时沿用空间租户。"""
    if settings.ENABLE_MULTI_TENANT_MODE:
        return resolve_internal_tenant_id(request)
    return space.tenant_id


def get_task_tenant_id(parent_data):
    """兼容升级前已持久化且没有租户字段的 Pipeline 上下文，仅查询所属 Engine。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return "default"
    tenant_id = parent_data.get_one_of_inputs("tenant_id")
    if tenant_id:
        return tenant_id

    task_id = parent_data.get_one_of_inputs("task_id")
    if not task_id:
        raise PermissionDenied(_("Pipeline 上下文缺少任务 ID，无法解析租户身份"))

    from bkflow.task.models import TaskInstance

    tenant_id = TaskInstance.objects.only("tenant_id").filter(pk=task_id).values_list("tenant_id", flat=True).first()
    if not tenant_id:
        raise PermissionDenied(_("任务缺少租户归属，请先完成存量数据回填"))
    return tenant_id


def verify_global_gateway_app(request, expected_code):
    """网关中间件会给缺失字段补空串，须同时核对原始应用身份和显式空租户。"""
    app = getattr(request, "app", None)
    payload = getattr(getattr(request, "jwt", None), "payload", None)
    raw = payload.get("app") if isinstance(payload, dict) else None
    if (
        not expected_code
        or getattr(app, "verified", None) is not True
        or getattr(app, "bk_app_code", None) != expected_code
        or getattr(app, "tenant_mode", None) != "global"
        or getattr(app, "tenant_id", None) != ""
        or not isinstance(raw, dict)
        or raw.get("verified") is not True
        or raw.get("tenant_mode") != "global"
        or raw.get("tenant_id") != ""
        or (raw.get("bk_app_code") or raw.get("app_code")) != expected_code
    ):
        raise PermissionDenied(_("全租户应用身份缺失或与空间绑定不一致"))


def verified_gateway_username(request, tenant_id):
    """用户态操作必须同时核对网关已验证用户和实际登录用户。"""
    identity = _get_jwt_user(request)
    username = identity.get("bk_username") or identity.get("username")
    user = getattr(request, "user", None)
    name_valid = isinstance(username, str) and bool(username) and username == username.strip()
    checks = {
        "verified": identity.get("verified") is True,
        "jwt_tenant_match": identity.get("tenant_id") == tenant_id,
        "name_valid": name_valid,
        "aliases_match": all(identity[key] == username for key in ("username", "bk_username") if key in identity),
        "authenticated": getattr(user, "is_authenticated", False) is True,
        "active": getattr(user, "is_active", True) is True,
        "user_tenant_match": getattr(user, "tenant_id", None) == tenant_id,
        "user_name_match": name_valid and getattr(user, "username", None) == username,
    }
    if not all(checks.values()):
        # 仅输出校验布尔值，不记录网关载荷、租户或用户标识。
        logger.warning("Gateway user identity check failed: %s", checks)
        raise PermissionDenied(_("网关用户与当前身份不一致或未通过验证"))
    return username


def ensure_operator_identity(request, operator, space_id):
    """global 暂不接受无法通过可信用户目录验证的代办，single 保留原应用态协议。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return
    from bkflow.space.models import Space

    space = getattr(request, "verified_gateway_space", None)
    if space is None or str(space.pk) != str(space_id):
        space = Space.objects.only("tenant_mode").get(pk=space_id, is_deleted=False)
    if space.tenant_mode != "global":
        return
    username = verified_gateway_username(request, get_apigw_request_tenant_id(request))
    if operator != username:
        raise PermissionDenied(_("操作人必须与当前认证用户一致"))


class EngineTenantScopeMixin:
    """Engine 用户操作经 Interface 授权；多租户内部请求同时绑定空间与租户。"""

    @staticmethod
    def _admin_cross_space_compat(request):
        """单租户平台管理员保留旧的跨空间查看能力；多租户仍强制收敛。"""
        return (
            not settings.ENABLE_MULTI_TENANT_MODE
            and getattr(settings, "ENGINE_ADMIN_CROSS_SPACE_COMPAT", True)
            and request.headers.get(settings.APP_INTERNAL_FROM_SUPERUSER_HEADER_KEY) == "1"
        )

    @staticmethod
    def _internal_tenant_id(request):
        tenant_id = request.headers.get(settings.APP_INTERNAL_TENANT_ID_HEADER_KEY)
        if not isinstance(tenant_id, str) or not tenant_id.strip() or len(tenant_id) > 255:
            raise PermissionDenied(_("模块调用缺少有效的租户 ID"))
        return tenant_id

    def check_permissions(self, request):
        space_id = request.headers.get(settings.APP_INTERNAL_SPACE_ID_HEADER_KEY)
        admin_cross_space = self._admin_cross_space_compat(request)
        tenant_id = None
        if settings.ENABLE_MULTI_TENANT_MODE:
            token = getattr(request, "app_internal_token", None)
            if not token or token != settings.APP_INTERNAL_TOKEN:
                raise PermissionDenied(_("多租户 Engine 接口仅接受已认证的模块调用"))
            if not space_id or not str(space_id).isdigit():
                raise PermissionDenied(_("模块调用缺少有效的空间 ID"))
            tenant_id = self._internal_tenant_id(request)
        if space_id and space_id != "0" and not admin_cross_space:
            data = getattr(request, "data", {})
            sources = [getattr(request, "query_params", {}), data]
            if hasattr(data, "get") and isinstance(data.get("config"), dict):
                sources.append(data["config"])
            for source in sources:
                if not hasattr(source, "get"):
                    continue
                if source.get("space_id") is not None and str(source["space_id"]) != str(space_id):
                    raise PermissionDenied(_("请求空间与内部调用空间不一致"))
                if tenant_id is not None and source.get("tenant_id") is not None:
                    if str(source["tenant_id"]) != tenant_id:
                        raise PermissionDenied(_("请求租户与内部调用租户不一致"))
        super().check_permissions(request)

    def get_queryset(self):
        queryset = super().get_queryset()
        if self._admin_cross_space_compat(self.request):
            return queryset
        # 单租户下也必须按内部调用空间收敛；space_id=0 是平台级默认配置查询，
        # 保留全局读取能力，其余请求一律绑定到调用空间。
        space_id = self.request.headers.get(settings.APP_INTERNAL_SPACE_ID_HEADER_KEY)
        if settings.ENABLE_MULTI_TENANT_MODE:
            if not space_id or space_id == "0" or not str(space_id).isdigit():
                raise PermissionDenied(_("模块调用缺少有效的空间 ID"))
        if space_id and space_id != "0":
            if not str(space_id).isdigit():
                raise PermissionDenied(_("模块调用缺少有效的空间 ID"))
            fields = {field.name for field in queryset.model._meta.fields}
            lookup = "space_id" if "space_id" in fields else "config__space_id"
            queryset = queryset.filter(**{lookup: int(space_id)})
        if settings.ENABLE_MULTI_TENANT_MODE:
            tenant_id = self._internal_tenant_id(self.request)
            fields = {field.name for field in queryset.model._meta.fields}
            if "tenant_id" in fields:
                queryset = queryset.filter(tenant_id=tenant_id)
            elif "config" in fields:
                queryset = queryset.filter(config__tenant_id=tenant_id)
        return queryset
