"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from bkflow.ai_decision.graph import CODE


def canvas(lang="boolrule", keys=("deploy", "capacity", "review")):
    branches = [{"key": k, "name": k, "when": k} for k in keys]
    gate = {
        "type": "ExclusiveGateway",
        "id": "d",
        "name": "决策",
        "incoming": ["first"],
        "outgoing": [],
        "conditions": {},
        "extra_info": {"parse_lang": lang},
        "converge_gateway_id": "join",
        CODE: {"goal": "原因", "context": ["${alarm}"], "branches": branches},
    }
    tree = {
        "id": "root",
        "activities": {},
        "gateways": {
            "d": gate,
            "join": {"type": "ConvergeGateway", "id": "join", "name": "合并", "incoming": [], "outgoing": "last"},
        },
        "flows": {},
        "outputs": [],
        "line": [],
        "location": [],
        "start_event": {"id": "start", "type": "EmptyStartEvent", "name": "开始", "outgoing": "first", "incoming": ""},
        "end_event": {"id": "end", "type": "EmptyEndEvent", "name": "结束", "incoming": ["last"], "outgoing": ""},
        "constants": {
            "${alarm}": {
                "name": "告警",
                "key": "${alarm}",
                "value": "error",
                "source_type": "custom",
                "source_info": {},
                "custom_type": "input",
                "show_type": "show",
                "is_param": False,
            }
        },
    }

    def edge(key, source, target):
        tree["flows"][key] = {"id": key, "source": source, "target": target, "is_default": False}

    edge("first", "start", "d")
    edge("last", "join", "end")
    for b in branches:
        key = b["key"]
        start, end = "to" + key, "from" + key
        edge(start, "d", key)
        edge(end, key, "join")
        gate["outgoing"].append(start)
        gate["conditions"][start] = {"decision_key": key, "name": key, "evaluate": "1 == 0"}
        tree["gateways"]["join"]["incoming"].append(end)
        tree["activities"][key] = {
            "id": key,
            "type": "ServiceActivity",
            "name": key,
            "incoming": [start],
            "outgoing": end,
            "component": {"code": "example", "data": {}},
            "error_ignorable": False,
        }
    return tree
