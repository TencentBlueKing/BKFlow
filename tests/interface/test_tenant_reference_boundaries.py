"""验证嵌套模板、快照和部署凭证边界，并对照单租户旧协议。"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.conf import settings
from django.test import override_settings
from django.urls import resolve
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIRequestFactory, force_authenticate

from bkflow.admin.models import ModuleInfo
from bkflow.admin.views import ModuleInfoAdminViewSet
from bkflow.apigw.serializers.template import (
    CreateTemplateSerializer,
    UpdateTemplateSerializer,
)
from bkflow.exceptions import ValidationError as FlowValidationError
from bkflow.label.models import Label, TemplateLabelRelation
from bkflow.space.configs import FlowVersioning, GatewayExpressionConfig, UniformApiConfig
from bkflow.space.models import Credential, Space, SpaceConfig
from bkflow.template.debug.service import DebugService
from bkflow.template.models import Template, TemplateReference, TemplateSnapshot
from bkflow.template.tenant import validate_template_references
from bkflow.template.views.template import (
    AdminTemplateViewSet,
    TemplateInternalViewSet,
    TemplateViewSet,
)
from bkflow.utils.pipeline import (
    build_default_pipeline_tree,
    replace_subprocess_version,
)


def invoke(view, action, data=None, method="get", internal=False, user_tenant="a", **kwargs):
    request = getattr(APIRequestFactory(), method)("/boundary-test/", data or {}, format="json")
    request.token = ""
    request.app_internal_token = settings.APP_INTERNAL_TOKEN if internal else ""
    force_authenticate(
        request,
        user=SimpleNamespace(username="admin", tenant_id=user_tenant, is_superuser=True, is_authenticated=True),
    )
    return view.as_view({method: action})(request, **kwargs)


@pytest.fixture
def templates(db):
    """建立真实空间和模板快照，避免模拟查询掩盖越界。"""
    result = []
    for tenant in ("a", "b"):
        space = Space.objects.create(name=tenant, tenant_id=tenant, app_code="global-app")
        tree = build_default_pipeline_tree()
        next(iter(tree["activities"].values()))["name"] = f"PRIVATE_NODE_{tenant}"
        snapshot = TemplateSnapshot.objects.create(data=tree, md5sum=tenant * 32, version="1.0.0")
        template = Template.objects.create(name=tenant, space_id=space.pk, snapshot_id=snapshot.pk)
        snapshot.template_id = template.pk
        snapshot.save(update_fields=["template_id"])
        result.append(template)
    return result


def reference_tree(template_id, converted=False, nested=False):
    node = {"type": "SubProcess", "template_id": template_id, "version": "a" * 32}
    if converted:
        node = {
            "type": "ServiceActivity",
            "component": {
                "code": "subprocess_plugin",
                "data": {"subprocess": {"hook": False, "value": node}},
            },
        }
    tree = {"activities": {"ref": node}}
    if nested:
        tree = {"activities": {"canvas": {"type": "SubCanvas", "pipeline": tree}}}
    return tree


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("converted,nested", [(False, False), (True, False), (False, True), (True, True)])
def test_nested_reference_scope_rejects_cross_space_in_both_modes(templates, enabled, converted, nested):
    """单租户与多租户均拒绝跨空间引用子流程。"""
    own, other = templates
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        validate_template_references(own.space_id, reference_tree(own.pk, converted, nested))
        with pytest.raises(ValidationError):
            validate_template_references(own.space_id, reference_tree(other.pk, converted, nested))


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("invalid_id", [None, "${template}", True, -1, ""])
def test_dynamic_reference_rejected(templates, enabled, invalid_id):
    """单租户与多租户均不能使用未固定归属的动态模板 ID。"""
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        with pytest.raises(ValidationError):
            validate_template_references(templates[0].space_id, reference_tree(invalid_id))


@pytest.mark.parametrize("enabled", [False, True])
def test_deleted_or_same_tenant_other_space_reference_rejected(templates, enabled):
    """租户相同仍不能跨空间引用，已删除模板也不能引用。"""
    own, other = templates
    Space.objects.filter(pk=other.space_id).update(tenant_id="a")
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        with pytest.raises(ValidationError):
            validate_template_references(own.space_id, reference_tree(other.pk))
        Template.objects.filter(pk=own.pk).update(is_deleted=True)
        with pytest.raises(ValidationError):
            validate_template_references(own.space_id, reference_tree(own.pk))


@pytest.mark.parametrize("enabled", [False, True])
def test_existing_reference_index_obeys_space_boundary(templates, enabled):
    """单租户与多租户下的引用索引同样拒绝跨空间引用。"""
    own, other = templates
    TemplateReference.objects.create(
        root_template_id=str(own.pk),
        subprocess_template_id=str(other.pk),
        subprocess_node_id="ref",
        version="b" * 32,
        always_use_latest=False,
    )
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        assert own.subprocess_info == []


def test_template_list_after_subprocess_soft_delete(templates):
    """子流程软删除后父流程仍可列出，读取列表不会改写引用索引。"""
    parent, _ = templates
    child = Template.objects.create(name="child", space_id=parent.space_id, snapshot_id=parent.snapshot_id)
    reference = TemplateReference.objects.create(
        root_template_id=parent.pk, subprocess_template_id=child.pk, subprocess_node_id="child", version="1.0.0"
    )
    child.is_deleted = True
    child.save(update_fields=["is_deleted"])

    response = invoke(AdminTemplateViewSet, "list", {"space_id": parent.space_id, "limit": 20, "offset": 0})
    assert response.data["result"] is True
    assert [(item["id"], item["subprocess_info"]) for item in response.data["data"]["results"]] == [(parent.pk, [])]
    assert TemplateReference.objects.filter(pk=reference.pk).exists()


@pytest.mark.parametrize("versioning", ["true", "false"])
def test_template_list_filters_stale_references_and_converts_versions(templates, versioning):
    """列表跳过失效索引，只用同空间有效快照转换版本并判断过期。"""
    own, other = templates
    child = Template.objects.create(name="child", space_id=own.space_id, snapshot_id=own.snapshot_id)
    current = TemplateSnapshot.objects.create(template_id=child.pk, version="2.0", md5sum="c" * 32)
    child.snapshot_id = current.pk
    child.save(update_fields=["snapshot_id"])
    deleted = Template.objects.create(name="deleted", space_id=own.space_id, snapshot_id=current.pk, is_deleted=True)
    TemplateSnapshot.objects.create(template_id=child.pk, version="1.0", md5sum="d" * 32)
    for flags in ({"is_deleted": True}, {"draft": True}):
        TemplateSnapshot.objects.create(template_id=child.pk, version="1.0", md5sum="e" * 32, **flags)
        TemplateSnapshot.objects.create(template_id=child.pk, version="private", md5sum="d" * 32, **flags)
    for index, target in enumerate([child.pk, other.pk, deleted.pk, 999999, "bad", "²", "9" * 32, "-1", "0", ""]):
        TemplateReference.objects.create(
            root_template_id=own.pk,
            subprocess_template_id=target,
            subprocess_node_id=str(index),
            version="d" * 32 if versioning == "true" else "1.0",
        )
    with patch("bkflow.template.models.SpaceConfig.get_config", return_value=versioning):
        response = invoke(AdminTemplateViewSet, "list", {"space_id": own.space_id})
    assert response.status_code == 200
    assert response.data["result"] is True
    results = {item["id"]: item for item in response.data["data"]["results"]}
    assert set(results) == {own.pk, child.pk}
    assert results[own.pk]["subprocess_info"] == [
        {
            "subprocess_template_id": str(child.pk),
            "subprocess_template_name": "child",
            "subprocess_node_id": "0",
            "version": "1.0" if versioning == "true" else "d" * 32,
            "always_use_latest": False,
            "expired": True,
        }
    ]


def test_subprocess_info_ignores_foreign_current_snapshot(templates):
    """子模板误指向其他空间快照时，过期判断不能使用对方版本。"""
    own, other = templates
    child = Template.objects.create(name="child", space_id=own.space_id, snapshot_id=other.snapshot_id)
    TemplateReference.objects.create(
        root_template_id=own.pk, subprocess_template_id=child.pk, subprocess_node_id="ref", version="b" * 32
    )
    with patch("bkflow.template.models.SpaceConfig.get_config", return_value="false"):
        assert own.subprocess_info[0]["expired"] is True


@override_settings(ENABLE_MULTI_TENANT_MODE=False)
def test_invalid_reference_rejected_before_database_query(db, django_assert_num_queries):
    """非法动态模板 ID 在查询数据库前即被拦截。"""
    with django_assert_num_queries(0):
        with pytest.raises(ValidationError):
            validate_template_references(None, reference_tree("${template}", converted=True, nested=True))


@pytest.mark.parametrize("enabled", [False, True])
def test_copy_keeps_old_snapshot_readable(templates, enabled):
    """复制模板仍创建自己的快照，旧模板的历史版本继续可读。"""
    own = templates[0]
    own_id = own.pk
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        copied = Template.objects.copy_template(own_id, own.space_id, "admin", version="a" * 32)
        assert copied.pk != own_id
        assert copied.snapshot.template_id == copied.pk
        assert copied.get_pipeline_tree_by_version(copied.version) == copied.pipeline_tree
        assert Template.objects.get(pk=own_id).get_pipeline_tree_by_version("a" * 32)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("serializer_class", [CreateTemplateSerializer, UpdateTemplateSerializer])
def test_apigw_save_checks_converted_subprocess_reference(templates, enabled, serializer_class):
    """网关实际序列化入口在单租户与多租户下均拒绝跨空间子流程。"""
    own, other = templates
    tree = build_default_pipeline_tree()
    next(iter(tree["activities"].values()))["component"] = reference_tree(other.pk, converted=True)["activities"][
        "ref"
    ]["component"]
    serializer = serializer_class(
        data={"name": "nested", "pipeline_tree": tree},
        context={
            "space_id": own.space_id,
            "request": SimpleNamespace(user=SimpleNamespace(username="admin", tenant_id="a")),
        },
    )
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        assert serializer.is_valid() is False, serializer.errors
        assert "空间" in str(serializer.errors)


@pytest.mark.parametrize("enabled", [False, True])
def test_debug_and_persisted_tree_recheck_existing_references(templates, enabled):
    """已有模板快照与调试临时树在单租户与多租户下均校验子流程空间归属。"""
    own, other = templates
    tree = reference_tree(other.pk, converted=True, nested=True)
    TemplateSnapshot.objects.filter(pk=own.snapshot_id).update(data=tree)
    service = DebugService(own.pk, space_id=own.space_id, pipeline_tree=tree)
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        for source in (own, service):
            with pytest.raises(ValidationError):
                _ = source.pipeline_tree


@pytest.mark.parametrize("enabled", [False, True])
def test_snapshot_version_belongs_to_template(templates, enabled):
    """旧 MD5 仍能读取本模板历史版本，但不能读取另一个模板的内容。"""
    own, other = templates
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        assert own.get_pipeline_tree_by_version("a" * 32) == own.pipeline_tree
        with pytest.raises(FlowValidationError):
            own.get_pipeline_tree_by_version("b" * 32)
        # 两个模板内容相同也必须使用各自的版本号。
        TemplateSnapshot.objects.create(template_id=other.pk, md5sum="a" * 32, version="9.0.0", data={})
        tree = replace_subprocess_version(reference_tree(own.pk), True)
        assert tree["activities"]["ref"]["version"] == "1.0.0"


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("semantic_version", [False, True])
def test_current_legacy_snapshot_with_blank_owner_is_still_readable(templates, enabled, semantic_version):
    """兼容旧当前快照的空归属；未知历史快照或明确属于他人的快照仍拒绝。"""
    own, other = templates
    TemplateSnapshot.objects.filter(pk__in=[own.snapshot_id, other.snapshot_id]).update(template_id=None)
    TemplateSnapshot.objects.filter(pk=other.snapshot_id).update(version="9.0.0")
    own_version = "1.0.0" if semantic_version else "a" * 32
    other_version = "9.0.0" if semantic_version else "b" * 32
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled), patch.object(
        own, "validate_space", return_value=semantic_version
    ):
        assert own.get_pipeline_tree_by_version(own_version) == own.pipeline_tree
        with pytest.raises(FlowValidationError):
            own.get_pipeline_tree_by_version(other_version)
        TemplateSnapshot.objects.filter(pk=own.snapshot_id).update(template_id=other.pk)
        with pytest.raises(FlowValidationError):
            own.get_pipeline_tree_by_version(own_version)


@pytest.mark.parametrize("enabled", [False, True])
@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_public_preview_cannot_read_foreign_snapshot(templates, enabled):
    """通过真实预览入口拒绝串用快照，正常历史预览仍可用。"""
    own, other = templates
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        for template, expected in ((own, True), (other, False)):
            response = invoke(
                TemplateViewSet,
                "preview_task_tree",
                {
                    "appoint_node_ids": list(template.pipeline_tree["activities"]),
                    "is_draft": False,
                    "version": template.snapshot.md5sum,
                },
                "post",
                pk=own.pk,
            )
            assert response.data["result"] is expected, response.data
            assert "PRIVATE_NODE_b" not in str(response.data)


@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_shared_system_preview_only_reads_published_snapshot(templates):
    """共享 system 模板的其他租户只能预览正式版本，不能按 md5 读取私有草稿。"""
    global_space = Space.objects.create(name="global", tenant_mode="global", tenant_id="system", app_code="global-app")
    published_snapshot = TemplateSnapshot.create_snapshot(build_default_pipeline_tree(), "admin", "1.0.0")
    template = Template.objects.create(
        name="shared", space_id=global_space.pk, tenant_id="system", snapshot_id=published_snapshot.pk
    )
    published_snapshot.template_id = template.pk
    published_snapshot.save(update_fields=["template_id"])
    draft_tree = build_default_pipeline_tree()
    next(iter(draft_tree["activities"].values()))["name"] = "SYSTEM_PRIVATE_DRAFT"
    draft_snapshot = TemplateSnapshot.create_unpublished_snapshot(draft_tree, "admin", draft=True)
    draft_snapshot.template_id = template.pk
    draft_snapshot.save(update_fields=["template_id"])
    with override_settings(ENABLE_MULTI_TENANT_MODE=True):
        published_response = invoke(
            TemplateViewSet,
            "preview_task_tree",
            {"appoint_node_ids": [], "is_draft": False, "version": published_snapshot.md5sum},
            "post",
            pk=template.pk,
        )
        draft_response = invoke(
            TemplateViewSet,
            "preview_task_tree",
            {"appoint_node_ids": [], "is_draft": False, "version": draft_snapshot.md5sum},
            "post",
            pk=template.pk,
        )
    assert published_response.data.get("result") is True
    assert "SYSTEM_PRIVATE_DRAFT" not in str(published_response.data)
    assert "SYSTEM_PRIVATE_DRAFT" not in str(draft_response.data)


@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_shared_system_template_hides_space_credentials_from_other_tenant(templates):
    """共享模板不能把 global 空间凭证列表暴露给其他租户。"""
    global_space = Space.objects.create(name="global", tenant_mode="global", tenant_id="system", app_code="global-app")
    snapshot = TemplateSnapshot.create_snapshot(build_default_pipeline_tree(), "admin", "1.0.0")
    template = Template.objects.create(
        name="shared", space_id=global_space.pk, tenant_id="system", snapshot_id=snapshot.pk
    )
    snapshot.template_id = template.pk
    snapshot.save(update_fields=["template_id"])
    Credential.objects.create(
        space_id=global_space.pk,
        name="global-secret",
        type="CUSTOM",
        content={"token": "private"},
        scope_level="all",
        creator="admin",
    )
    with override_settings(ENABLE_MULTI_TENANT_MODE=True):
        foreign = invoke(TemplateViewSet, "credentials", pk=template.pk)
        owner = invoke(TemplateViewSet, "credentials", pk=template.pk, user_tenant="system")
    assert foreign.data["data"] == {"results": [], "count": 0}, foreign.data
    assert "global-secret" not in str(foreign.data)
    assert owner.data["data"]["count"] == 1, owner.data


@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_shared_system_template_hides_private_space_config(templates):
    """共享模板不能把 global 空间的 uniform_api 配置暴露给其他租户。"""
    global_space = Space.objects.create(name="global", tenant_mode="global", tenant_id="system", app_code="global-app")
    snapshot = TemplateSnapshot.create_snapshot(build_default_pipeline_tree(), "admin", "1.0.0")
    template = Template.objects.create(
        name="shared", space_id=global_space.pk, tenant_id="system", snapshot_id=snapshot.pk
    )
    snapshot.template_id = template.pk
    snapshot.save(update_fields=["template_id"])
    SpaceConfig.objects.batch_update(
        global_space.pk,
        {
            UniformApiConfig.name: {
                "api": {
                    "demo": {
                        "meta_apis": "https://secret.example/meta",
                        "api_categories": "https://secret.example/categories",
                        "display_name": "demo",
                        "headers": {"Authorization": "Bearer private-header"},
                    }
                }
            },
            GatewayExpressionConfig.name: "FEEL",
        },
    )
    with override_settings(ENABLE_MULTI_TENANT_MODE=True):
        foreign = invoke(TemplateViewSet, "get_space_related_configs", pk=template.pk)
        owner = invoke(TemplateViewSet, "get_space_related_configs", pk=template.pk, user_tenant="system")
    assert foreign.status_code == 200, foreign.data
    assert "secret.example" not in str(foreign.data) and "private-header" not in str(foreign.data)
    assert "secret.example" in str(owner.data) and "private-header" in str(owner.data)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("scope", ["own", "other", "absent"])
@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_internal_template_read_space_and_legacy_request(templates, enabled, scope):
    """旧 Engine 无空间参数可继续工作；多租户调用必须绑定父任务空间。"""
    own, other = templates
    params = {} if scope == "absent" else {"space_id": own.space_id if scope == "own" else other.space_id}
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled), patch(
        "bkflow.template.serializers.template.get_webhook_configs", return_value=[]
    ):
        response = invoke(TemplateInternalViewSet, "get_template_data", params, internal=True, pk=own.pk)
    assert response.data["result"] is (not enabled or scope == "own"), response.data


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize(
    "action,method",
    [
        ("list", "get"),
        ("retrieve", "get"),
        ("create", "post"),
        ("partial_update", "patch"),
        ("destroy", "delete"),
        ("get_meta", "get"),
    ],
)
@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_module_admin_single_mode_retains_crud(templates, enabled, action, method):
    """单租户管理功能保持可用，多租户所有管理动作均不暴露部署凭证。"""
    payload = {
        "space_id": templates[0].space_id,
        "code": "engine",
        "url": "https://example.invalid/",
        "token": "test-engine-credential",
        "type": "TASK",
        "isolation_level": "only_calculation",
    }
    module = ModuleInfo.objects.create(**payload)
    create_data = {**payload, "code": "new-engine", "space_id": templates[1].space_id}
    data = create_data if action == "create" else {"token": "updated-test-token"}
    kwargs = {"pk": module.pk} if action in ("retrieve", "partial_update", "destroy") else {}
    with override_settings(ENABLE_MULTI_TENANT_MODE=enabled):
        response = invoke(ModuleInfoAdminViewSet, action, data, method, **kwargs)
    if enabled:
        assert response.status_code == 403 or response.data.get("result") is False, response.data
        assert "test-engine-credential" not in str(response.data)
        module.refresh_from_db()
        assert module.token == payload["token"]
        assert ModuleInfo.objects.count() == 1
    else:
        assert 200 <= response.status_code < 300, response.data
        if action == "retrieve":
            assert "test-engine-credential" in str(response.data)
        if action == "partial_update":
            module.refresh_from_db()
            assert module.token == "updated-test-token"


@pytest.mark.parametrize("converted,nested", [(False, False), (True, True)])
@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_detail_preserves_soft_deleted_subprocess(templates, converted, nested):
    """详情保留同空间已删除节点，不能用它执行或调试，也不改写快照。"""
    parent, _ = templates
    child = Template.objects.create(name="deleted", space_id=parent.space_id, snapshot_id=parent.snapshot_id)
    tree = reference_tree(str(child.pk), converted, nested)
    TemplateSnapshot.objects.filter(pk=parent.snapshot_id).update(data=tree)
    child.delete()

    response = invoke(TemplateViewSet, "retrieve", pk=parent.pk)
    assert response.data["result"] is True, response.data
    assert response.data["data"]["pipeline_tree"] == tree
    assert response.data["data"]["subprocess_info"] == []
    assert response.data["data"]["deleted_subprocess_ids"] == [child.pk]
    assert parent.snapshot.data == tree
    with pytest.raises(ValidationError):
        parent.get_pipeline_tree_by_version()
    with pytest.raises(ValidationError):
        _ = DebugService(parent.pk, space_id=parent.space_id, pipeline_tree=tree).pipeline_tree


@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_draft_marks_only_deleted_references_in_current_space(templates):
    parent, other = templates
    child = Template.objects.create(name="deleted", space_id=parent.space_id, snapshot_id=parent.snapshot_id)
    active = Template.objects.create(name="active", space_id=parent.space_id, snapshot_id=parent.snapshot_id)
    tree = reference_tree(str(child.pk))
    tree["activities"]["live"] = reference_tree(active.pk)["activities"]["ref"]
    tree["activities"]["empty"] = reference_tree("")["activities"]["ref"]
    tree["activities"]["foreign"] = reference_tree(other.pk)["activities"]["ref"]
    child.delete()
    other.delete()
    TemplateSnapshot.objects.create(template_id=parent.pk, data=tree, md5sum="c" * 32, draft=True)
    SpaceConfig.objects.create(space_id=parent.space_id, name=FlowVersioning.name, value_type="TEXT", text_value="true")
    response = invoke(TemplateViewSet, "get_draft_template", pk=parent.pk)
    assert response.data["result"] is True, response.data
    assert response.data["data"]["deleted_subprocess_ids"] == [child.pk]


@pytest.mark.parametrize("target", ["foreign", "missing"])
@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_detail_rejects_unowned_subprocess(templates, target):
    """跨空间软删除和缺失引用均无法证明同空间归属。"""
    parent, other = templates
    other.delete()
    tree = reference_tree(other.pk if target == "foreign" else 999999, converted=True, nested=True)
    TemplateSnapshot.objects.filter(pk=parent.snapshot_id).update(data=tree)
    response = invoke(TemplateViewSet, "retrieve", pk=parent.pk)
    assert response.data["result"] is False
    assert "空间" in str(response.data)


@override_settings(BK_APIGW_REQUIRE_EXEMPT=True, MIDDLEWARE=("tests.interface.apigw.middlewares.OverrideMiddleware",))
def test_gateway_detail_preserves_deleted_reference(templates, client):
    """空间和应用两个网关详情入口均可读取父节点。"""
    parent, _ = templates
    parent.bk_app_code = "test"
    parent.save(update_fields=["bk_app_code"])
    child = Template.objects.create(name="deleted", space_id=parent.space_id, snapshot_id=parent.snapshot_id)
    tree = reference_tree(child.pk)
    TemplateSnapshot.objects.filter(pk=parent.snapshot_id).update(data=tree)
    child.delete()
    for path in (
        f"/apigw/space/{parent.space_id}/template/{parent.pk}/get_template_detail/",
        f"/apigw/template/{parent.pk}/get_template_detail_by_app/",
    ):
        result = client.get(path).json()
        assert result["result"] is True, result
        assert result["data"]["pipeline_tree"] == tree


@pytest.mark.parametrize("versioning", ["true", "false"])
@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_replace_deleted_reference(templates, versioning):
    """移除失效引用后，版本管理开关两种模式均可保存。"""
    parent, _ = templates
    child = Template.objects.create(name="deleted", space_id=parent.space_id, snapshot_id=parent.snapshot_id)
    old_tree = reference_tree(child.pk)
    old_tree["activities"]["ref"]["id"] = "ref"
    TemplateSnapshot.objects.filter(pk=parent.snapshot_id).update(data=old_tree)
    parent.save()
    reference = TemplateReference.objects.get(root_template_id=parent.pk)
    child.delete()
    tree = build_default_pipeline_tree()
    SpaceConfig.objects.create(
        space_id=parent.space_id, name=FlowVersioning.name, value_type="TEXT", text_value=versioning
    )
    response = invoke(
        TemplateViewSet, "update", {"name": "fixed", "pipeline_tree": tree, "triggers": []}, "put", pk=parent.pk
    )
    assert response.data["result"] is True, response.data
    assert TemplateSnapshot.objects.filter(template_id=parent.pk).latest("id").data == tree
    assert TemplateReference.objects.filter(pk=reference.pk).exists() == (versioning == "true")
    parent.refresh_from_db()
    assert parent.name == "fixed"
    assert parent.snapshot.data == (old_tree if versioning == "true" else tree)


@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_detail_does_not_allow_saving_deleted_reference(templates):
    """详情可读不会放开写入校验，失效引用不能写回草稿。"""
    parent, _ = templates
    child = Template.objects.create(name="deleted", space_id=parent.space_id, snapshot_id=parent.snapshot_id)
    tree = build_default_pipeline_tree()
    node = next(iter(tree["activities"].values()))
    node["component"] = reference_tree(child.pk, converted=True)["activities"]["ref"]["component"]
    child.delete()
    SpaceConfig.objects.create(space_id=parent.space_id, name=FlowVersioning.name, value_type="TEXT", text_value="true")
    response = invoke(
        TemplateViewSet, "update", {"name": "invalid", "pipeline_tree": tree, "triggers": []}, "put", pk=parent.pk
    )
    assert response.data["result"] is False
    assert "空间" in str(response.data)
    assert not TemplateSnapshot.objects.filter(template_id=parent.pk, draft=True).exists()


@pytest.mark.parametrize("versioning", ["true", "false"])
@override_settings(BLOCK_ADMIN_PERMISSION=False, ENABLE_MULTI_TENANT_MODE=True)
def test_clone_with_reselected_subprocess(templates, versioning):
    source, _ = templates
    path = f"/api/template/admin/{source.pk}/clone/"
    assert resolve(path).func.actions["post"] == "clone"
    source.scope_type, source.scope_value = "project", "20"
    source.save()
    child = Template.objects.create(name="deleted", space_id=source.space_id, snapshot_id=source.snapshot_id)
    active = Template.objects.create(name="active", space_id=source.space_id, snapshot_id=source.snapshot_id)
    tree = build_default_pipeline_tree()
    node = next(iter(tree["activities"].values()))
    node["component"] = reference_tree(child.pk, converted=True)["activities"]["ref"]["component"]
    TemplateSnapshot.objects.filter(pk=source.snapshot_id).update(data=tree)
    child.delete()
    SpaceConfig.objects.create(
        space_id=source.space_id, name=FlowVersioning.name, value_type="TEXT", text_value=versioning
    )
    label = Label.objects.create(name="local", space_id=source.space_id)
    data = {
        "space_id": str(source.space_id),
        "name": "copy",
        "pipeline_tree": tree,
        "scope_value": "invalid",
        "creator": "other",
        "labels": [label.pk],
        "triggers": [{"id": 123}],
        "enable_webhook": True,
    }
    before = Template.objects.count(), TemplateSnapshot.objects.count()
    rejected = invoke(AdminTemplateViewSet, "clone", data, "post", pk=source.pk)
    assert rejected.data["result"] is False, rejected.data
    assert (Template.objects.count(), TemplateSnapshot.objects.count()) == before

    node["component"]["data"]["subprocess"]["value"]["template_id"] = active.pk
    response = invoke(AdminTemplateViewSet, "clone", data, "post", pk=source.pk)
    assert response.data["result"] is True, response.data
    result = response.data["data"]
    clone = Template.objects.get(pk=result["id"])
    assert clone.pk != source.pk and clone.name == "copy" and clone.creator == "admin"
    assert (clone.space_id, clone.scope_type, clone.scope_value) == (source.space_id, "project", "20")
    assert clone.snapshot.template_id == clone.pk
    assert clone.snapshot.draft == (versioning == "true")
    assert clone.snapshot.data == tree
    assert result["triggers"] == [] and not result["enable_webhook"]
    assert [item["id"] for item in result["labels"]] == [label.pk]
    source.refresh_from_db()
    assert source.name == "a" and source.snapshot.data != tree


@override_settings(BLOCK_ADMIN_PERMISSION=False, ENABLE_MULTI_TENANT_MODE=False)
def test_clone_requires_source_space_and_admin(templates):
    source, other = templates
    data = {"space_id": other.space_id, "name": "copy", "pipeline_tree": build_default_pipeline_tree()}
    response = invoke(AdminTemplateViewSet, "clone", data, "post", pk=source.pk)
    assert response.data["result"] is False
    data["space_id"] = source.space_id
    request = APIRequestFactory().post("/", data, format="json")
    force_authenticate(request, user=SimpleNamespace(username="viewer", is_superuser=False, is_authenticated=True))
    response = AdminTemplateViewSet.as_view({"post": "clone"})(request, pk=source.pk)
    assert response.data["result"] is False
    assert not Template.objects.filter(name="copy").exists()


@override_settings(BLOCK_ADMIN_PERMISSION=False)
def test_clone_label_failure_rolls_back_snapshot_and_allows_retry(templates):
    source, other = templates
    foreign = Label.objects.create(name="foreign", space_id=other.space_id)
    data = {
        "space_id": source.space_id,
        "name": "copy",
        "pipeline_tree": build_default_pipeline_tree(),
        "labels": [foreign.pk],
    }
    before = Template.objects.count(), TemplateSnapshot.objects.count()
    assert invoke(AdminTemplateViewSet, "clone", data, "post", pk=source.pk).data["result"] is False
    data["labels"] = [Label.objects.create(name="global").pk]
    with patch.object(TemplateLabelRelation.objects, "set_labels", side_effect=RuntimeError("label failure")):
        with pytest.raises(RuntimeError, match="label failure"):
            invoke(AdminTemplateViewSet, "clone", data, "post", pk=source.pk)
    assert (Template.objects.count(), TemplateSnapshot.objects.count()) == before
    response = invoke(AdminTemplateViewSet, "clone", data, "post", pk=source.pk)
    assert response.data["result"] is True, response.data
    assert Template.objects.filter(name="copy").count() == 1
