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

from copy import deepcopy

import pytest

from bkflow.template import release_comparison


def _build_variable(value="v1", custom_type="input"):
    return {
        "key": "input_key",
        "name": "输入参数",
        "desc": "",
        "show_type": "show",
        "value": value,
        "custom_type": custom_type,
        "validation": "",
    }


def _build_service_node(node_id="node_1", name="节点1"):
    return {
        "id": node_id,
        "type": "ServiceActivity",
        "name": name,
        "error_ignorable": False,
        "retryable": True,
        "skippable": True,
        "auto_retry": {"enable": False},
        "timeout_config": {"enable": False},
        "component": {
            "code": "bk_display",
            "version": "1.0.0",
            "data": {
                "message": {"hook": False, "value": "hello"},
                "legacy": {"hook": False, "value": "old"},
            },
        },
    }


def _build_pipeline_tree():
    return {
        "activities": {"node_1": _build_service_node()},
        "constants": {"input_key": _build_variable()},
        "gateways": {},
        "flows": {"flow_1": {"id": "flow_1", "source": "start_event_id", "target": "node_1"}},
    }


def test_compare_returns_no_change_when_trees_are_identical():
    """草稿与正式版本完全一致时返回 no_change"""
    tree = _build_pipeline_tree()

    result = release_comparison.compare_draft_and_release(deepcopy(tree), tree)

    assert result == {"change_type": "no_change"}


def test_compare_returns_no_change_when_only_layout_changed():
    """仅画布布局等非结构字段变化时返回 no_change"""
    release_tree = _build_pipeline_tree()
    draft_tree = deepcopy(release_tree)
    draft_tree["locations"] = [{"id": "node_1", "x": 100, "y": 200}]

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result == {"change_type": "no_change"}


def test_compare_returns_node_field_and_plugin_param_diff():
    """节点通用字段与插件参数变化时返回对应差异"""
    release_tree = _build_pipeline_tree()
    draft_tree = deepcopy(release_tree)
    node = draft_tree["activities"]["node_1"]
    node["name"] = "节点1-变更"
    node["retryable"] = False
    node["component"]["data"]["message"]["value"] = "world"
    del node["component"]["data"]["legacy"]
    node["component"]["data"]["added_param"] = {"hook": False, "value": 123}

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    node_diff = result["nodes"]["modified"]["node_1"]
    assert node_diff["fields"] == {
        "name": {"old": "节点1", "new": "节点1-变更"},
        "retryable": {"old": True, "new": False},
    }
    assert node_diff["plugin"]["message"] == {"old": "hello", "new": "world"}
    assert node_diff["plugin"]["legacy"] == {"old": "old", "new": None}
    assert node_diff["plugin"]["added_param"] == {"old": None, "new": 123}


def test_compare_returns_added_and_deleted_nodes():
    """新增或删除节点时返回 added/deleted 列表"""
    release_tree = _build_pipeline_tree()
    draft_tree = deepcopy(release_tree)
    del draft_tree["activities"]["node_1"]
    draft_tree["activities"]["node_2"] = _build_service_node(node_id="node_2", name="节点2")

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    assert result["nodes"] == {"added": ["node_2"], "deleted": ["node_1"], "modified": {}}


@pytest.mark.parametrize(
    "old_component,new_component",
    [
        (
            {"code": "bk_display", "version": "1.0.0", "data": {}},
            {"code": "bk_display", "version": "2.0.0", "data": {}},
        ),
        (
            {
                "code": "remote_plugin",
                "version": "v1",
                "data": {"plugin_code": {"value": "p1"}, "plugin_version": {"value": "1.0"}},
            },
            {
                "code": "remote_plugin",
                "version": "v1",
                "data": {"plugin_code": {"value": "p2"}, "plugin_version": {"value": "1.0"}},
            },
        ),
        (
            {"code": "uniform_api", "version": "v1", "api_meta": {"id": "api1"}, "data": {}},
            {"code": "uniform_api", "version": "v1", "api_meta": {"id": "api2"}, "data": {}},
        ),
    ],
)
def test_compare_returns_node_replaced_when_plugin_changed(old_component, new_component):
    """插件 code/version、远程插件标识或 API 插件标识变化时视为节点替换"""
    release_tree = _build_pipeline_tree()
    release_tree["activities"]["node_1"]["component"] = old_component
    draft_tree = deepcopy(release_tree)
    draft_tree["activities"]["node_1"]["component"] = deepcopy(new_component)

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    assert result["nodes"]["modified"]["node_1"] == {"change_type": "node_replaced"}


def test_is_plugin_changed_ignores_param_value_change():
    """仅插件参数变化不算插件替换"""
    old_component = {"code": "bk_display", "version": "1.0.0", "data": {"message": {"value": "a"}}}
    new_component = {"code": "bk_display", "version": "1.0.0", "data": {"message": {"value": "b"}}}

    assert release_comparison._is_plugin_changed(old_component, new_component) is False


def _build_subprocess_node(template_id="100", version="1.0.0", loop_config=None, var_value="v1"):
    return {
        "id": "sub_1",
        "type": "SubProcess",
        "name": "子流程节点",
        "error_ignorable": False,
        "retryable": True,
        "skippable": True,
        "auto_retry": {"enable": False},
        "timeout_config": {"enable": False},
        "template_id": template_id,
        "version": version,
        "always_use_latest": False,
        "loop_config": loop_config if loop_config is not None else {"enable": False},
        "constants": {"input_key": _build_variable(value=var_value)},
    }


def test_compare_returns_subprocess_field_loop_and_constants_diff():
    """子流程节点返回字段、循环配置和内部变量差异"""
    release_tree = _build_pipeline_tree()
    release_tree["activities"] = {
        "sub_1": _build_subprocess_node(
            template_id="100", version="1.0.0", loop_config={"enable": True, "loop_key": "k1"}, var_value="v1"
        )
    }
    draft_tree = deepcopy(release_tree)
    draft_tree["activities"]["sub_1"] = _build_subprocess_node(
        template_id="200", version="2.0.0", loop_config={"enable": True, "loop_key": "k2"}, var_value="v2"
    )

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    sub_diff = result["nodes"]["modified"]["sub_1"]
    assert sub_diff["fields"]["template_id"] == {"old": "100", "new": "200"}
    assert sub_diff["fields"]["version"] == {"old": "1.0.0", "new": "2.0.0"}
    assert sub_diff["fields"]["loop_config"] == {
        "old": {"enable": True, "loop_key": "k1"},
        "new": {"enable": True, "loop_key": "k2"},
    }
    assert sub_diff["constants"]["modified"]["input_key"]["value"] == {"old": "v1", "new": "v2"}


def test_compare_ignores_subprocess_loop_config_when_loop_disabled():
    """子流程未启用循环时忽略 loop_config 存量结构差异"""
    release_tree = _build_pipeline_tree()
    release_tree["activities"] = {"sub_1": _build_subprocess_node(loop_config={"enable": False, "residual": 1})}
    draft_tree = deepcopy(release_tree)
    draft_tree["activities"]["sub_1"]["loop_config"] = {"enable": False}

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result == {"change_type": "no_change"}


def _build_subcanvas_node():
    return {
        "id": "canvas_1",
        "type": "SubCanvas",
        "name": "子画布",
        "loop_config": {"enable": False},
        "pipeline": {
            "activities": {"inner_node": _build_service_node(node_id="inner_node", name="内部节点")},
            "constants": {},
            "gateways": {},
            "flows": {"inner_flow": {"id": "inner_flow", "source": "flow_start", "target": "inner_node"}},
        },
    }


def test_compare_returns_subcanvas_loop_and_nested_pipeline_diff():
    """子画布节点返回 loop_config 变化和内部 pipeline 差异，且仅包含有变更的类别"""
    release_tree = _build_pipeline_tree()
    release_tree["activities"] = {"canvas_1": _build_subcanvas_node()}
    draft_tree = deepcopy(release_tree)
    draft_node = draft_tree["activities"]["canvas_1"]
    draft_node["loop_config"] = {"enable": True, "loop_value": {"value": "1"}}
    draft_node["pipeline"]["activities"]["inner_node"]["name"] = "内部节点-变更"
    draft_node["pipeline"]["flows"]["inner_flow"]["target"] = "flow_end"

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    canvas_diff = result["nodes"]["modified"]["canvas_1"]
    assert canvas_diff["fields"]["loop_config"] == {
        "old": {"enable": False},
        "new": {"enable": True, "loop_value": {"value": "1"}},
    }
    pipeline_diff = canvas_diff["pipeline"]
    assert set(pipeline_diff) == {"nodes", "flows"}
    assert pipeline_diff["nodes"]["modified"]["inner_node"]["fields"]["name"] == {
        "old": "内部节点",
        "new": "内部节点-变更",
    }
    assert pipeline_diff["flows"]["modified"]["inner_flow"]["target"] == {"old": "inner_node", "new": "flow_end"}


def test_compare_returns_variable_field_and_replace_diff():
    """变量字段变化和 custom_type 变化分别返回 modified 与 variable_replaced"""
    release_tree = _build_pipeline_tree()
    release_tree["constants"] = {
        "input_key": _build_variable(value="v1"),
        "custom_key": _build_variable(value="x1", custom_type="input"),
    }
    draft_tree = deepcopy(release_tree)
    draft_tree["constants"]["input_key"]["value"] = "v2"
    draft_tree["constants"]["custom_key"]["custom_type"] = "component_outputs"
    # 保持变量 key 与常量映射 key 对应，避免依赖不相关数据
    draft_tree["constants"]["custom_key"]["key"] = "custom_key"
    release_tree["constants"]["custom_key"]["key"] = "custom_key"

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    variable_diff = result["variables"]["modified"]
    assert variable_diff["input_key"]["value"] == {"old": "v1", "new": "v2"}
    assert variable_diff["custom_key"] == {"change_type": "variable_replaced"}


def test_compare_returns_added_and_deleted_variables():
    """新增或删除变量时返回 added/deleted 列表"""
    release_tree = _build_pipeline_tree()
    draft_tree = deepcopy(release_tree)
    del draft_tree["constants"]["input_key"]
    draft_tree["constants"]["new_key"] = _build_variable(value="v2")

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    assert result["variables"] == {"added": ["new_key"], "deleted": ["input_key"], "modified": {}}


@pytest.mark.parametrize("gateway_type", ["ExclusiveGateway", "ConditionalParallelGateway"])
def test_compare_returns_gateway_conditions_and_default_condition_diff(gateway_type):
    """条件网关与条件平行网关返回分支条件和默认分支差异"""
    release_tree = _build_pipeline_tree()
    release_tree["gateways"] = {
        "gw_1": {
            "id": "gw_1",
            "type": gateway_type,
            "conditions": {"flow_a": {"evaluate": "1 == 1"}},
            "default_condition": {"flow_id": "flow_a"},
        }
    }
    draft_tree = deepcopy(release_tree)
    draft_tree["gateways"]["gw_1"]["conditions"] = {"flow_a": {"evaluate": "1 == 2"}}
    draft_tree["gateways"]["gw_1"]["default_condition"] = {"flow_id": "flow_b"}

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    gateway_diff = result["gateways"]["modified"]["gw_1"]
    assert gateway_diff["conditions"] == {
        "old": {"flow_a": {"evaluate": "1 == 1"}},
        "new": {"flow_a": {"evaluate": "1 == 2"}},
    }
    assert gateway_diff["default_condition.flow_id"] == {"old": "flow_a", "new": "flow_b"}


def test_compare_returns_flow_source_target_and_added_deleted_diff():
    """连线返回 source/target 变化，新增/删除连线附带起止点信息"""
    release_tree = _build_pipeline_tree()
    release_tree["flows"] = {
        "flow_1": {"id": "flow_1", "source": "a", "target": "b"},
        "flow_3": {"id": "flow_3", "source": "x", "target": "y"},
    }
    draft_tree = deepcopy(release_tree)
    draft_tree["flows"] = {
        "flow_1": {"id": "flow_1", "source": "a", "target": "c"},
        "flow_2": {"id": "flow_2", "source": "c", "target": "d"},
    }

    result = release_comparison.compare_draft_and_release(draft_tree, release_tree)

    assert result["change_type"] == "changed"
    assert result["flows"]["modified"]["flow_1"] == {"target": {"old": "b", "new": "c"}}
    assert result["flows"]["added"] == {"flow_2": {"source": "c", "target": "d"}}
    assert result["flows"]["deleted"] == {"flow_3": {"source": "x", "target": "y"}}


def test_diff_fields_supports_dotted_path_and_missing_parent():
    """_diff_fields 支持点号嵌套路径并兼容父级缺失"""
    field = "default_condition.flow_id"

    assert release_comparison._diff_fields(
        {"default_condition": {"flow_id": "f1"}}, {"default_condition": {"flow_id": "f2"}}, (field,)
    ) == {field: {"old": "f1", "new": "f2"}}
    assert release_comparison._diff_fields({}, {"default_condition": {"flow_id": "f2"}}, (field,)) == {
        field: {"old": None, "new": "f2"}
    }


def test_diff_by_key_returns_added_deleted_and_modified():
    """_diff_by_key 正确汇总新增、删除和修改的 key"""
    result = release_comparison._diff_by_key(
        {"same": {"value": 1}, "removed": {"value": 1}},
        {"same": {"value": 2}, "added": {"value": 1}},
        lambda old_item, new_item: (
            {"value": {"old": old_item["value"], "new": new_item["value"]}}
            if old_item["value"] != new_item["value"]
            else None
        ),
        "items",
    )

    assert result == {
        "added": ["added"],
        "deleted": ["removed"],
        "modified": {"same": {"value": {"old": 1, "new": 2}}},
    }


def test_compare_raises_when_common_item_diff_fails(monkeypatch):
    """单项差异计算异常时应向上抛出，避免结果被误判为无变更"""
    release_tree = _build_pipeline_tree()
    draft_tree = deepcopy(release_tree)
    draft_tree["activities"]["node_1"]["name"] = "节点1-变更"

    def _raise_diff(old_node, new_node):
        raise ValueError("diff node failed")

    monkeypatch.setattr(release_comparison, "diff_node", _raise_diff)

    with pytest.raises(ValueError, match="diff node failed"):
        release_comparison.compare_draft_and_release(draft_tree, release_tree)


def test_diff_by_key_reraises_instead_of_skipping_failed_item():
    """_diff_by_key 计算共有项异常时应直接抛出，不静默跳过该 key"""

    def _raise_diff(old_item, new_item):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        release_comparison._diff_by_key({"k1": {}}, {"k1": {}}, _raise_diff, "nodes")
