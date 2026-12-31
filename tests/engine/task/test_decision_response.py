"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

import json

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


def _answer():
    return {
        "outcome": "selected",
        "selected_branch": "deploy",
        "reason": "发布异常",
        "evidence": ["alarm"],
        "analysis": {
            "facts": [{"source": "alarm", "summary": "发布后出现故障"}],
            "branches": [
                {"key": "capacity", "matched": False, "reason": "无容量异常"},
                {"key": "deploy", "matched": True, "reason": "故障紧随发布"},
            ],
        },
    }


@pytest.mark.parametrize("abstain", [False, True])
def test_decision_explanation(abstain):
    """按配置顺序展示解释，兜底由平台生成，路由只取核心结果。"""
    answer = _answer()
    if abstain:
        answer.update(outcome="abstained", selected_branch=None)
        answer["analysis"]["branches"][1].update(matched=False, reason="证据不足")
    result = parse(canvas()["gateways"]["d"]["ai_decision"], json.dumps(answer))
    assert result["route_key"] == ("review" if abstain else "deploy")
    assert result["explanation"]["facts"] == answer["analysis"]["facts"]
    assert result["explanation"]["branches"] == answer["analysis"]["branches"][::-1]
    assert "analysis" not in result


@pytest.mark.parametrize(
    "change",
    [
        lambda a: a.update(analysis=None),
        lambda a: a.update(analysis=[]),
        lambda a: a["analysis"].update(facts=[{}]),
        lambda a: a["analysis"].update(branches=[None, None]),
        lambda a: a["analysis"]["facts"][0].update(source="other"),
        lambda a: a["analysis"]["facts"][0].update(summary="密钥"),
        lambda a: a["analysis"]["facts"][0].update(summary="${alarm}"),
        lambda a: a["analysis"]["facts"][0].update(summary="a" * 201),
        lambda a: a["analysis"]["facts"][0].update(raw="private"),
        lambda a: a["analysis"]["branches"].pop(),
        lambda a: a["analysis"]["branches"][0].update(key=[]),
        lambda a: a["analysis"]["branches"][0].update(key="review"),
        lambda a: a["analysis"]["branches"][1].update(key="capacity", matched=False),
        lambda a: a["analysis"]["branches"][0].update(matched=True),
        lambda a: a["analysis"]["branches"][1].update(matched=1),
        lambda a: a["analysis"]["branches"][1].update(reason="password"),
    ],
)
def test_bad_explanation_does_not_change_route(change):
    """扩展内容异常时仍保留核心选路结果。"""
    answer = _answer()
    change(answer)
    result = parse(canvas()["gateways"]["d"]["ai_decision"], json.dumps(answer))
    assert result["route_key"] == "deploy"
    assert "explanation" not in result


def test_duplicate_final_branch_brace():
    """仅兼容模型最后一个候选对象的额外右括号，仍检查路由、重复键和完整边界。"""
    spec = canvas()["gateways"]["d"]["ai_decision"]
    body = json.dumps(_answer())
    broken = body[:-3] + "}" + body[-3:]
    assert parse(spec, broken)["route_key"] == "deploy"
    assert parse(spec, f"```json\n{broken}\n```")["explanation"]
    for invalid in [
        broken + "text",
        broken + body,
        broken.replace("deploy", "unknown"),
        broken.replace('{"outcome"', '{"outcome":"selected","outcome"'),
        broken.replace("branches", "other"),
        body[:-3],
    ]:
        with pytest.raises(ValueError):
            parse(spec, invalid)


def test_verified_excerpts(mocker):
    """只展示输入中确有的短摘录，拒绝模型改写的数字。"""
    from bkflow.ai_decision.inference import infer

    spec = canvas()["gateways"]["d"]["ai_decision"]
    answer = _answer()
    answer["analysis"]["facts"] = [{"source": "alarm", "summary": value} for value in ("94%、95%、97%", "95%、96%、97%")]
    mocker.patch("bkflow.ai_decision.inference.available", return_value=True)
    mocker.patch("bkflow.ai_decision.inference.AiLlmClient.chat_llm", return_value={"text": json.dumps(answer)})
    result = infer(spec, {"alarm": "最后三个采样值：95%、96%、97%"}, username="admin")
    assert result["explanation"]["facts"] == answer["analysis"]["facts"][1:]
    assert result["explanation"]["verified"]
