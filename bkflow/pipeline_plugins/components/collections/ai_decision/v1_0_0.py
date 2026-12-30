"""
TencentBlueKing is pleased to support the open source community by making
蓝鲸流程引擎服务 (BlueKing Flow Engine Service) available.
Copyright (C) 2024 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (see LICENSE for details).
We undertake not to change the open source license (MIT license) applicable
to the current version of the project delivered to anyone in the future.
"""

from django.utils.translation import gettext_lazy as _
from pipeline.component_framework.component import Component

from bkflow.pipeline_plugins.components.collections.base import (
    BKFlowBaseService,
    StepIntervalGenerator,
)

__group_name__ = _("蓝鲸服务(BK)")


class DecisionService(BKFlowBaseService):
    """Internal activity generated from the canvas node."""

    plugin_name = "ai_decision"
    __need_schedule__ = True
    interval = StepIntervalGenerator(fix_interval=2)

    def inputs_format(self):
        return []

    def outputs_format(self):
        return []

    def plugin_execute(self, data, parent_data):
        from bkflow.task.decision import enqueue

        pk = enqueue(parent_data.get_one_of_inputs("task_id"), self.id, data.get_one_of_inputs("context"))
        data.set_outputs("attempt", pk)
        return True

    def plugin_schedule(self, data, parent_data, callback_data=None):
        from bkflow.task.decision import poll

        attempt = poll(data.get_one_of_outputs("attempt"), self.id)
        if attempt.status in ("pending", "running"):
            return True
        self.finish_schedule()
        if attempt.status != "finished":
            data.set_outputs("ex_data", attempt.error)
            return False
        # 解释只保留在决策记录中，不进入下游变量或引擎路由。
        for key, value in attempt.result.items():
            if key != "explanation":
                data.set_outputs(key, value)
        return True


class DecisionComponent(Component):
    name = _("AI 决策")
    code = "ai_decision"
    version = "v1.0.0"
    bound_service = DecisionService
    form = ""
