"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from bkflow.ai_decision.graph import CODE, compile_tree
from bkflow.pipeline_web.preview_base import PipelineTemplateWebPreviewer
from bkflow.template.utils import analysis_pipeline_constants_ref
from tests.decision_canvas import canvas


def test_preview_preserves_decision_context_dependencies():
    """预览保留仅决策使用的变量及间接依赖，裁掉无引用变量。"""
    tree = canvas()
    constants = tree["constants"]
    alarm = constants["${alarm}"]
    constants["${source}"] = dict(alarm, key="${source}", index=1)
    constants["${unused}"] = dict(alarm, key="${unused}", index=0)
    alarm.update(index=2, value="${source}")
    tree["outputs"] = ["${alarm}", "${unused}"]

    PipelineTemplateWebPreviewer.preview_pipeline_tree_exclude_task_nodes(tree)

    assert list(tree["constants"]) == ["${source}", "${alarm}"]
    assert tree["outputs"] == ["${alarm}"]
    compile_tree(tree)


def test_decision_context_counts_as_node_reference():
    """按决策节点统计依据，目标文本不计入变量引用。"""
    tree = canvas()
    tree["gateways"]["d"][CODE].update(context=["${alarm}", "${missing}"], goal="${ignored}")
    refs = analysis_pipeline_constants_ref(tree)
    assert refs["${alarm}"] == {"activities": ["d"], "conditions": [], "constants": []}
    assert refs["${missing}"]["activities"] == ["d"]
    assert "${ignored}" not in refs
