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

票据签发、续期、撤销与请求内有效性读取。
"""

from datetime import timedelta
from typing import Iterator, Optional, Sequence, Tuple

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from pytimeparse import parse
from rest_framework.exceptions import PermissionDenied

from bkflow.permission.grants import Grant, canonical_grants, grant_hash, grant_set_hash
from bkflow.permission.models import Token, TokenGrant
from bkflow.space.configs import TokenAutoRenewalConfig, TokenExpirationConfig
from bkflow.space.models import Space, SpaceConfig
from bkflow.utils.tenant import GLOBAL_TENANT_ID, resolve_internal_tenant_id


def _valid_tenant_value(value) -> bool:
    """租户 ID 必须是非空且不超长、无首尾空白的字符串。"""
    return isinstance(value, str) and bool(value.strip()) and value == value.strip() and len(value) <= 32


def _is_global_space(space) -> bool:
    return bool(space and space.tenant_mode == "global")


def _is_single_space(space) -> bool:
    return bool(space and space.tenant_mode != "global")


def _space_can_use_legacy_compat(space) -> bool:
    """仅已核实的 single 空间允许纳入 SQL NULL 旧票据。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return False
    if not settings.ENABLE_LEGACY_SINGLE_TOKEN_COMPAT:
        return False
    if space is None or space.is_deleted:
        return False
    if space.tenant_mode != "single":
        return False
    if not _valid_tenant_value(space.tenant_id):
        return False
    return True


def _expected_request_tenant(request=None, tenant_id=None) -> Optional[str]:
    """解析调用方提供的可信业务租户；多租户下缺失或异常返回 None。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return tenant_id if _valid_tenant_value(tenant_id) else None
    if tenant_id is not None:
        return tenant_id if _valid_tenant_value(tenant_id) else None
    if request is not None:
        try:
            resolved = resolve_internal_tenant_id(request)
        except PermissionDenied:
            return None
        return resolved if _valid_tenant_value(resolved) else None
    return None


def _infer_single_space_tenant(space_id) -> Optional[str]:
    """仅用于内部直接调用缺少请求对象时，从已核实的 single 空间推断租户。"""
    if space_id is None:
        return None
    try:
        space = Space.objects.filter(id=space_id, is_deleted=False).first()
    except (TypeError, ValueError):
        return None
    if space is None or not _is_single_space(space):
        return None
    if not _valid_tenant_value(space.tenant_id):
        return None
    return space.tenant_id


def _resolve_read_tenant(space_id, request=None, tenant_id=None) -> Tuple[Optional[str], Optional[object]]:
    """返回 (期望租户, 空间对象)。多租户下无法证明租户时返回空。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return None, None
    space = None
    if space_id is not None:
        try:
            space = Space.objects.filter(id=space_id, is_deleted=False).first()
        except (TypeError, ValueError):
            space = None
    expected = _expected_request_tenant(request, tenant_id)
    if expected is None and space is not None and _is_single_space(space) and _valid_tenant_value(space.tenant_id):
        expected = space.tenant_id
    return expected, space


def _effective_token_tenant(token, expected_tenant=None, space=None) -> Optional[str]:
    """按 P06 规则返回票据的有效签发租户；不可证明归属时返回 None。"""
    raw_tenant = token.tenant_id
    if not settings.ENABLE_MULTI_TENANT_MODE:
        if isinstance(raw_tenant, str) and raw_tenant.strip():
            if expected_tenant is not None and raw_tenant != expected_tenant:
                return None
            return raw_tenant
        return expected_tenant
    if isinstance(raw_tenant, str) and raw_tenant.strip():
        if raw_tenant != raw_tenant.strip() or len(raw_tenant) > 32:
            return None
        if expected_tenant is not None and raw_tenant != expected_tenant:
            return None
        return raw_tenant
    if raw_tenant == "":
        # 空串不等于 SQL NULL，global 和 single 都不授予访问。
        return None
    if raw_tenant is not None:
        return None
    if space is None:
        try:
            space = Space.objects.filter(id=token.space_id).first()
        except (TypeError, ValueError):
            space = None
    if not _space_can_use_legacy_compat(space):
        return None
    if expected_tenant is not None and space.tenant_id != expected_tenant:
        return None
    return space.tenant_id


def _renew_locked_token(token, user, expiration_seconds=None, auto_renewal=None, expected_tenant=None):
    """持有主票据行锁时重新校验，再按空间配置更新整个票据。"""
    now = timezone.now()
    if token is None or token.expired_time <= now:
        return False, "Token 已过期或不存在", token
    if user is not None and token.user != user:
        return False, "Token 续期失败，当前续期的用户与正在登录的用户不一致", token
    if not token.get_grants():
        return False, "Token 授权不完整", token
    if settings.ENABLE_MULTI_TENANT_MODE:
        space = Space.objects.filter(id=token.space_id, is_deleted=False).first()
        if space is None or _effective_token_tenant(token, expected_tenant, space) is None:
            return False, "Token 租户归属无效", token

    if auto_renewal is None:
        auto_renewal = SpaceConfig.get_config(token.space_id, TokenAutoRenewalConfig.name) == "true"
    if not auto_renewal:
        return False, "续期失败，当前空间未开启token自动续期", token
    if expiration_seconds is None:
        expiration_seconds = parse(SpaceConfig.get_config(token.space_id, TokenExpirationConfig.name))

    # 配置和明细查询也可能跨过到期边界；实际写入前仍须有效。
    now = timezone.now()
    if token.expired_time <= now:
        return False, "Token 已过期或不存在", token
    token.expired_time = now + timedelta(seconds=expiration_seconds)
    token.save(update_fields=["expired_time"])
    return True, "", token


def _lock_token_candidates(token_ids):
    """统一按主键顺序锁主行，避免二级有效期索引与主行的反向锁等待。"""
    return list(Token.objects.select_for_update().filter(pk__in=token_ids).order_by("pk"))


def _resolve_issue_tenant(space_id, tenant_id=None):
    """解析新票据归属租户，并校验空间归属和组合约束。"""
    space = Space.objects.filter(id=space_id, is_deleted=False).first()
    if not settings.ENABLE_MULTI_TENANT_MODE:
        if _valid_tenant_value(tenant_id):
            return tenant_id
        if space is not None and _valid_tenant_value(space.tenant_id):
            return space.tenant_id
        return "default"
    if space is None:
        raise ValueError("空间不存在")
    if not _valid_tenant_value(tenant_id):
        if _is_single_space(space) and _valid_tenant_value(space.tenant_id):
            tenant_id = space.tenant_id
        else:
            raise ValueError("缺少有效的租户归属")
    if _is_global_space(space):
        if space.tenant_id != GLOBAL_TENANT_ID:
            raise ValueError("空间归属异常")
    elif space.tenant_id != tenant_id:
        raise ValueError("空间不存在或不属于当前租户")
    return tenant_id


def _issue_reuse_queryset(space_id, user, digest, space, tenant_id):
    """构造可复用候选查询，按迁移窗口决定是否纳入 SQL NULL 旧票据。"""
    tokens = Token.objects.filter(space_id=space_id, user=user, grant_set_hash=digest, expired_time__gt=timezone.now())
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return tokens
    if _space_can_use_legacy_compat(space) and space.tenant_id == tenant_id:
        return tokens.filter(Q(tenant_id=tenant_id) | Q(tenant_id__isnull=True))
    return tokens.filter(tenant_id=tenant_id)


def issue_token(
    space_id, user, grants: Sequence[Grant], expiration_seconds, auto_renewal, tenant_id=None
) -> Token:
    """签发已完成资源校验的授权集合，原子复用或创建完整票据。"""
    grants = canonical_grants(grants)
    if not grants:
        raise ValueError("授权集合不能为空")
    # 与 IntegerField 查询转换保持一致；资源 ID 仍保留字符串身份。
    space_id = Token._meta.get_field("space_id").get_prep_value(space_id)
    effective_tenant = _resolve_issue_tenant(space_id, tenant_id)
    space = Space.objects.filter(id=space_id).first() if settings.ENABLE_MULTI_TENANT_MODE else None
    digest = grant_set_hash(grants)
    with transaction.atomic():
        # 候选发现不加二级索引锁；所有生命周期写入先按相同顺序锁主键。
        candidate_ids = list(
            _issue_reuse_queryset(space_id, user, digest, space, effective_tenant).values_list("pk", flat=True)
        )
        candidates = _lock_token_candidates(candidate_ids)
        # 锁顺序不决定复用优先级；在持锁后的最新数据中仍选择最晚过期者。
        candidates.sort(key=lambda token: token.pk)
        candidates.sort(key=lambda token: token.expired_time, reverse=True)
        for token in candidates:
            if token.has_expired() or token.user != user or token.space_id != space_id or token.get_grants() != grants:
                continue
            if settings.ENABLE_MULTI_TENANT_MODE:
                if _effective_token_tenant(token, effective_tenant, space) is None:
                    continue
            if auto_renewal:
                result, _, token = _renew_locked_token(
                    token, user, expiration_seconds, auto_renewal, expected_tenant=effective_tenant
                )
                if not result:
                    continue
            elif token.has_expired():
                continue
            return token

        token = Token.objects.create(
            token=Token.generate_token(),
            space_id=space_id,
            tenant_id=effective_tenant,
            user=user,
            expired_time=timezone.now() + timedelta(seconds=expiration_seconds),
            grant_set_hash=digest,
        )
        TokenGrant.objects.bulk_create(
            [TokenGrant(token=token, grant_hash=grant_hash(grant), **grant.as_dict()) for grant in grants]
        )
        return token


def renew_token(token_id, user=None, tenant_id=None) -> Tuple[bool, str, Optional[Token]]:
    """锁定并重新读取票据后续期，不恢复已撤销或已到期的票据。"""
    expected_tenant = None
    if settings.ENABLE_MULTI_TENANT_MODE:
        if tenant_id is not None:
            expected_tenant = tenant_id if _valid_tenant_value(tenant_id) else None
        if expected_tenant is None:
            token_tenant = Token.objects.filter(pk=token_id).values_list("tenant_id", flat=True).first()
            if _valid_tenant_value(token_tenant):
                expected_tenant = token_tenant
            else:
                token_space_id = Token.objects.filter(pk=token_id).values_list("space_id", flat=True).first()
                expected_tenant = _infer_single_space_tenant(token_space_id)
    with transaction.atomic():
        token = Token.objects.select_for_update().filter(pk=token_id).first()
        return _renew_locked_token(token, user, expected_tenant=expected_tenant)


def _revoke_tenant_queryset(tokens, space_id, tenant_id):
    """多租户撤销只覆盖本租户；窗口内 single 的 SQL NULL 旧票同样覆盖。"""
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return tokens
    expected = tenant_id if _valid_tenant_value(tenant_id) else _infer_single_space_tenant(space_id)
    if expected is None:
        return tokens.none()
    space = Space.objects.filter(id=space_id, is_deleted=False).first()
    if space is None:
        return tokens.none()
    if _is_global_space(space):
        if space.tenant_id != GLOBAL_TENANT_ID:
            return tokens.none()
        return tokens.filter(tenant_id=expected)
    if space.tenant_id != expected:
        return tokens.none()
    if _space_can_use_legacy_compat(space):
        return tokens.filter(Q(tenant_id=expected) | Q(tenant_id__isnull=True))
    return tokens.filter(tenant_id=expected)


def revoke_tokens(space_id, filters: dict, tenant_id=None) -> int:
    """按完整授权条件筛选并撤销整张票据，返回不同主票据数量。"""
    resource_fields = {"resource_type", "resource_id", "permission_type"}
    resource_filters = {key: value for key, value in filters.items() if key in resource_fields}
    main_filters = {key: value for key, value in filters.items() if key not in resource_fields}
    tokens = Token.objects.filter(space_id=space_id).filter(**main_filters)
    tokens = _revoke_tenant_queryset(tokens, space_id, tenant_id)
    if resource_filters:
        # EXISTS 保证所有资源条件落在同一条明细，也避免多条匹配产生重复主行。
        matching_grants = TokenGrant.objects.filter(token_id=OuterRef("pk"), **resource_filters)
        tokens = tokens.annotate(has_matching_grant=Exists(matching_grants)).filter(has_matching_grant=True)
    with transaction.atomic():
        candidate_ids = list(tokens.values_list("pk", flat=True))
        locked = _lock_token_candidates(candidate_ids)
        # 持锁后重新核对原过滤条件；删除或不再匹配的候选不纳入计数。
        token_ids = list(tokens.filter(pk__in=[token.pk for token in locked]).values_list("pk", flat=True))
        return Token.objects.filter(pk__in=token_ids).update(expired_time=timezone.now())


def get_effective_token_tenant(token, request=None, tenant_id=None) -> Optional[str]:
    """返回已通过校验的票据有效租户，供资源匹配与引擎调用复用。"""
    if token is None:
        return None
    if not settings.ENABLE_MULTI_TENANT_MODE:
        return token.tenant_id or tenant_id
    expected, space = _resolve_read_tenant(token.space_id, request, tenant_id)
    if expected is None:
        return None
    return _effective_token_tenant(token, expected, space)


def get_valid_token(token_id, user, space_id=None, request=None, tenant_id=None) -> Optional[Token]:
    """读取当前身份空间内的有效完整票据，仅在同一请求内复用数据库读取。"""
    if space_id is not None:
        space_id = Token._meta.get_field("space_id").get_prep_value(space_id)
    expected_tenant, token_space = _resolve_read_tenant(space_id, request, tenant_id)
    if settings.ENABLE_MULTI_TENANT_MODE and expected_tenant is None:
        return None
    cache_key = (token_id, user, space_id, expected_tenant)
    cache = None
    if request is not None:
        cache = getattr(request, "_bkflow_valid_token_cache", None)
        if cache is None:
            cache = request._bkflow_valid_token_cache = {}
    if cache is not None and cache_key in cache:
        token = cache[cache_key]
    else:
        tokens = Token.objects.filter(pk=token_id, user=user)
        if space_id is not None:
            tokens = tokens.filter(space_id=space_id)
        token = tokens.prefetch_related("grants").first()
        if cache is not None:
            cache[cache_key] = token

    if token is None or token.user != user or token.expired_time <= timezone.now():
        return None
    if space_id is not None and token.space_id != space_id:
        return None
    if not token.get_grants():
        return None
    if settings.ENABLE_MULTI_TENANT_MODE:
        space = token_space
        if space is None or getattr(space, "id", None) != token.space_id:
            space = Space.objects.filter(id=token.space_id, is_deleted=False).first()
        if space is None or space.is_deleted:
            return None
        if _effective_token_tenant(token, expected_tenant, space) is None:
            return None
    return token


def iter_user_grants(space_id, user, resource_selectors, request=None, tenant_id=None) -> Iterator[Grant]:
    """批量读取当前用户空间内相关票据，完整性验证后仅投影匹配授权。"""
    selectors = {(resource_type, str(resource_id)) for resource_type, resource_id in resource_selectors}
    if not selectors:
        return
    expected_tenant, space = _resolve_read_tenant(space_id, request, tenant_id)
    if settings.ENABLE_MULTI_TENANT_MODE and expected_tenant is None:
        return
    resource_filter = Q()
    for resource_type, resource_id in selectors:
        resource_filter |= Q(resource_type=resource_type, resource_id=resource_id)
    matching_grants = TokenGrant.objects.filter(resource_filter, token_id=OuterRef("pk"))
    tokens = (
        Token.objects.filter(space_id=space_id, user=user, expired_time__gt=timezone.now())
        .annotate(has_matching_grant=Exists(matching_grants))
        .filter(has_matching_grant=True)
        .prefetch_related("grants")
    )
    if settings.ENABLE_MULTI_TENANT_MODE:
        if _space_can_use_legacy_compat(space) and space.tenant_id == expected_tenant:
            tokens = tokens.filter(Q(tenant_id=expected_tenant) | Q(tenant_id__isnull=True))
        else:
            tokens = tokens.filter(tenant_id=expected_tenant)
    for token in tokens:
        # 数据库排序规则可能忽略大小写；鉴权仍严格绑定登录身份。
        if token.user != user or token.has_expired():
            continue
        if settings.ENABLE_MULTI_TENANT_MODE:
            if _effective_token_tenant(token, expected_tenant, space) is None:
                continue
        for grant in token.get_grants():
            if (grant.resource_type, grant.resource_id) in selectors:
                yield grant
