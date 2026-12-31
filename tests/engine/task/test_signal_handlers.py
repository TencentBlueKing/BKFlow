"""任务状态信号处理测试。"""

import pytest
from bamboo_engine import states as bamboo_engine_states
from django.conf import settings
from pipeline.eri.models import State

from bkflow.task.models import TaskInstance, TaskNodeEvent
from bkflow.task.signals.context import (
    is_node_failure_side_effects_suppressed,
    suppress_node_failure_side_effects,
)
from bkflow.task.signals.handlers import bamboo_engine_eri_post_set_state_handler


@pytest.fixture(autouse=True)
def mock_redis_inst(mocker):
    """兼容 master 测试配置未初始化 redis_inst。"""
    mocker.patch.object(settings, "redis_inst", create=True)


def test_failure_side_effect_suppression_only_applies_inside_context():
    """副作用屏蔽仅在指定节点的当前调用上下文内生效。"""
    assert not is_node_failure_side_effects_suppressed("debug-root", "runtime-node")

    with suppress_node_failure_side_effects("debug-root", "runtime-node"):
        assert is_node_failure_side_effects_suppressed("debug-root", "runtime-node")
        assert not is_node_failure_side_effects_suppressed("debug-root", "other-node")

    assert not is_node_failure_side_effects_suppressed("debug-root", "runtime-node")


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("suppressed", [True, False])
def test_failure_side_effects(mocker, suppressed):
    """调试终止抑制回调和通知，普通失败重复信号只通知一次，两者都清理超时。"""
    task = TaskInstance.objects.create(space_id=1, instance_id="root", trigger_method="sub_canvas")
    State.objects.create(node_id="node", root_id="root", version="v1", name=bamboo_engine_states.FAILED)
    mocker.patch("bkflow.task.signals.handlers.is_node_failure_side_effects_suppressed", return_value=suppressed)
    send_message = mocker.patch("bkflow.task.signals.handlers.send_task_message.apply_async")
    timeout_update = mocker.patch("bkflow.task.signals.handlers._node_timeout_info_update")
    for _ in range(2):
        bamboo_engine_eri_post_set_state_handler(
            sender=None,
            node_id="node",
            to_state=bamboo_engine_states.FAILED,
            version="v1",
            root_id="root",
            parent_id="root",
            loop=1,
        )
    event = TaskNodeEvent.objects.get(task_id=task.id)
    assert event.status == (TaskNodeEvent.SUPPRESSED if suppressed else TaskNodeEvent.REVIEW)
    assert send_message.call_count == int(not suppressed)
    assert timeout_update.call_count == 2
