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
from abc import ABCMeta, abstractmethod

from bamboo_engine import states
from pipeline.eri.models import State

from bkflow.task.operations import TaskNodeOperation
from bkflow.task.signals.context import timeout_skip


class NodeTimeoutStrategy(metaclass=ABCMeta):
    TIMEOUT_NODE_OPERATOR = "bkflow_engine"

    @abstractmethod
    def deal_with_timeout_node(self, task, node_id):
        pass


class ForcedFailStrategy(NodeTimeoutStrategy):
    def deal_with_timeout_node(self, task, node_id):
        return dict(TaskNodeOperation(task, node_id).forced_fail(operator=self.TIMEOUT_NODE_OPERATOR))


class ForcedFailAndSkipStrategy(NodeTimeoutStrategy):
    def deal_with_timeout_node(self, task, node_id):
        # 强制失败同步触发信号。跳过尚未返回时不能让自动重试或父回调抢先处理这次失败。
        pending = {"root_id": task.instance_id, "node_id": node_id}
        token = timeout_skip.set(pending)
        skipped = False
        try:
            operation = TaskNodeOperation(task, node_id)
            fail_result = operation.forced_fail(operator=self.TIMEOUT_NODE_OPERATOR)
            if not fail_result.result:
                return dict(fail_result)
            if "version" in pending and not State.objects.filter(**pending, name=states.FAILED).exists():
                return {"result": False, "message": "超时节点状态已变化"}
            result = dict(operation.skip(operator=self.TIMEOUT_NODE_OPERATOR))
            skipped = result["result"]
            return result
        finally:
            timeout_skip.reset(token)
            if not skipped and "version" in pending and State.objects.filter(**pending, name=states.FAILED).exists():
                from bkflow.task.signals.handlers import _handle_failure

                _handle_failure(**pending)


node_timeout_handler = {
    "forced_fail": ForcedFailStrategy(),
    "forced_fail_and_skip": ForcedFailAndSkipStrategy(),
}
