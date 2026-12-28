"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import pytest

from bkflow.ai_decision.inference import parse
from tests.decision_canvas import canvas

ANSWER = '{"outcome":"selected","selected_branch":"deploy","reason":"符合条件","evidence":["alarm"]}'


@pytest.mark.parametrize("lang", ["json", "JSON", ""])
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_fenced_decision(lang, newline):
    """只解开完整围栏，业务分支和弃权仍按相同规则解析。"""
    spec = canvas()["gateways"]["d"]["ai_decision"]
    abstain = ANSWER.replace('"selected"', '"abstained"').replace('"deploy"', "null")
    for body, expected in [(ANSWER, "deploy"), (abstain, "review")]:
        text = newline.join([f"```{lang}", body, "```"])
        assert parse(spec, f"  {text}\n")["route_key"] == expected


@pytest.mark.parametrize(
    "text",
    [
        f"解释\n```json\n{ANSWER}\n```",
        f"```json\n{ANSWER}\n```\n解释",
        f"```python\n{ANSWER}\n```",
        f"```json\n{ANSWER}",
        f"```json\n{ANSWER}\n```\n```json\n{ANSWER}\n```",
        f"```json\n{ANSWER}{ANSWER}\n```",
        "```json\n" + ANSWER.replace("{", '{"reason":"重复",') + "\n```",
        "```json\n" + ANSWER.replace("deploy", "unknown") + "\n```",
        "```json\n" + ANSWER.replace("alarm", "unknown") + "\n```",
    ],
)
def test_reject_invalid_fenced_decision(text):
    """拒绝不完整或夹杂其他输出的代码块，保留字段校验。"""
    with pytest.raises(ValueError):
        parse(canvas()["gateways"]["d"]["ai_decision"], text)
