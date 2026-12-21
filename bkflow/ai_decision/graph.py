"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import copy
import re

from pipeline.exceptions import PipelineException
from pipeline.utils.uniqid import line_uniqid, node_uniqid

CODE = "ai_decision"
ROUTES = "_bkflow_ai_routes_v1"
OUTPUTS = ("selected_branch", "decision_status", "reason", "evidence", "decision_id")
PRIVATE = re.compile(r"password|secret|token|credential|private_key|密钥|密码|凭证", re.I)


def check(ok, message):
    if not ok:
        raise PipelineException("AI 决策：" + message)


def decisions(tree):
    return {k: v for k, v in tree.get("gateways", {}).items() if isinstance(v, dict) and CODE in v}


def _upstream(tree, node):
    seen, pending = set(), [node]
    while pending:
        target = pending.pop()
        for edge in tree["flows"].values():
            if edge["target"] == target and edge["source"] not in seen:
                pending.append(edge["source"])
                seen.add(edge["source"])
    check(node not in seen, "不支持循环回边")
    return seen


def _validate_context(tree, node, keys):
    check(isinstance(keys, list) and 0 < len(keys) <= 32, "请选择决策依据")
    upstream = _upstream(tree, node)
    for key in keys:
        check(isinstance(key, str) and re.fullmatch(r"\${\w+}", key), "引用格式无效")
        var = tree.get("constants", {}).get(key)
        check(var and not any(var.get(k) for k in ("is_sensitive", "sensitive", "is_secret")), "变量不可用")
        check(not PRIVATE.search(key + str(var.get("name", "")) + str(var.get("custom_type", ""))), "请移除敏感变量")
        if var.get("source_type") == "component_outputs":
            sources = var.get("source_info", {})
            check(sources and set(sources) <= upstream and not PRIVATE.search(str(sources)), "仅支持上游非敏感输出")


def validate(tree, node):
    gateway = tree["gateways"][node]
    spec = gateway[CODE]
    check(gateway["type"] == "ExclusiveGateway" and isinstance(spec, dict), "节点类型不匹配")
    check(gateway.get("incoming") and not gateway.get("default_condition"), "需要接入上游且不允许默认条件")
    check(isinstance(spec.get("goal"), str) and 0 < len(spec["goal"].strip()) <= 2000, "请填写决策目标")
    _validate_context(tree, node, spec.get("context"))
    branches = spec.get("branches")
    check(isinstance(branches, list) and 3 <= len(branches) <= 20, "需要 2 至 19 个业务分支和一个转人工分支")
    keys, names = set(), set()
    for item in branches:
        check(isinstance(item, dict), "无效分支")
        key, name = item.get("key"), item.get("name")
        check(isinstance(key, str) and re.fullmatch("[a-z][a-z0-9_]{0,47}", key) and key not in keys, "分支键无效")
        check(isinstance(name, str) and name.strip() and name.strip() not in names, "分支名称为空或重复")
        when = item.get("when")
        check(key == "review" or (isinstance(when, str) and when.strip() and len(when) <= 1000), "请填写判断条件")
        keys.add(key)
        names.add(name.strip())
    check("review" in keys, "缺少转人工分支")
    outgoing = gateway["outgoing"]
    conditions = gateway["conditions"]
    check(len(keys) == len(outgoing) == len(conditions) and set(conditions) == set(outgoing), "请连接全部分支")
    check({c.get("decision_key") for c in conditions.values()} == keys, "分支与连线未一一绑定")
    edges = [e for e in tree["flows"].values() if e["source"] == node]
    check(
        {e["id"] for e in edges} == set(outgoing) and len({e["target"] for e in edges}) == len(keys),
        "分支目标重复或缺失",
    )
    outputs = set()
    for var in tree.get("constants", {}).values():
        fields = (var.get("source_info") or {}).get(node)
        if fields:
            check(len(fields) == 1 and fields[0] in OUTPUTS, "不支持的输出项")
            check(fields[0] not in outputs and var.get("source_type") == "component_outputs", "输出变量重复或来源错误")
            outputs.add(fields[0])


def expression(lang, var, key):
    if lang == "MAKO":
        return "${{{} == '{}'}}".format(var[2:-1], key)
    check(lang in ("FEEL", "boolrule"), "不支持该表达式语言")
    return '"{}" {} "{}"'.format(var, "=" if lang == "FEEL" else "==", key)


def compile_tree(tree):
    """Validate raw input and keep the editable snapshot separate from the runtime graph."""
    if (
        not isinstance(tree, dict)
        or not isinstance(tree.get("activities", {}), dict)
        or not isinstance(tree.get("gateways", {}), dict)
    ):
        return tree
    for act in tree.get("activities", {}).values():
        if not isinstance(act, dict):
            continue
        if isinstance(act.get("component"), dict):
            check(act["component"].get("code") != CODE, "不可直接添加内部插件")
        if isinstance(act.get("pipeline"), dict):
            check(not decisions(act["pipeline"]), "暂不支持嵌套决策")
    if not decisions(tree):
        return tree
    check(tree.get("canvas_mode") != "stage", "暂不支持阶段画布")
    result = copy.deepcopy(tree)
    try:
        expand(result)
    except (KeyError, TypeError, AttributeError) as error:
        raise PipelineException("AI 决策配置不完整") from error
    return result


def expand(tree):
    """Called once before replace_all_id. IDs are remapped by the standard pipeline parser."""
    for node, gateway in decisions(tree).items():
        validate(tree, node)
        spec = gateway[CODE]
        route, bridge = node_uniqid(), line_uniqid()
        var = "${ai_%s}" % route
        check(var not in tree["constants"], "内部变量冲突")
        tree["constants"][var] = {
            "key": var,
            "name": "内部选路",
            "source_type": "component_outputs",
            "source_info": {node: ["route_key"]},
            "source_tag": "ai_decision.route_key",
            "value": "",
            "custom_type": "",
            "show_type": "hide",
            "is_param": False,
        }
        tree["activities"][node] = {
            "id": node,
            "type": "ServiceActivity",
            "name": gateway["name"],
            "incoming": gateway["incoming"],
            "outgoing": bridge,
            "retryable": True,
            "skippable": False,
            "error_ignorable": False,
            "component": {
                "code": CODE,
                "version": "v1.0.0",
                "data": {
                    "context": {"hook": False, "value": {k[2:-1]: k for k in spec["context"]}},
                },
            },
        }
        tree["flows"][bridge] = {"id": bridge, "source": node, "target": route, "is_default": False}
        del tree["gateways"][node]
        tree["gateways"][route] = gateway
        gateway.pop("template_node_id", None)
        gateway.update(id=route, incoming=bridge, decision_var=var)
        lang = (gateway.get("extra_info") or {}).get("parse_lang") or "boolrule"
        for edge, condition in gateway["conditions"].items():
            tree["flows"][edge]["source"] = route
            condition["evaluate"] = expression(lang, var, condition["decision_key"])


def bindings(tree):
    """Use the actual bridge in the frozen snapshot, including after a task clone."""
    for route, gateway in decisions(tree).items():
        if not gateway.get("decision_var"):
            continue
        source = tree["flows"][gateway["incoming"]]["source"]
        if tree["activities"][source]["component"]["code"] == CODE:
            yield source, route, gateway


def fold(tree):
    if not tree or not decisions(tree):
        return tree
    result = copy.deepcopy(tree)
    for node, route, gateway in list(bindings(result)):
        plugin = result["activities"].pop(node)
        result["gateways"].pop(route)
        result["flows"].pop(gateway["incoming"])
        result["constants"].pop(gateway.pop("decision_var"))
        gateway.update(id=node, incoming=plugin["incoming"], template_node_id=plugin.get("template_node_id", node))
        result["gateways"][node] = gateway
        for edge, condition in gateway["conditions"].items():
            result["flows"][edge]["source"] = node
            condition["evaluate"] = ""
    return result
