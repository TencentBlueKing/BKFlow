"""Interface 插件服务使用空间真实归属，单租户不增加查询或请求字段。"""

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import PermissionDenied


def get_plugin_tenant_id(space_id, tenant_id=None):
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return None
    if isinstance(tenant_id, str) and tenant_id.strip():
        return tenant_id.strip()
    from bkflow.space.models import Space

    space_tenant = Space.objects.filter(id=space_id, is_deleted=False).values_list("tenant_id", flat=True).first()
    if not space_tenant or not space_tenant.strip():
        raise PermissionDenied(_("插件查询空间缺少有效租户"))
    return space_tenant
