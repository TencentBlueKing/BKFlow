"""蓝鲸插件二次授权在复制、子流程、更新及 Schema 查询中的回归用例。"""

from unittest.mock import patch

import pytest
from django.test import override_settings
from rest_framework.exceptions import ValidationError as DRFValidationError

from bkflow.bk_plugin.models import BKPlugin, BKPluginAuthorization
from bkflow.exceptions import PluginUnAuthorization, ValidationError
from bkflow.pipeline_plugins.components.collections.converter import (
    PipelineTreeSubprocessConverter,
)
from bkflow.plugin.services.plugin_schema_service import PluginSchemaService
from bkflow.space.models import Space, SpaceConfig
from bkflow.template.models import Template, TemplateSnapshot
from tests.interface.apigw.test_create_task import build_pipeline_tree

pytestmark = pytest.mark.django_db


@pytest.fixture
def space(settings):
    """开启二次授权，使用测试请求身份。"""
    settings.ENABLE_BK_PLUGIN_AUTHORIZATION = True
    settings.BK_APIGW_REQUIRE_EXEMPT = True
    settings.MIDDLEWARE = ("tests.interface.apigw.middlewares.OverrideMiddleware",)
    return Space.objects.create(name="test", app_code="test", platform_url="http://test.com")


def remote_tree():
    """包含已撤权插件的流程树。"""
    tree = build_pipeline_tree()
    node = next(iter(tree["activities"].values()))
    tree.update(constants={}, outputs=[])
    tree["start_event"]["name"] = "开始"
    tree["end_event"]["name"] = "结束"
    node["name"] = "远程插件"
    node["component"] = {
        "code": "remote_plugin",
        "version": "1.0.0",
        "data": {
            "plugin_code": {"hook": False, "value": "revoked"},
            "plugin_version": {"hook": False, "value": "1.0.0"},
        },
    }
    return tree


def publish(space, tree):
    """建立模板及归属明确的正式快照。"""
    snapshot = TemplateSnapshot.create_snapshot(tree, "tester", "1.0.0")
    template = Template.objects.create(name="source", space_id=space.id, snapshot_id=snapshot.pk)
    snapshot.template_id = template.pk
    snapshot.save()
    return template


def reference(template, version, latest=False):
    """生成引擎转换前的子流程引用。"""
    return {
        "id": "ref",
        "type": "SubProcess",
        "name": "child",
        "template_id": str(template.id),
        "version": version,
        "always_use_latest": latest,
        "constants": {},
    }


def test_copy_and_update_check_effective_tree(space, client):
    """复制时以源快照为准，拒绝后两个入口均不写入新快照。"""
    template = publish(space, remote_tree())
    grant = BKPluginAuthorization.objects.create(code="revoked", status=0)
    base = f"/apigw/space/{space.id}"
    initial_counts = (Template.objects.count(), TemplateSnapshot.objects.count())
    for url, body in [
        ("create_template", {"name": "copy", "source_template_id": template.pk}),
        (
            "create_template",
            {"name": "copy", "source_template_id": template.pk, "pipeline_tree": build_pipeline_tree()},
        ),
        (f"update_template/{template.pk}", {"pipeline_tree": remote_tree()}),
    ]:
        response = client.post(f"{base}/{url}/", body, content_type="application/json").json()
        assert response["result"] is False and response["code"] == 400, response
        assert "revoked" in response["message"], response
    with pytest.raises(ValidationError, match="revoked"):
        Template.objects.copy_template(template.pk, space.pk, "tester")
    assert (Template.objects.count(), TemplateSnapshot.objects.count()) == initial_counts
    grant.status = 1
    grant.save()
    result = client.post(
        f"{base}/create_template/", {"name": "copy", "source_template_id": template.pk}, content_type="application/json"
    ).json()
    assert result["result"], result
    copied = Template.objects.get(name="copy")
    assert next(iter(copied.pipeline_tree["activities"].values()))["component"]["code"] == "remote_plugin"


@pytest.mark.parametrize("converted", [False, True])
@pytest.mark.parametrize("versioning", ["true", "false"])
def test_references_check_actual_version_and_reuse_shared_child(space, converted, versioning):
    """固定版本与最新版分别校验，同一版本重复引用只加载一次。"""
    SpaceConfig.objects.create(space_id=space.id, name="flow_versioning", text_value=versioning)
    child = publish(space, remote_tree())
    denied_version = child.version
    current = TemplateSnapshot.create_snapshot(build_pipeline_tree(), "tester", "2.0.0")
    current.template_id = child.id
    current.save()
    child.snapshot_id = current.pk
    child.save()
    tree = {"activities": {k: reference(child, denied_version, latest=True) for k in ("a", "b")}}
    if converted:
        PipelineTreeSubprocessConverter(tree).convert()
    check = BKPluginAuthorization.objects.check_pipeline_tree_authorization
    with patch.object(Template, "get_pipeline_tree_by_version", wraps=child.get_pipeline_tree_by_version) as read:
        check(tree, space.id)
        read.assert_called_once_with(None)
    tree["activities"]["c"] = reference(child, denied_version)
    if converted:
        PipelineTreeSubprocessConverter(tree).convert()
    with pytest.raises(PluginUnAuthorization, match="revoked"):
        check(tree, space.id)
    with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False), patch.object(
        Template, "get_pipeline_tree_by_version"
    ) as read:
        check(tree, space.id)
        read.assert_not_called()


def test_references_reject_cycle_foreign_space_and_missing_version(space):
    """多级引用不能循环、越过空间或回退到其他版本。"""
    child = publish(space, build_pipeline_tree())
    tree = {"activities": {"ref": reference(child, child.version, latest=True)}}
    check = BKPluginAuthorization.objects.check_pipeline_tree_authorization
    with pytest.raises(DRFValidationError, match="当前空间"):
        check(tree, space.pk + 1)
    with pytest.raises(DRFValidationError, match="not found"):
        check({"activities": {"ref": reference(child, "missing")}}, space.pk)
    parent = publish(space, tree)
    TemplateSnapshot.objects.filter(pk=child.snapshot_id).update(
        data={"activities": {"ref": reference(parent, "", latest=True)}}
    )
    with pytest.raises(DRFValidationError, match="循环引用"):
        check(tree, space.id)


@pytest.mark.parametrize("cached", [None, {"version": "1.0.0", "inputs": [], "outputs": []}])
@pytest.mark.parametrize("plugin_type", ["remote_plugin", None])
def test_schema_denied_before_cache_or_remote(space, cached, plugin_type):
    """显式和自动识别均应先检查授权，再查缓存及远端。"""
    BKPlugin.objects.create(code="revoked", name="demo", tag=1)
    service = PluginSchemaService(space.pk)
    with patch.object(service, "_list_uniform_api_plugins", return_value=[]), patch(
        "bkflow.plugin.services.plugin_schema_service.cache"
    ) as cache, patch("bkflow.plugin.services.plugin_schema_service.PluginServiceApiClient") as client:
        cache.get.return_value = cached
        with pytest.raises(ValueError, match="未找到"):
            service.get_plugin_schema("revoked", plugin_type=plugin_type)
        cache.get.assert_not_called()
        client.assert_not_called()
        client.return_value.get_meta.return_value = {"result": True, "data": {"versions": ["1.0.0"]}}
        with override_settings(ENABLE_BK_PLUGIN_AUTHORIZATION=False):
            assert service.get_plugin_schema("revoked", plugin_type=plugin_type)["version"] == "1.0.0"
        BKPluginAuthorization.objects.create(code="revoked", status=1, config={"white_list": [str(space.pk)]})
        assert service.get_plugin_schema("revoked", plugin_type=plugin_type)["version"] == "1.0.0"


def test_task_without_template_checks_nested_latest_before_engine_call(space, client):
    """无模板任务跨两层引用，最新版撤权后拦截，不能请求引擎。"""
    child = publish(space, build_pipeline_tree())
    prior = child.version
    current = TemplateSnapshot.create_snapshot(remote_tree(), "tester", "2.0.0")
    current.template_id = child.pk
    current.save()
    child.snapshot_id = current.pk
    child.save()
    parent = publish(space, {"activities": {"ref": reference(child, prior, latest=True)}})
    tree = {"activities": {"ref": reference(parent, parent.version)}}
    PipelineTreeSubprocessConverter(tree).convert()
    with patch("bkflow.apigw.views.create_task_without_template.TaskComponentClient") as engine:
        response = client.post(
            f"/apigw/space/{space.id}/create_task_without_template/",
            {"creator": "tester", "pipeline_tree": tree},
            content_type="application/json",
        ).json()
        assert response["code"] == 400 and "revoked" in response["message"], response
        engine.assert_not_called()
